"""Local FFmpeg adapter for trusted recordings supplied by the user."""
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .workflow import Step
from .ced_inference import ffmpeg


def duration_ms(source: Path) -> int:
    if not shutil.which("ffprobe"):
        # The imageio binary is sufficient on a clean machine, without ffprobe.
        result = subprocess.check_output([ffmpeg(),"-v","error","-nostdin","-i",str(source.resolve(strict=True)),
            "-map","0:a:0","-c","copy","-progress","pipe:1","-f","null","-"],
            text=True,timeout=600)
        times = [int(s.split("=")[1]) for s in result.splitlines()
                 if s.startswith("out_time_us=") and s.split("=")[1].isdigit()]
        if not times:
            raise ValueError("Cannot measure the recording duration")
        return round(max(times)/1000)
    data = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
        "-of", "json", str(source.resolve(strict=True)),
    ], timeout=60)
    info = json.loads(data)
    streams = {s["codec_type"] for s in info["streams"]}
    if not {"video", "audio"} <= streams:
        raise ValueError("The recording must have video and audio streams")
    return round(float(info["format"]["duration"]) * 1000)


def export_selection(step: Step, source: Path, output: Path) -> list[Path]:
    """Render selected ranges into a new directory. Refuse to overwrite any files."""
    if step.action != "build" or not step.selected:
        raise ValueError("Expected a confirmed project selection")
    source = source.resolve(strict=True)
    duration = duration_ms(source)
    cuts = [(n, *step.intervals[n - 1]) for n in step.selected]
    if any(end > duration or end - start < 500 for _, start, end in cuts):
        raise ValueError("Cuts must be inside the recording and at least 500 ms long")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        names = []
        for number, start, end in cuts:
            name = f"clip-{number:03d}.mkv"
            target = Path(temp) / name
            subprocess.run([
                ffmpeg(), "-nostdin", "-v", "error", "-n",
                "-ss", f"{start / 1000:.3f}", "-i", str(source),
                "-t", f"{(end - start) / 1000:.3f}", "-map", "0:v:0", "-map", "0:a:0",
                "-map_metadata", "-1", "-map_chapters", "-1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "flac", str(target),
            ], check=True)
            if abs(duration_ms(target) - (end - start)) > 500:
                raise ValueError(f"Unexpected output duration for {name}")
            names.append(name)
        output.mkdir()
        for name in names:
            shutil.move(Path(temp) / name, output / name)
    return [output / name for name in names]
