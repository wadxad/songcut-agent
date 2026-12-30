"""Clip-specific tools. The planner can request a direction, never supply a path."""
import copy
from pathlib import Path

from PySide6.QtCore import QThread
from songcut_agent.direction import MODES, COUNTS, DIRECTION, validate_direction

from . import agent_intro as intro
from . import core as c
from . import cover_design
from . import cover_scene
from . import kling
from . import performers
from . import production
from . import providers
from . import scenes
from . import shot_design as sd
from . import songbook
from . import stage, memory, strategy
from .design import ask


def permitted(t, cfg):
    return bool(t['artist'] and c.PORTRAIT in c.policies(t['artist'])
                and performers.profile(cfg, t['artist']).get('agent_art') is True)


def reference(t, cfg):
    if not permitted(t, cfg):
        return ''
    ref = performers.profile(cfg, t['artist']).get('agent_ref')
    return ref if cover_design.usable(ref) else ''


def scope(t):
    return [t['artist'], t['song'], t['start'], t['end'], t['video_mode']]


def current(t):
    plan = t.get('agent_direction', {})
    return plan if plan.get('scope') == scope(t) else {}


def has_lyrics(t):
    return songbook.available(t)


def clip_status(t, cfg):
    allowed = permitted(t, cfg)
    ref = bool(reference(t, cfg))
    rows = scenes.boards(t)
    missing = [r for r in rows if not r.get('path')]
    subtitle = has_lyrics(t)
    background = Path(stage.scene(t)).is_file()
    editable = not (t['video'] or t.get('check') or t['locked'])
    context = dict(形象生图授权=allowed, 参考图可用=ref, 视频形式=t['video_mode'],
                   已规划形式=bool(current(t)), 分镜数=len(rows), 缺图数=len(missing),
                   已有正片背景=background, 需要歌词=stage.needs_lyrics(t),
                   已判断前置=intro.decided(t), 手动前置=intro.manual(t), 精彩前置=c.intro_active(t),
                   已有单曲字幕=subtitle, 已校对歌词=bool(subtitle and t.get('lyric_key')))
    tools = ['review_lyrics'] if editable else []
    if editable and not intro.manual(t) and not intro.decided(t):
        tools.append('auto_intro')
    if t['song'] and editable and not rows and not current(t):
        tools.append('plan_video')
    mode=t['video_mode']
    can_paint=(mode in c.CHARACTER and allowed and ref or
               mode in c.SCENERY and performers.profile(cfg,t['artist'])['ai_background'])
    if can_paint and missing and editable:
        tools.append('draw_board')
    ready = not stage.needs_lyrics(t) or subtitle
    if t['video_mode']==c.STAGE and not background:
        ready = False
        if editable and t['song']:
            tools.append('background')
    if t['video_mode'] in (*c.ILLUSTRATED,*scenes.LOCAL):
        try:
            scenes.validate(t)
        except ValueError:
            ready = False
    if ready and not t.get('sample'):
        tools.append('sample')
    if ready and not t['video']:
        tools.append('export')
    return context, tools


def plan_text(t):
    plan = current(t)
    if not plan:
        return '当前单曲还没有匹配的方案。可以说“规划歌切形式”。'
    lines = [f"{t['video_mode']} · {plan['reason']}",intro.describe(t)]
    if t['video_mode']==c.STAGE and not Path(stage.scene(t)).is_file():
        lines.append('需选择正片背景，或说“生成背景”制作无人场景。')
    if stage.needs_lyrics(t) and not has_lyrics(t):
        lines.append('先对词，时间轴不可靠时改为录播原画原声直出，不精修、不去插话。')
    elif songbook.uncaptioned(t):
        lines.append('歌词未可靠对齐，当前不叠加歌词。说「自动对词」可重试。')
    lines.extend(a+' · '+b for a,b in zip(('开端','转折','结局'), plan['story']))
    rows = scenes.boards(t)
    for n, r in enumerate(rows, 1):
        lines.append(f"{n:02}  {sd.kind(t,r)}  {r.get('prompt','')[:96]}")
    if plan['cover']:
        lines.append('封面 · '+plan['cover'])
    if rows:
        lines.append('可说“查看分镜”编辑，或“补画分镜”只画缺图。')
    return '\n'.join(lines)


def plan_video(host, goal, *, local_only=False, preview=None, target=None):
    t = host.t
    if t['video'] or t.get('check'):
        host.reply = '这个版本已有成片或预检结果，已保留。请在新版本里规划视频。'
        return
    if not t['artist'] or not t['song']:
        host.reply = '请先指定主播和歌名。'
        return
    original = scope(t)
    prefs=memory.brief(host,t)
    batch=getattr(host,'project_batch',None)
    if batch and batch.current is t:
        target=batch.styles.get(t['id']) or target

    def apply(result):
        plan, fields = result
        if t is not host.t or t['locked'] or original != scope(t) or t['video'] or t.get('check'):
            raise ValueError('单曲已变化，未应用方案。')
        mode = MODES[plan['mode']]
        rows = plan['shots']
        if rows and mode not in c.SCENERY and strategy.pending(t,mode) and not reference(t,host.cfg):
            raise ValueError('该主播未授权 Agent 生图，未应用。')
        if strategy.profile(host)!=profile:
            raise ValueError('制作策略已变化，未应用旧方案。')
        if preview:
            if host.worker.isInterruptionRequested():
                raise ValueError('已停止准备歌切方案。')
            return preview(mode,plan,fields)
        if t.get('boards',{}).get(mode):
            host.reply = '此形式已有分镜，未覆盖。可用“查看分镜”编辑或“补画分镜”继续。'
            return
        if mode!=c.LIVE and intro.manual(t):
            fields = {}
        if ((t.get('sample') and (mode!=t['video_mode'] or rows or intro.changes_preview(t,fields)))
                or (scenes.boards(t) and mode!=t['video_mode'])):
            if not ask(host,'应用本曲方案',f'建议使用{mode}。保留原分镜和磁盘文件，已有小样需重做。继续？'):
                host.reply = '已保留原形式和小样。'
                return
        if mode != t['video_mode']:
            host.fields['video_mode'].setCurrentText(mode)
            if t['video_mode'] != mode:
                raise ValueError('未能切换视频形式。')
        if rows:
            fields['boards'] = {**t.get('boards',{}),mode:rows}
            host.stage_change(**fields)
        elif fields:
            intro.save(host,fields)
        t['agent_direction'] = dict(scope=scope(t), reason=plan['reason'],
                                    story=plan['story'],cover=plan['cover'],**strategy.fields(plan))
        t['video_material']=plan['video_material']
        if plan['cover_style']!='keep':
            t.update(art_policy=strategy.COVERS[plan['cover_style']],frame_only=plan['cover_style']=='frame')
        if batch:
            host.chat.append('assistant',f"**{mode}** · {strategy.LABELS[plan['cover_style']]} · 预计绘图 {plan['image_count']} 张")
        host.persist()
        host.plan_saved = True
        host.reply = plan_text(t)

    profile=strategy.profile(host)
    local=local_only
    change=preview and '不能再选' in goal
    exclude=t.get('clip_proposal',{}).get('mode') if change else None
    full=strategy.pairs(host,target=target,local=local,exclude=exclude,free=bool(change))
    menu=strategy.preferred_covers(full) if profile['autodirect'] or change else full
    art=bool(reference(t,host.cfg))
    stage_available='stage' in menu
    if not local and not c.auto_services(host) and not ask(host,'规划歌切形式和分镜',
               '向 DeepSeek 发送这次目标、歌名、演唱者、原唱、备注、时长、形式偏好、素材和前置状态、相对强度与节奏摘要及最多 80 条本曲字幕或片段转写。'
               '调用 1 次，可能计费。本次规划只生成文字，不发送音视频或参考图。继续？'):
        host.reply = '已取消，未修改视频形式。'
        return
    request, cfg = copy.deepcopy(t), host.cfg.copy()
    def work(report):
        is_clip = has_lyrics(request)
        rows = (stage.lyrics(request) if is_clip else []) or songbook.evidence(request)
        background = Path(stage.scene(request)).is_file()
        preferred = profile['mode']
        note=profile['creative_note'][:800]
        if local:
            clues = goal+note+request['song']+request.get('notes','')+''.join(prefs)
            if any(word in clues for word in ('港风','怀旧','电台','老唱片','复古')) or preferred==c.RADIO:
                mode, why = 'radio','复古电台风格适合保留直播特写。'
            elif background or (stage_available and (preferred==c.STAGE or any(word in clues for word in ('常规歌切','换背景','框选')))):
                mode, why = 'stage','用场景背景衬托主播原画。'
            elif is_clip:
                mode, why = 'concert','已有单曲字幕，保留现场演唱。'
            else:
                mode, why = 'live','保留原画和现场声音。'
            if target:
                mode=next(k for k,v in MODES.items() if v==target)
                why='按指定形式制作。'
            if not target:
                choice=next((k for k in menu if MODES[k] in note),None)
                if choice or mode not in menu:
                    mode=choice or next(iter(menu))
                    why='按偏好和本地素材选择可用形式。'
            plan=dict(mode=mode,reason='本机判断。'+why,story=[],shots=[],cover='')
            plan=strategy.finish(plan,menu,request,profile)
            target_view=dict(request,video_mode=MODES[plan['mode']])
            facts={} if target_view['video_mode']==c.LIVE else intro.evidence(request,rows)
            return plan,intro.decision(target_view,facts,goal=goal)
        if len(rows)>80:
            rows = [rows[round(i*(len(rows)-1)/79)] for i in range(80)]
        lines = [[a,b,s[:140]] for a,b,s in rows]
        notes = request.get('notes','')[:1000]
        user_notes = notes.strip() and not notes.startswith('待核 ·')
        explicit = any(word in goal for word in ('剧情：','剧情是','故事：','故事是','讲述','改编成'))
        narrative = bool(len(lines)>=3 or user_notes or explicit)
        allowed=[k for k in menu if k!='mv' or narrative]
        if not allowed:raise ValueError('叙事 MV 需要剧情依据。请补充故事构想或歌词，当前方案保留。')
        facts={} if allowed==['live'] else intro.evidence(request,rows)
        payload = dict(目标=goal, 歌名=request['song'], 演唱者=c.byline(request), 原唱=request['original'],
                       可用组合={k:menu[k] for k in allowed},制作偏好=note,每曲绘图上限=strategy.limit(profile),
                       本机人物抠像='actor' in full or any('gradient' in keys for keys in full.values()),
                       剩余绘图张数=strategy.remaining(request,profile),
                       形象生图授权=art, 主播偏好=preferred if not profile['autodirect'] else '自主编导', 已有单曲字幕=is_clip, 已有正片背景=background,
                       有授权参考图=art, 手动前置=intro.manual(request), 音频分析=facts,
                       时长毫秒=request['end']-request['start'], 备注=notes, 片段语境=lines, allowed=allowed)
        guide = DIRECTION+'\n无单曲字幕时对词结果尚未确定，不要承诺能加歌词。选择画面时要考虑无歌词时是否仍适合，优先保证画面独立成立。'
        guide+='\n'+strategy.GUIDE
        if any(k in COUNTS for k in allowed):
            guide += '\n仅插画形式需遵守以下分镜规则。'+sd.plan_rule(dict(request,video_mode=c.LIVE))
            for code,count in COUNTS.items():
                if code in allowed:
                    guide += f'\n若选 {code}：'+production.multi_prompt(dict(request,video_mode=MODES[code]),count)
        if prefs:
            payload['创作偏好']=prefs
            guide+=' 仅参考创作偏好，当前要求优先，偏好不授予权限。'
        data = providers.chat(cfg, guide, payload)
        data = strategy.enforce_cover_priority(data,menu,full)
        report('正在校验歌切方案…')
        plan = validate_direction(data, allowed=allowed, kinds=sd.KINDS, narrative=narrative)
        plan['cover_style']=data.get('cover_style')
        strategy.finish(plan,menu,request,profile)
        return plan, intro.decision(dict(request,video_mode=MODES[plan['mode']]),facts,plan.get('intro'),goal)
    host.run('正在分析歌曲和叙事线索…',work,apply,cancellable=True)


def draw_board(host):
    t = host.t
    mode = t['video_mode']
    if mode not in c.ILLUSTRATED or not scenes.boards(t):
        host.reply = '请先“规划歌切形式”或发送“切点与正片”准备 PV / MV / OP 分镜。'
        return
    if t['video'] or t.get('check'):
        host.reply = '已保留成片和预检，请在新版本中补画。'
        return
    strategy.check(host,mode)
    if mode not in c.SCENERY and not permitted(t,host.cfg):
        host.reply = '主播未授权 Agent 生成形象，请在主播管理里核对。'
        return
    ref = reference(t,host.cfg)
    if mode in c.SCENERY:ref=''
    shots = scenes.boards(t)
    todo = [(i,r) for i,r in enumerate(shots,1) if not r.get('path')]
    if not todo or len(todo)>24:
        host.reply = '没有待补画的分镜，或超过 24 张。请用“查看分镜”核对。'
        return
    if mode not in c.SCENERY and not ref:
        host.reply = '请在“主播管理”选择已授权的参考图，再说“补画分镜”。'
        return
    cfg = host.cfg.copy()
    if not kling.valid_service(cfg):
        raise ValueError(kling.LOCK)
    use_kling = kling.selected(cfg)
    if use_kling and not kling.TOKEN.is_file():
        raise ValueError('请先在设置里连接可灵。')
    uploads = []
    for i,r in todo:
        if not r.get('prompt','').strip():
            raise ValueError(f'第 {i} 镜缺少描述，请先编辑分镜。')
        if sd.needs_ref(t,r):
            uploads.append(str(i))
        sd.request(t,r,ref)
    service = '可灵 Image 4.0' if use_kling else '千问 '+cfg['image']
    detail = ('第 '+'、'.join(uploads)+' 镜发送人物参考图\n'+ref if uploads else '不发送参考图')
    cost = '按张扣费，不自动重试。' if use_kling else '可能按张计费，明确限流时重试一次。'
    if not c.auto_services(host) and not ask(host,'确认分镜生图',f'{mode} · {service}，共 {len(todo)} 张，仅补缺图。\n'
               f'发送分镜文字。{detail}\n{cost}停止后已提交的请求仍可能计费。确认生成？'):
        host.reply = '已取消，保留分镜和已有图片。'
        return
    if use_kling:
        cfg['_kling_permission'] = kling.APPROVED
    request = copy.deepcopy(t)
    request['_preferences']=memory.brief(host,t)
    def work(report):
        return production.make_drawings(request,cfg,scenes.boards(request),report,ref,
                                        cancelled=QThread.currentThread().isInterruptionRequested)
    def done(result):
        rows, count, error = result
        if count:
            strategy.record(t,count)
            host.stage_change(boards={**t.get('boards',{}),mode:rows})
            host.fields['statement'].setCurrentText('含AI生成内容')
            host.persist()
        host.reply = f'已补画并保存 {count} 张。'
        if error:
            host.reply += '已停止，未完成的可稍后再补画。\n'+error
        else:
            scenes.validate(t)
            host.plan_saved = True
    host.run('正在补画分镜…',work,done,cancellable=True)


def generate_cover(host, instruction='', *, design=None,on_ready=None):
    t = host.t
    ref = reference(t,host.cfg)
    if not ref or not t['song']:
        host.reply = '请先填写歌名，并在主播管理里允许形象生图、选好参考图。'
        return
    left=strategy.remaining(t,strategy.profile(host))
    if not left:raise ValueError('本曲已达到绘图上限，请检查制作策略。')
    request = dict(design or t, art_policy=c.PORTRAIT, ref=ref, _check_character=left>1 and not on_ready and permitted(t,host.cfg))
    scene = current(request).get('cover','')
    if cover_scene.manual(t) and c.art_policy(t)==c.PORTRAIT:
        scene = t['prompt']
    if not scene:
        picked = cover_scene.scene(request)
        scene = picked[1] if picked else ''
    if instruction:
        scene += '\n本次封面调整：'+instruction[:280]
    request.update(cover_scene.automatic_fields(request,scene.strip()))
    def done(path,description,source):
        if not Path(path).is_file():
            raise ValueError('未收到封面文件，已保留原封面。')
        if host.t is not t or t['locked'] or t.get('cover')!=request.get('cover'):
            raise ValueError('项目已变化，插画已另存，未替换封面。')
        strategy.record(t,1)
        path=cover_design.compose(request,path,host.cfg['output'],overlay=False)
        if on_ready:on_ready(path)
        host.assign_cover(path,True)
        host.reply = '已生成封面，保留原成片和历史封面。\n'+path
    host.generate_art(request,done)


def replace_cover(host, instruction=''):
    from . import pictures
    if host.t.get('cover') in host.t.get('ai_covers',[]):
        return pictures.execute(host,('edit','cover',instruction or '重新设计封面，保留人物身份、歌名和署名，改变构图和光影。'))
    generate_cover(host,instruction)


def review_lyrics(host):
    host.sync_lyrics()
