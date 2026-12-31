"""Single-song lyric candidates, timing and translations. All times are local milliseconds."""
from difflib import SequenceMatcher
from statistics import median
from datetime import datetime
from pathlib import Path
import re
import ctypes
import os
from . import core as c
from . import providers as ai
from . import recognition as rec


def lrc(text):
    pattern=r'\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]'
    stamps={}
    offset=re.search(r'\[offset:([+-]?\d+)\]',text,re.I)
    for line in text.splitlines():
        for m,s,u in re.findall(pattern,line):
            ms=int(m)*60000+int(s)*1000+int(u.ljust(3,'0'))-(int(offset[1]) if offset else 0)
            words=re.sub(pattern,'',line).strip()
            stamps.setdefault(ms,[])
            if words and words not in stamps[ms]:stamps[ms].append(words)
    keys=sorted(stamps)
    return [[a,min(a+8500,b),'\n'.join(stamps[a])] for a,b in zip(keys,keys[1:]+[keys[-1]+4500] if keys else [])
            if stamps[a] and b-a>60]


def align(lines,transcript):
    # Unique lyric anchors avoid shifting a repeated chorus onto an earlier repeat.
    normalized=[rec.normalized(row[2].splitlines()[0]) for row in lines]
    evidence=[(a,rec.normalized(s)) for a,b,s in transcript if 400<b-a<12000]
    pairs=[]
    for row,key in zip(lines,normalized):
        if len(key)<5 or normalized.count(key)>1:continue
        hits=[(SequenceMatcher(None,key,x).ratio(),a) for a,x in evidence
              if abs(a-row[0])<45000 and abs(len(x)-len(key))<=max(3,len(key)//2)]
        if hits and max(hits)[0]>=.77:pairs.append((row[0],max(hits)[1]))
    if len(pairs)<3:return 0,0
    center=median(y-x for x,y in pairs)
    good=[(x,y) for x,y in pairs if abs(y-x-center)<1400]
    if len({y for _,y in good})<3 or good[-1][0]-good[0][0]<12000:return 0,0
    return round(median(y-x for x,y in good)),len(good)


def signature(t):
    return [t.get('identity'),t['start'],t['end'],t['artist'],rec.normalized(t['song']),
            rec.normalized(t.get('original',''))]


def preview_key(t):
    """A failed alignment may only relax the caption requirement on this take."""
    return [signature(t),t['video_mode'],t.get('source'),t.get('transcript'),
            t.get('transcript_language'),t.get('album')]


def uncaptioned(t):
    return bool(t.get('lyric_fallback') and not t.get('subtitle') and not t.get('burn')
                and t['lyric_fallback']==preview_key(t))


def recording_only(t):
    from . import sound
    return (uncaptioned(t) and t['video_mode']==c.LIVE and not t.get('intro_enabled')
            and not t.get('portrait') and not t.get('intro_range')
            and sound.choice(t)==sound.RAW and not t.get('auto_speech',True)
            and not any(t.get(k) for k in ('speech','instrumental','separate')))


def fallback_to_live(t):
    """Use only the source recording. Keep a recoverable visual plan, never a processed mix."""
    from . import agent_direction as direction, agent_intro, sound
    if t.get('video') or t.get('check') or t.get('locked'):return {}
    old=direction.current(t)
    prior=t.get('lyric_return') if uncaptioned(t) and t['video_mode']==c.LIVE else None
    if recording_only(t) and prior and 'visual' in prior:return {}
    saved=dict(prior or dict(mode=t['video_mode'],plan=old))
    saved.setdefault('visual',{k:t.get(k) for k in ('intro_enabled','intro_range','intro_key',
                                                     'intro_policy','intro_reason','portrait','burn')})
    live=dict(t,video_mode=c.LIVE)
    plan=dict(scope=direction.scope(live),reason='对词未通过，按原切点保留录播原画和原声。',
              story=[],cover=old.get('cover',''),cover_style=old.get('cover_style'))
    changes=dict(video_mode=c.LIVE,burn=False,portrait=False,intro_enabled=False,intro_range=None,
                 intro_key=agent_intro.key(t),intro_policy='auto',intro_reason='录播直出，保留原开头',
                 sound=sound.RAW,auto_speech=False,speech='',instrumental='',separate=False,lyric_return=saved,
                 lyric_fallback=preview_key(live),agent_direction=plan)
    if t.get('subtitle'):
        changes.update(previous_lyrics=previous(t),subtitle='',lyric_key=None,lyric_stamp=None,
                       lyric_origin='',lyric_review=[],lyric_offset=0)
    return changes


def restore_mode(t):
    saved=t.get('lyric_return') or {}
    if uncaptioned(t) and t['video_mode']==c.LIVE and saved.get('mode') in c.VIDEO_GUIDES:
        visual=saved.get('visual',{})
        fields=('portrait','burn')
        if saved['mode']!=c.LIVE:
            fields+=('intro_enabled','intro_range','intro_key','intro_policy','intro_reason')
        return dict(video_mode=saved['mode'],agent_direction=saved.get('plan',{}),
                    **{k:visual[k] for k in fields if k in visual})
    return {}


def available(t):
    """A whole-show transcript or an externally modified file is not a saved take."""
    path=t.get('subtitle')
    if not path or not Path(path).is_file():return False
    if t.get('transcript') and Path(path).resolve()==Path(t['transcript']).resolve():return False
    if not t.get('lyric_key'):return True  # Legacy single-song projects.
    try:
        return t['lyric_key'][3:]==signature(t)[3:] and t.get('lyric_stamp')==c.stamp(path)
    except (OSError,ValueError):
        return False


def confirmed(t,tasks):
    """Only reuse reviewed captions from this exact recording, interval and song."""
    if not t.get('identity') or not t['song']:return
    key=signature(t)
    for other in tasks:
        if (other.get('lyric_review') or other.get('lyric_key')!=key or
                signature(other)!=key or not available(other)):continue
        if t.get('transcript') and Path(other['subtitle']).resolve()==Path(t['transcript']).resolve():
            continue
        return dict(subtitle=other['subtitle'],lyric_key=key,lyric_stamp=other['lyric_stamp'],
                    lyric_origin=other.get('lyric_origin','本地同曲'),lyric_offset=other.get('lyric_offset',0))


def previous(t):
    if not available(t):return None
    return dict(subtitle=t['subtitle'],lyric_offset=t.get('lyric_offset',0),
                lyric_key=t.get('lyric_key'),lyric_stamp=t.get('lyric_stamp'),
                lyric_origin=t.get('lyric_origin','单曲字幕'),lyric_review=t.get('lyric_review',[]),take=signature(t),
                file_stamp=c.stamp(t['subtitle']))


def restore(t):
    data=dict(t.get('previous_lyrics') or {})
    data.setdefault('lyric_review',[])
    if data.pop('take',None)!=signature(t):
        raise ValueError('当前切点或歌曲资料已改变，请重新对歌词。')
    if data.pop('file_stamp',None)!=c.stamp(data['subtitle']):
        raise ValueError('旧版字幕文件有变化，请重新自动对词。')
    data['previous_lyrics']=previous(t)
    return data


def reviewed(t,path,origin):
    return dict(subtitle=path,lyric_offset=0,lyric_key=signature(t),lyric_stamp=c.stamp(path),
                lyric_origin=origin,lyric_review=[],previous_lyrics=previous(t))


def spellings(s):
    yield s
    if os.name=='nt' and s:
        for flag in (0x02000000,0x04000000):
            buf=ctypes.create_unicode_buffer(len(s)*2+2)
            if ctypes.windll.kernel32.LCMapStringW(0x804,flag,s,-1,buf,len(buf)) and buf.value!=s:
                yield buf.value


def history(t,root):
    """Return local candidates for validation against this recording."""
    if not root:return []
    found=[]
    for title in dict.fromkeys(spellings(t['song'])):
        folder=Path(root)/c.safe_name(title)
        if not folder.is_dir():continue
        for path in sorted([*folder.glob('*.srt'),*folder.glob('*/*.srt')],reverse=True):
            if path.parent.name=='工程' or not rec.normalized(path.stem).startswith(rec.normalized(title)):continue
            try:rows=c.subtitles(path)
            except (OSError,ValueError):continue
            found.append((rows,path))
            if len(found)>=12:return found
    return found


def evidence(t):
    try:return c.excerpt(t)
    except (OSError,ValueError):return []


def netease_json(route,params):
    response=rec.requests.get('https://music.163.com/api/'+route,params=params,
                              timeout=(4,8),allow_redirects=False)
    if response.status_code!=200:raise ValueError('网易云音乐暂时无法连接')
    data=response.json()
    if not isinstance(data,dict) or data.get('code')!=200:raise ValueError('网易云音乐响应异常')
    return data


def netease_candidates(title,artist,album,duration):
    """Use only track metadata and text captions. No audio or recording leaves the machine."""
    data=netease_json('search/get/web',dict(s=title,type=1,limit=20,offset=0))
    result=data.get('result')
    if not isinstance(result,dict):raise ValueError('搜索结果异常')
    tracks=[]
    songs=result.get('songs') or []
    if not isinstance(songs,list):raise ValueError('搜索结果异常')
    for item in songs[:20]:
        if not isinstance(item,dict) or rec.normalized(str(item.get('name','')))!=rec.normalized(title):continue
        if not isinstance(item.get('artists'),list):continue
        names=[s['name'] for s in item['artists'] if isinstance(s,dict) and isinstance(s.get('name'),str)]
        singer='、'.join(names)
        record=item.get('album') or {}
        album_name=record.get('name','') if isinstance(record,dict) else ''
        if artist and rec.normalized(artist)!=rec.normalized(singer):continue
        if album and rec.normalized(album)!=rec.normalized(str(album_name)):continue
        if not isinstance(item.get('id'),int) or not isinstance(item.get('duration'),(float,int)):continue
        tracks.append((abs(item['duration']-duration),item['id'],dict(trackName=item['name'],
                      artistName=singer,albumName=album_name,duration=item['duration']/1000)))
    seen=set()
    for _,track_id,info in sorted(tracks,key=lambda x:x[0]):
        if track_id in seen:continue
        seen.add(track_id)
        data=netease_json('song/lyric',dict(id=track_id,lv=-1))
        lyrics=data.get('lrc')
        text=lyrics.get('lyric') if isinstance(lyrics,dict) else None
        if isinstance(text,str) and not data.get('nolyric') and not data.get('uncollected'):
            yield dict(info,syncedLyrics=text)
        if len(seen)>=4:break


_CREDIT=re.compile(
    r'^\s*(?:作词|作曲|词曲|编曲|制作人|和声|吉他|钢琴|贝斯|鼓手|演唱|原唱|词|曲|策划|'
    r'(?:混音|录音|母带)(?:师|工程师)?|配唱制作人?|协力配唱|统筹|项目协力|营销|音乐项目总监|'
    r'出品方?|总?监制|版权(?:运营方)?|发行方?|OP|SP|Vocal Editing|Lyrics by|Composed by|'
    r'Arranged by|Produced by|Mixed by|Mastered by)\s*[:：]',re.I)


def find(t,*,netease_only=False):
    title=t['song'].strip()
    original=t.get('original','').strip()
    album=t.get('album','').strip()
    duration=t['end']-t['start']
    cues=evidence(t)
    versions={}
    issues=set()
    def consider(song,source='LRCLIB'):
        if not isinstance(song,dict):return
        if rec.normalized(str(song.get('trackName',title)))!=rec.normalized(title):return
        artist=str(song.get('artistName') or '未知')
        if original and rec.normalized(original)!=rec.normalized(artist):
            issues.add('已排除同名的其他歌手版本')
            return
        if album and rec.normalized(album)!=rec.normalized(str(song.get('albumName') or '')):
            issues.add('专辑不符')
            return
        if song.get('instrumental'):
            issues.add('已排除纯伴奏')
            return
        text=song.get('syncedLyrics')
        rows=lrc(text) if isinstance(text,str) else []
        # A credit and a sung line may share an LRC timestamp.
        rows=[[a,b,clean] for a,b,block in rows
              if (clean:='\n'.join(line for line in block.splitlines() if not _CREDIT.match(line)))
              and not re.match(r'^\s*(?:纯音乐|纯伴奏|此歌曲为没有填词)',clean)]
        if rows and len(rows)<3:return
        if not rows:
            if song.get('plainLyrics'):issues.add('有纯文本歌词，缺少时间轴')
            return
        key=(artist,tuple(map(tuple,rows)))
        _,n=align(rows,cues)
        try:delta=abs(round(float(song.get('duration') or 0)*1000)-duration)
        except (TypeError,ValueError,OverflowError):delta=duration
        rank=(n,bool(original),-delta)
        if key not in versions or rank>versions[key][0]:
            versions[key]=(rank,f"{source} · {artist}",rows)

    def query(fn,*args):
        try:return fn(*args)
        except (ValueError,rec.requests.RequestException):
            issues.add('歌词库连接或响应异常')
            return None

    if original and not netease_only:
        params=dict(track_name=title,artist_name=original,duration=round(duration/1000))
        if album:params['album_name']=album
        exact=query(rec.lyric_request,'get',params)
        if isinstance(exact,dict) and exact.get('trackName'):consider(exact)
        if not versions:issues.add('未命中精确版本')
    if not versions and not netease_only:
        for name in dict.fromkeys(spellings(title)):
            for song in (query(rec.lyrics_for,name,original) if original else query(rec.lyrics_for,name)) or []:
                consider(song)
            if original and not versions:
                for song in query(rec.lyrics_for,name) or []:consider(song)
            if versions:break
    if netease_only:
        try:
            for song in netease_candidates(title,original,album,duration):
                consider(song,'网易云音乐')
            if not versions:issues.add('网易云音乐未找到同名匹配的同步歌词')
        except (ValueError,rec.requests.RequestException):
            issues.add('网易云音乐连接或响应异常')
    if not versions:
        detail='，'.join(sorted(issues)) or '没有同名同步歌词'
        raise ValueError(f'{detail}。请核对歌名、原唱或稍后重试。')
    return [(origin,rows,None) for _,origin,rows in sorted(versions.values(),key=lambda x:x[0],reverse=True)]


def translate(rows,cfg,report):
    if not rows:raise ValueError('请先取得歌词。')
    result=[]
    for pos in range(0,len(rows),32):
        part=rows[pos:pos+32]
        report(f'翻译第 {pos+1} 至 {pos+len(part)} 行…')
        items=[dict(id=i,text=s.splitlines()[0]) for i,(_,_,s) in enumerate(part)]
        data=ai.chat(cfg,'逐行翻译提供的歌词，保留词序、粤语和原意，不补写其他歌词。按每行语言判断。'
                     '中文歌返回繁体原词和英文译文，英文歌返回繁体译文和英文原词，日文歌返回日文原词和繁体译文。'
                     '返回 {"lines":[{"id":0,"top":"主行","bottom":"副行"}]}，保持原编号与行数。',items)
        values=data.get('lines')
        if not isinstance(values,list) or len(values)!=len(part):raise ValueError('译文行数不符，原字幕未改动。')
        for i,((a,b,_),v) in enumerate(zip(part,values)):
            if not isinstance(v,dict) or v.get('id')!=i or not all(isinstance(v.get(k),str) and v[k].strip() for k in ('top','bottom')):
                raise ValueError('译文编号或内容异常，原字幕未改动。')
            result.append([a,b,'\n'.join(' '.join(v[k].split()) for k in ('top','bottom'))])
    return result


def store(t,rows,cfg):
    if not rows:raise ValueError('没有可用歌词。')
    output=Path(cfg['output'])/c.safe_name(t['artist'])/c.safe_name(c.clip_name(t))/'歌词版本'
    output.mkdir(parents=True,exist_ok=True)
    stem=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    def ts(x):return c.clock(x).replace('.',',')
    content='\n\n'.join(f'{i}\n{ts(a)} --> {ts(b)}\n{s}' for i,(a,b,s) in enumerate(rows,1))
    # Consecutive saves may share a Windows clock tick. Never overwrite the previous take.
    for n in range(1000):
        dest=output/(stem+(f'-{n}' if n else '')+'.srt')
        try:
            with dest.open('x',encoding='utf-8') as f:f.write(content)
            return str(dest)
        except FileExistsError:continue
    raise OSError('无法创建新的歌词版本，请检查输出目录。')
