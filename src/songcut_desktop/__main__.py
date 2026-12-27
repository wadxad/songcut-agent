"""Start the Windows studio with a self-contained media toolchain."""
import os
from pathlib import Path
import shutil
import sys


def configure_media():
    if (Path(sys.executable).parent/"python312._pth").is_file() or not all(
            shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        from importlib.metadata import distribution
        folder = distribution("ffmpeg-binaries").locate_file("ffmpeg/binaries/bin")
        if not all((folder / name).is_file() for name in ("ffmpeg.exe", "ffprobe.exe")):
            raise RuntimeError("请安装 Windows 64 位版 FFmpeg 和 FFprobe。")
        os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


def main():
    if sys.platform != "win32":
        raise SystemExit("桌面版目前支持 Windows。其他平台可运行 songcut-scan。")
    configure_media()
    if "--setup-whisper" in sys.argv:
        import whisper
        from .core import MODELS
        whisper.load_model("base", device="cpu", download_root=str(MODELS/"whisper"))
        print("已准备本地 Whisper base。")
        return
    if "--check" in sys.argv:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from tempfile import TemporaryDirectory
        # Import the UI after redirecting all desktop state to an empty workspace.
        with TemporaryDirectory() as tmp:
            os.environ["LOCALAPPDATA"] = tmp
            from songcut_agent import storage
            storage.ROOT = Path(tmp)
            from PySide6.QtWidgets import QApplication
            from . import core, agent_studio
            app = QApplication([])
            store = core.Store()
            window = agent_studio.AgentStudio(store)
            app.processEvents()
            assert not window.tasks and window.chatting()
            window.close()
            store.conn.close()
            print("Agent 启动自检通过。")
        return
    from .agent_studio import AgentStudio
    from .studio import main as launch
    launch(AgentStudio)


if __name__ == "__main__":
    main()
