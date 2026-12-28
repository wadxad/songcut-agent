"""CPU accompaniment extraction for short, local passages of the user's recording."""
import hashlib
from pathlib import Path
import os
import subprocess
import tempfile
import urllib.request

import numpy as np

NAME = "UVR-MDX-NET-Inst_HQ_3.onnx"
URL = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/" + NAME
SHA = "317554b07fe1ea5279a77f2b1520a41ea4b93432560c4ffd08792c30fddf9adc"
RATE = 44100
FFT, HOP = 6144, 1024
SIZE = HOP * 255
WINDOW = np.hanning(FFT+1)[:-1].astype("f")


def verified(path):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == SHA


def prepare(root, online, report):
    path = root / "mdx" / NAME
    if verified(path):
        return path
    if not online:
        return None
    report("首次准备本地伴奏分离模型（约 64 MB），不会上传录音…")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        target = Path(tmp) / NAME
        with urllib.request.urlopen(URL, timeout=30) as response, target.open("wb") as out:
            while data := response.read(1024*1024):
                out.write(data)
                report(f"正在下载伴奏分离模型 · {out.tell()//1048576} MB")
                if out.tell() > 66759214:
                    raise ValueError("伴奏模型大小异常。")
        if not verified(target):
            raise ValueError("伴奏模型校验失败。")
        target.replace(path)
    return path


def decode(t, folder):
    # Use the same seek as the master track. Random seeks into AAC at each
    # interruption may shift the phase of the crossfade by a few samples.
    path = folder/"source.f32"
    subprocess.run(["ffmpeg","-n","-nostdin","-v","error","-ss",f"{t['start']/1000:.3f}",
        "-i",str(t["source"]),"-t",f"{(t['end']-t['start'])/1000:.3f}","-map","0:a:0",
        "-ac","2","-ar",str(RATE),"-f","f32le",path],check=True,timeout=180,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    return path


def read(stream, a, b):
    first,last = round(a*RATE/1000),round(b*RATE/1000)
    stream.seek(first*8)
    return np.frombuffer(stream.read((last-first)*8),"<f4").reshape(-1,2)


class Separator:
    def __init__(self, path):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = min(4, os.cpu_count() or 1)
        self.net = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])

    def predict(self, samples):
        # Periodic Hann STFT, in L-real, L-imag, R-real, R-imag order.
        pad = FFT//2
        signal = np.pad(samples.T, ((0,0),(pad,pad)), mode="reflect")
        blocks = np.lib.stride_tricks.sliding_window_view(signal, FFT, axis=1)[:,::HOP]
        spec = np.fft.rfft(blocks*WINDOW, axis=-1)[:,:,:-1].transpose(0,2,1)
        x = np.stack((spec.real,spec.imag),axis=1).reshape(1,4,pad,256).astype("f")
        x[:,:,:3] = 0
        y = self.net.run(None, {"input":x})[0][0]
        frames = np.fft.irfft((y[::2]+1j*y[1::2]).transpose(0,2,1), n=FFT)*WINDOW
        out = np.zeros_like(signal)
        norm = np.zeros(signal.shape[1], dtype="f")
        for i in range(256):
            section = slice(i*HOP, i*HOP+FFT)
            out[:,section] += frames[:,i]
            norm[section] += WINDOW**2
        return (out[:,pad:-pad]*(1.022/norm[pad:-pad])).T

    def separate(self, samples, report):
        # Discard model edges and crossfade adjacent predictions.
        margin, fade = 24*HOP, 16*HOP
        step = SIZE - 2*margin - fade
        ramp = np.linspace(0, 1, fade, dtype="f")[:,None]
        signal = np.pad(samples, ((margin,SIZE),(0,0)))
        bed = np.zeros_like(samples)
        for a in range(0, len(samples), step):
            report("正在本机分离说话声与伴奏…")
            b = min(len(samples),a+step+fade)
            part = self.predict(signal[a:a+SIZE])[margin:margin+b-a]
            if a:
                part[:fade] = bed[a:a+fade]*(1-ramp) + part[:fade]*ramp
            bed[a:b] = part
            if b == len(bed):
                break
        if not np.isfinite(bed).all():
            raise ValueError("伴奏分离异常，未应用处理。")
        return bed
