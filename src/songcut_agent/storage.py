"""Paths for the Windows distribution. Source checkouts keep their own workspace."""
import os
from pathlib import Path
import sys


def installed_root():
    runtime = Path(sys.executable).resolve().parent
    if runtime.parent.name != "runtime" or not (runtime/"python312._pth").is_file():
        return None
    root = runtime.parent.parent
    return root if (root/".songcut-root").is_file() else None


def agent_workspace():
    if ROOT:
        return ROOT/"projects"
    legacy = Path(os.environ["LOCALAPPDATA"])/"SongcutAgent"
    pointer = legacy/"install.path"
    if pointer.is_file():
        root = Path(pointer.read_text("utf-8-sig").strip())
        if root.is_absolute() and (root/".songcut-root").is_file():
            return root/"projects"
        raise ValueError("安装目录不可用，请用 --workspace 指定项目目录。")
    return legacy


ROOT = installed_root()
