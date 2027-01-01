"""Pinned, data-only ONNX aligners. No audio or project metadata is sent."""
from pathlib import Path
import hashlib
import tempfile
import urllib.request

CMN = 'urktv-align-cmn-small-v2.site.int8.onnx'
QWEN = 'qwen3-forced-aligner-0.6b-q4.onnx'
UR = 'urktv/urktv-align-cmn/resolve/ee05aaa53f0c1991adf97294d6ca0dd535539dd4/'
FILES = {
    CMN: (UR, 62667212, 'b436acb4bd4ace2f05c1332dbbaf894240b68c537a59f3d7a69760bcfb19f02a'),
    'tokens.txt': (UR, 13366, '6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd'),
    'NOTICE': (UR, 1269, 'f27cee85a64eabf10df295e597264ce6aefe45fa11be1dfa6afc6cfd52cb3a9e'),
    QWEN: ('Chris-Kode/qwen3-forced-aligner-0.6b-onnx/resolve/0e2120f9893c6f345fbc063b61e227bdcb50cdf9/',
           589447679, '228f127baf68f9c71af16cdd3ada97d64122424caafee364b241d2c0f9ab49df'),
    'vocab.json': ('Qwen/Qwen3-ForcedAligner-0.6B/resolve/c7cbfc2048c462b0d63a45797104fc9db3ad62b7/',
                   2776833, 'ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910'),
}


def valid(path, name):
    _, size, sha = FILES[name]
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == sha


def ensure(folder, name, online, report):
    path = Path(folder)/name
    if valid(path, name):
        return path
    if not online:
        raise ValueError('缺少本地对齐模型或文件校验失败。')
    root, size, _ = FILES[name]
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        dest = Path(tmp)/name
        report(f'首次准备本地对齐组件 · {size/1e6:.1f} MB，录播留在本机…')
        with urllib.request.urlopen('https://huggingface.co/'+root+name, timeout=35) as src, dest.open('wb') as out:
            while block := src.read(1024*1024):
                out.write(block)
                if out.tell() > size:
                    raise ValueError('对齐模型大小异常。')
                report(f'正在下载本地对齐组件 · {out.tell()*100//size}%')
        if not valid(dest, name):
            raise ValueError('对齐模型校验失败。')
        dest.replace(path)
    return path
