"""Resolve a song's credited original performers without touching media."""
from copy import deepcopy
import json

import requests

from . import core as c, recognition as rec, songbook, song_evidence as evidence


def artists(track):
    values = track.get('artists')
    if not isinstance(values, list) or not values:
        return ''
    names = [v.get('name') for v in values if isinstance(v, dict)]
    if len(names)!=len(values) or not all(isinstance(n,str) and n.strip() for n in names):
        return ''
    return '、'.join(n.strip() for n in names)


def catalog(title, hints, report):
    """A search hit names a version. Require an original flag or an explicit cover link."""
    title = rec.base_title(title) or title
    key = rec.normalized(title)
    if not key:
        return {}, ''
    report('正在网易云核对《'+title+'》的原版和翻唱关联…')
    def exact(track):
        return (isinstance(track,dict) and isinstance(track.get('name'),str)
                and rec.normalized(track['name'])==key)
    def positive(value):
        return type(value) is int and value>0
    search = songbook.netease_json('search/get/web',dict(s=title,type=1,limit=20,offset=0))
    result = search.get('result')
    items = result.get('songs') if isinstance(result,dict) else None
    if not isinstance(items,list):
        return {}, '网易云未找到匹配曲目'
    ids = list(dict.fromkeys(item['id'] for item in items[:20]
                             if exact(item) and positive(item.get('id'))))
    if not ids:
        return {}, '网易云没有同名曲目'
    details = songbook.netease_json('song/detail',dict(ids=json.dumps(ids,separators=(',',':'))))
    songs = details.get('songs')
    if not isinstance(songs,list):
        return {}, '网易云没有返回署名'
    choices = {}
    for item in songs:
        if not exact(item) or not positive(item.get('id')) or item['id'] not in ids:
            continue
        version = artists(item)
        flag = item.get('originCoverType')
        if type(flag) is not int or flag not in (1,2):
            continue
        if flag==1:
            ident, singer = item['id'], version
        else:
            origin = item.get('originSongSimpleData')
            if not exact(origin) or origin.get('songId')==item['id']:
                continue
            ident, singer = origin.get('songId'), artists(origin)
        if not positive(ident) or not c.credit(title,singer):
            continue
        previous, versions = choices.setdefault(ident,(singer,set()))
        if not evidence.same_artists(singer,previous):
            return {}, '同一原版的署名有冲突'
        versions.update((singer,version))
    if not choices:
        return {}, '曲库未标明原版'
    possible = set(choices)
    for hint in hints:
        subset = {k for k,(_,names) in choices.items() if any(evidence.same_artists(hint,n) for n in names)}
        if not subset:
            return {}, '版本歌手和原版关联尚未核实'
        possible &= subset
    if not possible:
        return {}, '同名作品的版本线索有冲突'
    ident = min(possible)
    singer = choices[ident][0]
    if any(not evidence.same_artists(singer,choices[k][0]) for k in possible):
        return {}, '有多首同名原版，无法确定'
    return c.credit(title,singer,'网易云原版署名',f'https://music.163.com/song?id={ident}'), ''


def search(song,hints,report):
    try:
        return catalog(song,hints,report)
    except (ValueError,OSError,requests.RequestException) as exc:
        if '已停止' in str(exc):
            raise
        return {}, '网易云查询暂时不可用'


def hints_for(t):
    part = t.get('suggested') or {}
    matches = (part.get('matches') or []) if part.get('song')==t['song'] else []
    hints = [h['artist'] for h in matches if isinstance(h,dict) and h.get('song')==t['song']
             and c.credit(t['song'],h.get('artist'))]
    origin = (t.get('lyric_origin') or '').split(' · ')
    if len(origin)>1 and origin[0] in ('LRCLIB','网易云音乐') and songbook.available(t) and c.credit(t['song'],origin[1]):
        hints.append(origin[1])
    return list(dict.fromkeys(hints))


def lookup(t,cfg,report):
    hints = hints_for(t)
    fields, reason = search(t['song'],hints,report)
    if fields or '冲突' in reason or '多首' in reason or not evidence.deep_ready():
        return fields,reason
    part = dict(song=t['song'],recognition='手动确认',song_edited=True,
                matches=[dict(song=t['song'],artist=v) for v in hints])
    issues = []
    evidence.fill_credits([part],cfg,report,issues,check_catalog=False)
    fields = c.inherit_credit(t['song'],part)
    return fields,'。'.join(issues) or reason


def protected(t):
    return (any(t.get(k) for k in ('locked','bv','draft_attempt','check','job','original_edited'))
            or t.get('state') in (*c.ACTIVE,'已登记发布','待人工发布')
            or bool(t.get('original') and t.get('original_source')!='AI 待核')
            or bool(t.get('original_url')))


def changes(t, tasks, fields):
    """Stage only missing, unprotected credits. Keep existing timing and render keys valid."""
    if protected(t) or not fields or t.get('kind') not in ('clip','product'):
        return []
    if t.get('original') and (not fields.get('original_url') or
            not evidence.same_artists(t['original'],fields['original'])):
        return []
    updated = dict(t,**fields)
    if t.get('lyric_key')==songbook.signature(t) and songbook.available(t):
        updated['lyric_key'] = songbook.signature(updated)
    if songbook.uncaptioned(t):
        updated['lyric_fallback'] = songbook.preview_key(updated)
    staged = [(t,updated)]
    part = t.get('suggested') or {}
    if (t['kind']!='clip' or part.get('song')!=t['song'] or protected(part)
            or part.get('original') or t.get('song_edited')):
        return staged
    updated['suggested'] = dict(part,**fields)
    root = next((r for r in tasks if r.get('id')==t.get('parent_id') and r.get('kind')=='recording'),None)
    if (not root or root.get('locked') or not t.get('identity') or root.get('identity')!=t['identity']
            or not all(k in part for k in ('start','end'))):
        return staged
    indices = [i for i,p in enumerate(root['candidates']) if c.interval(p)==c.interval(part)]
    if len(indices)==1:
        i = indices[0]
        p = root['candidates'][i]
        if p.get('song')==t['song'] and not protected(p) and not p.get('original'):
            rows = list(root['candidates'])
            rows[i] = dict(p,**fields)
            staged.append((root,dict(root,candidates=rows)))
    return staged


def run(host, *, readonly=False):
    from .design import ask
    t = host.t
    if t['kind']=='recording' or not t.get('song'):
        host.reply = '请先打开一首已有歌名的单曲，再发送「查原唱」。'
        return
    if readonly and t.get('original'):
        host.reply = f"《{t['song']}》的原唱记录为 **{t['original']}**。可发送「重新核实原唱」。"
        return
    if not c.auto_services(host) and not ask(host,'查原唱',evidence.CREDIT_NOTICE+'\n继续查询本曲吗？'):
        host.reply = '已取消原唱查询。'
        return
    before = deepcopy(t)
    cfg = dict(host.cfg)
    def done(result):
        if host.t is not t or t!=before or host.worker.isInterruptionRequested():
            host.reply = '项目已变化或查询已取消，未修改资料。'
            return
        fields,reason = result
        if not fields:
            host.reply = f"《{t['song']}》原唱待核。{reason}。已保留资料，可发「原唱：歌手名」。"
            return
        host.reply = f"《{t['song']}》原唱 · **{fields['original']}**（{fields['original_source']}）"
        staged = [] if readonly else changes(t,host.tasks,fields)
        if not staged:
            host.reply += '\n\n仅展示结果，现有资料未改动。'
            if not t.get('original') and not readonly:
                host.reply += '如需手填，可发「原唱：歌手名」。'
            return
        host.store.save_many([(v['id'],v) for _,v in staged])
        for row,values in staged:
            row.update(values)
        host.load()
        host.reply += '\n\n已补入投稿资料，未上传。可发送「投稿资料」核对。'
    host.run('正在查原唱…',lambda report:lookup(before,cfg,report),done,cancellable=True)
