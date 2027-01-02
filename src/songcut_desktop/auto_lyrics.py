"""Select timed lyrics against the performance. No dialogs or writes to the project."""
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from math import ceil
import subprocess

from . import core as c
from . import lyric_sync as sync
from . import recognition as rec
from . import songbook


@dataclass
class Match:
    origin: str
    result: sync.Result

    @property
    def score(self):
        r = self.result
        total = len(r.rows) + r.omitted
        return ((len(r.rows) - len(r.review)) / max(total, 1), r.matched)

    def reliable(self, length):
        r = self.result
        if not r.rows or r.omitted or any(a < 0 or b <= a or b > length or
                (i and a < r.rows[i-1][1]) for i, (a,b,_) in enumerate(r.rows)):
            return False
        if r.rows[-1][1]-r.rows[0][0] < .45*length:return False
        if r.ready:
            return True
        # A few missing words may be inferred from nearby cues. Never bridge a
        # long missing verse, a clipped version, or a match confined to one chorus.
        if r.matched < max(6, .72*len(r.rows)) or self.score[0] < .70:
            return False
        unsure = set(r.review)
        good = [i for i in range(len(r.rows)) if i not in unsure]
        if not good or r.rows[good[-1]][1]-r.rows[good[0]][0] < length*.45:
            return False
        return all(b-a <= 4 for a,b in zip([-1]+good,good+[len(r.rows)]))


def compatible(left, right):
    """Duplicate editions with the same words and timing don't constitute a tie."""
    def text(match):
        return ''.join(rec.normalized(s.splitlines()[0]) for _,_,s in match.result.rows)
    if SequenceMatcher(None, text(left), text(right), autojunk=False).ratio() < .85:
        return False
    a,b = left.result.rows,right.result.rows
    if len(a)==len(b):
        return sum(abs(x[0]-y[0]) <= 1800 for x,y in zip(a,b)) >= .85*len(a)
    return all(abs(a[i][0]-b[i][0]) <= 2000 for i in (0,-1))


def choose(t, report, *, online, current=False):
    length = t['end']-t['start']
    cues = [] if t.get('transcript_language')=='yue' else songbook.evidence(t)
    best = None
    issues = []
    seen = set()
    read_gap = sync.gap_reader(t,report)
    from .singing_align import VocalClock
    clock = VocalClock(t,report) if 10000<=length<=600000 else None

    @lru_cache(maxsize=1)
    def analysis():
        return sync.analyze(dict(t,transcript_language='auto',_vocal_clock=clock),length,report,True)

    @lru_cache(maxsize=1)
    def samples():
        try:
            return sync.mono(t['source'],t['start'],length)
        except (OSError,ValueError,subprocess.SubprocessError):
            return None

    @lru_cache(maxsize=1)
    def onsets():
        report('正在核对实唱附近的声音起落…')
        pcm=samples()
        return sync.attacks(pcm) if pcm is not None else []

    @lru_cache(maxsize=1)
    def features():
        if length>600000:return None
        report('正在检查重复唱段的伴奏节奏…')
        pcm=samples()
        return sync.spectrum(pcm) if pcm is not None and len(pcm)>=8000 else None

    if clock is not None:clock.features=features
    prior={}

    def compare(versions):
        nonlocal best
        accepted = []
        for origin,rows,ref in versions:
            if not 3 <= len(rows) <= 1500:continue
            key = (str(ref or ''),tuple(map(tuple,rows)))
            if key in seen:continue
            seen.add(key)
            report(f'正在比对第 {len(seen)} 个歌词版本…')
            from .lyric_evidence import edition_intervals
            split=[w for _,part in clock.parts for w in part] if clock else []
            timed=edition_intervals(rows,split,prior) if not current else rows
            result = sync.synchronize(t,timed,cues,report,ref,analysis=analysis,
                                      read_gap=read_gap,onset_reader=onsets,features=features,clock=clock)
            if timed is not rows:result.detail+='，已按实唱核对不同版本的分句间隔'
            match = Match(origin,result)
            if not best or (match.score,result.tentative) > (best.score,best.result.tentative):best = match
            if match.reliable(length):accepted.append(match)
        if not accepted:return
        accepted.sort(key=lambda v:v.score,reverse=True)
        first = accepted[0]
        for other in accepted[1:]:
            if first.score[0]-other.score[0] > .05:break
            if not compatible(first,other):
                issues.append('多个版本得分接近，歌词或时间轴有冲突')
                return
        return first

    if current:
        # Explicit re-timing keeps edits and translations in the current take.
        from . import stage
        match = compare([('当前单曲',stage.lyrics(t),None if t.get('lyric_offset') else t['subtitle'])])
        if match:return match,''
        return None,'现有歌词与实唱的匹配不足，原字幕文件已保留。可发送“重新找歌词”尝试其他版本。'
    if online:
        titles = dict.fromkeys([t['song'],rec.base_title(t['song'])])
        for netease in (False,True):
            for title in titles:
                if not title:continue
                source = '网易云音乐' if netease else 'LRCLIB'
                report(f'正在查询 {source} 同步歌词…')
                try:
                    results = songbook.find(dict(t,song=title),netease_only=netease)
                except ValueError as exc:
                    issues.append(str(exc).split('。')[0])
                    continue
                match = compare(results)
                if match:return match,''
    report('正在汇总歌词比对结果…')
    reason = '没有找到可验证的同步歌词'
    if best:
        r = best.result
        total=len(r.rows)+r.omitted
        reason = (f'候选 {total} 句中找到 {r.tentative} 句线索，'+r.detail.split('，')[0]
                  if not r.matched else f'最接近的版本匹配 {r.matched}/{total} 句，时间轴仍不可靠')
        if r.matched and r.omitted:
            reason+=f'，有 {r.omitted} 句超出切点范围'
        elif r.matched and r.review:
            longest=run=0
            unsure=set(r.review)
            for i in range(len(r.rows)):
                run=run+1 if i in unsure else 0
                longest=max(longest,run)
            if longest>=4:reason+=f'，连续 {longest} 句缺少可靠时间依据'
            if not r.omitted:
                indexes='、'.join(str(i+1) for i in r.review[:6])
                reason+=f'。第 {indexes}'+(' 等' if len(r.review)>6 else '')+' 句需要复核'
        if r.matched and r.matched<.72*total:
            reason+=f'。至少需要 {min(total,max(6,ceil(.72*total)))} 句匹配'
    if best:issues = [x for x in issues if '冲突' in x or '异常' in x]
    if issues:reason += '。'+'。'.join(dict.fromkeys(issues))
    return None,reason+'。'
