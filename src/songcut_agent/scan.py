"""Standalone local recording scan. Built-in INA and CED models, no API key required."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.request

from . import ced_inference as engine
from . import ina
from .ced import music_intervals
from .refinement import refine_intervals


def model_dir():
    from .storage import ROOT
    if ROOT:
        return ROOT/"models"
    cache = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or Path.home()/".cache")
    return cache/"SongcutStudio"/"models"


def weights(device, root):
    if device == "ina":
        return root/"ina"/ina.NAME,None,ina.SHA256
    if device == "cpu":
        return root/"ced-small"/"model.onnx",engine.SMALL_REVISION,engine.SMALL_SHA256
    return root/"ced-base"/"model.safetensors",engine.REVISION,engine.SHA256


def install(device, root, progress=print):
    """Only download pinned data, verify before replacing anything."""
    target,revision,expected = weights(device,root)
    if target.is_file():
        with target.open("rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest() == expected:
                return target
    target.parent.mkdir(parents=True,exist_ok=True)
    url = ina.URL if device=="ina" else f"https://huggingface.co/mispeech/{target.parent.name}/resolve/{revision}/{target.name}"
    progress(f"正在下载 {target.parent.name} 模型到本机，首次运行需要联网…")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp)/target.name
        digest = hashlib.sha256()
        with urllib.request.urlopen(url,timeout=90) as stream, path.open("wb") as f:
            while data := stream.read(1024*1024):
                digest.update(data)
                f.write(data)
        if digest.hexdigest()!=expected:
            raise ValueError(f"{target.parent.name} 模型校验失败，未安装。")
        path.replace(target)
    return target


def choose_device(mode):
    if mode!="cpu":
        try:
            import torch
            import safetensors
            if torch.cuda.is_available():
                return "cuda:0"
        except (ImportError, OSError, RuntimeError):
            pass
        if mode=="gpu":
            raise ValueError("没有可用的 CUDA 运行环境，请选 auto 或 cpu。")
    return "cpu"


def _ced(source, mode, device, progress, root):
    for attempt in [device,"cpu"] if device!="cpu" and mode=="auto" else [device]:
        try:
            path = install(attempt,root,progress)
            progress("正在本地分析 · "+path.parent.name+" · "+attempt)
            frames,ms,quiet = engine.analyze(source,path,attempt,
                lambda elapsed:progress(f"已分析 {elapsed//60000:02}:{elapsed//1000%60:02}"))
            return frames,ms,quiet,attempt
        except (OSError,ImportError,RuntimeError,ValueError):
            if attempt=="cpu" or mode!="auto":
                raise
            progress("GPU 不可用，改用本机 CED-Small CPU。")


def _backend(value):
    # Accept pre-1.0.3 scripts without advertising the retired name in --help.
    return "ina" if value == "oneclick" else value


def scan_file(source,mode="auto",progress=print,root=None,*,backend="auto"):
    backend = _backend(backend)
    source = Path(source).resolve(strict=True)
    root = root or model_dir()
    if backend not in ("auto","ina","ced") or mode not in ("auto","cpu","gpu"):
        raise ValueError("不支持的分段方式。")
    if backend=="ina" and mode=="gpu":
        raise ValueError("内置 INA 分段使用 CPU，强制 GPU 请使用 CED。")
    parts = None
    if backend!="ced" and mode!="gpu":
        try:
            path = install("ina",root,progress)
            progress("INA 音乐分段 · CPU")
            parts = ina.analyze(source,path,lambda ms:progress("INA · "+clock(ms)))
            if backend=="ina":
                return parts,"cpu"
        except (OSError,ImportError,RuntimeError,ValueError) as exc:
            if backend=="ina":
                raise
            progress(f"内置分段不可用，继续 CED 分段。{exc}")
    try:
        frames,ms,quiet,device = _ced(source,mode,choose_device(mode),progress,root)
    except (OSError,ImportError,RuntimeError,ValueError) as exc:
        if parts is None:
            raise
        progress(f"CED 不可用，保留 INA 分段。{exc}")
        return parts,"cpu"
    seeds = parts or music_intervals(frames,ms)
    return refine_intervals(seeds,[],quiet,ms,frames=frames),device


def show(parts):
    for n,s in enumerate(parts,1):
        e = s.get("ced")
        detail = (f"{e['label']}  歌声 {e['vocal_pct']}%  说话 {e['speech_pct']}%" if e else "")
        hints = list(dict.fromkeys(h["song"] for h in s.get("matches",[])))
        titles = "  待核实 · "+" / ".join(hints) if hints else ""
        print(f"{n:02}  {clock(s['start'])} – {clock(s['end'])}  {s['origin']}  {detail}{titles}")


def clock(ms):
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}"


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",nargs="?",type=Path)
    parser.add_argument("--device",choices=("auto","cpu","gpu"),default="auto")
    parser.add_argument("--backend",type=_backend,choices=("auto","ina","ced"),default="auto",
                        help="Default: built-in INA segmentation followed by CED review")
    parser.add_argument("--identify",action="store_true",
                        help="Send up to 3 local fingerprints per candidate to NetEase for title suggestions")
    parser.add_argument("--setup",action="store_true",help="Download and verify the model only")
    parser.add_argument("--interactive",action="store_true",help="Choose a video and optionally export clips")
    parser.add_argument("--json",type=Path,help="Save candidates to a new file")
    parser.add_argument("--pick",help="Clip numbers, e.g. 1,3")
    parser.add_argument("--output",type=Path,help="New folder for confirmed clips")
    args = parser.parse_args()
    if args.backend=="ina" and args.device=="gpu":
        parser.error("内置 INA 分段使用 CPU，强制 GPU 请使用 CED。")
    if args.setup:
        devices = []
        if args.backend!="ced" and args.device!="gpu":
            devices.append("ina")
        if args.backend!="ina":
            devices.append(choose_device(args.device))
        errors = []
        for device in devices:
            try:
                print(install(device,model_dir()))
            except (OSError,ValueError,RuntimeError) as exc:
                errors.append(f"{device} 模型安装失败。{exc}")
        if args.identify:
            from . import fingerprint
            print(fingerprint.install(model_dir()))
        if errors:
            raise ValueError("\n".join(errors))
        return
    if args.interactive and not args.source:
        from tkinter import Tk, filedialog
        ui = Tk()
        ui.withdraw()
        name = filedialog.askopenfilename(title="选择本地录播")
        ui.destroy()
        if not name:
            return
        args.source = Path(name)
    if not args.source:
        parser.error("Provide a recording or --interactive")
    if args.pick and not args.output:
        parser.error("--pick requires --output")
    if args.json and args.json.exists():
        raise FileExistsError(args.json)
    parts,device = scan_file(args.source,args.device,backend=args.backend)
    if parts:
        print(f"找到 {len(parts)} 段候选，请试听确认。")
        show(parts)
        if args.interactive and not args.pick and not args.identify:
            choice = input("输入导出编号（如 1,3），回车退出。输入 S 同意向网易云发送每段最多 3 个指纹查询歌名。").strip()
            args.identify = choice.lower()=="s"
            if not args.identify:
                args.pick = choice
        if args.identify:
            from .fingerprint import identify
            identify(parts,args.source,model_dir())
            show(parts)
    if args.json:
        with args.json.open("x",encoding="utf8") as f:
            json.dump({"device":device,"candidates":parts},f,ensure_ascii=False,indent=2)
    if not parts:
        print("未检测到持续音乐或演唱，请核对音轨。")
        return
    if args.interactive:
        if args.pick is None:
            args.pick = input("输入要导出的编号（如 1,3），直接回车退出。").strip()
        if args.pick and not args.output:
            from datetime import datetime
            args.output = args.source.parent / ("Songcut-"+datetime.now().strftime("%Y%m%d-%H%M%S"))
    if args.pick:
        from .workflow import SongcutAgent
        from .selection import parse_selection
        from .media import export_selection
        with SongcutAgent() as agent:
            step = agent.start("local","projects")
            step = agent.resume(step,[[s["start"],s["end"]] for s in parts])
            step = agent.resume(step,parse_selection(args.pick,allow_bare=True))
            for clip in export_selection(step,args.source,args.output):
                print(clip)


def main():
    try:
        run()
    except (OSError,ValueError,RuntimeError,ImportError) as exc:
        print(str(exc),file=sys.stderr)
        raise SystemExit(1) from exc


if __name__=="__main__":
    main()
