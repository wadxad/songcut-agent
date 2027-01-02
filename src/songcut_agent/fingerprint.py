"""Opt-in song title lookup. Decode locally, send only a fingerprint for matching."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import urllib.parse
import urllib.request
import uuid

from .ced_inference import ffmpeg
from .refinement import sample_windows

PACKAGE = "https://registry.npmjs.org/ncm-audio-recognize/-/ncm-audio-recognize-1.4.0.tgz"
DIGEST = "479f0cf56880b18d04824a2cfe6989fe8b34d1f2891f295841fc72ecffdffa2d"
FILES = {
    "sandbox.bundle.cjs": "ac81ef0d783e9048c5eebcaac0b367d330149d72aa1a6d8f2f30fb99e3ad46b3",
    "afp.wasm": "8064415bb66e45410e88877f07cd007a3ae62ebf463aac13c159a8f13e4c8fe8",
}
ENCODE = """
const fs = require('node:fs');
globalThis.crypto ??= require('node:crypto').webcrypto;
globalThis.msCrypto = globalThis.crypto;
const encoder = require('./sandbox.bundle.cjs');
const data = fs.readFileSync(0);
const samples = new Float32Array(data.buffer, data.byteOffset, data.byteLength / 4);
const track = {sampleRate:48000, numberOfChannels:1, length:samples.length,
               getChannelData: () => samples};
Promise.resolve(encoder.Encode(track, 4, 6, 0)).then(x => process.stdout.write(JSON.stringify(x)));
"""


def node():
    if os.environ.get("OCS_NODE"):
        return shutil.which(os.environ["OCS_NODE"])
    try:
        from nodejs_wheel.executable import ROOT_DIR
        exe = Path(ROOT_DIR) / ("node.exe" if os.name == "nt" else "bin/node")
        if exe.is_file():
            return str(exe)
    except ImportError:
        pass
    return shutil.which("node")


def install(root):
    """Use only the two checked files from the pinned package. No npm scripts."""
    folder = root / "ncm-1.4.0"
    folder.mkdir(exist_ok=True, parents=True)
    if all((folder/k).is_file() and hashlib.sha256((folder/k).read_bytes()).hexdigest() == v
           for k,v in FILES.items()):
        return folder
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        archive = Path(tmp) / "encoder.tgz"
        with urllib.request.urlopen(PACKAGE, timeout=30) as response:
            data = response.read(200000)
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise ValueError("识曲组件校验失败。")
        archive.write_bytes(data)
        with tarfile.open(archive, "r:gz") as pkg:
            for name, digest in FILES.items():
                data = pkg.extractfile("package/src/" + name).read()
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("指纹文件校验失败。")
                (Path(tmp)/name).write_bytes(data)
                (Path(tmp)/name).replace(folder/name)
    return folder


def encode(source, start, root, exe):
    folder = install(root)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        pcm = subprocess.check_output([ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{start/1000:.3f}",
            "-i", str(source), "-map", "0:a:0", "-t", "12", "-ac", "1", "-ar", "48000",
            "-f", "f32le", "pipe:1"], timeout=25, creationflags=flags)
        if len(pcm) < 10*48000*4:
            raise ValueError("指纹采样过短。")
        env = {k:v for k,v in os.environ.items()
               if k.upper() in {"SYSTEMROOT", "WINDIR", "TMP", "TEMP", "PATH", "HOME"}}
        result = subprocess.check_output([exe, "-e", ENCODE], input=pcm, timeout=25,
            stderr=subprocess.DEVNULL, cwd=folder, env=env, creationflags=flags)
        encoded = json.loads(result.strip().rpartition(b"\n")[2])
    except subprocess.SubprocessError as exc:
        raise ValueError("指纹提取失败，请检查音轨和 Node 环境。") from exc
    if not isinstance(encoded, str) or not encoded or len(encoded) > 65536:
        raise ValueError("指纹编码异常。")
    return encoded


def _song(entry, depth=0):
    if depth > 5:
        return None
    if isinstance(entry, list):
        for item in entry[:20]:
            hit = _song(item, depth+1)
            if hit:
                return hit
    if isinstance(entry, dict):
        for key in ("song", "songs", "music", "songInfo", "result", "matches"):
            hit = _song(entry.get(key), depth+1)
            if hit:
                return hit
        title = entry.get("name") or entry.get("title") or entry.get("songName")
        if isinstance(title, str) and title.strip():
            artists = entry.get("artists") or entry.get("ar") or entry.get("artist") or []
            if not isinstance(artists, list):
                artists = [artists]
            names = [v.get("name") if isinstance(v,dict) else v for v in artists]
            clean = lambda s: "".join(c for c in s if c.isprintable()).strip()[:100]
            return dict(song=clean(title), artist=clean(" / ".join(s for s in names if isinstance(s,str))))


class RateLimited(ValueError):
    """A service-level refusal, even when the HTTP request succeeded."""


def match(encoded):
    payload = urllib.parse.urlencode(dict(sessionId=str(uuid.uuid4()), algorithmCode="shazam_v2",
        duration="6", rawdata=encoded, times="2", decrypt="1")).encode()
    request = urllib.request.Request("https://interface.music.163.com/api/music/audio/match",
        data=payload, headers={"Accept":"application/json", "User-Agent":"Songcut-Agent/0.9"})
    with urllib.request.urlopen(request, timeout=15) as response:
        doc = json.loads(response.read(1024*1024))
    if isinstance(doc,dict) and (str(doc.get("code")) in ("405","429") or
                                 any("操作频繁" in str(doc.get(k)) for k in ("msg","message"))):
        raise RateLimited("网易云指纹识曲限流，请稍后再试。")
    if not isinstance(doc,dict) or doc.get("code",200) != 200 or not isinstance(doc.get("data"),dict):
        raise ValueError("网易云识曲服务不可用。")
    return _song(doc["data"].get("result"))


def identify(parts, source, root, progress=print):
    """Keep suggestions separate from verified titles. Stop on service errors."""
    exe = node()
    if not exe:
        progress('未找到 Node，跳过指纹识曲。可安装 .[identify]。')
        return
    for i, part in enumerate(parts, 1):
        events = part.get("ced", {})
        hits = []
        for start in sample_windows(part["start"], part["end"], speech=part.get("speech", []),
                                    vocals=events.get("vocals", []), talking=events.get("speech", []), limit=3):
            progress(f"网易云指纹识曲 · {i}/{len(parts)}")
            try:
                hit = match(encode(source, start, root, exe))
            except (OSError, RuntimeError, ValueError) as exc:
                progress(f"已停止联网识曲，保留本地分段。{exc}")
                return
            if hit:
                hits.append(hit)
                part["matches"] = hits
                if sum(h["song"] == hit["song"] for h in hits) >= 2:
                    break
