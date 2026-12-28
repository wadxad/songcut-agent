"""Local speech removal shared by the Agent, previews and full renders."""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import tempfile
import uuid

from songcut_agent import ced, quality
from . import accompaniment, ced_runtime, core as c, selection, sound, speech_scan, stage


def save_rows(path,rows):
    def ts(v):
        return c.clock(v).replace(".",",")
    path.write_text("\n\n".join(f"{i}\n{ts(a)} --> {ts(b)}\n{text}"
                                for i,(a,b,text) in enumerate(rows,1)),encoding="utf8")


def evidence(t,cfg,report):
    selection.ensure_source(t)
    p = dict(t.get("suggested") or {},start=t["start"],end=t["end"])
    if not t.get("suggested") and not t.get("transcript") and not (c.MODELS/"ced-small"/"model.onnx").is_file():
        return p,[]
    if cfg.get("ced_mode")==ced_runtime.OFF:
        p["ced"] = {}
    elif "overlap" not in p.get("ced",{}) or c.interval(t)!=c.interval(t.get("suggested") or t):
        frames,_ = ced_runtime.analyze(t,cfg.get("ced_mode",ced_runtime.AUTO),report)
        p["ced"] = ced.describe(frames,*c.interval(t)) if frames else {}
    try:
        rows = c.subtitles(t["transcript"]) if t.get("transcript") else []
    except (OSError,ValueError):
        rows = []
    return p,rows


def automatic(t,cfg,report,lyrics):
    """Derive a temporary mix request. Never persist automatic ranges as manual edits."""
    if (t.get("kind")!="clip" or not t.get("auto_speech",True) or t.get("speech")
            or t.get("repair_parent") or cfg.get("ced_mode")==ced_runtime.OFF):
        return t,None
    length = t["end"]-t["start"]
    if not 500<=length<=1800000:
        return t,None
    part,rows = evidence(t,cfg,report)
    start = t["start"]
    protected = [(a+start,b+start) for a,b,_ in lyrics]
    if t.get("intro_enabled") and t.get("intro_range"):
        protected.append(tuple(x+start for x in t["intro_range"]))
    hits = quality.automatic_speech(part,rows,protected)
    bed = t.get("instrumental","")
    demucs = sound.WEIGHT.is_file() and sound.SEPARATOR.is_file()
    spans = []
    reason = ""
    windows,_ = speech_scan.cues(part,rows,lyrics,t.get("intro_range") if t.get("intro_enabled") else None)
    if windows and part.get("ced",{}).get("vocals") and (c.MODELS/"ced-small"/"model.onnx").is_file():
        try:
            path = accompaniment.prepare(c.MODELS,cfg.get("auto_services") is True,report)
            if path:
                path_bed,spans = speech_scan.analyze(t,part,rows,lyrics,path,report)
                if spans:
                    bed = bed or path_bed
                hits = []  # A negative fine check overrides even a coarse positive.
            elif not (bed or demucs):
                reason = "本机未准备伴奏分离模型，已保留原声。"
        except (OSError,ValueError,RuntimeError,ImportError,subprocess.SubprocessError) as exc:
            if "已停止" in str(exc):
                raise
            selection.ensure_source(t)
            reason = "伴奏分离未完成，已保留原声。"
            hits = []
    if hits and not (bed or demucs) and not reason:
        reason = "缺少可用的伴奏分离模型，已保留原声。"
    if spans:
        evidence_labels = ["分离人声 + CED 复核"]*len(spans)
    elif hits and (bed or demucs):
        spans = [[a-start,b-start] for a,b,_ in hits]
        evidence_labels = [why for _,_,why in hits]
    else:
        if reason:
            report(reason)
        return t,dict(spans=[],reason=reason) if reason else None
    selection.ensure_source(t)
    report(f"已定位 {len(spans)} 处停唱插话，正在保留同场伴奏。")
    ranges = ",".join(f"{a/1000:.3f}-{b/1000:.3f}" for a,b in spans)
    return (dict(t,speech=ranges,instrumental=bed,separate=not bed),
            dict(method="同场伴奏替换",spans=spans,evidence=evidence_labels))


def summary(spans):
    stamps = "、".join(f"{c.clock(a)[3:]}–{c.clock(b)[3:]}" for a,b in spans)
    return f"已自动处理 {len(spans)} 处插话，保留伴奏和原时长。\n单曲位置　{stamps}"


def render_summary(path):
    try:
        info = json.loads((Path(path).parent/"工程"/"自动去插话.json").read_text("utf8"))
        if info.get("reason"):
            return info["reason"]
        left,right = info["offset"],info["offset"]+info["body"]
        spans = [(a,b) for a,b in info["spans"] if a<right and b>left]
        if not spans:
            return f"全曲已定位 {len(info['spans'])} 处插话，本次小样未覆盖这些位置。"
        return summary(spans)
    except (OSError,ValueError,KeyError,TypeError):
        return ""


def start(host):
    t = host.t
    cfg = host.cfg.copy()
    if t.get("repair_parent") or t.get("speech"):
        host.reply = "已有修复副本或指定的处理区间，已保留现有设置，避免重复处理。"
        return
    if cfg.get("ced_mode")==ced_runtime.OFF:
        host.reply = "本地歌声分析已关闭，无法区分唱词和说话声，已保留原声。"
        return
    if not 0<=t["start"]<t["end"]<=t["duration"] or not 500<=t["end"]-t["start"]<=1800000:
        raise ValueError("请使用 0.5 秒至 30 分钟的单曲。")
    request = deepcopy(t)
    request["auto_speech"] = True
    keys = ("identity","source","start","end","subtitle","lyric_offset","intro_range","intro_enabled",
            "instrumental","speech","auto_speech","video","check","suggested","transcript")
    original = deepcopy([t.get(k) for k in keys])
    def stamps():
        return [c.stamp(request[k]) for k in ("subtitle","instrumental") if request.get(k)]
    before = stamps()
    def guard():
        if host.t is not t or t["locked"] or original!=[t.get(k) for k in keys] or stamps()!=before:
            raise ValueError("项目或字幕有变化，未应用本次修复。")
        selection.ensure_source(t)
    def work(report):
        selection.ensure_source(request)
        mix,record = automatic(request,cfg,report,stage.lyrics(request))
        if not record or not record["spans"]:
            return None,record
        base = Path(cfg["output"])/"插话修复"/c.safe_name(request["song"] or "单曲")
        base.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=base,ignore_cleanup_errors=True) as temp:
            folder = Path(temp)
            track,_,_ = sound.prepare(dict(mix,sound=sound.RAW),folder,report)
            duration = float(c.run(["ffprobe","-v","error","-show_entries","format=duration",
                                    "-of","csv=p=0",track]))
            if abs(duration*1000-(mix["end"]-mix["start"]))>150:
                raise ValueError("修复音轨时长异常，未应用本次修复。")
            selection.ensure_source(request)
            report("正在保存修复音轨和处理记录…")
            dest = base/uuid.uuid4().hex
            dest.mkdir()
            (dest/"自动去插话.json").write_text(c.encode(dict(record,start=request["start"],
                end=request["end"],identity=request["identity"])),encoding="utf8")
            return track.replace(dest/track.name),record
    def done(result):
        guard()
        track,record = result
        host.speech_count = len(record["spans"]) if record else 0
        if not track:
            host.reply = record["reason"] if record else "没有定位到能安全去除的说话声，已保留原声。"
            host.plan_saved = not record
            return
        t["auto_speech"] = True
        t["speech_result"] = dict(path=str(track),spans=record["spans"],identity=t["identity"],start=t["start"],end=t["end"])
        if not t.get("video") and not t.get("check"):
            t["sample"] = ""
        host.persist()
        host.plan_saved = True
        host.reply = summary(record["spans"])+"\n\n"+str(track)+"\n可发送「播放修复音轨」。后续制作会自动复核，原录播和已导出的文件不变。"
    host.run("正在本机区分说话声和演唱…",work,done,cancellable=True)
