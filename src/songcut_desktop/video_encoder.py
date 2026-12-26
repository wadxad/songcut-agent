"""H.264 output shared by the raw cutter, sample and final compositors."""
import subprocess

AUTO='自动 · 优先 NVIDIA 显卡'
CPU='仅 CPU · x264'
SOFTWARE=['-c:v','libx264','-crf','18','-preset','veryfast']
HARDWARE=['-c:v','h264_nvenc','-preset','p4','-tune','hq','-rc','vbr','-cq','18','-b:v','0']


def available():
    # FFmpeg can list NVENC even on computers without a usable driver or free session.
    try:
        result=subprocess.run(['ffmpeg','-v','error','-nostdin','-f','lavfi','-i',
            'color=s=1920x1080:r=30','-frames:v','2',*HARDWARE,'-pix_fmt','yuv420p','-f','null','-'],
            timeout=8,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)
        return result.returncode==0
    except (OSError,subprocess.TimeoutExpired):
        return False


def encode(cfg,progress,temp,write):
    """Retry only encoder errors, never cancellation, bad input or composition errors."""
    hardware=cfg.get('video_encoder',AUTO)==AUTO
    if hardware:
        progress('正在检测 NVIDIA 硬件编码…')
        if available():
            progress('使用 NVIDIA NVENC 硬件编码')
            try:
                write(HARDWARE,'NVENC')
                return 'h264_nvenc'
            except ValueError as exc:
                if 'nvenc' not in str(exc).lower():raise
                temp.unlink(missing_ok=True)
                progress('显卡编码失败，正在切换 CPU 重新编码…')
        else:progress('显卡编码不可用，改用 CPU…')
    write(SOFTWARE,'CPU')
    return 'libx264'
