"""Standalone local recording scan. No OneClick installation or API key required."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import urllib.request

from . import ced_inference as engine
from .ced import music_intervals
from .refinement import refine_intervals


def model_dir():
    cache = Path(os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or Path.home()/".cache")
    return cache/"SongcutStudio"/"models"


def weights(device, root):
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
    url = f"https://huggingface.co/mispeech/{target.parent.name}/resolve/{revision}/{target.name}"
    progress(f"正在下载 {target.parent.name} 模型到本机，首次运行需要联网…")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        path = Path(tmp)/target.name
        digest = hashlib.sha256()
        with urllib.request.urlopen(url,timeout=90) as stream, path.open("wb") as f:
            while data := stream.read(1024*1024):
                digest.update(data)
                f.write(data)
        if digest.hexdigest()!=expected:
            raise ValueError("CED 模型校验失败，未安装。")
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


def scan_file(source,mode="auto",progress=print,root=None):
    source = Path(source).resolve(strict=True)
    root = root or model_dir()
    device = choose_device(mode)
    for attempt in [device,"cpu"] if device!="cpu" and mode=="auto" else [device]:
        try:
            path = install(attempt,root,progress)
            progress("正在本地分析 · "+path.parent.name+" · "+attempt)
            frames,ms,quiet = engine.analyze(source,path,attempt,
                lambda elapsed:progress(f"已分析 {elapsed//60000:02}:{elapsed//1000%60:02}"))
            return refine_intervals(music_intervals(frames,ms),[],quiet,ms,frames=frames),attempt
        except (OSError,ImportError,RuntimeError,ValueError):
            if attempt=="cpu" or mode!="auto":
                raise
            progress("GPU 不可用，改用本机 CED-Small CPU。")


def clock(ms):
    return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02}"


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",nargs="?",type=Path)
    parser.add_argument("--device",choices=("auto","cpu","gpu"),default="auto")
    parser.add_argument("--setup",action="store_true",help="Download and verify the model only")
    parser.add_argument("--interactive",action="store_true",help="Choose a video and optionally export clips")
    parser.add_argument("--json",type=Path,help="Save candidates to a new file")
    parser.add_argument("--pick",help="Clip numbers, e.g. 1,3")
    parser.add_argument("--output",type=Path,help="New folder for confirmed clips")
    args = parser.parse_args()
    if args.setup:
        print(install(choose_device(args.device),model_dir()))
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
    parts,device = scan_file(args.source,args.device)
    if args.json:
        with args.json.open("x",encoding="utf8") as f:
            json.dump({"device":device,"candidates":parts},f,ensure_ascii=False,indent=2)
    if not parts:
        print("未检测到持续音乐或演唱，请核对音轨。")
        return
    print(f"找到 {len(parts)} 段候选，歌声和说话比例按窗口统计，请试听确认。")
    for n,s in enumerate(parts,1):
        e = s["ced"]
        print(f"{n:02}  {clock(s['start'])} – {clock(s['end'])}  {e['label']}  "
              f"歌声 {e['vocal_pct']}%  说话 {e['speech_pct']}%")
    if args.interactive and not args.pick:
        args.pick = input("输入要导出的编号（如 1,3），直接回车退出。").strip()
        if not args.output:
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
