"""First launch installer. Runs with the isolated CPython bundled in the EXE."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
from http.client import HTTPException
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib.request import urlopen
import maintenance

ROOT = Path(__file__).resolve().parent
HOME = ROOT.parents[1]
PREVIOUS = Path(os.getenv("SONGCUT_PREVIOUS", HOME))
HOSTS = ("https://files.pythonhosted.org/packages/", "https://pypi.tuna.tsinghua.edu.cn/packages/")
LOCK = threading.Lock()


def report(percent, text):
    with LOCK:
        print(f"PROGRESS {percent} {text}", flush=True)


def verify(path, expected, size):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def fetch(entry, cache, offline=False):
    digest, size, relative = entry
    target = cache / relative.rsplit("/", 1)[-1]
    if verify(target, digest, size):
        return target
    if offline:
        raise ValueError("离线组件缺失或校验失败 "+target.name)
    for host in HOSTS * 2:
        tmp = None
        try:
            with urlopen(host+relative, timeout=45) as response:
                if not response.geturl().startswith("https://"):
                    raise ValueError("需要 HTTPS 下载地址。")
                with tempfile.NamedTemporaryFile(dir=cache, delete=False) as stream:
                    tmp = Path(stream.name)
                    while data := response.read(512 * 1024):
                        stream.write(data)
                        if stream.tell() > size:
                            raise ValueError("下载文件超出预期大小。")
            if not verify(tmp, digest, size):
                raise ValueError("文件校验失败。")
            tmp.replace(target)
            return target
        except (OSError, ValueError, EOFError, HTTPException) as exc:
            print(target.name, type(exc).__name__, flush=True)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    raise RuntimeError("无法下载或校验 "+target.name+"，请检查网络后重试。")


def entries_from_lock():
    entries = []
    for line in (ROOT / "wheels.lock").read_text("ascii").splitlines():
        digest, size, relative = line.split()
        entries.append((digest, int(size), relative))
    return entries


def install_packages(cache, offline=False):
    cache.mkdir(parents=True, exist_ok=True)
    entries = entries_from_lock()
    total = sum(row[1] for row in entries)
    done = 0
    paths = []
    report(5, "正在校验内置组件…" if offline else f"正在下载并校验运行组件，共 {total/1e6:.0f} MB")
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fetch, entry, cache, offline):entry for entry in entries}
        for result in as_completed(futures):
            try:
                paths.append(result.result())
            except Exception:
                for job in futures:
                    job.cancel()
                raise
            done += futures[result][1]
            report(5+int(60*done/total), f"已校验 {done/1e6:.1f} / {total/1e6:.0f} MB    ·    {len(paths)} / {len(entries)}")
    report(67, "正在安装界面、推理组件和音视频工具…")
    # Install only the selected, hashed wheels. Never resolve or build packages here.
    requirements = ROOT/"packages.txt"
    requirements.write_text("\n".join(f"{relative.split('/')[-1]} --hash=sha256:{digest}"
                                      for digest,_,relative in entries)+"\n", encoding="ascii")
    env = os.environ.copy()
    env["PIP_CONFIG_FILE"] = os.devnull
    subprocess.run([sys.executable,"-I","-B","-X","utf8","-m","pip","--isolated","--disable-pip-version-check",
                    "--no-cache-dir","install","--only-binary=:all:","--no-index","--no-deps","--no-compile",
                    "--require-hashes","--target",str(ROOT/"Lib"/"site-packages"),"-r",str(requirements)],
                   cwd=cache, env=env, check=True)
    requirements.unlink()
    return paths


def prepare(cache, offline=False):
    paths = []
    report(5, "正在检查可复用的运行组件…")
    if maintenance.reuse(ROOT, PREVIOUS):
        report(67, "已复用校验通过的运行组件。")
    else:
        paths = install_packages(cache, offline)
    # The CED worker loads ONNX Runtime before Qt. Supply the wheel's VC++ runtime
    # next to python.exe so this also works without a system-wide redistributable.
    qt = ROOT/"Lib"/"site-packages"/"PySide6"
    for dll in [*qt.glob("msvcp140*.dll"), qt/"concrt140.dll"]:
        shutil.copyfile(dll, ROOT/dll.name)
    report(84,"正在检查桌面工作台、FFmpeg 和 CPU 推理…")
    subprocess.run([sys.executable,"-I","-B","-X","utf8",str(ROOT/"setup_runtime.py"),"verify"],check=True)
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def check():
    from songcut_desktop.__main__ import configure_media
    configure_media()
    import PySide6.QtMultimedia
    import numpy, onnx, onnxruntime, h5py, cv2
    from songcut_agent.fingerprint import node
    for binary in ("ffmpeg", "ffprobe"):
        subprocess.run([binary,"-version"],check=True,stdout=subprocess.DEVNULL,timeout=20)
    if not node():
        raise RuntimeError("未找到指纹编码运行组件。")
    subprocess.run([node(),"--version"],check=True,timeout=20)
    subprocess.run([sys.executable,"-I","-B","-X","utf8","-m","songcut_desktop","--check"],check=True,timeout=150)


def models(offline=False):
    from songcut_agent.scan import install, model_dir, weights
    missing = []
    for device, pct, title in (("ina",89,"INA 音乐分段"),("cpu",94,"CED 歌声分析")):
        report(pct, "正在准备 "+title+" 模型…")
        target, _, expected = weights(device, model_dir())
        if target.is_file() and maintenance.digest(target) == expected:
            continue
        locations = [ROOT/"offline"/"models"] if offline else [
            PREVIOUS/"models", Path(os.environ["LOCALAPPDATA"])/"SongcutStudio"/"models"]
        for folder in locations:
            source = weights(device, folder)[0]
            if source.is_file() and maintenance.digest(source) == expected:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
                    candidate = Path(tmp)/target.name
                    shutil.copyfile(source, candidate)
                    if maintenance.digest(candidate) != expected:
                        raise ValueError(title+" 模型校验失败。")
                    candidate.replace(target)
                break
        else:
            if offline:
                raise ValueError(title+" 离线模型校验失败。")
        if offline:
            continue
        try:
            install(device,model_dir())
        except (OSError,ValueError,RuntimeError,HTTPException) as exc:
            print(type(exc).__name__,flush=True)
            missing.append(title)
    if missing:
        print("MISSING "+"、".join(missing),flush=True)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "install":
        prepare(Path(sys.argv[2]))
    elif action == "install-offline":
        prepare(ROOT/"offline"/"wheels", offline=True)
    elif action == "verify":
        check()
    elif action in ("models", "models-offline"):
        models(action == "models-offline")
    elif action == "migrate":
        if not (ROOT/"ready").exists():
            if (ROOT/"offline").is_dir():
                shutil.rmtree(ROOT/"offline")
            report(96, "正在记录运行组件校验信息…")
            maintenance.record(ROOT)
        report(98, "正在准备项目与设置目录…")
        maintenance.migrate(HOME, PREVIOUS, os.getenv("SONGCUT_IMPORT") == "1")
    elif action == "cleanup":
        report(99, "正在检查旧版组件…")
        maintenance.cleanup(ROOT)
    else:
        raise SystemExit(2)
