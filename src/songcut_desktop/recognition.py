"""综合选曲中的补查。联网前由 Agent 一次性说明服务和数据范围。"""
import copy
import hashlib
import threading
import ctypes
import json
import os
from pathlib import Path
import re
import tempfile
import time
from collections import Counter
from functools import lru_cache
from difflib import SequenceMatcher

import requests
from . import core as c
from . import selection
from . import providers as ai
from songcut_agent.refinement import sample_windows
from songcut_agent import fingerprint as ncm


def fingerprint_tools(cfg):
    node=ncm.node()
    if not node:return None
    js=Path(cfg.get('segmenter') or '.')/'music'/'ncm_recognize.js'
    if cfg.get('segmenter') and js.is_file() and (js.parent/'node_modules/ncm-audio-recognize/src/sandbox.bundle.cjs').is_file():
        return node,js
    return node,None


def sample_starts(seg, lines=(), *, retry=False):
    events=seg.get('ced',{})
    return sample_windows(*c.interval(seg),lines=lines,speech=seg.get('speech',[]),
                          retry=retry,limit=5 if lines or retry else 3,
                          vocals=events.get('vocals',()),talking=events.get('speech',()))


def performance_starts(seg, lines=()):
    """Probe both sides before accepting two early hits from a single song."""
    a,b=c.interval(seg)
    events=seg.get('ced',{})
    points=[]
    for fraction in (.16,.84,.33,.67,.50):
        mid=a+round((b-a)*fraction)
        radius=(b-a)//14
        lo,hi=mid-radius,mid+radius
        vocals=[(max(x,lo),min(y,hi)) for x,y in events.get('vocals',()) if x<hi and y>lo]
        options=sample_windows(lo,hi,lines=lines,speech=seg.get('speech',[]),
                               vocals=vocals,talking=events.get('speech',()))
        if options:
            points.append(options[0])
    return prefer_singing(seg,points)


def prefer_singing(seg,points):
    """Move speech-heavy probes to a nearby unused vocal window where possible."""
    a,b=c.interval(seg)
    events=seg.get('ced',{})
    vocals=events.get('vocals',[])
    speech=[*events.get('speech',[]),*events.get('overlap',[]),*seg.get('speech',[])]
    if not vocals or not speech:
        return points
    def overlap(p,spans):
        return sum(max(0,min(p+12000,y)-max(p,x)) for x,y in spans)
    for i,point in enumerate(points):
        if not overlap(point,speech) and overlap(point,vocals)>=8000:
            continue
        radius=min(30000,(b-a)//6)
        options=[p for p in range(max(a,point-radius),min(b-12000,point+radius)+1,500)
                 if all(i==j or abs(p-q)>=12000 for j,q in enumerate(points))]
        points[i]=max([point,*options],key=lambda p:overlap(p,vocals)-2*overlap(p,speech)-.13*abs(point-p))
    return points


COOLDOWN_SECONDS=60
_gate=threading.Lock()
_next_request=0.
_cooldown_until=0.


def _cache_file(stamp,start):
    digest=hashlib.sha256(json.dumps([stamp,start]).encode()).hexdigest()
    return c.CACHE/'fingerprint-v1'/(digest+'.json')


def _cached_hit(path):
    try:
        if 0<=time.time()-path.stat().st_mtime<30*86400:
            hit=json.loads(path.read_text('utf8'))
            if (isinstance(hit,dict) and isinstance(hit.get('song'),str) and hit['song']
                    and isinstance(hit.get('artist'),str)):
                return hit
    except (OSError,ValueError):pass


def fingerprint(source,start,tools):
    global _next_request,_cooldown_until
    cached=_cache_file(c.stamp(source),start)
    folder=cached.parent
    pause=folder/'resume-at'
    with _gate:
        hit=_cached_hit(cached)
        if hit:return hit
        now=time.time()
        try:
            resume=float(pause.read_text('ascii'))
            if now<resume<=now+COOLDOWN_SECONDS:_cooldown_until=max(_cooldown_until,resume)
        except (OSError,ValueError):pass
        if now<_cooldown_until:raise ncm.RateLimited('网易云指纹识曲冷却中')
        delay=_next_request-time.monotonic()
        if delay>0:time.sleep(delay)
        try:
            hit=_lookup(source,start,tools)
        except ncm.RateLimited:
            _cooldown_until=time.time()+COOLDOWN_SECONDS
            try:
                folder.mkdir(parents=True,exist_ok=True)
                pause.write_text(str(_cooldown_until),'ascii')
            except OSError:pass
            raise
        finally:
            _next_request=time.monotonic()+2
        if hit:
            try:
                folder.mkdir(parents=True,exist_ok=True)
                cached.write_text(json.dumps(hit),'utf8')
            except OSError:pass
        return hit


def _lookup(source,start,tools):
    node,js=tools
    if js is None:
        hit=ncm.match(ncm.encode(source,start,c.MODELS,node))
        if hit:
            name=selection.clean_title(hit['song'])
            if name:return dict(song=name,artist=hit['artist'][:80])
        return None
    env={k:v for k,v in os.environ.items() if k not in ai.ENV.values()}
    with tempfile.TemporaryDirectory(prefix='songcut-match-') as tmp:
        wav=Path(tmp)/'sample.wav'
        c.run(['ffmpeg','-nostdin','-v','error','-ss',f'{start/1000:.3f}','-i',source,
               '-t','12','-map','0:a:0','-vn','-ac','1','-ar','48000','-c:a','pcm_s16le',wav],timeout=25)
        output=c.run([node,js,wav],timeout=25,cwd=js.parent,env=env)
    result=json.loads(output.splitlines()[-1])
    if not isinstance(result,dict):raise ValueError('识曲响应格式异常')
    if not result.get('success'):
        if result.get('error')=='no match':return None
        if str(result.get('code')) in ('405','429') or '操作频繁' in str(result.get('error')):
            raise ncm.RateLimited('网易云指纹识曲限流')
        raise ValueError('网易云识曲暂不可用')
    name=selection.clean_title(result.get('title'))
    if not name:return None
    return dict(song=name,artist=str(result.get('artist') or '')[:80])


@lru_cache(maxsize=4096)
def normalized(line):
    text=re.sub(r'[\W_]+','',line.casefold())
    if os.name=='nt' and text:
        buf=ctypes.create_unicode_buffer(len(text)*2+2)
        if ctypes.windll.kernel32.LCMapStringW(0x804,0x02000000,text,-1,buf,len(buf)):
            text=buf.value
    return text


def base_title(title):
    # A cover or a live edition can match different parts of the same recording.
    title=re.sub(r'[\(（【\[]\s*(?:[^）)】\]]*?cover\b|live\b|伴奏|翻唱|现场版|原唱)[^）)】\]]*[）)】\]]',
                 '',title,flags=re.I)
    return title.strip()


def song_key(title):
    return normalized(base_title(title))


PROBE_NOTICE='每段常规最多 5 处，单点异名或交错命中时最多补查 2 处。'


def independent_hits(part):
    hits=sorted((h for h in part.get('matches',()) if type(h.get('at')) is int
                 and part['start']<=h['at']<=part['end']-12000 and selection.clean_title(h.get('song'))),
                key=lambda h:h['at'])
    last=part['start']-12000
    for hit in hits:
        if not song_key(hit['song']) or hit['at']<last+12000:
            continue
        last=hit['at']
        yield hit


def different_songs(part):
    """Only repeated, ordered evidence on BOTH sides can justify a split."""
    runs=[]
    for hit in independent_hits(part):
        key=song_key(hit['song'])
        if not runs or song_key(runs[-1][0]['song'])!=key:
            runs.append([])
        runs[-1].append(hit)
    if len(runs)==2 and min(map(len,runs))>=2:
        return runs


def singleton(hits):
    counts=Counter(song_key(h['song']) for h in hits)
    if len(counts)==2 and min(counts.values())==1 and max(counts.values())>=2:
        return next(h for h in hits if counts[song_key(h['song'])]==1)


def interleaved(hits):
    keys=[song_key(h['song']) for h in sorted(hits,key=lambda h:h['at'])]
    return len(set(keys))==2 and sum(x!=y for x,y in zip(keys,keys[1:]))>=2


def nearby_starts(part,hits,log):
    """Check the minority hit locally, without reusing any audio, including misses."""
    odd=singleton(hits)
    if any(v.get('extra') for v in log) or not (odd or interleaved(hits)):
        return []
    a,b=c.interval(part)
    used=[v['at'] for v in log]
    events=part.get('ced',{})
    speech=[*part.get('speech',()),*events.get('speech',()),*events.get('overlap',())]
    if odd:
        at=odd['at']
        points=[at+sign*d for sign in (-1,1) for d in range(12000,36001,500)]
    else:
        points=range(a,b-11999,1000)
    picks=[]
    for _ in range(2):
        options=[]
        for p in points:
            gap=min(abs(p-q) for q in used+picks)
            if not a<=p<=b-12000 or gap<12000:continue
            talk=sum(max(0,min(p+12000,y)-max(p,x)) for x,y in speech)
            if talk<6000:
                options.append(((abs(p-at) if odd else -gap)+talk*2,p))
        if not options:break
        picks.append(min(options)[1])
    return picks


def resolve_singleton(part,verified):
    """Retain the dissenting result in the audit log, never as artist evidence."""
    hits=list(independent_hits(part))
    odd=singleton(hits)
    if not odd or len(hits)!=len(part['matches']) or odd in (hits[0],hits[-1]):
        return
    initial=[v for v in part['probe_log'] if v.get('song') and not v.get('extra')]
    if not initial or not min(v['at'] for v in initial)<odd['at']<max(v['at'] for v in initial):
        return
    main=song_key(hits[0]['song'])
    if set(verified)-{main}:
        return
    a,b=c.interval(part)
    if hits[0]['at']>a+(b-a)//3 or hits[-1]['at']+12000<b-(b-a)//3:
        return
    log=part['probe_log']
    supported=any(v.get('extra') and song_key(v.get('song',''))==main
                  and abs(v['at']-odd['at'])<=36000 for v in log)
    if not ((supported and len(hits)>=5) or (main in verified and len(hits)>=4)):
        return
    entry=next(v for v in log if v['at']==odd['at'])
    entry['status']='疑似误识'
    part['matches']=[h for h in hits if h is not odd]
    part['title_detail']=(f"{c.clock(odd['at']).split('.')[0]}《{odd['song']}》仅 1 处，疑似误识。"
                          +('附近补查支持主歌名' if supported else '歌词支持主歌名'))
    return main


def vote_summary(part):
    log=part.get('probe_log',[])
    hits=[v for v in log if v.get('song')] or part.get('matches',[])
    counts=Counter(song_key(h['song']) for h in hits)
    if len(counts)<2:return ''
    labels={song_key(h['song']):h['song'] for h in hits}
    text='、'.join(f'《{labels[k]}》{n} 处' for k,n in counts.most_common())
    extra=sum(bool(v.get('extra')) for v in log)
    return '命中分布 · '+text+(f'（含补查 {extra} 处）' if extra else '')


def lyric_matches(lines,lyrics):
    """Require distinct lines. Repeated chorus fragments count only once."""
    ref={normalized(re.sub(r'^\[.*?\]','',line)) for line in lyrics.splitlines()[:350]}
    ref={line for line in ref if 6<=len(line)<=140}
    if not ref:return 0
    count=0
    for text in dict.fromkeys(normalized(line) for line in lines):
        if not 6<=len(text)<=120:continue
        matches=[v for v in ref if (len(text)>=8 and text in v) or
                 (abs(len(v)-len(text))<=len(text)*.33 and
                  len(set(text)&set(v))>=min(4,len(set(text))) and
                  SequenceMatcher(None,text,v).ratio()>=.81)]
        if matches:
            ref.remove(min(matches,key=lambda v:abs(len(v)-len(text))))
            count+=1
        if count>=5:break
    return count


def lyric_request(method,params):
    response=requests.get('https://lrclib.net/api/'+method,params=params,
                          headers={'User-Agent':'Songcut-Agent/1.0'},timeout=(4,8),allow_redirects=False)
    if method=='get' and response.status_code==404:return None
    if response.status_code!=200:raise ValueError('歌词库未响应')
    return response.json()


def lyrics_for(title,artist=''):
    params={'track_name':title}
    if artist:params['artist_name']=artist
    rows=lyric_request('search',params)
    if not isinstance(rows,list):raise ValueError('歌词库格式异常')
    return [v for v in rows[:16] if isinstance(v,dict) and isinstance(v.get('trackName'),str)
            and normalized(v['trackName'])==normalized(title)]


def prepare(root,items,children):
    old={c.interval(s):s for s in root['candidates']}
    result=copy.deepcopy(items)
    edits=root.get('song_edits',{})
    for seg in result:
        key=c.interval(seg)
        prior=tuple(seg['raw_span']) if seg.get('refinement')=='首尾精修' else key
        prev=old.get(key,old.get(prior,{}))
        child=children.get(key,{})
        title=edits.get(f'{key[0]}-{key[1]}',prev.get('song') or seg['song'] or child.get('song',''))
        if title and not selection.clean_title(title) and not child.get('song_edited') and f'{key[0]}-{key[1]}' not in edits:
            title=''
        if title!=seg['song']:c.clear_credit(seg)
        seg['song']=title
        for row in (prev,child):
            if not seg.get('original') or row.get('original_url'):
                seg.update(c.inherit_credit(title,row))
        for k in ('picked','recognition','matches','song_edited','original_edited'):
            if k in prev:seg[k]=prev[k]
        if key in old:
            for k in ('verdict','integrity','talk','cue','reason','probe_count',
                      'probe_log','probe_note','title_detail','title_source'):
                if k in prev:seg[k]=prev[k]
        if f'{key[0]}-{key[1]}' in edits:
            seg['song_edited']=True
            seg['recognition']='手动确认' if title else '手动留空'
            seg.pop('matches',None)
    return result


def title_verified(seg):
    return bool(seg.get('song') and (seg.get('song_edited') or not selection.collection_title(seg['song'])) and (seg.get('original_url') or
                seg.get('recognition','').startswith(('高把握','已有资料','已核实','手动确认'))))


def retry_indices(root,tasks,selected_numbers=()):
    """Use original intervals. A protected version of a song takes precedence."""
    protected=set()
    children=set()
    for t in tasks:
        if t.get('parent_id')!=root['id'] or not t.get('suggested'):continue
        key=c.interval(t['suggested'])
        children.add(key)
        if (t.get('locked') or t.get('check') or t.get('bv') or t.get('song_edited')
                or t.get('original_edited') or t.get('original_url') or title_verified(t['suggested'])
                or (t.get('song') and t['song']!=t['suggested'].get('song'))):
            protected.add(key)
    targets=[]
    for i,s in enumerate(root['candidates']):
        key=c.interval(s)
        a,b=key
        if key in protected or f'{a}-{b}' in root.get('song_edits',{}):continue
        if s.get('song_edited') or s.get('original_edited') or title_verified(s):continue
        if (s.get('verdict')=='不选' and not s.get('picked')
                and i+1 not in selected_numbers and key not in children):continue
        targets.append(i)
    return targets


def child_updates(root,results,tasks,*,recheck=False,focused=False):
    """Match on original boundaries, never the edited cut or a song title alone."""
    by_interval={c.interval(seg):seg for seg in results}
    updates=[]
    for child in tasks:
        if child.get('parent_id')!=root['id'] or not child.get('suggested') or child['locked']:continue
        if child.get('identity')!=root.get('identity') or child.get('check'):continue
        seg=by_interval.get(c.interval(child['suggested']))
        if not seg or not seg['song']:continue
        fields={}
        if recheck:
            if (not title_verified(seg) or child.get('song_edited') or child.get('original_edited')
                    or child.get('bv') or child.get('original_url') or child['suggested'].get('song_edited')
                    or (not focused and title_verified(child['suggested']))):
                continue
            if any(child.get(k) for k in ('video','title','cover','subtitle','sample')):continue
            if child['song'] and child['song']!=seg['song']:
                if child['song']!=child['suggested'].get('song'):continue
                fields['song']=seg['song']
                c.clear_credit(fields)
                fields.update(c.inherit_credit(seg['song'],seg))
        if not child['song'] and not child.get('song_edited'):fields['song']=seg['song']
        if not child['original'] and not child.get('original_edited'):
            fields.update(c.inherit_credit(fields.get('song',child['song']),seg))
        if fields or recheck:
            fields['suggested']=dict(child['suggested'],**fields,recognition=seg.get('recognition',''))
            if focused:
                fields['suggested'].pop('matches',None)
                if seg.get('song_edited'):
                    fields['song_edited']=fields['suggested']['song_edited']=True
            updates.append((child,fields))
    return updates


LIMITED='网易云指纹限流'
PAUSED='连续请求失败，暂停指纹识曲'
SKIPPED='重试 3 次仍失败，本轮跳过此曲'


def interrupted(part):
    """A successful no-match is different from a probe the service never processed."""
    log=part.get('probe_log',())
    return (part.get('probe_note') in (PAUSED,SKIPPED,LIMITED) or
            bool(log and log[-1]['status'].startswith(('请求超时','指纹服务异常','指纹提取失败'))))


def missed_numbers(parts):
    return [i for i,s in enumerate(parts,1) if interrupted(s) and not title_verified(s)
            and not s.get('song_edited') and not s.get('original_edited') and s.get('verdict')!='不选']


def interruption_report(parts):
    numbers=missed_numbers(parts)
    if not numbers:return ''
    ids='、'.join(f'{i:02}' for i in numbers[:12])+(' 等' if len(numbers)>12 else '')
    if any(p.get('probe_note')==LIMITED for p in parts):
        return f'网易云指纹限流 · 仍有 {len(numbers)} 首待核（{ids}），稍后可说「补查漏识」。'
    return f'指纹未查完 · {len(numbers)} 首（{ids}），可说「补查漏识」继续。'


class ProbeHealth:
    """Keep service refusals separate from exhausting one song's retries."""
    def __init__(self,*,automatic=False):
        self.automatic=automatic
        self.delays=(3,8,15) if automatic else (3,8)
        self.failures=0
        self.waits=0
        self.delay=0
        self.stopped=False
        self.limited=False
        self.recovered=0

    def failed(self,exc):
        self.failures+=1
        code=getattr(exc,'code',None)
        if isinstance(exc,ncm.RateLimited):
            self.stopped=self.limited=True
        if code in (401,403):
            self.stopped=True
        if code==429 or (code==503 and getattr(exc,'headers',None)):
            after=(getattr(exc,'headers',None) or {}).get('Retry-After','')
            if after and (not after.isdecimal() or len(after)>2 or int(after)>30):
                self.stopped=True
            else:
                self.delay=max(8,int(after or 0))
        if not self.automatic and self.paused and self.waits>=len(self.delays):
            self.stopped=True

    @property
    def paused(self):
        return self.failures>=(1 if self.automatic else 2) or bool(self.delay)

    def ready(self,progress):
        if self.stopped or (self.paused and self.waits>=len(self.delays)):return False
        if self.delay and not self.failures:
            # A rate limit may outlive the failed song. Do not debit the next one.
            for left in range(self.delay,0,-1):
                progress(f'指纹服务限流，{left} 秒后继续下一首…')
                time.sleep(1)
            self.delay=0
            return True
        if self.paused:
            seconds=max(self.delay,self.delays[self.waits])
            self.waits+=1
            action=f'重试原采样点（{self.waits}/{len(self.delays)}）' if self.automatic else '自动补查'
            for left in range(seconds,0,-1):
                progress(f'指纹识曲暂时中断，{left} 秒后{action}…')
                time.sleep(1)
            self.delay=0
            # Check cancellation again after the final tick, before sending.
            if self.automatic:progress('正在'+action+'…')
        return True

    def skip_exhausted(self):
        if not self.automatic or self.stopped or self.waits<len(self.delays):
            return False
        # Leave a server-requested delay in force for the next request.
        self.failures=self.waits=0
        return True

    def lookup(self,source,start,tools,progress,entry):
        while True:
            try:
                hit=fingerprint(source,start,tools)
            except (ValueError,OSError,IndexError) as exc:
                if '已停止' in str(exc):raise
                if self.automatic and ('提取' in str(exc) or '采样过短' in str(exc)):
                    self.failures=self.waits=0
                    raise
                self.failed(exc)
                if not self.automatic or not self.ready(progress):raise
                entry['retries']=self.waits
                continue
            if self.failures:self.recovered+=1
            self.failures=0
            if self.automatic:self.waits=0
            return hit


class LookupSession:
    """Share evidence only within one approved pass and its targeted retry."""
    def __init__(self):
        self.samples = {}
        self.logs = {}
        self.lyrics = {}
        self.health = ProbeHealth(automatic=True)

    def remaining(self, seg, starts, retry):
        used = self.samples.setdefault(c.interval(seg), {})
        limit = 5 if retry else 3
        selected=[]
        for p in starts:
            if len(used)+len(selected)>=limit:break
            if all(abs(p-q)>=12000 for q in (*used,*selected)):
                selected.append(p)
        return selected

    def retry_starts(self,seg,lines=()):
        # Prefer the single-song coverage for missed rows. Fill gaps around
        # first-pass probes without replaying any part of their audio.
        spread=spread_starts(seg,lines)
        regular=(performance_starts(seg,lines) if seg['end']-seg['start']>=180000
                 else sample_starts(seg,lines,retry=True))
        choices=spread+regular if interrupted(seg) else regular+spread
        return self.remaining(seg,choices,True)


def complete(root,items,groups,cfg,progress,deep,tools,children,*,session=None):
    selection.ensure_source(root)
    issues=[]
    old={c.interval(s):s for s in root['candidates']}
    results=selection.assess(items,[],cfg,progress)
    for seg in results:
        prev=old.get(c.interval(seg),{})
        if prev.get('verdict'):
            seg.update({k:prev[k] for k in ('verdict','integrity','talk','cue','reason') if k in prev})
        elif groups:seg['reason']='尚未核实是否实唱，请试听。'
    if deep:
        for i,batch in enumerate(groups,1):
            progress(f'DeepSeek 核对演唱段落 {i}/{len(groups)}')
            try:
                assessed=selection.assess(items,[batch],cfg,lambda _:None)
            except ValueError as exc:
                issues.append('初筛未完成，'+str(exc)[:90])
                deep=False
                break
            for block in batch:
                index=block['id']
                if assessed[index]['reason'].startswith('模型漏报') and results[index].get('verdict')!='待核':continue
                results[index]=assessed[index]
    for item,seg in zip(items,results):
        if seg.get('ced',{}).get('risk') and seg.get('verdict')=='优先试听':
            seg['verdict']='待核'
            seg['reason']='CED 提示复听，'+seg['reason']
        if item.get('title_source')=='history':
            seg.update(song=item['song'],recognition=item['recognition'],title_source='history')
            c.clear_credit(seg)
            seg.update(c.inherit_credit(item['song'],item))
        if item.get('song_edited') or item.get('original_edited'):
            seg['song']=item['song']
            c.clear_credit(seg)
            seg.update(c.inherit_credit(item['song'],item))
    return resolve_titles(root,items,results,groups,cfg,progress,deep,tools,children,issues,session=session)


def spread_starts(seg,lines=()):
    # Search across the entire disputed span, including both ends of possible medleys.
    a,b=c.interval(seg)
    n=min(5,(b-a)//12000)
    if n<1:return []
    events=seg.get('ced',{})
    starts=[]
    # Older project versions stored the hit list without offsets. Reconstruct
    # likely locations as an avoidance hint, never as proof of the old title.
    previous=set(sample_starts(seg,lines)+sample_starts(seg,lines,retry=True))
    previous.update(h['at'] for h in seg.get('matches',()) if isinstance(h.get('at'),int))
    previous.update(h['at'] for h in seg.get('probe_log',()) if isinstance(h.get('at'),int))
    for j in range(n):
        lo,hi=a+(b-a)*j//n,a+(b-a)*(j+1)//n
        def clipped(windows):
            return [(max(lo,x),min(hi,y)) for x,y in windows if x<hi and y>lo]
        vocals=clipped(events.get('vocals',()))
        options=sample_windows(lo,hi,limit=5,lines=lines,speech=seg.get('speech',[]),
                               vocals=vocals,talking=clipped(events.get('speech',())))
        def fresh(p):
            return (all(abs(p-prev)>=12000 for prev in previous)
                    and (not vocals or any(x<p+12000 and y>p for x,y in vocals)))
        starts.append(next((p for p in options if fresh(p)),options[0]))
    return prefer_singing(seg,starts)


def retry_titles(root,indices,groups,cfg,progress,deep,tools,*,session=None,focused=False):
    """Verify only the supplied candidates, retaining all selection and timing fields."""
    selection.ensure_source(root)
    items=[root['candidates'][i] for i in indices]
    results=copy.deepcopy(items)
    for seg in results:
        seg.pop('matches',None)
        for field in ('probe_log','title_detail','title_source'):
            seg.pop(field,None)
        if focused:
            for key in ('recognition','song_edited','original_edited','probe_count'):
                seg.pop(key,None)
            c.clear_credit(seg)
    return resolve_titles(root,items,results,groups,cfg,progress,deep,tools,{},[],
                          recheck=True,session=session,focused=focused)


def resolve_titles(root,items,results,groups,cfg,progress,deep,tools,children,issues,*,recheck=False,session=None,focused=False):
    blocks={b['id']:b for group in groups for b in group}
    def can_verify(i):
        item=items[i]
        child=children.get(c.interval(item),{})
        return not (title_verified(item) or item.get('song_edited') or item.get('original_edited')
                    or child.get('song') or child.get('song_edited') or child.get('original_edited')
                    or child.get('locked') or child.get('check') or child.get('bv'))
    targets=[i for i,s in enumerate(results) if recheck or (
             (s.get('verdict')!='不选' or s.get('picked') or c.interval(s) in children)
             and not items[i].get('song_edited') and not items[i].get('original_edited')
             and (not s['song'] or not s.get('original') or can_verify(i)))]
    targets.sort(key=lambda i:(not interrupted(items[i]),results[i].get('verdict')!='优先试听'))
    if not tools and any(not results[i]['song'] for i in targets):issues.append('未找到 Node，请运行Songcut.cmd')
    health=session.health if session else ProbeHealth(automatic=len(targets)>1)
    recovered=health.recovered
    for n,i in enumerate(targets,1):
        seg=results[i]
        if not recheck and not can_verify(i):continue
        for field in ('title_detail','title_source','probe_note','probe_log','probe_count','matches'):
            seg.pop(field,None)
        log=session.logs.setdefault(c.interval(seg),[]) if session else []
        used=session.samples.setdefault(c.interval(seg),{}) if session else {}
        hits=[v for v in used.values() if v]
        if not tools or (health.stopped and not health.limited):
            seg['probe_note']='指纹工具不可用' if not tools else PAUSED
            if log:seg.update(probe_log=log,probe_count=len(log))
            if hits:seg['matches']=hits
            continue
        seg['probe_log']=log
        lines=blocks.get(i,{}).get('lines',[])
        missed=interrupted(items[i])
        if session and recheck:
            starts=session.retry_starts(items[i],lines)
        elif focused or (missed and recheck):
            starts=spread_starts(items[i],lines)
        elif (session or recheck) and seg['end']-seg['start']>=180000:
            starts=performance_starts(seg,lines)
        else:
            starts=sample_starts(seg,lines,retry=recheck)
        if session and not recheck:
            starts=session.remaining(seg,starts,False)
        seg['probe_count']=len(used)
        def probes():
            for p in starts:
                yield p,False
            if not session or recheck:
                for p in nearby_starts(seg,hits,log):
                    yield p,True
        for j,(start,extra) in enumerate(probes(),1):
            if health.limited:
                seg['probe_note']=LIMITED
                hit=_cached_hit(_cache_file(root['identity'],start))
                if hit and start not in used:
                    cached=dict(hit,at=start)
                    hits.append(cached)
                    used[start]=cached
                    log.append(dict(at=start,status='命中',song=hit['song'],extra=extra,cached=True))
                    seg['probe_count']+=1
                continue
            if not health.ready(progress):
                seg['probe_note']=PAUSED
                break
            label='异名附近补查' if extra else ('换位置复核' if recheck or j>3 else '指纹识曲')
            progress(f'网易云{label} {n}/{len(targets)} · 第 {j} 个采样点')
            seg['probe_count']+=1
            if session:
                used[start]=None
            entry=dict(at=start,status='无匹配',extra=extra)
            try:
                hit=health.lookup(root['source'],start,tools,progress,entry)
            except (ValueError,OSError,IndexError) as exc:
                if '已停止' in str(exc):raise
                if health.limited:
                    seg['probe_note']=LIMITED
                    entry['status']=LIMITED
                    log.append(entry)
                    note='网易云提示操作频繁，指纹请求将冷却 1 分钟。可用的其他识曲方式会继续。'
                    issues.append(note)
                    progress(note)
                    continue
                status=('指纹提取失败' if '提取' in str(exc) or '采样过短' in str(exc) else
                        '请求超时' if isinstance(exc,TimeoutError) else '指纹服务异常')
                if getattr(exc,'code',None):
                    status+=f' HTTP {exc.code}'
                if entry.get('retries'):
                    status+=f" · 已重试 {entry['retries']} 次"
                entry['status']=status
                log.append(entry)
                if health.skip_exhausted():
                    seg['probe_note']=SKIPPED
                    status+='，本轮跳过此曲'
                    progress(f'{c.clock(start)} · {status}')
                issues.append(f'{c.clock(start)} · {status}')
                if seg.get('probe_note')==SKIPPED:break
                retry_here=(recheck and (session or missed)) or (not session and len(targets)>1)
                if retry_here and not health.stopped and status!='指纹提取失败':
                    continue
                break
            log.append(entry)
            if hit and selection.clean_title(hit['song']):
                hit=dict(hit,at=start)
                entry.update(status='命中',song=hit['song'])
                hits.append(hit)
                if session:
                    used[start]=hit
            if not focused and not (missed and recheck) and len(hits)>=2 and len({song_key(v['song']) for v in hits})==1:
                if recheck or not seg['song'] or song_key(seg['song'])==song_key(hits[0]['song']):
                    break
        if not used and not starts:seg['probe_note']='没有独立的 12 秒采样区间'
        if hits:seg['matches']=hits
        elif starts:seg.pop('matches',None)
    if health.recovered>recovered and not health.stopped and not health.paused:
        issues.append('指纹识曲已恢复，已继续处理剩余采样。')
    # Use the same consented transcript windows. Never pass downloaded lyrics to a model.
    proposals={}
    skipped={i for i in targets if results[i].get('probe_note')==SKIPPED}
    for i in skipped:
        # Do not promote a preliminary model guess or partial fingerprint hits.
        seg=results[i]
        seg['song']=items[i]['song']
        c.clear_credit(seg)
        seg.update(c.inherit_credit(seg['song'],items[i]))
        seg['recognition']='待核 · 指纹重试失败'
    wanted=set(targets)-skipped
    if deep:
        for n,group in enumerate(groups,1):
            retry=[]
            for block in group:
                index=block['id']
                if index not in wanted:continue
                seg=results[index]
                hits=seg.get('matches',[])
                conflict=any(normalized(h['song'])!=normalized(seg['song']) for h in hits)
                if not recheck and seg.get('original') and not conflict:continue
                hint='' if recheck or can_verify(index) else seg['song']
                retry.append(dict(block,name_hint=hint,fingerprints=hits))
            if not retry:continue
            progress(f'DeepSeek 复核歌名与原唱 · 第 {n} 组')
            try:proposals.update(selection.identify([retry],cfg,lambda _:None,include_original=True))
            except ValueError as exc:
                issues.append('补查未完成，'+str(exc)[:80])
                break
    cache=session.lyrics if session else {}
    lyric_errors=0
    checks=[i for i in targets if i in wanted]
    checks.extend(i for i,s in enumerate(results) if i not in wanted and i not in skipped
                  and s['song'] and not items[i]['song'] and can_verify(i)
                  and s['verdict']!='不选' and len(blocks.get(i,{}).get('lines',[]))>=3)
    for n,i in enumerate(checks,1):
        seg=results[i]
        if not recheck and not can_verify(i) and seg['song']:
            guess=proposals.get(i,{})
            if not seg.get('original') and guess.get('song')==seg['song']:
                seg.update(c.inherit_credit(seg['song'],guess))
            continue
        hits=seg.get('matches',[])
        guess=proposals.get(i,{})
        counts=Counter(song_key(m['song']) for m in hits)
        ranked=Counter(m['song'] for m in hits).most_common()
        names=[s for s in (seg['song'],*(title for title,_ in ranked),guess.get('song')) if s]
        choices={song_key(s):s for s in reversed(names)}
        lines=[v[2] for v in blocks.get(i,{}).get('lines',[]) if seg['start']<=v[0]<seg['end']]
        scores={}
        for k,title in choices.items():
            if len(lines)<2 or lyric_errors>=2:continue
            progress(f'歌词库交叉核对 {n}/{len(checks)} · {title}')
            cache_key=normalized(title)
            if cache_key not in cache:
                try:cache[cache_key]=lyrics_for(title)
                except (ValueError,requests.RequestException):
                    lyric_errors+=1
                    cache[cache_key]=[]
                    if '歌词库部分查询失败' not in issues:issues.append('歌词库部分查询失败')
            scores[k]=max((lyric_matches(lines,row['plainLyrics']) for row in cache[cache_key]
                           if isinstance(row.get('plainLyrics'),str)),default=0)
        verified=[k for k,v in scores.items() if v>=2]
        if len(counts)>1:
            winner=resolve_singleton(seg,verified)
            if not winner:
                seg['recognition']='待核 · '+('疑似连唱' if different_songs(seg) else '歌名有分歧')
                seg['title_detail']=vote_summary(seg)
                if verified:
                    seg['title_detail']+=' · 已有歌词线索仍有分歧'
                continue
            counts=Counter({winner:counts[winner]})
        agreed=[k for k,v in counts.items() if v>=2]
        pick=song_key(seg['song'])
        if recheck or pick:
            # Never let a previous guess count as new evidence. Conflicts stay pending.
            strong_names=set(verified+agreed)
            if len(strong_names)!=1 or (focused and len(set(counts)|set(verified))>1):
                seg['recognition']='待核 · '+(' / '.join(choices.values()) or '暂无线索')
                continue
            pick=next(iter(strong_names))
            if song_key(seg['song'])!=pick:
                if not recheck and pick not in verified:
                    seg['recognition']='待核 · 歌名与指纹冲突 · '+' / '.join(choices.values())
                    continue
                c.clear_credit(seg)
        elif not pick:
            if len(verified)==1 and (not agreed or verified==agreed):pick=verified[0]
            elif not verified and len(choices)==1 and (agreed or guess):pick=next(iter(choices))
        if pick:
            seg['song']=choices[pick]
            if not seg.get('original') and song_key(guess.get('song',''))==pick:
                seg.update(c.inherit_credit(guess['song'],guess))
            sources=[]
            if scores.get(pick,0)>=2:sources.append('歌词吻合')
            if counts[pick]:sources.append(f'指纹命中 {counts[pick]} 次')
            strong=pick in verified or pick in agreed
            seg['recognition']=('高把握 · ' if strong else '待核 · ')+('、'.join(sources) or '字幕识曲')
        else:
            seg['recognition']='待核 · '+(' / '.join(choices.values()) or '暂无线索')
    for seg in results:
        if seg['song'] and not seg.get('recognition'):
            seg['recognition']='已有资料' if seg.get('original_url') else '歌名待核'
    selection.ensure_source(root)
    return results,issues


def diagnostics(part):
    log=part.get('probe_log',[])
    counts=Counter(entry['status'] for entry in log if entry['status'] not in ('命中','疑似误识'))
    detail='、'.join(f'{status} {n} 次' for status,n in counts.items())
    names={song_key(h['song']) for h in part.get('matches',[])}
    reason='不同位置歌名冲突' if len(names)>1 and not part.get('title_detail','').startswith('命中分布 · ') else ''
    return ' · '.join(filter(None,[part.get('probe_note'),detail,reason,part.get('title_detail')]))
