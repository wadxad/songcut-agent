"""Local acoustic evidence for known lyrics. Never returns replacement text."""
import json
from functools import lru_cache
from statistics import median

import numpy as np

from . import align_assets as assets
from .recognition import normalized


def session(path):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.log_severity_level = 3
    return ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])


@lru_cache(maxsize=1)
def filters():
    mel = lambda hz: 1127*np.log1p(hz/700)
    edges = np.linspace(mel(20), mel(7600), 82)
    slopes = (mel(np.arange(257)*16000/512)[:, None]-edges[None, :])/(edges[1]-edges[0])
    return np.maximum(0, np.minimum(slopes[:, :-2], -slopes[:, 2:])).astype('f')


def fbank(samples):
    # Kaldi 25 ms Povey windows, 10 ms hop, reflected edges, 16-bit scale.
    x = np.pad(samples*32768, (120, 200), 'symmetric')
    frames = np.lib.stride_tricks.sliding_window_view(x, 400)[::160]
    frames = frames-frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= .97*frames[:, :-1]
    frames[:, 0] *= .03
    power = np.abs(np.fft.rfft(frames*np.hanning(400)**.85, 512, axis=1))**2
    return np.log(np.maximum(1.1920929e-7, power@filters())).astype('f')


def cmn_scores(net, pcm, report):
    scores = []
    for start in range(0, len(pcm), 80000):
        report(f'普通话歌声对齐 · {start//16000} / {len(pcm)//16000} 秒')
        clip = pcm[max(0, start-16000):start+96000]
        padded = np.pad(clip, (max(0, 16000-start), 96000-min(96000, len(pcm)-start)))
        x = fbank(padded)
        outs = net.run(None, {'x': x[None], 'x_lens': np.array([len(x)], dtype='int64')})
        scores.append(outs[0][0, 25:150].copy())
    return np.concatenate(scores)[:len(pcm)//640]


def alphabet():
    # icefall byte-BPE printable alphabet, positions 0..255.
    return ''.join(map(chr, [*range(256,288), *range(32,127),
                  *(x for x in range(288,423) if x not in (306,307,319,320,329,383))]))


def tokens(path):
    return {k:int(v) for k,v in (row.rsplit(' ',1) for row in path.read_text('utf8').splitlines())}


def encode_char(key, vocab):
    parts = []
    while key:
        piece = next((key[:n] for n in range(len(key),0,-1) if key[:n] in vocab), None)
        if not piece:
            return []
        parts.append(vocab[piece])
        key = key[len(piece):]
    return parts


def ctc_path(scores, labels):
    """Best monotone CTC path with explicit blank states and repeated-token separation."""
    n = 2*len(labels)+1
    if not labels or len(labels)>len(scores) or n*len(scores)>24000000:
        return
    ids = np.zeros(n, dtype=int)
    ids[1::2] = labels
    skip = (ids[2:] != ids[:-2]) & (ids[2:] != 0)
    prev = np.full(n, -np.inf, dtype='f')
    prev[0] = 0
    trace = np.zeros((len(scores),n),dtype='uint8')
    for i, frame in enumerate(scores):
        best = prev.copy()
        trace[i,1:] = prev[:-1] > best[1:]
        np.maximum(best[1:],prev[:-1],out=best[1:])
        jump = skip & (prev[:-2] > best[2:])
        trace[i,2:][jump] = 2
        best[2:][jump] = prev[:-2][jump]
        prev = best+frame[ids]
    k = n-1 if prev[-1]>prev[-2] else n-2
    if not np.isfinite(prev[k]):
        return
    peaks = [(-np.inf,0)]*len(labels)
    for i in reversed(range(len(scores))):
        if k%2:
            peaks[k//2] = max(peaks[k//2], (float(scores[i,ids[k]]), i*40))
        k -= int(trace[i,k])
    return peaks


def line_keys(rows):
    return [normalized(s.splitlines()[0]) if s.strip() else '' for _,_,s in rows]


def cmn_lines(keys, scores, vocab):
    table = alphabet()
    labels, ranges = [], []
    for i,key in enumerate(keys):
        begin = len(labels)
        for ch in key:
            ids = encode_char('▁'+''.join(table[b] for b in ch.encode()), vocab)
            if not ids:
                break
            labels.extend(ids)
        else:
            if len(key)>=3:
                ranges.append((i,begin,len(labels)))
            continue
        del labels[begin:]
    path = ctc_path(scores,labels)
    if not path:
        return {}
    result = {}
    for i,a,b in ranges:
        times = [t for _,t in path[a:b]]
        likes = [p for p,_ in path[a:b]]
        if (likes[0] >= -4 and np.mean(likes)>=-2.4 and sum(p>=-3 for p in likes)>=.7*len(likes)
                and 280<=times[-1]-times[0]<=15000 and max(np.diff(times))<4500):
            result[i] = times[0]
    return result


def qwen_chars(net, pcm, keys, vocab):
    # The aligner places two timestamp tokens after each CJK character.
    plain = [*range(33,127),*range(161,173),*range(174,256)]
    table = dict(zip(plain,map(chr,plain)))
    table.update({b:chr(256+j) for j,b in enumerate(b for b in range(256) if b not in table)})
    ids = []
    for ch in ''.join(keys):
        pieces = encode_char(''.join(table[b] for b in ch.encode()), vocab)
        if not pieces:
            return []
        ids.extend([*pieces,151705,151705])
    if not ids or len(ids)>768 or len(pcm)<16000:
        return []
    ids = np.asarray(ids,dtype='int64')
    pred = net.run(None, {'samples':pcm[:len(pcm)//160*160], 'text_ids':ids})[0]
    return (pred[ids==151705].reshape(-1,2)*80).tolist()


def near_clock(rows, points, i):
    nearby = sorted(points,key=lambda j:abs(i-j))
    offsets = [points[j]-rows[j][0] for j in nearby[:6] if j!=i and abs(j-i)<=7]
    if len(offsets)<3:
        return
    center = median(offsets)
    if sum(abs(x-center)<1250 for x in offsets)>=max(3,len(offsets)*.65):
        return rows[i][0]+round(center)


def corroborate(rows, original, split, acoustic, spans, *, forced=False):
    """Never promote a forced timestamp based solely on model output or interpolation."""
    keys = line_keys(rows)
    direct = dict(original)
    for i,pos in split.items():
        if i not in direct or abs(pos-direct[i])<=1100:
            direct[i] = pos
    if len(direct)<max(4,.20*len(rows)) or len({keys[i] for i in direct})<4:
        return original
    result = dict(original)
    for i in sorted(set(split)|set(acoustic)):
        expected = near_clock(rows,direct,i)
        pos = acoustic.get(i)
        hit = split.get(i)
        if hit is not None and (i not in original or abs(hit-original[i])<1000):
            if (expected is not None and abs(hit-expected)<=1500 or
                    pos is not None and abs(hit-pos)<=700 or
                    i in original and abs(hit-original[i])<800):
                result[i] = hit
        if pos is None or not any(a-450<=pos<b for a,b in spans):
            continue
        agrees = any(i in clocks and abs(clocks[i]-pos)<=950 for clocks in (original,split))
        # CTC can also fill a hole when its token likelihoods and neighboring
        # clocks agree. Qwen emits times even for unsung lines, not likelihoods.
        if agrees or (not forced and expected is not None and abs(pos-expected)<=850):
            result[i] = pos
    return result


def qwen_lines(net, pcm, rows, direct, vocab, report):
    """Bound attention memory. Only feed sections with a plausible local time base."""
    keys = line_keys(rows)
    result = {}
    i = 0
    while i<len(rows):
        at = near_clock(rows,direct,i)
        if at is None:
            at = direct.get(i)
        if at is None or not keys[i]:
            i += 1
            continue
        delta = at-rows[i][0]
        j = i+1
        while j<len(rows) and rows[j][1]-rows[i][0]<23000 and keys[j]:
            j += 1
        start = max(0,at-1500)
        stop = min(len(pcm)//16,rows[j-1][1]+delta+1800,start+28000)
        if stop-start>1000:
            report(f'本地千问核对唱句 · {j}/{len(rows)}')
            marks = qwen_chars(net,pcm[start*16:stop*16],keys[i:j],vocab)
            for k in range(i,j):
                part, marks = marks[:len(keys[k])], marks[len(keys[k]):]
                if len(part)<3 or any(not 0<=x<=y<=stop-start+80 for x,y in part):
                    continue
                if (sum(y>x for x,y in part)>=len(part)*.65 and
                        all(b[0]>=a[0] for a,b in zip(part,part[1:])) and
                        part[-1][1]-part[0][0]>=400):
                    result[k] = start+part[0][0]
        i = j
    return result


def verified_fragments(keys,positions,words):
    """Require ordered, literal fragments near an independent acoustic prediction."""
    from difflib import SequenceMatcher
    found = {}
    for i,pos in positions.items():
        key = keys[i]
        if not 5<=len(key)<=40 or len(set(key))<4:
            continue
        end = min(pos+min(len(key)*600,9500),positions.get(i+1,pos+9500))
        hits = [(ch,x) for x,y,s in words if pos-600<=x<end and y-x<=2500
                for ch in normalized(s)]
        blocks = SequenceMatcher(None,key,''.join(ch for ch,_ in hits),autojunk=False).get_matching_blocks()
        if sum(b.size for b in blocks)<max(4,.6*len(key)) or max(b.size for b in blocks)<2:
            continue
        first,last = blocks[0],blocks[-2]
        if (first.a<=1 and last.a+last.size>=.75*len(key) and
                abs(hits[first.b][1]-pos)<750 and hits[last.b+last.size-1][1]-pos>300):
            found[i] = pos
    return found


def windows(length, spans):
    return [(a,min(a+11000,length)) for a in range(0,length-600,11000)
            if not spans or any(x<a+11000 and y>a for x,y in spans)]


class VocalClock:
    """Shared across editions of one song. Keep separated samples in memory only."""
    def __init__(self,t,report):
        from . import core
        self.report = report
        self.folder = core.MODELS/'align'
        self.online = t.get('_allow_mdx') is True
        self.yue = t.get('transcript_language')=='yue'
        self.length = t['end']-t['start']
        self.parts = []
        self.pcm = None
        self.mixed = False
        self.scores = self.net = self.vocab = self.qvocab = None
        self.disabled = False
        self.tries = 0
        self.features = None

    def capture(self, samples, rate, folder):
        from . import sound
        raw = folder/'singer.f32'
        mono = folder/'singer16.f32'
        samples.astype('<f4').tofile(raw)
        sound.ff(['-f','f32le','-ar',str(rate),'-ac','1','-i',raw,
                  '-ar','16000','-f','f32le',mono])
        self.pcm = np.fromfile(mono,dtype='<f4')[:16*self.length]

    def listen(self, model, spans, folder):
        import wave
        from . import core
        manifest = folder/'windows.json'
        output = folder/'singer-times.json'
        audio = folder/'singer.wav'
        jobs = windows(min(self.length,len(self.pcm)//16),spans)
        if not jobs:
            return []
        with wave.open(str(audio),'wb') as stream:
            stream.setparams((1,2,16000,0,'NONE','not compressed'))
            stream.writeframes(np.clip(self.pcm*32768,-32768,32767).astype('<i2').tobytes())
        manifest.write_text(json.dumps(dict(mode='vocal-clock',parts=jobs)),encoding='utf8')
        core.run_whisper(model,audio,output,manifest=manifest,progress=self.report)
        return json.loads(output.read_text('utf8'))

    def refine(self, rows, original, spans, words=()):
        from . import lyric_sync as sync
        if self.pcm is None or self.length>600000 or len(rows)>250:
            return original, ''
        heard = [w for _,part in self.parts for w in part]
        split = sync.anchors(rows,heard)
        direct = {**original,**split}
        keys = line_keys(rows)
        if sum('\u4e00'<=ch<='\u9fff' for ch in ''.join(keys))<max(12,sum(map(len,keys))*.65):
            return corroborate(rows,original,split,{},spans), '分段人声'
        if len(direct)<4 or self.disabled:
            return corroborate(rows,original,split,{},spans), '分段人声'
        cantonese = self.yue or sum(lang=='yue' for lang,_ in self.parts)>=max(2,.25*len(self.parts))
        def asset(name):
            return assets.ensure(self.folder,name,self.online,self.report)
        positions = {}
        method = '普通话 · URKTV'
        try:
            if not cantonese:
                if self.scores is None:
                    asset('NOTICE')
                    self.vocab = tokens(asset('tokens.txt'))
                    self.scores = cmn_scores(session(asset(assets.CMN)),self.pcm,self.report)
                positions = cmn_lines(keys,self.scores,self.vocab)
                # Whisper may label a Cantonese ballad zh/en. Poor Mandarin
                # likelihood triggers an independent check, not a language claim.
                if len(positions)<.30*len(rows) and len(direct)>=max(5,.15*len(rows)):
                    cantonese = True
            if cantonese:
                if self.tries>=3:
                    return corroborate(rows,original,split,{},spans), '分段人声'
                self.tries += 1
                if self.net is None:
                    self.qvocab = json.loads(asset('vocab.json').read_text('utf8'))
                    self.net = session(asset(assets.QWEN))
                positions = qwen_lines(self.net,self.pcm,rows,direct,self.qvocab,self.report)
                method = '本地千问'
        except Exception as exc:
            if '已停止' in str(exc):
                raise
            if not (isinstance(exc,(OSError,ValueError,RuntimeError,ImportError,MemoryError))
                    or type(exc).__module__.startswith('onnxruntime.')):
                raise
            self.disabled = True
            self.report('本地对齐模型不可用，继续用分段人声核对…')
            return corroborate(rows,original,split,{},spans), '分段人声'
        matches = {**verified_fragments(keys,positions,words),**verified_fragments(keys,positions,heard)}
        points = corroborate(rows,original,{**matches,**split},positions,spans,forced=cantonese)
        if cantonese and len(points)<.72*len(rows):
            from .lyric_evidence import check_readings
            extra=check_readings(rows,points,spans,words,heard,self.length,self.features)
            if extra:
                points={**points,**extra}
                method+=f'、粤语读音与原字 {len(extra)} 句'
        return points, ('原录播分段 · ' if self.mixed else '')+method
