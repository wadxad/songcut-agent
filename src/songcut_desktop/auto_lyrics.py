"""Select timed lyrics against the performance. No dialogs or writes to the project."""
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import re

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


def local_versions(t, root, tasks):
    seen = set()
    for name in ('transcript','subtitle'):
        if t.get(name):seen.add(Path(t[name]).resolve())
    paths = []
    for other in tasks:
        if (other.get('kind')=='clip' and other.get('subtitle') and
                rec.song_key(other['song'])==rec.song_key(t['song']) and songbook.available(other)):
            paths.append(Path(other['subtitle']))
    for path in paths:
        if path.resolve() in seen:continue
        seen.add(path.resolve())
        try:rows = c.subtitles(path)
        except (OSError, ValueError):continue
        yield '本地同曲',rows,path
    if not root:return
    for rows,path in songbook.history(t,root):
        if path.resolve() in seen:continue
        seen.add(path.resolve())
        yield '本地同曲',rows,path


def choose(t, root, tasks, report, *, online, current=False, remote_only=False):
    length = t['end']-t['start']
    cues = songbook.evidence(t)
    best = None
    issues = []
    seen = set()

    @lru_cache(maxsize=1)
    def analysis():
        return sync.analyze(t,length,report,True)

    retry=[]
    def compare(versions, *, cantonese=None):
        nonlocal best
        accepted = []
        for origin,rows,ref in versions:
            if not 3 <= len(rows) <= 1500:continue
            key = (str(ref or ''),tuple(map(tuple,rows)))
            if cantonese is None:
                if key in seen:continue
                seen.add(key)
                report(f'正在比对第 {len(seen)} 个歌词版本…')
                result = sync.synchronize(t,rows,cues,report,ref,analysis=analysis)
                if not current and sum(bool(re.search(r'[\u4e00-\u9fff]',s)) for _,_,s in rows)>=max(3,len(rows)*.5):
                    retry.append((origin,rows,None))
            else:
                result=sync.synchronize(t,rows,[],report,analysis=lambda:cantonese)
                origin+=' · 粤语复核'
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
        return None,'现有歌词与实唱的匹配不足，已保留原版。可发送“重新找歌词”尝试其他版本。'
    if not remote_only:
        report('正在查找本机同曲歌词…')
        match = compare(local_versions(t,root,tasks))
        if match:return match,''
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
    # Reuse candidates and the local time cache. Never resolve a version conflict by
    # discarding a previously reliable take or weakening the acceptance thresholds.
    if (retry and t.get('transcript_language')!='yue'
            and not any('冲突' in x for x in issues) and c.local_model()):
        report('首次对词未通过，正在本机用粤语复核本曲…')
        alt=sync.analyze(dict(t,transcript_language='yue'),length,report,True)
        if alt[0]:
            match=compare(retry,cantonese=alt)
            if match:return match,''
            issues.append('粤语复核也未通过')
    report('正在汇总歌词比对结果…')
    reason = '没有找到可验证的同步歌词'
    if best:
        r = best.result
        total=len(r.rows)+r.omitted
        reason = (f'候选 {total} 句中找到 {r.tentative} 句线索，'+r.detail.split('，')[0]
                  if not r.matched else f'最接近的版本匹配 {r.matched}/{total} 句，时间轴仍不可靠')
    if best:issues = [x for x in issues if '冲突' in x or '异常' in x or '粤语' in x]
    if issues:reason += '。'+'。'.join(dict.fromkeys(issues))
    return None,reason+'。'
