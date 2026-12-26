"""Optional CED-Base inference worker. No network, pickle or remote code.

Architecture and AudioSet labels: https://huggingface.co/mispeech/ced-base
Xiaomi Corporation and Hugging Face, Apache-2.0. This implementation uses
batched SDPA, a local mel bank and overlapping windows for long recordings.
"""
import hashlib
import json
import math
import os
import shutil
from pathlib import Path
import subprocess
import sys


REVISION = "db3e14a8db4c21b56b165261c39649741a900e7f"
SHA256 = "314935693ed1dcef07576ca0c41277c51c642f3847bc5eb03918c5277eb79af9"
SMALL_REVISION = "06bb40c5ec089e96867ebc5246be02441f4a71e4"
SMALL_SHA256 = "18fa4fa30c1872c322c6b08f2824c9dd6f7fe149b8aa21320ddceb77007cff75"
VOCALS = [27,28,32,33,34,35,36,37,255]
STEP_MS = 4000
RATE = 16000


class CedBase:
    def __init__(self, path, device):
        import torch
        from safetensors.torch import load_file

        with open(path, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != SHA256:
                raise ValueError("CED-Base model checksum mismatch")
        self.device = device
        self.weights = load_file(str(path), device=device)
        self.window = torch.hann_window(512, device=device)
        # 64 HTK triangular filters on the 0-8 kHz power spectrum.
        bins = torch.linspace(0, 8000, 257, device=device)[:, None]
        hz = 700 * (10 ** torch.linspace(0, math.log10(1+8000/700), 66, device=device) - 1)
        slopes = (bins - hz[:-1]) / hz.diff()
        self.bank = torch.minimum(slopes[:, :-1], 1 - slopes[:, 1:]).clamp_min(0)

    def predict(self, pcm):
        import torch
        from torch.nn import functional as F

        w = self.weights

        def project(x, name):
            return F.linear(x, w[name+".weight"], w[name+".bias"])

        def norm(x, name, eps=1e-6):
            return F.layer_norm(x, (768,), w[name+".weight"], w[name+".bias"], eps)

        with torch.inference_mode():
            x = pcm.to(self.device, dtype=torch.float32) / 32768
            power = torch.stft(x, 512, hop_length=160, window=self.window,
                               return_complex=True).abs().square()
            db = 10 * (self.bank.T @ power).clamp_min(1e-10).log10()
            db = torch.maximum(db, db.amax((1,2), keepdim=True)-120)
            x = F.batch_norm(db, w["encoder.init_bn.running_mean"], w["encoder.init_bn.running_var"],
                             w["encoder.init_bn.weight"], w["encoder.init_bn.bias"])
            with torch.autocast("cuda", dtype=torch.float16, enabled=self.device.startswith("cuda")):
                x = F.conv2d(x[:, None], w["encoder.patch_embed.proj.weight"],
                             w["encoder.patch_embed.proj.bias"], stride=16)
                x = x + w["encoder.freq_pos_embed"] + w["encoder.time_pos_embed"][..., :x.size(-1)]
                x = x.flatten(2).transpose(1, 2)
                batch, length, _ = x.shape
                for i in range(12):
                    key = f"encoder.blocks.{i}."
                    qkv = project(norm(x,key+"norm1"), key+"attn.qkv")
                    q,k,v = qkv.view(batch,length,3,12,64).permute(2,0,3,1,4).unbind()
                    y = F.scaled_dot_product_attention(q,k,v)
                    x = x + project(y.transpose(1,2).reshape(batch,length,768), key+"attn.proj")
                    hidden = project(norm(x,key+"norm2"), key+"mlp.fc1")
                    x = x + project(F.gelu(hidden), key+"mlp.fc2")
                pooled = norm(x,"encoder.norm").mean(1)
            scores = project(norm(pooled,"outputlayer.0",1e-5), "outputlayer.1").sigmoid()
            vocals = scores[:, VOCALS].amax(1)
            return torch.stack((vocals,scores[:,137],scores[:,0]),dim=1).cpu().tolist()


def ort_call(function, *args, **kwargs):
    """Normalize native runtime failures so another local backend can take over."""
    try:
        return function(*args, **kwargs)
    except Exception as exc:
        if not type(exc).__module__.startswith("onnxruntime."):
            raise
        raise RuntimeError(f"ONNX Runtime: {exc}") from exc


class CedSmall:
    def __init__(self,path):
        import onnxruntime as ort
        with open(path,"rb") as f:
            if hashlib.file_digest(f,"sha256").hexdigest() != SMALL_SHA256:
                raise ValueError("CED-Small model checksum mismatch")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = min(4,os.cpu_count() or 1)
        self.session = ort_call(ort.InferenceSession,str(path),sess_options=opts,providers=["CPUExecutionProvider"])

    def predict(self,pcm):
        import numpy as np
        scores = ort_call(self.session.run,["logits"],{"waveform":pcm.astype(np.float32)/32768})[0]
        return np.column_stack((scores[:,VOCALS].max(1),scores[:,137],scores[:,0])).tolist()


def ffmpeg():
    found = shutil.which("ffmpeg")
    if found:
        return found
    from imageio_ffmpeg import get_ffmpeg_exe
    return get_ffmpeg_exe()


def windows(stream):
    """8 s per prediction centered on each 4 s bin. Bound memory to one batch."""
    import numpy as np
    step = RATE * STEP_MS // 1000 * 2
    part = stream.read(step)
    prev = bytes(step//2)
    while part:
        following = stream.read(step)
        data = prev + part + following[:step//2]
        yield np.frombuffer(data.ljust(2*step,b"\0"),dtype="<i2"),len(part)//2
        prev,part = part[-step//2:],following


def analyze(source, model_path, device, progress):
    import numpy as np
    if device=="cpu":
        model = CedSmall(model_path)
    else:
        import torch
        torch.set_num_threads(4)
        model = CedBase(model_path,device)

    def predict(batch):
        pcm = np.stack(batch)
        return model.predict(pcm if device=="cpu" else torch.from_numpy(pcm))

    command = [ffmpeg(),"-nostdin","-v","error","-i",str(source),"-map","0:a:0",
               "-vn","-ar",str(RATE),"-ac","1","-f","s16le","pipe:1"]
    result, batch, samples, silent = [], [], 0, []
    with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as ff:
        try:
            for window,count in windows(ff.stdout):
                middle = window[2*RATE:2*RATE+count//1600*1600].astype(np.float32)
                silent.extend((np.mean(middle.reshape(-1,1600)**2,axis=1)<60**2).tolist())
                samples += count
                batch.append(window)
                if len(batch) >= (32 if device.startswith("cuda") else 4):
                    result.extend(predict(batch))
                    batch.clear()
                    progress(len(result)*STEP_MS)
            if batch:
                result.extend(predict(batch))
        except BaseException:
            ff.kill()
            raise
        if ff.wait() or not result:
            raise ValueError("CED audio decode failed")
    if not np.isfinite(result).all():
        raise ValueError("CED returned invalid scores")
    edges = np.flatnonzero(np.diff(np.asarray([False,*silent,False]))).reshape(-1,2)
    quiet = [(int(a)*100,int(b)*100) for a,b in edges if b-a>=6]
    return [[round(x,5) for x in frame] for frame in result], samples*1000//RATE, quiet


if __name__ == "__main__":
    source, weights, mode, output = sys.argv[1:]
    device = "cpu" if mode=="cpu" else "cuda:0"
    label = "CED-Small CPU" if device=="cpu" else "CED-Base GPU"
    print("PROGRESS "+label,flush=True)
    frames,duration,_ = analyze(source,weights,device,
                     lambda ms: print(f"PROGRESS {label} · {ms//60000:02}:{ms//1000%60:02}",flush=True))
    Path(output).write_text(json.dumps(dict(device=device,frames=frames,duration=duration),allow_nan=False),encoding="utf8")
