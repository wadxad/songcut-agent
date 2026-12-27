"""User-initiated updates from the public stable Windows release."""
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.request import Request, urlopen

from . import __version__

REPO = "wadxad/songcut-agent"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
BASE = f"https://github.com/{REPO}/releases/download"
RELEASES = f"https://github.com/{REPO}/releases"
VERSION = r"v([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})"
EDITIONS = {"Online": "在线安装版", "Offline": "离线安装版"}


def read_url(url):
    return urlopen(Request(url, headers={"User-Agent": "Songcut-Agent/"+__version__}), timeout=25)


def public_release():
    """Resolve GitHub's stable release redirect without an API token or quota."""
    with read_url(RELEASES+"/latest") as response:
        match = re.fullmatch(re.escape(RELEASES+"/tag/")+VERSION, response.geturl())
    if not match:
        raise ValueError("无法核实 GitHub 最新稳定版地址。")
    version = match[1]
    return {"tag_name": "v"+version}


def public_assets(version):
    prefix = f"{BASE}/v{version}/"
    with read_url(prefix+"SHA256SUMS.txt") as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("校验文件需要 HTTPS。")
        lines = response.read(16384).decode("ascii").splitlines()
    assets = []
    for edition in EDITIONS:
        name = f"Songcut-Agent-{version}-win-x64-{edition}.exe"
        hashes = [line[:64] for line in lines if re.fullmatch(r"[0-9a-f]{64}  "+re.escape(name), line)]
        if len(hashes) == 1:
            assets.append(dict(name=name, state="uploaded", digest="sha256:"+hashes[0], size=None))
    return assets


def latest():
    try:
        with read_url(API) as result:
            release = json.loads(result.read(1024*1024))
    except (OSError, HTTPException, ValueError):
        release = public_release()
    if release.get("draft") or release.get("prerelease"):
        return None
    match = re.fullmatch(VERSION, release["tag_name"])
    if not match:
        raise ValueError("发布版本号格式有误。")
    version = match[1]
    if tuple(map(int, version.split("."))) <= tuple(map(int, __version__.split("."))):
        return None
    entries = release["assets"] if "assets" in release else public_assets(version)
    assets = {a["name"]: a for a in entries if a.get("state") == "uploaded"}
    choices = {}
    for edition, title in EDITIONS.items():
        name = f"Songcut-Agent-{version}-win-x64-{edition}.exe"
        if name not in assets:
            continue
        asset = assets[name]
        size = asset["size"]
        digest = asset.get("digest") or ""
        if not ((size is None or 0 < size < 2**31) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
            continue
        url = f"{BASE}/v{version}/{name}"
        label = f"{title}    {size/1e6:.1f} MB" if size else title
        choices[label] = (url, name, size, digest[7:])
    if not choices:
        raise ValueError("新版缺少带 SHA-256 校验信息的 Windows 安装包。")
    return version, choices


def download(asset, directory, progress):
    url, name, size, expected = asset
    directory.mkdir(parents=True, exist_ok=True)
    target = directory/name
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        path = Path(tmp)/name
        with read_url(url) as response, path.open("wb") as out:
            if not response.geturl().startswith("https://"):
                raise ValueError("更新下载需要 HTTPS。")
            if size is None:
                size = int(response.getheader("Content-Length") or 0)
                if not 0 < size < 2**31:
                    raise ValueError("无法核实安装包大小。")
            while chunk := response.read(512*1024):
                if out.tell()+len(chunk) > size:
                    raise ValueError("下载文件过大。")
                out.write(chunk)
                digest.update(chunk)
                progress(int(100*out.tell()/size))
        if path.stat().st_size != size or digest.hexdigest() != expected:
            raise ValueError("安装包大小或 SHA-256 不匹配，已丢弃本次下载。")
        path.replace(target)
        # Only the updater creates receipts. A manually saved EXE has none.
        receipt = target.with_suffix(".sha256")
        if not receipt.exists():
            try:
                with receipt.open("x", encoding="ascii") as stream:
                    stream.write(expected)
            except OSError:
                pass
    return target


def remove_installed_downloads(root):
    from .disk import safe
    folder = root/"updates"
    try:
        if not safe(root) or not safe(folder) or (root/".songcut-root").read_text("ascii").strip() != "songcut-v2":
            return
        for receipt in folder.glob("*.sha256"):
            match = re.fullmatch(r"Songcut-Agent-(\d{1,6}\.\d{1,6}\.\d{1,6})-win-x64-(Online|Offline)\.sha256",receipt.name)
            if not match or tuple(map(int,match[1].split("."))) > tuple(map(int,__version__.split("."))):
                continue
            path = receipt.with_suffix(".exe")
            if not safe(receipt) or receipt.stat().st_size != 64 or not path.is_file() or not safe(path):
                continue
            with path.open("rb") as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest() != receipt.read_text("ascii"):
                    continue
            path.unlink()
            receipt.unlink()
    except (OSError, UnicodeError):
        pass  # The installer can still be running. Retry on the next launch.


def run_dialog(host, title, task, *, determinate=False):
    from PySide6.QtCore import QThread, Signal, QTimer
    from PySide6.QtWidgets import QDialog, QProgressBar, QPushButton, QVBoxLayout, QMessageBox

    class Worker(QThread):
        changed = Signal(int)
        result = error = None

        def progress(self, pct):
            if self.isInterruptionRequested():
                raise InterruptedError()
            self.changed.emit(pct)

        def run(self):
            try:
                self.result = task(self.progress)
            except Exception as exc:
                self.error = exc

    class Dialog(QDialog):
        def reject(self):
            worker.requestInterruption()
            cancel.setEnabled(False)
            cancel.setText("正在取消…")

    worker = Worker()
    dialog = Dialog(host)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(380)
    layout = QVBoxLayout(dialog)
    bar = QProgressBar()
    bar.setRange(0, 100 if determinate else 0)
    cancel = QPushButton("取消")
    cancel.clicked.connect(dialog.reject)
    layout.addWidget(bar)
    layout.addWidget(cancel)
    worker.changed.connect(bar.setValue)
    worker.finished.connect(dialog.accept)
    QTimer.singleShot(0, worker.start)
    dialog.exec()
    worker.wait()
    dialog.deleteLater()
    if not cancel.isEnabled():
        return
    if worker.error:
        QMessageBox.warning(host, title, f"{worker.error}\n可稍后重试，或前往 GitHub Releases 手动下载安装。")
        return
    return worker.result


def request(host):
    from PySide6.QtWidgets import QInputDialog, QMessageBox
    from .core import ROOT, UPDATES
    if host.busy or host.action or getattr(host, "polling", False):
        QMessageBox.information(host, "检查更新", "请等待当前任务结束后再检查更新。")
        return
    checked = run_dialog(host, "正在检查 GitHub 更新", lambda _: latest() or (__version__, {}))
    if checked is None:
        return
    version, choices = checked
    if not choices:
        QMessageBox.information(host, "检查更新", f"当前已是最新稳定版 v{__version__}。")
        return
    choice, ok = QInputDialog.getItem(host, "发现新版本",
        f"v{__version__} → v{version}    选择要下载的安装包\n在线版安装时还会下载运行组件。", list(choices), 0, False)
    if not ok:
        return
    path = run_dialog(host, "正在下载并校验安装包",
                      lambda report: download(choices[choice], UPDATES, report), determinate=True)
    if path is None:
        return
    if QMessageBox.question(host, "更新已就绪",
            f"安装包已通过 SHA-256 校验，保存在\n{path}\n\n退出 Agent 并启动新版安装器？项目和设置会保留。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
        return
    if host.close():
        try:
            subprocess.Popen([str(path), *(["--dir",str(ROOT)] if ROOT else [])], cwd=path.parent)
        except OSError as exc:
            QMessageBox.warning(None, "启动失败", f"{exc}\n请手动运行 {path}")
