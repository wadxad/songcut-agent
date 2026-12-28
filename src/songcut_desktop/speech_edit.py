"""Local interruption edits for render jobs and optional manual repair copies."""
from pathlib import Path
import tempfile
import uuid
import shutil
import json

from PySide6.QtCore import QUrl, Qt
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QDialog, QFileDialog, QListWidget, QListWidgetItem, QMessageBox
from songcut_agent import ced, quality
from . import ced_runtime, core as c, selection, sound, stage, video_encoder
from .design import button, heading, hint, line, row, combo
from .production import dialog

BED = "保留伴奏 · 同场伴奏或本机 Demucs"
CUT = "剪掉停聊 · 同步拼接音画"
DIALOGUE = "只减说话 · 导入同步的独立说话轨"


def parse(value, length):
    spans = []
    for pair in value.replace("，",",").split(","):
        if not pair.strip():
            continue
        bounds = pair.split("-")
        if len(bounds)!=2:
            raise ValueError("请输入单曲内时间，例如 12.3-14.6, 68-70。")
        x,y = map(c.parse_time,bounds)
        if not 0 <= x <= y-100 < length or y>length or (spans and x<spans[-1][1]):
            raise ValueError("区间需要按时间排序、互不重叠，且在单曲内。")
        spans.append((x,y))
    if not 1 <= len(spans) <= 16:
        raise ValueError("请勾选或输入 1 至 16 处插话。")
    return spans


def kept(length, spans, *, minimum=500):
    out = [(x,y) for x,y in zip([0]+[b for a,b in spans],[a for a,b in spans]+[length]) if x<y]
    if not out or any(y-x<minimum for x,y in out):
        raise ValueError("剪掉后有片段不足半秒，请调整插话区间。")
    return out


def retime(rows, windows):
    offset = 0
    result = []
    for left,right in windows:
        for a,b,text in rows:
            x,y = max(left,a),min(right,b)
            if y-x>=80:
                result.append((x-left+offset,y-left+offset,text))
        offset += right-left
    return result


def save_rows(path,rows):
    def ts(v):
        return c.clock(v).replace(".",",")
    path.write_text("\n\n".join(f"{i}\n{ts(a)} --> {ts(b)}\n{text}"
                                for i,(a,b,text) in enumerate(rows,1)),encoding="utf8")


def prepare_audio(t,work,spans,method,reference,report):
    if method==BED:
        request = dict(t,speech=",".join(f"{a/1000}-{b/1000}" for a,b in spans),
                       sound=sound.RAW,instrumental=reference,separate=not reference)
        track,_,_ = sound.prepare(request,work,report)
        return track
    if method!=DIALOGUE or not reference:
        raise ValueError("需要与单曲等长、同相位、同增益的独立说话轨。")
    seconds = float(c.run(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",reference]))
    length = (t["end"]-t["start"])/1000
    if not abs(seconds-length)<=.025:
        raise ValueError("说话轨与单曲时长不符，请先按采样点对齐。")
    mask = "+".join(f"clip(min((t-{a/1000})/.04,({b/1000}-t)/.04),0,1)" for a,b in spans)
    dest = work/"减去说话.wav"
    sound.ff(["-ss",str(t["start"]/1000),"-t",str(length),"-i",t["source"],"-i",reference,
              "-filter_complex","[0:a:0]aresample=48000,asetpts=PTS-STARTPTS[d];"
              "[1:a:0]aresample=48000,asetpts=PTS-STARTPTS,asetnsamples=n=96:p=0,"
              f"volume='-({mask})':eval=frame[w];[d][w]amix=normalize=0:duration=first[out]",
              "-map","[out]","-c:a","pcm_s24le",dest])
    return dest


def render(t,cfg,work,spans,method,reference,report):
    selection.ensure_source(t)
    length = t["end"]-t["start"]
    if not 0 <= t["start"] < t["end"] <= t["duration"] or not 500 <= length <= 1800000 or method not in (BED,CUT,DIALOGUE):
        raise ValueError("请先选择 0.5 秒至 30 分钟的单曲。")
    windows = kept(length,spans) if method==CUT else [(0,length)]
    expected = sum(b-a for a,b in windows)
    args = ["ffmpeg","-nostdin","-n","-v","error","-progress","pipe:1"]
    if method==CUT:
        # Each retained range gets its own accurate input seek. Fade only the
        # audio at the seams. No overlap, so subtitles keep the same time base.
        filters,streams = [],[]
        for i,(a,b) in enumerate(windows):
            secs = (b-a)/1000
            args += ["-ss",str((t["start"]+a)/1000),"-t",str(secs),"-i",t["source"]]
            filters.append(f"[{i}:v:0]setpts=PTS-STARTPTS[v{i}]")
            filters.append(f"[{i}:a:0]aresample=48000,asetpts=PTS-STARTPTS,"
                           f"afade=t=in:d=0.012,afade=t=out:st={secs-.012:.3f}:d=0.012[a{i}]")
            streams.append(f"[v{i}][a{i}]")
        filters.append("".join(streams)+f"concat=n={len(windows)}:v=1:a=1[v][a]")
        args += ["-filter_complex",";".join(filters),"-map","[v]","-map","[a]"]
    else:
        track = prepare_audio(t,work,spans,method,reference,report)
        args += ["-ss",str(t["start"]/1000),"-t",str(length/1000),"-i",t["source"],
                 "-i",track,"-map","0:v:0","-map","1:a:0"]
    out = work/"修复副本.mkv"
    def write(codec,label):
        c.run([*args,*codec,"-pix_fmt","yuv420p","-c:a","flac","-sample_fmt","s32","-ar","48000",
               "-map_metadata","-1","-map_chapters","-1",out],progress=report)
    video_encoder.encode(cfg,report,out,write)
    meta = c.probe(out)
    if abs(meta["duration"]-expected)>250:
        raise ValueError("拼接后时长异常，未创建副本。")
    report("正在复核副本音画解码…")
    c.run(["ffmpeg","-nostdin","-v","error","-xerror","-progress","pipe:1","-i",out,
           "-map","0:v:0","-map","0:a:0","-f","null","-"],progress=report)
    for name,rows in (("单曲",stage.lyrics(t)),("转写",c.excerpt(t))):
        mapped = retime(rows,windows)
        if mapped:
            save_rows(work/(name+".srt"),mapped)
    selection.ensure_source(t)
    (work/"修复记录.json").write_text(c.encode(dict(source=t["identity"],start=t["start"],end=t["end"],
        method=method,spans=spans,kept=windows,duration=meta["duration"])),encoding="utf8")
    return meta


def evidence(t,cfg,report):
    selection.ensure_source(t)
    p = dict(t.get("suggested") or {},start=t["start"],end=t["end"])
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


def find(t,cfg,report):
    p,rows = evidence(t,cfg,report)
    return [(a-t["start"],b-t["start"],why,safe) for a,b,why,safe in quality.speech_windows(p,rows)]


def automatic(t,cfg,report,lyrics):
    """Use clip-relative times on a render-only copy. Manual edits take precedence."""
    if (t.get("kind")!="clip" or not t.get("auto_speech",True) or t.get("speech")
            or t.get("repair_parent") or cfg.get("ced_mode")==ced_runtime.OFF):
        return t,[],None
    if not t.get("suggested") and not t.get("transcript"):
        return t,[],None
    part,rows = evidence(t,cfg,report)
    start = t["start"]
    protected = [(a+start,b+start) for a,b,_ in lyrics]
    if t.get("intro_enabled") and t.get("intro_range"):
        protected.append(tuple(x+start for x in t["intro_range"]))
    hits = quality.automatic_speech(part,rows,protected)
    if not hits:
        return t,[],None
    # Align edits inwards to whole 30 fps frames and 48 kHz samples.
    spans = [(((a-start+99)//100)*100,((b-start)//100)*100) for a,b,_ in hits]
    bed = t.get("instrumental","")
    keep_music = bool(bed or (sound.WEIGHT.is_file() and sound.SEPARATOR.is_file()))
    method = "同场伴奏替换" if keep_music else "音画同步剪除"
    record = dict(method=method,spans=spans,evidence=[why for _,_,why in hits])
    report(f"检测到 {len(spans)} 处停唱插话，{method}。")
    if keep_music:
        ranges = ",".join(f"{a/1000:.3f}-{b/1000:.3f}" for a,b in spans)
        return dict(t,speech=ranges,instrumental=bed,separate=not bed),[],record
    return t,spans,record


def cut_filters(spans):
    """Remove the same time ranges from composed frames and the final audio mix."""
    if not spans:
        return "",""
    def keep(rate):
        drop = "+".join(f"between(n,{a*rate//1000},{b*rate//1000-1})" for a,b in spans)
        return f"'not({drop})'"
    video = f"select={keep(30)},setpts=N/(30*TB),"
    # Fixed 10 ms audio blocks, with a short fade on both sides of each seam.
    fades = ",".join(f"afade=t=out:st={(a-20)/1000}:d=0.02:enable='lt(t,{a/1000})',"
                     f"afade=t=in:st={b/1000}:d=0.02:enable='gte(t,{b/1000})'" for a,b in spans)
    audio = (f"aresample=48000,asetpts=N/SR/TB,asetnsamples=n=480:p=0,{fades},"
             f"aselect={keep(100)},asetpts=N/SR/TB")
    return video,audio


def render_summary(path):
    try:
        info=json.loads((Path(path).parent/"工程"/"自动去插话.json").read_text("utf8"))
        left,right=info["offset"],info["offset"]+info["body"]
        spans=[(a,b) for a,b in info["spans"] if a<right and b>left]
        if not spans:
            return "本次小样未覆盖检测到的插话区间。"
        return f"已自动处理 {len(spans)} 处插话（{info['method']}），请试听衔接。"
    except (OSError,ValueError,KeyError,TypeError):
        return ""


def options(host,t,windows):
    d,lay = dialog(host,"处理插话",730,560)
    lay.addWidget(heading("先试听，再选择处理区间"))
    lay.addWidget(hint("时间从单曲开头计算。CED 是粗定位，可能误判念白和说唱。重叠或不确定的区间默认保留。"))
    items = QListWidget()
    ranges = line("单曲内秒数，例如 12.3-14.6, 68-70")
    fmt = lambda a,b: f"{a/1000:.3f}-{b/1000:.3f}"
    for a,b,why,safe in windows:
        item = QListWidgetItem(f"{fmt(a,b)}     {why}     "+("疑似停唱插话" if safe else "可能有歌声，请核对"))
        item.setCheckState(Qt.Checked if safe else Qt.Unchecked)
        items.addItem(item)
    def update(*_):
        ranges.setText(", ".join(fmt(a,b) for i,(a,b,_,_) in enumerate(windows)
                                if items.item(i).checkState()==Qt.Checked))
    items.itemChanged.connect(update)
    update()
    if not windows:
        lay.addWidget(hint("没有定位到可靠插话。可手填起止时间，或取消以保留原声。"))
    def listen():
        if items.currentRow()<0:
            return
        a,b,_,_ = windows[items.currentRow()]
        host.pause_preview()
        host.seek(t["start"]+max(0,a-3000))
        host.limit = min(t["end"],t["start"]+b+3000)
        host.play_preview()
    lay.addWidget(items)
    lay.addLayout(row((ranges,1),button("试听当前行",listen)))
    method = combo([BED,CUT,DIALOGUE])
    if (not t.get("instrumental") and not (sound.WEIGHT.is_file() and sound.SEPARATOR.is_file())
            and any(why=="合并间隔" for a,b,why,safe in windows)):
        method.setCurrentText(CUT)
    path = line("同场伴奏可留空使用已安装的 Demucs。剪掉停聊不需要音轨。")
    path.setText(t.get("instrumental",""))
    def pick():
        chosen,_ = QFileDialog.getOpenFileName(d,"导入与单曲对齐的音轨","","音频 (*.wav *.flac *.m4a *.aac *.mp3)")
        if chosen:
            path.setText(chosen)
    method.currentIndexChanged.connect(lambda *_:path.clear())
    lay.addWidget(method)
    lay.addLayout(row((path,1),button("选择音轨",pick)))
    lay.addWidget(hint("伴奏替换也会削弱唱声。剪掉停聊会缩短画面和字幕。独立说话轨必须只含说话、采样对齐且增益一致。所有方法都只创建新副本。"))
    lay.addLayout(row(button("保留原声",d.reject),1,button("生成对比试听",d.accept,"primary")))
    try:
        while d.exec()==QDialog.Accepted:
            try:
                spans = parse(ranges.text(),t["end"]-t["start"])
                ref = path.text().strip() if method.currentText()!=CUT else ""
                if method.currentText()==CUT:
                    kept(t["end"]-t["start"],spans)
                elif ref and not Path(ref).is_file():
                    raise ValueError("找不到所选音轨。")
                elif method.currentText()==DIALOGUE and not ref:
                    raise ValueError("请导入单独的说话轨，不要使用混有歌声的人声轨。")
                elif not ref and not (sound.WEIGHT.is_file() and sound.SEPARATOR.is_file()):
                    raise ValueError("未安装 Demucs。可选择同步伴奏，或在停唱时改用「剪掉停聊」。")
                return spans,method.currentText(),ref
            except ValueError as exc:
                QMessageBox.information(d,"核对设置",str(exc))
    finally:
        host.pause_preview()
        d.deleteLater()


def compare(host,t,file,spans,method):
    d,lay = dialog(host,"试听修复副本",620,240)
    lay.addWidget(heading("对比原声与处理结果"))
    lay.addWidget(hint("试听前后各约 3 秒。留意误删歌声、残留说话、音量跳变与衔接。确认后新建独立单曲，原项目不会改变。"))
    area = combo([f"{i+1}    {c.clock(a)} – {c.clock(b)}" for i,(a,b) in enumerate(spans)])
    lay.addWidget(area)
    audio = QAudioOutput(host.audio.device(),d)
    audio.setVolume(host.audio.volume())
    audio.setMuted(host.audio.isMuted())
    player = QMediaPlayer(d)
    player.setAudioOutput(audio)
    limit = [0]
    pending = [None]
    def loaded(status):
        if status==QMediaPlayer.LoadedMedia and pending[0] is not None:
            player.setPosition(pending[0])
            pending[0] = None
            player.play()
    player.mediaStatusChanged.connect(loaded)
    def play(after):
        player.stop()
        n = area.currentIndex()
        a,b = spans[n]
        if after and method==CUT:
            a -= sum(v-u for u,v in spans[:n])
            b = a
        offset = 0 if after else t["start"]
        limit[0] = offset+b+3000
        url = QUrl.fromLocalFile(str(file if after else t["source"]))
        pending[0] = offset+max(0,a-3000)
        if player.source()==url and player.isSeekable():
            loaded(QMediaPlayer.LoadedMedia)
        else:
            player.setSource(url)
    player.positionChanged.connect(lambda v: player.stop() if v>=limit[0] and player.isPlaying() else None)
    lay.addLayout(row(button("听原声",lambda:play(False)),button("听副本",lambda:play(True)),1,
                      button("放弃",d.reject),button("保存为新单曲",d.accept,"primary")))
    try:
        return d.exec()==QDialog.Accepted
    finally:
        player.stop()
        player.setSource(QUrl())
        d.deleteLater()


def save_copy(t,work,meta,cfg):
    folder = Path(cfg["output"])/"插话修复"/uuid.uuid4().hex
    folder.mkdir(parents=True)
    for name in ("修复副本.mkv","单曲.srt","转写.srt","修复记录.json"):
        if (work/name).is_file():
            shutil.copyfile(work/name,folder/name)
    source = folder/"修复副本.mkv"
    return c.task(kind="clip",parent_id=t["parent_id"],version_label="插话修复",source=str(source),
        start=0,end=meta["duration"],duration=meta["duration"],info=meta["info"],identity=c.stamp(source),
        song=t["song"],artist=t["artist"],original=t["original"],video_mode=c.LIVE,
        art_policy=c.art_policy(t),art_custom=t.get("art_custom",False),
        repair_parent=t["id"],subtitle=str(folder/"单曲.srt") if (folder/"单曲.srt").exists() else "",
        transcript=str(folder/"转写.srt") if (folder/"转写.srt").exists() else "",
        notes="插话修复副本。请核对新时间轴，制作设置需重新确认。")


def start(host):
    t = host.t
    cfg = host.cfg.copy()
    def guard():
        if host.t is not t or t["locked"]:
            raise ValueError("项目已切换或锁定，停止修复。")
        selection.ensure_source(t)
    def ready(windows):
        guard()
        args = options(host,t,windows)
        if not args:
            host.reply = "已保留原声。"
            return
        temp = tempfile.TemporaryDirectory(prefix="songcut-speech-",ignore_cleanup_errors=True)
        work = Path(temp.name)
        def done(meta):
            try:
                guard()
                if not compare(host,t,work/"修复副本.mkv",*args[:2]):
                    host.reply = "已放弃副本，原项目未修改。"
                    return
                guard()
                new = save_copy(t,work,meta,cfg)
                host.plan_loop = None
                host.new(new)
                host.chat.refresh()
                host.reply = "已另建插话修复副本。请复查歌词和切点，原单曲仍在左侧。"
            finally:
                temp.cleanup()
        host.run("正在处理插话…",lambda p:render(t,cfg,work,*args,p),done,cancellable=True)
    host.run("正在本地定位插话…",lambda p:find(t,cfg,p),ready,cancellable=True)
