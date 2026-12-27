"""Inspect installed data. Only known, replaceable files are eligible for cleanup."""
from pathlib import Path
import re
import sys

FOLDERS = {
    "runtime": "运行组件", "models": "模型", "projects": "项目与对话", "config": "设置与登录资料",
    "cache": "缓存与临时文件", "updates": "更新安装包", "logs": "安装日志", "output": "默认作品目录",
}


def safe(path):
    return not (path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def usage(folder):
    try:
        if not safe(folder):
            return 0
        if folder.is_file():
            return folder.stat().st_size
        return sum(usage(p) for p in folder.iterdir())
    except OSError:
        return 0


def sizes(root):
    return {key: usage(root/key) for key in FOLDERS}


def candidates(root):
    if not safe(root) or (root/".songcut-root").read_text("ascii").strip() != "songcut-v2":
        return
    lock = Path(sys.executable).parent/"wheels.lock"
    wheels = {line.split()[-1].split("/")[-1] for line in lock.read_text("ascii").splitlines()
              if line.endswith(".whl")} if lock.is_file() else set()
    patterns = {
        "cache/ced-cache": r"[a-f0-9]{64}\.json",
        "cache/lyrics-timing": r"[a-f0-9]{24}(words|phrases)\.json",
        "cache/downloads": None,
        "updates": r"Songcut-Agent-\d+\.\d+\.\d+-win-x64-(Online|Offline)\.(exe|sha256)",
    }
    for folder, pattern in patterns.items():
        path = root/folder
        try:
            if not safe(path.parent) or not safe(path):
                continue
            for file in path.iterdir():
                if (file.name in wheels if pattern is None else re.fullmatch(pattern, file.name)):
                    if safe(file) and file.is_file():
                        yield file
        except OSError:
            continue


def clear(root):
    freed = 0
    for path in candidates(root):
        try:
            size = path.stat().st_size
            path.unlink()
            freed += size
        except OSError:
            continue
    return freed


def display(size):
    if size >= 1024**3:
        return f"{size/1024**3:.2f} GB"
    if size >= 1024**2:
        return f"{size/1024**2:.1f} MB"
    return f"{(size+1023)//1024} KB"


def show_storage(host):
    from PySide6.QtCore import QUrl, Qt
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QMessageBox, QVBoxLayout
    from .core import ROOT
    from .design import button, hint, row
    from .updates import run_dialog

    dialog = QDialog(host)
    dialog.setWindowTitle("存储与缓存")
    dialog.setMinimumWidth(570)
    layout = QVBoxLayout(dialog)
    location = QLabel(str(ROOT))
    location.setTextInteractionFlags(Qt.TextSelectableByMouse)
    location.setWordWrap(True)
    layout.addLayout(row((location,1), button("打开安装目录",
        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(ROOT))), "outline")))
    grid = QGridLayout()
    labels = {}
    for i, (folder, desc) in enumerate(FOLDERS.items()):
        labels[folder] = QLabel("计算中…")
        grid.addWidget(QLabel(desc), i, 0)
        grid.addWidget(hint(folder), i, 1)
        grid.addWidget(labels[folder], i, 2, Qt.AlignRight)
    layout.addLayout(grid)
    layout.addWidget(hint("清理范围仅含分段和歌词分析缓存、下载的依赖包与更新安装包。\n会保留模型、项目、配置、作品和正在使用的临时目录。"))

    def refresh():
        result = run_dialog(dialog, "正在计算目录占用", lambda _: sizes(ROOT))
        if result:
            for folder, size in result.items():
                labels[folder].setText(display(size))

    def clean():
        if QMessageBox.question(dialog, "清理缓存", "确认删除上述可重新生成或下载的文件？",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        freed = clear(ROOT)
        QMessageBox.information(dialog, "清理完成", f"已释放 {display(freed)}。占用中的文件会保留。")
        refresh()

    layout.addLayout(row(button("清理缓存", clean, "outline"), 1, button("完成", dialog.accept, "primary")))
    refresh()
    dialog.exec()
