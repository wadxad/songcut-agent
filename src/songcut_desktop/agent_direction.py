"""Clip-specific tools. The planner can request a direction, never supply a path."""
import copy
from pathlib import Path

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QInputDialog, QFileDialog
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
from . import stage
from .design import ask


def permitted(t, cfg):
    return bool(t['artist'] and c.PORTRAIT in c.policies(t['artist'])
                and performers.profile(cfg, t['artist']).get('agent_art') is True)


def reference(t, cfg):
    if not permitted(t, cfg):
        return ''
    ref = (performers.profile(cfg, t['artist']).get('agent_ref')
           or cover_design.reference(dict(t, art_policy=c.PORTRAIT)))
    return ref if ref and Path(ref).is_file() else ''


def scope(t):
    return [t['artist'], t['song'], t['start'], t['end'], t['video_mode']]


def current(t):
    plan = t.get('agent_direction', {})
    return plan if plan.get('scope') == scope(t) else {}


def has_lyrics(t):
    path = t.get('subtitle')
    return bool(path and Path(path).is_file() and (not t.get('transcript')
                or Path(path).resolve()!=Path(t['transcript']).resolve()))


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
                   已判断前置=intro.decided(t), 手动前置=intro.manual(t), 精彩前置=bool(t.get('intro_enabled')),
                   已有单曲字幕=subtitle, 已校对歌词=bool(subtitle and t.get('lyric_key')))
    tools = ['review_lyrics']
    if editable and not intro.manual(t) and not intro.decided(t):
        tools.append('auto_intro')
    if t['song'] and editable and not rows and not current(t):
        tools.append('plan_video')
    if t['video_mode'] in c.ILLUSTRATED and allowed and ref and missing and editable:
        tools.append('draw_board')
    ready = not stage.needs_lyrics(t) or subtitle
    if t['video_mode']==c.STAGE and not background:
        ready = False
        if editable and t['song']:
            tools.append('background')
    if t['video_mode'] in c.ILLUSTRATED:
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
        lines.append('小样前请“核对歌词时间轴”并保存单曲字幕。')
    lines.extend(a+' · '+b for a,b in zip(('开端','转折','结局'), plan['story']))
    rows = scenes.boards(t)
    for n, r in enumerate(rows, 1):
        lines.append(f"{n:02}  {sd.kind(t,r)}  {r.get('prompt','')[:96]}")
    if plan['cover']:
        lines.append('封面 · '+plan['cover'])
    if rows:
        lines.append('可说“查看分镜”编辑，或“补画分镜”只画缺图。')
    return '\n'.join(lines)


def plan_video(host, goal, *, local_only=False):
    t = host.t
    if t['video'] or t.get('check'):
        host.reply = '这个版本已有成片或预检结果，已保留。请在新版本里规划视频。'
        return
    if not t['artist'] or not t['song']:
        host.reply = '请先指定主播和歌名。'
        return
    original = scope(t)
    def apply(result):
        plan, fields = result
        if t is not host.t or t['locked'] or original != scope(t) or t['video'] or t.get('check'):
            raise ValueError('单曲已变化，未应用方案。')
        mode = MODES[plan['mode']]
        rows = plan['shots']
        if rows and not permitted(t, host.cfg):
            raise ValueError('该主播未授权 Agent 生图，未应用。')
        if t.get('boards',{}).get(mode):
            host.reply = '此形式已有分镜，未覆盖。可用“查看分镜”编辑或“补画分镜”继续。'
            return
        if intro.manual(t):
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
                                    story=plan['story'],cover=plan['cover'])
        host.persist()
        host.plan_saved = True
        host.reply = plan_text(t)

    art = permitted(t,host.cfg)
    automatic = getattr(host,'automatic_plan',False)
    if automatic:
        art = art and host.remote_art
    local = local_only or (not art and not host.plan_loop)
    if not local and not c.auto_services(host) and not ask(host,'规划歌切形式和分镜',
               '向 DeepSeek 发送这次目标、歌名、演唱者、原唱、备注、时长、形式偏好、素材和前置状态、相对强度与节奏摘要及最多 80 条本曲字幕或片段转写。'
               '调用 1 次，可能计费。只生成文字方案和切换形式，不发送音视频或参考图。继续？'):
        host.reply = '已取消，未修改视频形式。'
        return
    request, cfg = copy.deepcopy(t), host.cfg.copy()
    def work(report):
        is_clip = has_lyrics(request)
        rows = (stage.lyrics(request) if is_clip else []) or songbook.evidence(request)
        facts = intro.evidence(request,rows)
        background = Path(stage.scene(request)).is_file()
        preferred = performers.profile(cfg,request['artist'])['mode']
        if local:
            clues = goal+request['song']+request.get('notes','')
            if any(word in clues for word in ('港风','怀旧','电台','老唱片','复古')) or preferred==c.RADIO:
                mode, why = 'radio','复古电台风格适合保留直播特写。'
            elif background or any(word in clues for word in ('常规歌切','换背景','框选')):
                mode, why = 'stage','用场景背景衬托主播原画。'
            elif is_clip:
                mode, why = 'concert','已有单曲字幕，保留现场演唱。'
            else:
                mode, why = 'live','保留原画和现场声音。'
            return (dict(mode=mode,reason='本机判断。'+why,story=[],shots=[],cover=''),
                    intro.decision(request,facts,goal=goal))
        if len(rows)>80:
            rows = [rows[round(i*(len(rows)-1)/79)] for i in range(80)]
        lines = [[a,b,s[:140]] for a,b,s in rows]
        notes = request.get('notes','')[:1000]
        user_notes = notes.strip() and not notes.startswith('待核 ·')
        explicit = any(word in goal for word in ('剧情：','剧情是','故事：','故事是','讲述','改编成'))
        narrative = bool(len(lines)>=3 or user_notes or explicit)
        allowed = [code for code in MODES if (art or code not in COUNTS) and (code!='mv' or narrative)]
        if automatic and not art and not background:
            allowed.remove('stage')
        payload = dict(目标=goal, 歌名=request['song'], 演唱者=c.byline(request), 原唱=request['original'],
                       形象生图授权=art, 主播偏好=preferred, 已有单曲字幕=is_clip, 已有正片背景=background,
                       有授权参考图=bool(reference(request,cfg)), 手动前置=intro.manual(request), 音频分析=facts,
                       时长毫秒=request['end']-request['start'], 备注=notes, 片段语境=lines, allowed=allowed)
        guide = DIRECTION
        if art:
            guide += '\n仅插画形式需遵守以下分镜规则。'+sd.plan_rule(request)
            for code,count in COUNTS.items():
                if code in allowed:
                    guide += f'\n若选 {code}：'+production.multi_prompt(dict(request,video_mode=MODES[code]),count)
        data = providers.chat(cfg, guide, payload)
        report('正在校验歌切方案…')
        plan = validate_direction(data, allowed=allowed, kinds=sd.allowed(request), narrative=narrative)
        return plan, intro.decision(request,facts,plan.get('intro'),goal)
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
    if not permitted(t,host.cfg):
        host.reply = '主播未授权 Agent 生成形象，请在主播管理里核对。'
        return
    ref = reference(t,host.cfg)
    shots = scenes.boards(t)
    todo = [(i,r) for i,r in enumerate(shots,1) if not r.get('path')]
    if not todo or len(todo)>24:
        host.reply = '没有待补画的分镜，或超过 24 张。请用“查看分镜”核对。'
        return
    if not ref:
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
    def work(report):
        return production.make_drawings(request,cfg,scenes.boards(request),report,ref,
                                        cancelled=QThread.currentThread().isInterruptionRequested)
    def done(result):
        rows, count, error = result
        if count:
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


def generate_cover(host, instruction=''):
    t = host.t
    ref = reference(t,host.cfg)
    if not ref or not t['song']:
        host.reply = '请先填写歌名，并在主播管理里允许形象生图、选好参考图。也可发送“选择封面”导入本地图片。'
        return
    request = dict(t, art_policy=c.PORTRAIT, ref=ref)
    scene = current(t).get('cover','')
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
        host.assign_cover(path,True)
        host.reply = '已生成封面，保留原成片和历史封面。\n'+path
    host.generate_art(request,done)


def replace_cover(host, instruction=''):
    t = host.t
    history = [p for p in reversed(t.get('covers',[])) if p!=t.get('cover') and Path(p).is_file()]
    options = ['导入本地封面']
    if reference(t,host.cfg):
        options.append('按分镜重新生成封面')
    options += [f'{i}. {Path(p).name}' for i,p in enumerate(history,1)]
    option, ok = QInputDialog.getItem(host,'更换封面','只改封面，保留成片、歌词和分镜。',options,0,False)
    if not ok:
        host.reply = '未更换封面。'
    elif option==options[0]:
        host.pick_cover()
    elif option=='按分镜重新生成封面':
        text,confirmed = QInputDialog.getText(host,'调整封面','请核对要发给生图服务的描述，留空沿用分镜。',text=instruction[:280])
        if confirmed:
            generate_cover(host,text)
    else:
        path = history[int(option.split('.')[0])-1]
        host.assign_cover(path,path in t.get('ai_covers',[]))
    if not host.busy and not host.reply:
        host.reply = '已更换封面，成片保持不变。' if t['cover']!=host.previous_cover else '未更换封面。'


def review_lyrics(host):
    t = host.t
    if t.get('subtitle') and Path(t['subtitle']).is_file():
        if t.get('transcript') and Path(t['transcript']).resolve()==Path(t['subtitle']).resolve():
            host.reply = '当前文件是整场转写，请先导入从单曲起点计时的字幕。'
            return
        host.retime()
        return
    if not c.auto_services(host) and not ask(host,'导入歌词时间轴','还没有可用单曲字幕。选择本机 SRT 或 LRC，按演唱校准后试听，保存前不更改原字幕。继续？'):
        host.reply = '已取消，未更改歌词。'
        return
    path = QFileDialog.getOpenFileName(host,'核对单曲歌词时间轴','','单曲字幕 (*.srt *.lrc)')[0]
    if path:
        if t.get('transcript') and Path(t['transcript']).resolve()==Path(path).resolve():
            raise ValueError('请导入单曲字幕，不能使用整场转写。')
        rows = songbook.lrc(Path(path).read_text(encoding='utf-8-sig')) if path.lower().endswith('.lrc') else c.subtitles(path)
        host.auto_time(rows,'本机单曲字幕',reference=path,manual=True)
