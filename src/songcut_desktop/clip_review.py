"""A per-song proposal. Only a direct reply can commit it and start production."""
import copy
import re
from pathlib import Path

from PIL import Image

from . import agent_direction as direction, agent_intro as intro, autocut, core as c
from . import highlight, render_history, scenes, selection, stage, strategy


ALIASES = {**{v.replace(' ','').upper():v for v in c.VIDEO_GUIDES},
           '原录播':c.LIVE,'播放器':c.PLAYER,'固定背景图':c.BACKDROP,'单图':c.SINGLE,'直播':c.LIVE,'原画':c.LIVE,'直播原画版':c.LIVE,'现场':c.LIVE,
           '字幕版':c.CONCERT,'现场字幕':c.CONCERT,'原画字幕':c.CONCERT,
           '常规':c.STAGE,'常规版':c.STAGE,'换背景':c.STAGE,
           '电台':c.RADIO,'复古电台':c.RADIO,'港风':c.RADIO,'港风电台':c.RADIO,
           'PV':c.PV,'插画':c.PV,'插画PV':c.PV,'多图PV':c.PV,'多图插画':c.PV,
           'MV':c.MV,'叙事MV':c.MV,'OP':c.OP,'动漫OP':c.OP}
CONFIRM = {'确认制作','确认方案','确认歌切','确认开始制作','按这个方案做','就按这个做',
           '用这个方案','就用这个','开始制作','确认','确定制作','按这个做','确认做小样','确认生成小样',
           '确认方案并制作','确认制作小样','就按这个方案制作','按这个方案制作','就按这个方案做'}
HELP = '可以说「封面换一种形式」「换个视频形式」「封面调暖一点」。满意后说「确认制作」。'
BLOCKED = {'make','produce','auto_clip','sample','export','raw','background','draw_board','board',
           'plan_video','review_lyrics','find_lyrics','lyrics','auto_intro','edit_intro','repair_speech',
           'restore_mode','production_settings','pick_video','publish','check','cut','candidate'}


def route(t,text,command):
    """Only called on user input, before any external planner can interpret it."""
    s=re.sub(r'\s+','',text).rstrip('。！!').upper()
    s=re.sub(r'^(?:请帮我|麻烦帮我|请|帮我|给我)','',s)
    pending=t.get('clip_proposal')
    if re.fullmatch(r'(?:确认)?(?:放弃|撤回|重做|重新做|重新制作|重新做一版)(?:当前|这个|这首歌?的?)?(?:单曲)?(?:成片|正片|歌切|视频)(?:吧)?',s) or s in (
            '退回制作','返回制作','回到制作阶段','重新歌切','重新自动歌切','重新做一版','重新制作','重新做','重做'):
        return 'redo_clip',None
    if s in ('确认放弃','确定放弃'):
        return 'redo_help',None
    if re.fullmatch(r'(?:只)?(?:把)?(?:精彩)?前置(?:部分)?(?:的)?(?:音频|声音)?(?:有问题|卡了|卡顿|重复了)?[，,]?(?:换一?个|换一?段|重选|重做|重新选)(?:一下|一段)?(?:吧)?',s) or re.fullmatch(
            r'(?:只)?(?:换(?:一?段|一?个|掉)?|重选|更换|重新选|重做|重新做)(?:精彩)?前置(?:片段)?'
            r'(?:[，,]?正片(?:保持原样|不动|不变))?(?:[，,]?(?:先)?做小样)?(?:吧)?',s):
        return 'replace_intro',None
    if not pending and (t.get('video') or t.get('sample')) and '前置' in s and re.search(
            '音频有问题|声音有问题|卡顿|卡了|有重复|重复了|有问题|不对劲',s):
        return 'intro_help',None
    if not pending and t.get('video') and s in ('确认','确定'):
        return 'redo_help',None
    if s in CONFIRM or (pending and s in ('继续制作','就这样做','确定','可以做了')):
        return 'clip_review','confirm'
    if re.fullmatch(r'(?:把)?封面[：:,，]?(?:再|重新)?(?:换|改|切换)(?:一?种|一?个|另一种|其他|别的|个别的)?(?:形式|方式|样式|模式|风格|方案)(?:吧|看看)?|(?:再)?换(?:一?个|一?种|另一种|其他|别的)封面(?:形式|方式|样式|风格|方案)',s):
        return 'clip_review','cover_next'
    for name,key in (('人设插画','portrait'),('AI人设插画','portrait'),('AI背景','background'),('渐变','gradient'),('渐变底色','gradient'),('固定背景','fixed'),('固定背景图','fixed'),('录播选帧','frame'),('人物抠像','actor'),('直播人物抠像','actor'),('抠像','actor')):
        if s in ('封面换成'+name,'封面改成'+name,'封面用'+name,'换成'+name+'封面','用'+name+'封面'):
            return 'clip_review','cover_'+key
    if not pending or t.get('video') or t.get('check'):
        return command
    if s in ('取消方案','取消制作','取消歌切','放弃方案','先不做','取消'):
        return 'clip_review','cancel'
    if s in ('上一个方案','换回上一个形式','换回刚才的形式','撤销换形式','撤销换方案','上一种形式','换回上个方案'):
        return 'clip_review','previous'
    if s in ('查看歌切方案','查看方案','看看方案','歌切方案','项目进度','查看封面和方案'):
        return 'clip_review','show'
    if s.rstrip('?？') in ('有哪些形式','有哪些歌切形式','可选形式','查看形式','换什么形式','选择形式','还有什么形式','都有哪些形式','还有哪些形式'):
        return 'clip_review','choices'
    if pending['mode']==c.LIVE and command and command[0] in ('auto_intro','edit_intro','show_intro'):
        return 'clip_review','show_live_intro'
    if s in ('开启精彩前置','打开精彩前置','加精彩前置','关闭精彩前置','取消精彩前置','不要精彩前置','不加前置','关掉前置'):
        return 'clip_review','intro_on' if s.startswith(('开启','打开','加')) else 'intro_off'
    phrase=re.sub(r'^(?:封面(?:不动|不变|保留)|保留封面)[，,]?','',s)
    phrase=re.sub(r'[，,]?(?:封面(?:不动|不变|保留)|保留封面)$','',phrase)
    if re.fullmatch(r'(?:视频|歌切)?(?:再|重新)?(?:换|改|选|推荐|切换)(?:一?个|其他|另一个|一种|种|个别的|个其他的)?(?:歌切|视频|制作)?(?:形式|模式|风格|方案)(?:吧|看看)?',phrase):
        return 'clip_review','next'
    mode=re.fullmatch(r'(?:把|我想|这次|这首歌?)?(?:(?:歌切|视频|制作)?(?:形式|模式))?'
                      r'(?:换成|换回|换为|改成|改为|切换到|切换成|换|改|用|做成|我要|来个|选|设为|[:：])?(.+?)(?:吧)?',phrase)
    if mode and mode[1] in ALIASES:
        return 'clip_review',ALIASES[mode[1]]
    if s in ('换个封面','换一个封面','换封面','更换封面','重画封面','重新生成封面','换一张封面','封面换一张'):
        return 'clip_review','cover'
    if s in ('自动歌切','自动切歌','一键歌切','自主制作歌切','规划歌切形式','生成封面'):
        return 'autocut',None
    if s in ('查看精彩前置','精彩前置'):
        return 'clip_review','show'
    if s in ('调整封面','编辑封面','改封面','打开封面'):
        return 'pictures',('view','cover','')
    if not command or command[0] in BLOCKED or (command[0]=='set' and command[1][0]=='video_mode'):
        return 'clip_review','help'
    return command


def scope(t):
    return [t['id'],*direction.scope(t),t.get('identity'),t.get('source'),t.get('sample','')]


def stale_message(t):
    draft=t['clip_proposal']
    old=draft.get('scope',[])
    lines=['## 旧方案 · 项目已变化','**原方案**　'+draft['mode']]
    if len(old)>=5 and all(type(x) is int for x in old[3:5]) and old[3:5]!=[t['start'],t['end']]:
        lines.extend(['**原切点**　'+c.clock(old[3])+' — '+c.clock(old[4]),
                      '**当前切点**　'+c.clock(t['start'])+' — '+c.clock(t['end'])])
    if draft.get('reason'):
        lines.append('**原依据**　'+draft['reason'])
    lines.append('> 旧方案不能直接制作。说「更新方案」按当前项目重新规划，已有封面会保留。')
    return '\n'.join(lines)


def design(t,draft):
    """Materialize a preview without replacing the active mode, sample or storyboard."""
    mode=draft['mode']
    view=dict(t,video_mode=mode,**intro.for_mode(t,mode,draft['intro']))
    if draft.get('shots') and not scenes.boards(view):
        view['boards']={**t.get('boards',{}),mode:draft['shots']}
    view['agent_direction']=dict(scope=direction.scope(view),reason=draft['reason'],
                                 story=draft['story'],cover=draft['scene'],**strategy.fields(draft))
    if 'video_material' in draft:view['video_material']=draft['video_material']
    return view


def text(t):
    draft=t['clip_proposal']
    mode=draft['mode']
    view=design(t,draft)
    rows=scenes.boards(view)
    missing=sum(not r.get('path') for r in rows)
    lines=[f"## 《{t['song']}》 · 待确认",f'**歌切形式**　{mode}',c.VIDEO_GUIDES[mode],
           f"**封面**　{'已生成' if t['cover'] in t.get('ai_covers',[]) else '已就绪'}，可直接说怎么改。"]
    label=strategy.LABELS.get(draft.get('cover_style'),'现有封面')
    count=missing+int(mode==c.STAGE and not Path(stage.scene(view)).is_file())
    lines[3]=f'**封面**　{label} · 已就绪，可直接说怎么改。'
    drawn=t.get('images_made',0)
    lines.append(f'**预计绘图**　共 {count+drawn} 张 · 已绘 {drawn} 张 · 确认后 {count} 张'+
                 (f" · 上限 {draft['image_limit']} 张" if 'image_limit' in draft else ''))
    if draft.get('cover_note'):lines.append(draft['cover_note'])
    if draft['story']:
        lines.append('**剧情**　'+' → '.join(draft['story']))
    if rows:
        lines.append(f'**分镜**　共 {len(rows)} 镜，'+(f'待绘制 {missing} 张' if missing else '沿用已有原画'))
    if mode!=c.LIVE and intro.decided(view):
        lines.append('**精彩前置**　'+(highlight.describe(view) if view.get('intro_enabled') else '关闭'))
    steps=[]
    if not intro.decided(view):steps.append('判断精彩前置')
    if stage.needs_lyrics(view) and not direction.has_lyrics(view):
        steps.append('自动对词')
        lines.append('**歌词待校准**　对不上就按切点直出录播原画原声，保留封面。不加字幕、前置或背景，不精修、不去插话。')
    elif not stage.needs_lyrics(view) and mode!=c.LIVE:
        lines[2]=stage.guide(view)
        lines.append('**无歌词小样**　上次未能可靠对齐。可在制作后说「自动对词」重试。')
    if missing:steps.append(f'补画 {missing} 张分镜')
    if mode==c.STAGE and not Path(stage.scene(view)).is_file():steps.append('生成正片背景')
    steps.append('制作小样')
    if t.get('sample') and mode==t['video_mode'] and not intro.changes_preview(t,intro.for_mode(t,mode,draft['intro'])):
        steps=['保留并复用现有小样']
    lines.append('**确认后**　'+' → '.join(steps))
    if any('画' in step or '背景' in step for step in steps):
        lines.append('> 生成图片可能计费，已有图片会保留。')
    lines.append('> '+HELP)
    lines.extend(['### 方案依据',draft['reason']])
    if mode!=c.LIVE and intro.decided(view):lines.append(intro.describe(view))
    if rows:
        lines.append('### 分镜草案')
        lines.extend(f"**{n:02}**　{row.get('prompt') or '沿用原画'}" for n,row in enumerate(rows,1))
    return '\n'.join(lines)


def show(host):
    t=host.t
    draft=t['clip_proposal']
    if draft['scope']!=scope(t):
        host.reply=stale_message(t)
        return
    stamp=render_history.stamp(t.get('cover'))
    if not stamp:
        host.reply='封面暂未就绪。发送「自动歌切」补齐封面后再确认。'
        return
    with Image.open(t['cover']) as im:
        im.verify()
    draft['cover_stamp']=stamp
    host.persist()
    host.show_proposal=True
    host.reply=text(t)


def cover(host,*,replace=False):
    t=host.t
    draft=t['clip_proposal']
    if t.get('cover') and not replace:
        return show(host)
    host.reply='未生成新封面，方案已保留。'
    return autocut.automatic_cover(host,design=design(t,draft),alternate=replace)


def prepare(host,target=None,*,goal='',force=False,intro_change='keep',tone=None):
    t=host.t
    pending=t.get('clip_proposal')
    if pending and pending['scope']==scope(t) and not target and not goal and upgrade_frame(host):
        return
    if pending and pending['scope']==scope(t) and not target and not goal and not force:
        return cover(host)
    if (target and not pending and not goal) or ((target or goal) and pending and pending['scope']!=scope(t)):
        host.reply='单曲已变化，请重新发送「自动歌切」。'
        return
    original=copy.deepcopy(scope(t))
    def apply_edits():
        draft=t['clip_proposal']
        if intro_change!='keep':
            draft['intro']=dict(intro_enabled=intro_change=='on',intro_policy='manual')
        draft['intro']=intro.for_mode(t,draft['mode'],draft['intro'])
        host.persist()
        if tone:
            from . import pictures
            return pictures.execute(host,('edit','cover','封面'+tone))
        return cover(host)
    if goal and pending and not force and (not target or pending['mode']==target):
        return apply_edits()
    def proposed(mode,plan,fields):
        if host.t is not t or t['locked'] or t.get('video') or t.get('check') or scope(t)!=original:
            raise ValueError('项目状态变化，请重新查看方案。')
        draft=dict(scope=original,mode=mode,reason=plan['reason'],
                   story=plan.get('story',[]),shots=plan.get('shots',[]),
                   scene=plan.get('cover',''),intro=fields,**strategy.fields(plan))
        if 'cover_style' not in draft:
            menu=strategy.pairs(host,target=mode)
            defaults=strategy.finish(dict(mode=strategy.CODES[mode]),menu,t,strategy.profile(host))
            draft.update(strategy.fields(defaults))
        if pending and pending['scope']==original:
            if pending.get('cover_drawn'):
                draft['cover_drawn']=True
                if strategy.pending(t,mode)>strategy.remaining(t,strategy.profile(host)):
                    raise ValueError('封面已用 1 张，换成此形式将超出绘图上限。')
            if t['cover'] and pending.get('cover_style'):
                draft['cover_style']=pending['cover_style']
                draft['cover_explicit']=pending.get('cover_explicit',False)
            draft['previous']={k:v for k,v in pending.items() if k not in ('previous','cover_stamp')}
            if pending['intro'].get('intro_policy')=='manual':
                draft['intro']=pending['intro']
        t['clip_proposal']=draft
        apply_edits()
    mode=target or t['video_mode']
    if target and pending and pending.get('previous',{}).get('mode')==mode:
        previous=pending['previous']
        return proposed(mode,dict(previous,cover=previous['scene']),previous['intro'])
    rows=t.get('boards',{}).get(mode,[])
    if target and mode not in c.ILLUSTRATED:
        if mode==c.STAGE and not autocut.stage_ready(host):
            host.reply='常规歌切还缺背景。请先准备背景或配置生图，原方案保留。'
            return
        reasons={**c.VIDEO_GUIDES,c.LIVE:'保留现场演唱，不需要另画背景。',c.CONCERT:'保留现场画面，让观众跟着歌词听歌。',
                 c.RADIO:'用复古电台版式突出人声和歌名。',c.STAGE:'保留主播动作，用场景背景烘托歌曲氛围。'}
        return proposed(mode,dict(reason=reasons[mode]),(pending or {}).get('intro',{}))
    if not force and (rows or (not target and (direction.current(t) or t.get('sample')))):
        plan=direction.current(t) if mode==t['video_mode'] else {}
        return proposed(mode,plan or dict(reason='沿用当前单曲已有的画面设置。'),{})
    host.automatic_plan=True
    host.remote_art=autocut.deep_enabled(host) and autocut.can_draw(host)
    if target and target in c.CHARACTER and not host.remote_art:
        host.reply='此形式需要分镜。请先配置规划和生图服务，在主播管理中授权并选择人设图。当前方案保留。'
        return
    goal='只规划这首歌的形式、封面场景和精彩前置，先供用户确认。'+goal
    if target:goal+='用户指定使用'+target+'。'
    direction.plan_video(host,goal,local_only=not autocut.deep_enabled(host),preview=proposed,target=target)


def confirm(host):
    t=host.t
    draft=t['clip_proposal']
    if draft['scope']!=scope(t):
        host.reply=stale_message(t)
        return
    if t.get('video') or t.get('check') or t['locked']:
        host.reply='单曲或切点已变化，没有开始制作。请重新发送「自动歌切」。'
        return
    selection.ensure_source(t)
    if not draft.get('cover_stamp') or draft['cover_stamp']!=render_history.stamp(t.get('cover')):
        host.reply='封面已变化或文件找不到，没有开始制作。请重新查看歌切方案。'
        return
    view=design(t,draft)
    missing=any(not r.get('path') for r in scenes.boards(view))
    if draft['mode']==c.STAGE and not autocut.stage_ready(host):
        host.reply='常规歌切缺少背景，请准备背景、连接生图服务或说「换成直播原画」。'
        return
    strategy.check(host,draft['mode'])
    if missing and draft['mode'] in c.CHARACTER and not (autocut.deep_enabled(host) and autocut.can_draw(host)):
        host.reply='缺少生图服务或授权参考图。可说「换成直播原画」，当前方案保留。'
        return
    fields=intro.for_mode(t,draft['mode'],draft['intro'])
    if draft['mode']!=t['video_mode'] or intro.changes_preview(t,fields):
        host.reset_render()
    t.update(video_mode=draft['mode'],agent_direction=view['agent_direction'],**fields)
    if 'boards' in view:t['boards']=view['boards']
    if 'video_material' in draft:t['video_material']=draft['video_material']
    if draft.get('cover_style') in strategy.COVERS:
        t.update(art_policy=strategy.COVERS[draft['cover_style']],frame_only=draft['cover_style']=='frame')
    t.pop('clip_proposal')
    host.persist()
    host.load()
    host.chat.append('assistant',f"已确认《{t['song']}》 · **{t['video_mode']}**，保留当前封面。")
    autocut.start_clip(host)


def upgrade_frame(host):
    """Repair only untouched, unconfirmed automatic frame proposals on a fresh auto-cut request."""
    t=host.t
    draft=t['clip_proposal']
    if (draft.get('cover_style')!='frame' or draft.get('cover_explicit') or t.get('sample')
            or not Path(t['cover']).name.startswith('录播封面-') or not draft.get('cover_stamp')
            or draft['cover_stamp']!=render_history.stamp(t['cover'])):
        return False
    p=strategy.profile(host)
    if not p['autodirect']:return False
    actor,fixed=strategy.materials(t,p)
    if not actor and not fixed:return False
    old=copy.deepcopy(draft)
    try:
        autocut.automatic_cover(host,design=design(t,draft),alternate=True,style='gradient' if actor else 'fixed')
    except Exception:
        t['clip_proposal']=old
        raise
    return True


def change_cover(host,style):
    t=host.t
    draft=t.get('clip_proposal')
    mode=draft['mode'] if draft else t['video_mode']
    keys=strategy.covers(host,mode)
    current=t.get('cover_styles',{}).get(t['cover']) or (draft or direction.current(t)).get('cover_style')
    if current in ('keep',None):
        current='frame' if Path(t['cover']).name.startswith('录播封面-') else next((k for k,v in strategy.COVERS.items() if v==c.art_policy(t)),None)
    explicit=style not in ('next','actor')
    if style=='next':
        options=[key for key in keys if key!='frame' and key!=current]
        if not options:
            host.reply='目前没有其他可用的非录播封面，已保留原图。可以补充主播素材，或明确说「封面换成录播选帧」。'
            return
        style=options[0]
    if style=='actor':style=next((k for k in keys if k in ('background','gradient')),None)
    if style not in keys:
        host.reply='该封面缺少素材或授权，或超出绘图上限。保留原方案。'
        return
    if style=='frame':selection.ensure_source(t)
    return autocut.automatic_cover(host,design=design(t,draft) if draft else None,alternate=True,style=style,explicit=explicit)


def execute(host,arg):
    t=host.t
    draft=t.get('clip_proposal')
    if not host.mcp.job and arg.startswith('cover_') and not draft:
        return change_cover(host,arg[6:])
    if not draft or host.mcp.job:
        host.reply='当前没有可确认的单曲方案。请先在单曲中发送「自动歌切」。'
        return
    if arg=='confirm':return confirm(host)
    if arg=='cancel':
        t.pop('clip_proposal')
        host.persist()
        host.reply='已取消本次方案，保留封面和原制作设置。'
        return
    if draft['scope']!=scope(t):
        host.reply=stale_message(t)
        return
    if arg=='show':return show(host)
    if arg=='choices':
        menu=strategy.pairs(host,free=True,local=not autocut.deep_enabled(host))
        host.reply='## 可选形式\n'+'\n'.join(f'- **{k}**　{v}' for k,v in c.VIDEO_GUIDES.items() if strategy.CODES[k] in menu)+'\n> 例如「改成多图 PV」。封面会保留。'
        return
    if arg=='show_live_intro' or (draft['mode']==c.LIVE and arg in ('intro_on','intro_off')):
        host.reply=intro.LIVE_NOTE+' 说「确认制作」即可继续。'
        return
    if arg in ('intro_on','intro_off'):
        draft['intro']=dict(intro_enabled=arg=='intro_on',intro_policy='manual')
        host.persist()
        return show(host)
    if arg.startswith('cover_'):
        return change_cover(host,arg[6:])
    if arg=='cover':
        selection.ensure_source(t)
        return cover(host,replace=True)
    if arg=='previous':
        if not draft.get('previous'):
            host.reply='还没有切换过形式。可以说「换一个形式」。'
            return
        arg=draft['previous']['mode']
    if arg=='next':
        if autocut.deep_enabled(host):
            selection.ensure_source(t)
            return prepare(host,goal='结合这首歌和素材，换一个形式，不能再选'+draft['mode']+'。',force=True)
        choices=[c.LIVE,c.CONCERT,c.RADIO]
        index=choices.index(draft['mode']) if draft['mode'] in choices else -1
        arg=choices[(index+1)%len(choices)]
    if arg in c.VIDEO_GUIDES:
        if arg==draft['mode']:return show(host)
        selection.ensure_source(t)
        return prepare(host,arg)
    host.reply='方案仍待确认，未开始制作。\n'+HELP+' 说「有哪些形式」查看全部选择。'
