"""Local render references. Only an exact match can become the current export."""
from hashlib import sha256
import json
from pathlib import Path

from . import core as c, sound


def stamp(path):
    if path:
        try:
            return c.stamp(path)
        except (OSError, ValueError, RuntimeError):
            return None


def signature(t):
    """Track inputs used by this mode, excluding submission copy and other modes' art."""
    mode=t['video_mode']
    params={k:t.get(k) for k in ('source','identity','start','end','artist','song','video_mode',
                               'intro_enabled','intro_seconds','intro_range','repair_parent')}
    params.update(portrait=bool(t.get('portrait')),sound=sound.choice(t),
                  speech=t.get('speech',''),auto_speech=t.get('auto_speech',True),
                  separate=bool(t.get('separate')))
    paths=[t.get('source'),t.get('instrumental')]
    if mode==c.PLAYER:paths.append(t.get('cover'))
    if mode in (c.ACTOR,c.BACKDROP,*c.SCENERY):paths.append(t.get('video_material'))
    from . import songbook
    if songbook.uncaptioned(t):
        params.update(lyrics=False)
    elif mode!=c.LIVE or t.get('burn'):
        params.update(lyrics=True,offset=t.get('lyric_offset',0),style=t.get('lyric_style','清晰白'))
        paths.append(t.get('subtitle'))
    if mode in (c.STAGE,c.RADIO):
        params.update({k:t.get(k) for k in ('matte','stage_method','frame_box')})
    if mode in (c.STAGE,c.OP):
        paths.append(t.get('stage_scene') or t.get('background'))
    if mode in (c.STAGE,*c.ILLUSTRATED):
        paths.append(t.get('foreground'))
    if mode in c.ILLUSTRATED:
        rows=t.get('boards',{}).get(mode,[])
        params['shots']=[(r.get('at'),r.get('motion','自动')) for r in rows]
        paths.extend(r.get('path') for r in rows)
    params['files']=[stamp(p) for p in paths if p]
    if None in params['files']:
        return None
    return sha256(json.dumps(params,sort_keys=True).encode()).hexdigest()


def mark(t,key):
    """Pin the input and file identity at export, before any later edits on disk."""
    t.setdefault('render_marks',{})[key]=[t[key],stamp(t[key]),signature(t)]


def intro_fields(t):
    return {k:t.get(k) for k in ('intro_enabled','intro_seconds','intro_range','intro_policy','intro_reason','intro_key')}


def remember(t):
    """Call before replacing an output or changing any input."""
    if t.get('kind')!='clip' or t.get('locked'):
        return
    video=t.get('video') if t.get('rendered_mode') else ''
    sample=t.get('sample','')
    if not (video or sample):
        return
    mode=t.get('rendered_mode') if video else t['video_mode']
    row=dict(mode=mode,video=video,sample=sample,preview=t.get('intro_preview'),
             inputs=signature(t) if mode==t['video_mode'] else None,
             video_stamp=stamp(video),sample_stamp=stamp(sample))
    if c.intro_active(t):
        row['intro']=intro_fields(t)
    for key in ('video','sample'):
        mark=t.get('render_marks',{}).get(key)
        if mark and row[key] and mark[0]==row[key]:
            row[key+'_stamp']=mark[1]
            if mark[2]!=row['inputs']:
                row['inputs']=None
    rows=t.setdefault('render_history',[])
    if row not in rows:
        rows.insert(0,row)
    elif rows[0]!=row:
        rows.remove(row)
        rows.insert(0,row)


def require_editable(t):
    if t.get('kind')!='clip' or (t.get('video') and not t.get('rendered_mode')):
        raise ValueError('只能重做从录播导出的单曲，已保留外部成片。')
    if (t.get('locked') or t.get('job') or t.get('bv') or t.get('state') in c.ACTIVE
            or t.get('state') in ('待人工发布','待处理','已登记发布') or c.has_draft(t)):
        raise ValueError('当前项目有投稿或核验记录，请先复制项目再重做。')
    if t.get('clip_proposal'):
        raise ValueError('已有待确认方案，请先调整或取消方案。')
    if not (t.get('video') or t.get('sample')):
        raise ValueError('已经在制作阶段。可以发送「自动歌切」查看方案。')


def reopen(t):
    """Archive renders without letting a later mode switch resurrect a discarded export."""
    from . import selection
    require_editable(t)
    selection.ensure_source(t)
    remember(t)
    for row in t['render_history']:
        if ((t.get('video') and row.get('video')==t['video']) or
                (t.get('sample') and row.get('sample')==t['sample'])):
            row['retired']=True
    for k in ('snap','check','agent_run','agent_checkpoint','draft_attempt','manager_status','intro_preview','render_marks'):
        t.pop(k,None)
    t.update(video='',sample='',folder='',rendered_mode='',state='待编辑',job='',
             message='已回到制作阶段，原文件保留在历史版本。')


def retire_live_intro(t):
    """Keep legacy previews accessible without reusing an obsolete opening."""
    if (t['video_mode']!=c.LIVE or t['kind']!='clip' or t.get('video') or t.get('locked')
            or t.get('check') or not (t.get('intro_enabled') or t.get('intro_preview') or t.get('intro_range'))):
        return
    if t.get('sample') and (t.get('intro_enabled') or t.get('intro_preview')):
        remember(t)
        t.update(sample='',message='直播原画不加精彩前置。旧小样已保留在历史版本，请重新制作小样。')
    t.update(intro_enabled=False,intro_range=None,intro_preview=None,intro_policy='live',
             intro_key=None,intro_reason='')


def available(row,key):
    return bool(row.get(key+'_stamp') and row[key+'_stamp']==stamp(row.get(key)))


def matching(t,mode):
    rows=[v for v in t.get('render_history',[]) if v['mode']==mode and v.get('inputs') and not v.get('retired')]
    if rows:
        view=dict(t,video_mode=mode)
        if mode==c.LIVE:view.update(intro_enabled=False,intro_range=None)
        key=signature(view)
        for row in rows:
            if mode==c.LIVE and row.get('preview'):
                continue
            # A live detour must not make a previously rendered PV unrecoverable.
            expected=key
            if mode!=c.LIVE and t.get('intro_policy')=='live' and row.get('intro'):
                expected=signature(dict(view,**intro_fields(row['intro'])))
            if row['inputs']==expected and (available(row,'video') or available(row,'sample')):
                return row


def reconnect(t):
    if t.get('kind')!='clip' or t['locked'] or t.get('video') or t.get('sample'):
        return ''
    row=matching(t,t['video_mode'])
    if not row:
        return ''
    restored=[]
    if available(row,'video'):
        t.update(video=row['video'],folder=str(Path(row['video']).parent),
                 rendered_mode=row['mode'],state='待预检')
        t.pop('check',None)
        t.pop('snap',None)
        restored.append('正片')
    if available(row,'sample'):
        t.update(sample=row['sample'],intro_preview=row['preview'])
        restored.append('小样')
    if restored:
        if t['video_mode']!=c.LIVE and t.get('intro_policy')=='live' and row.get('intro'):
            t.update(intro_fields(row['intro']))
        for key in ('video','sample'):
            if t.get(key):mark(t,key)
        t['message']='已恢复「'+row['mode']+'」的'+'和'.join(restored)+'。'
        return t['message']
    return ''


def describe(t):
    rows=t.get('render_history',[])
    if not rows:
        return '本项目还没有历史成片或小样。'
    lines=['## 历史成片与小样']
    for i,row in enumerate(rows,1):
        parts=[]
        for key,name in (('video','正片'),('sample','小样')):
            if row.get(key):
                play='播放历史'+('成片' if key=='video' else '小样')+str(i)
                parts.append('「'+play+'」' if available(row,key) else name+'（已移动或变化）')
        lines.append(f"**{i:02}**　{row['mode']} · {'、'.join(parts)}  \n{Path(row['video'] or row['sample']).parent.name}")
    lines.append('点击带下划线的版本试听。切回原形式时，参数和文件一致会自动恢复。')
    return '\n\n'.join(lines)
