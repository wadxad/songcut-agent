"""Local Demucs process. Never downloads model weights or changes the source."""
import sys
import json
import soundfile as sf
from demucs.apply import apply_model
from pathlib import Path
import torch
import numpy as np
from fractions import Fraction
from demucs.repo import LocalRepo
from demucs.htdemucs import HTDemucs
torch.serialization.add_safe_globals([HTDemucs,Fraction,np.dtype,type(np.dtype('float64')),type(np.dtype('float32')),(np.core.multiarray.scalar,'numpy.core.multiarray.scalar')])
model=LocalRepo(Path.home()/'.cache/torch/hub/checkpoints').get_model('955717e8')
device='cuda' if torch.cuda.is_available() else 'cpu'
model.eval().to(device)
rate=model.samplerate
wave,sr=sf.read(sys.argv[1],dtype='float32',always_2d=True)
if sr!=rate or wave.shape[1]!=2:raise ValueError('需 44.1 kHz 立体声分离输入')
measure='--timing' in sys.argv
if measure and device!='cuda':raise SystemExit('未检测到可用的 CUDA 设备')
bed=wave.copy()
for start,end in json.loads(sys.argv[3]):
    a,b=round(start*rate/1000),round(end*rate/1000)
    left=max(0,a-2*rate)
    right=min(len(wave),b+2*rate)
    chunk=torch.from_numpy(wave[left:right].T.copy()).to(device)
    ref=chunk.mean(0)
    gain=ref.std().clamp_min(1.e-6)
    with torch.inference_mode():
        tracks=apply_model(model,((chunk-ref.mean())/gain)[None],shifts=0,overlap=.25,
                           device=device,progress=False)[0]
        voice=tracks[model.sources.index('vocals')]*gain
        music=(voice if measure else chunk-voice).T.cpu().numpy()
    bed[a:b]=music[a-left:b-left]
    print('PROGRESS 分析人声起落' if measure else 'PROGRESS 已分离插话区间',start,end,flush=True)
sf.write(sys.argv[2],bed,rate,subtype='PCM_24')
