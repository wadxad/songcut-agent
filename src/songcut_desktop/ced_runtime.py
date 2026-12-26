"""Run CED outside Qt. Only the three local score tracks are cached."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

from songcut_agent import ced_inference as model
from songcut_agent.ced import music_intervals
from songcut_agent.scan import weights
from . import core as c


AUTO = '自动（优先 GPU）'
OFF = '关闭'
CPU = '仅 CPU'
MODES = {AUTO:'auto','仅 GPU':'gpu',CPU:'cpu',OFF:'off'}


def _read(path,duration,device):
    info = json.loads(path.read_text(encoding='utf8'))
    frames = info['frames']
    if (not isinstance(frames,list) or not frames or info['device']!=device
            or abs(len(frames)*model.STEP_MS-duration)>model.STEP_MS+2000
            or any(not isinstance(row,list) or len(row)!=3 or
                   any(type(value) not in (int,float) or not 0<=value<=1 for value in row) for row in frames)):
        raise ValueError('CED 结果无效')
    return frames


def _run(t,device,report):
    base = device!='cpu'
    path,revision,_=weights(device,c.MODELS)
    label='CED-Base GPU' if base else 'CED-Small CPU'
    exe=Path(os.getenv('SONGCUT_CED_PYTHON') or sys.executable) if base else Path(sys.executable)
    cache=c.HOME/'ced-cache'
    key=hashlib.sha256(c.encode(['ced-2',revision,t['identity']]).encode()).hexdigest()
    target=cache/(key+'.json')
    if target.is_file():
        try:
            return _read(target,t['duration'],device),label+' · 复用本机缓存。'
        except (KeyError,OSError,ValueError,TypeError):
            pass
    if not path.is_file() or not exe.is_file():
        raise FileNotFoundError(label)
    if base and os.getenv('CUDA_VISIBLE_DEVICES') in ('','-1'):
        raise ValueError('CUDA 不可用')
    report('加载 '+label+'，分析歌声、音乐和说话…')
    env=os.environ.copy()
    env['PYTHONPATH']=str(path.parent/'lib')
    env.pop('PYTHONHOME',None)
    cache.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        tmp=Path(temp)/'result.json'
        c.run([exe,'-s','-B','-X','utf8',model.__file__,t['source'],path,'gpu' if base else 'cpu',tmp],
              progress=report,env=env)
        frames=_read(tmp,t['duration'],device)
        if c.stamp(t['source'])!=t['identity']:raise ValueError('录播已变化')
        tmp.replace(target)
    return frames,label+' 分析完成。'


def analyze(t,mode,report):
    if mode not in MODES or mode==OFF:
        return [],'CED 已关闭。'
    if c.stamp(t['source'])!=t['identity']:raise ValueError('录播已变化')
    devices=['cuda:0','cpu'] if mode==AUTO else ['cpu' if mode==CPU else 'cuda:0']
    for device in devices:
        try:
            return _run(t,device,report)
        except (KeyError,OSError,ValueError,TypeError) as exc:
            if '已停止本次操作' in str(exc):
                raise
            if c.stamp(t['source'])!=t['identity']:raise ValueError('录播已变化') from exc
            if mode==AUTO and device!='cpu':
                report('GPU 或大模型不可用，改用 CED-Small CPU…')
    return [],'CED 不可用，请检查模型、运行环境和音轨。'


def segment(t,mode,report):
    frames,info=analyze(t,mode,report)
    if not frames:
        raise ValueError(info+'可运行 Songcut.cmd 准备 CED-Small，或检查 OneClick 环境。')
    report(info)
    return music_intervals(frames,t['duration'])
