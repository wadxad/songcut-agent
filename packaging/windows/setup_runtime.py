"""First launch installer. Runs with the isolated CPython bundled in the EXE."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import errno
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
HOSTS = {
    "PyPI 官方源": "https://files.pythonhosted.org/packages/",
    "清华镜像": "https://pypi.tuna.tsinghua.edu.cn/packages/",
    "阿里云镜像": "https://mirrors.aliyun.com/pypi/packages/",
    "华为云镜像": "https://mirrors.huaweicloud.com/repository/pypi/packages/",
}
LOCK = threading.Lock()
WHISPER_HOSTS = {
    "Hugging Face": "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/",
    "HF-Mirror": "https://hf-mirror.com/ggerganov/whisper.cpp/resolve/main/",
}
WHISPER_ENTRY = ("394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
                 574041195, "ggml-large-v3-turbo-q5_0.bin")


class Sources:
    """Share failover across workers for this installation only."""

    def __init__(self, hosts=HOSTS):
        self.hosts = hosts
        self.order = list(hosts)
        self.lock = threading.Lock()

    def next_source(self, attempted=()):
        with self.lock:
            return next(name for name in self.order if name not in attempted)

    def failed(self, name, filename, reason):
        with self.lock:
            print(name, filename, reason, flush=True)
            if self.order[0] == name:
                self.order.append(self.order.pop(0))
                print(f"SOURCE {name}下载或校验失败，切换到{self.order[0]}…", flush=True)


def report(percent, text):
    with LOCK:
        print(f"PROGRESS {percent} {text}", flush=True)


def verify(path, expected, size):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def fetch(entry, cache, offline=False, sources=None, progress=None):
    digest, size, relative = entry
    target = cache / relative.rsplit("/", 1)[-1]
    if verify(target, digest, size):
        return target
    if offline:
        raise ValueError("离线组件缺失或校验失败 "+target.name)
    sources = sources or Sources()
    attempted = set()
    while len(attempted) < len(sources.hosts):
        name = sources.next_source(attempted)
        attempted.add(name)
        tmp = None
        try:
            with urlopen(sources.hosts[name]+relative, timeout=45 if progress else 10) as response:
                if not response.geturl().startswith("https://"):
                    raise ValueError("需要 HTTPS 下载地址。")
                length = response.getheader("Content-Length")
                if length is not None and int(length) != size:
                    raise ValueError("下载文件大小不匹配。")
                with tempfile.NamedTemporaryFile(dir=cache, delete=False) as stream:
                    tmp = Path(stream.name)
                    while data := response.read(512 * 1024):
                        stream.write(data)
                        if progress and stream.tell() // 8388608 != (stream.tell()-len(data)) // 8388608:
                            progress(name, stream.tell(), size)
                        if stream.tell() > size:
                            raise ValueError("下载文件超出预期大小。")
            if not verify(tmp, digest, size):
                raise ValueError("文件校验失败。")
            tmp.replace(target)
            return target
        except (OSError, ValueError, EOFError, HTTPException) as exc:
            # A disk error will persist regardless of which server is chosen.
            if isinstance(exc, (PermissionError, FileNotFoundError)) or getattr(exc, "errno", None) == errno.ENOSPC:
                raise
            sources.failed(name, target.name, type(exc).__name__)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    print("FAILED "+target.name,flush=True)
    raise RuntimeError("官方源及国内镜像均未取得有效的 "+target.name+"，请重试或改用离线版。")


def whisper_model(models, bundled=None):
    folder = models/"whisper"
    folder.mkdir(parents=True, exist_ok=True)
    digest, size, filename = WHISPER_ENTRY
    target = folder/filename
    report(90, "正在校验 Whisper Large-v3 Turbo…")
    if verify(target, digest, size):
        return target
    if bundled is not None:
        source = fetch(WHISPER_ENTRY, bundled/"whisper", offline=True)
        source.replace(target)
        return target

    def progress(name, current, total):
        report(90+int(4*current/total), f"{name} · Whisper Large-v3 Turbo {current/1e6:.0f} / {total/1e6:.0f} MB")

    return fetch(WHISPER_ENTRY, folder, sources=Sources(WHISPER_HOSTS), progress=progress)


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
    sources = Sources()
    report(5, "正在校验内置组件…" if offline else f"正在下载并校验运行组件，共 {total/1e6:.0f} MB")
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fetch, entry, cache, offline, sources):entry for entry in entries}
        for result in as_completed(futures):
            try:
                paths.append(result.result())
            except Exception:
                for job in futures:
                    job.cancel()
                raise
            done += futures[result][1]
            source = "内置组件" if offline else "首选 "+sources.next_source()
            report(5+int(60*done/total), f"{source}    ·    已校验 {done/1e6:.1f} / {total/1e6:.0f} MB    ·    {len(paths)} / {len(entries)}")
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
    report(84,"正在检查桌面 Agent、FFmpeg 和 CPU 推理…")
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


def models(bundled):
    from songcut_agent.scan import model_dir, weights
    for device, pct, title in (("ina",88,"INA 音乐分段"),("cpu",89,"CED 歌声分析")):
        report(pct, "正在准备 "+title+" 模型…")
        target, _, expected = weights(device, model_dir())
        if target.is_file() and maintenance.digest(target) == expected:
            continue
        source = weights(device, bundled)[0]
        if maintenance.digest(source) != expected:
            raise ValueError(title+" 内置模型校验失败，请重新下载安装包。")
        target.parent.mkdir(parents=True, exist_ok=True)
        source.replace(target)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "install":
        prepare(Path(sys.argv[2]))
    elif action == "install-offline":
        prepare(ROOT/"offline"/"wheels", offline=True)
    elif action == "verify":
        check()
    elif action == "models":
        models(Path(sys.argv[2]))
        if "--offline" in sys.argv:
            from songcut_desktop import align_assets
            report(90, "正在校验并安装本地歌声对齐模型…")
            target = HOME/"models"/"align"
            target.mkdir(exist_ok=True)
            for name in align_assets.FILES:
                source = align_assets.ensure(ROOT/"offline"/"align", name, False, report)
                if not align_assets.valid(target/name, name):
                    source.replace(target/name)
        weights = whisper_model(HOME/"models", ROOT/"offline" if "--offline" in sys.argv else None)
        report(95, "正在加载 Whisper Large-v3 Turbo，检查本地转写…")
        from songcut_desktop.lyric_worker import load_builtin
        load_builtin(weights,language='yue')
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
