"""Local composer suggestions. Only explicit input can start production or posting."""
from dataclasses import dataclass
from pathlib import Path

from . import agent, core as c, pictures, recognition, scenes, songbook, stage


@dataclass(frozen=True)
class Guide:
    stage: str
    commands: tuple[str, ...]
    placeholder: str


PHASES=('导入','选歌','制作','导出','投稿')
ROUTE=(
    '点「导入录播」，或「导入已有成品」直接准备投稿。',
    '在录播中点「自动歌切」并发送，试听、勾选，再点「建立项目」并发送。',
    '打开左侧单曲，发送「自动歌切」。看过封面和形式后，发送「确认制作」。',
    '点「播放小样」试听。满意后发送「导出正片」，将整首视频存到电脑。',
    '核对「投稿资料」，发送「投稿预检」。通过后发送「上传并填稿」，在 B 站亲自发布后点「查投稿状态」。',
)


def guidance(t,step):
    """Phase, plain-language consequence and the highlighted button index."""
    first=step.commands[0]
    if not t:
        return 0,'点「导入录播」选择视频文件。已有剪好的视频，可以直接导入成品。',0
    if first=='继续任务':
        return 2,'上次任务没有做完。点「继续任务」从已保存的进度接着做。',0
    if t['kind']=='recording':
        if first=='做已建项目歌切':
            return 2,'批量为已建单曲制作小样和封面，可能计费。只做一首可打开左侧单曲。',0
        if first=='自动歌切':
            return 1,'点「自动歌切」再发送，我会找出录播里的歌曲。完成后试听并勾选。',0
        if first=='建立项目':
            return 1,'每首勾选的歌会在左侧生成一个单曲项目，打开后即可制作。',0
        if first=='查看勾选的歌曲':
            return 1,'还有已勾选的歌曲被筛选条件隐藏。先核对清单，避免漏选或多选。',0
        if first=='全部候选':
            return 1,'当前筛选没有结果。先显示全部歌曲，再试听和勾选。',0
        return 1,'选中一行，点「试听这首」。勾选歌名前的方框后，这里会出现「建立项目」。',0
    if t['state']=='已登记发布':
        return 4,'本曲已经登记发布。可查看投稿资料，无需重复上传。',1
    if t['state'] in c.ACTIVE:
        return 4,'请保持投稿页打开。完成后在这里核对填写结果。',0
    if step.stage in ('调整图片','查看图片'):
        return (4 if t.get('video') else 3 if t.get('sample') else 2), '正在查看图片。点「返回制作流程」继续，也可以直接说想怎么改。',0
    if first.startswith('用第'):
        return 4,'选一个标题填入投稿资料，再检查其他信息。选择标题不会上传。',0
    if first=='查投稿状态':
        if t.get('manager_status'):
            return 4,'上次查询为「'+t['manager_status']+'」。点「查投稿状态」刷新结果，无需重新上传。',0
        return 4,'请在 B 站核对并亲自发布。之后点「查投稿状态」自动登记 BV，关掉原页也能查。',0
    if t.get('video') or t['kind']=='product':
        if first=='打开目录' or first=='选择成片':
            return 4,'请先找到完整视频并重新关联，再准备投稿资料。',0
        if '投稿预检' in step.commands:
            return 4,'先检查视频、封面和资料。预检不会上传，确认后再点「上传并填稿」。',1
        if '上传并填稿' in step.commands:
            return 4,'先核对投稿资料。「上传并填稿」会立即上传一次，最后由你在 B 站发布。',1
        action=step.commands[-1]
        tip={'查原唱':'核对原版署名并补入投稿资料，不会上传。也可输入「原唱：歌手名」。',
             '生成标题':'先生成候选标题，选好后再补齐投稿资料。',
             '查看候选标题':'挑一个合适的标题，再核对封面和投稿资料。',
             '生成封面':'制作投稿用的封面，准备好后再做投稿预检。',
             '选择封面':'请选择本机的封面图片，再检查投稿资料。',
             '创作声明':'按实际使用的素材填写创作声明，再做预检。',
             '选择主播':'选择这首歌的演唱者，再补齐投稿资料。'}.get(action)
        return 4,tip or ('在下方输入「原唱：歌手名」补齐原唱，再检查投稿资料。'
                         if not t.get('original') else '打开投稿资料，按提示补齐缺少的信息。'),len(step.commands)-1
    if first=='播放小样':
        if '微调歌词' in step.commands:
            return 3,'点「微调歌词」逐句试听，确认时间后可导出正片。',1
        if songbook.recording_only(t):
            return 3,'当前是录播原画原声，保留现场插话。试听满意后点「导出正片」。',1
        tip=('无需再对词。试听满意后点「导出正片」，把无歌词完整版保存到电脑。'
             if songbook.uncaptioned(t) else '小样只是一段预览。试听满意后点「导出正片」，把整首视频保存到电脑。')
        return 3,tip,1
    tips={'确认制作':'核对封面和视频形式。确认后只做一段小样，绘图可能计费。',
          '更新方案':'歌曲或切点已变化。先更新方案，再确认制作。',
          '自动歌切':'点「自动歌切」再发送，先看封面和视频形式。可以说想怎么改，确认后才做小样。',
          '选择主播':'先选演唱者。没有合适的主播，可以在列表中添加。',
          '投稿资料':'在输入框中发送「歌名：歌曲名称」，再开始制作。',
          '自动对词':'先对齐歌词。对不上时只按切点截取录播原画原声，不精修、不去插话。',
          '补画分镜':'补齐当前方案缺少的画面，已有图片会保留。绘图可能计费。',
          '生成背景':'这首歌还缺视频背景。生成后就能制作小样，绘图可能计费。',
          '查看分镜':'检查缺少或已移动的画面，然后继续制作小样。'}
    return 2,tips.get(first,'先做一段小样，检查取景和声音，再导出整首视频。'),0


def walkthrough(step,phase,tip,primary,*,details=ROUTE,product=False,finished=False,recording=False):
    lines=[f'## 下一步 · {step.stage}',tip,f'**建议操作**　{step.commands[primary]}','### 从录播到投稿']
    for i,(name,detail) in enumerate(zip(PHASES,ROUTE)):
        label=f'{i+1}. {name}'
        if product and i in (1,2,3):
            if i==1:lines.append('2–4. 已导入成品，跳过选歌、制作和导出。')
            continue
        if i<=phase or recording:
            detail=details[i]
        if finished and i==4:detail=step.stage
        lines.append((f'**{label} · 当前**' if i==phase and not finished else label)+'　'+detail)
    lines.append('> 青绿色下划线可直接打开，金色下划线先填入输入框，点「发送」执行。金色按钮是推荐操作。')
    return '\n\n'.join(lines)


def recording(t, picker):
    if not t['candidates']:
        return Guide('录播已导入', ('自动歌切','本地分段','自动选曲'), '说「自动歌切」，或直接指定切点…')
    checked = picker.selected() if picker else []
    if checked:
        if set(checked) - picker.visible_numbers:
            return Guide('有勾选项被隐藏', ('查看勾选的歌曲','全部候选','清空勾选'), '先核对筛选范围，勾选已保留…')
        return Guide('处理勾选歌曲', ('建立项目','勾选的歌名重新识别','清空勾选'),
                     '可以说「重新识曲」或「建立项目」…')
    if picker and not picker.visible_numbers:
        return Guide('没有匹配的歌曲', ('全部候选','项目进度'), '试试清空搜索或查看全部候选…')
    if not picker:
        return Guide('候选已就绪', ('候选歌曲','查看疑点','试听这首'), '勾选后可以建立项目…')
    n = picker.songs.indexOfTopLevelItem(picker.songs.currentItem()) + 1
    if n not in picker.visible_numbers:
        return Guide('选择歌曲', ('候选歌曲','查看疑点'), '选择一行试听，或勾选要制作的歌曲…')
    pending = n in picker.pending
    third = '勾选推荐' if picker.priority and picker.priority <= picker.visible_numbers else '查看疑点'
    if recognition.missed_numbers(t['candidates']):
        third='补查漏识'
    return Guide(f'第 {n:02} 首' + (' · 歌名待核' if pending else ' · 试听选歌'),
                 ('试听这首','重查这首' if pending else '调整这首',third),
                 f'可以说「{n:02}重新识曲」或勾选后建项目…')


def posting(t):
    missing = agent.missing(t)
    if t['cover'] and not Path(t['cover']).is_file():
        return '封面文件已移动', '选择封面'
    if not missing:
        return '资料已齐', '投稿预检'
    if not t['artist']:
        command = '选择主播'
    elif not t['song']:
        command = '投稿资料'
    elif not t['title']:
        command = '查看候选标题' if t.get('titles') else '生成标题'
    elif not t['cover']:
        command = '生成封面' if t['kind']=='clip' or c.art_policy(t)!=c.LOCAL else '选择封面'
    elif '创作声明' in missing:
        command = '创作声明'
    elif not t.get('original'):
        command = '查原唱'
    else:
        command = '投稿资料'
    return '待补'+'、'.join(missing), command


def checked(t, cfg):
    if not t.get('check') or not t.get('snap') or not cfg:
        return False
    try:
        return c.snapshot_matches(t,cfg)
    except (OSError,ValueError,KeyError,TypeError):
        return False


def production(t, pics, cfg):
    if t['state'] in c.ACTIVE:
        return Guide(t['state'], ('项目进度','投稿资料','打开目录'), '本次操作进行中…')
    if t['state']=='已登记发布':
        first='播放成片' if Path(t['video']).is_file() else '打开目录'
        return Guide('已登记发布', (first,'投稿资料','上传并填稿' if checked(t,cfg) else '项目进度'), '查看投稿资料或历史版本…')
    if c.has_draft(t) and checked(t,cfg):
        if t.get('manager_status'):
            return Guide('稿件管理 · '+t['manager_status'],('查投稿状态','投稿资料','播放成片'),'可查询最新投稿状态…')
        title='已填稿 · 待网页发布' if t['state']=='待人工发布' else '上次填稿待检查'
        return Guide(title, ('查投稿状态','原页续填','上传并填稿'), '再次上传会新开一页，只补资料请选「原页续填」…')
    if t['video']:
        if not Path(t['video']).is_file():
            return Guide('成片文件已移动', ('打开目录','选择成片','项目进度'), '请先检查成片所在目录…')
        if checked(t,cfg):
            return Guide('预检通过 · 待核对', ('播放成片','投稿资料','上传并填稿'), '点击即上传一次，最后由你在 B 站发布…')
        status, command = posting(t)
        state = '成片已导出' if t.get('rendered_mode') else '已有成片'
        if command=='投稿预检':
            if t.get('check'):status='上传前将重新预检'
            return Guide(state+' · '+status, ('播放成片','投稿预检','上传并填稿'),
                         '点击后自动预检并上传一次，最后由你在 B 站发布…')
        alternate='换一段前置' if t.get('rendered_mode') and c.intro_active(t) and not t.get('bv') and not c.has_draft(t) else '打开目录'
        if command=='查原唱':
            return Guide(state+' · '+status, ('播放成片','投稿资料',command),'可发「查原唱」或「原唱：歌手名」…')
        return Guide(state+' · '+status, ('播放成片',alternate,command),'直接说你的要求，或按 / 查看指令…')
    if t['kind']=='product':
        return Guide('待关联成片', ('选择成片','打开目录','投稿资料'), '先选择要投稿的视频…')
    if t.get('sample') and Path(t['sample']).is_file():
        if songbook.uncaptioned(t):
            return Guide('录播直出 · 无歌词小样' if songbook.recording_only(t) else '无歌词小样已就绪', ('播放小样','导出正片','自动对词'),
                         '可说「导出正片」或直接告诉我哪里要改…')
        if (t.get('subtitle') and t.get('lyric_review') and t.get('lyric_key')==songbook.signature(t)
                and not t.get('check') and not t.get('locked') and Path(t['subtitle']).is_file()):
            return Guide(f"小样已就绪 · {len(t['lyric_review'])} 句待听", ('播放小样','导出正片','微调歌词'),
                         '点「微调歌词」核对时间，或告诉我哪里要调整…')
        return Guide('小样已就绪', ('播放小样','导出正片','查看图片' if pics else '成片设置'),
                     '试听满意后，可发送「导出正片」…')
    if not t['artist']:
        return Guide('待选主播', ('选择主播','成片设置','项目进度'), '选择主播，或输入「主播：名字」…')
    if not t['song']:
        return Guide('待确认歌名', ('投稿资料','项目进度','返回录播') if t['parent_id'] else
                     ('投稿资料','项目进度'), '输入「歌名：曲名」补全歌曲信息…')
    if t['video_mode'] in c.ILLUSTRATED:
        rows = scenes.boards(t)
        if rows and any(not r.get('path') for r in rows):
            return Guide('待补分镜', ('补画分镜','查看分镜','自动歌切'), '可以补画缺少的分镜，或继续自动歌切…')
    if not (pics or t.get('subtitle') or t.get('agent_direction') or t.get('sample')):
        return Guide('单曲已建立', ('自动歌切','项目进度','成片设置'), '说「自动歌切」先看封面和方案…')
    if stage.needs_lyrics(t) and not songbook.available(t):
        return Guide('待对词', ('自动对词','自动歌切','成片设置'), '可以说「自动对词」校准歌词…')
    if t['video_mode']==c.STAGE and not Path(stage.scene(t)).is_file():
        return Guide('待准备背景', ('生成背景','成片设置','自动歌切'), '说「生成背景」准备画面…')
    if t['video_mode'] in c.ILLUSTRATED:
        try:
            scenes.validate(t)
        except (ValueError,OSError):
            return Guide('待检查分镜', ('查看分镜','自动歌切','成片设置'), '检查原画和分镜时间…')
    return Guide('待制作小样', ('制作小样','导出正片','查看图片' if pics else '成片设置'),
                 '先制作小样，或直接导出正片…')


def guide(t, *, picker=None, picture='', focus=False, siblings=False, cfg=None, choosing_title=False,
          clip_count=0):
    """Return the visible steps and the same ranking for the slash menu."""
    general = ['导入录播','添加文件夹','刷新录播文件夹','导入成品','主播管理','设置','帮助','停止云端规划']
    if not t:
        step = Guide('开始创作', ('导入录播','导入成品','帮助'), '输入「导入录播」开始，或问我能做什么…')
        actions = []
    elif t['kind']=='recording':
        step = recording(t,picker)
        actions = ['自动歌切','本地分段','精修分段','智能精修','自动选曲']
        if clip_count:
            batch = '做已建项目歌切'
            actions.insert(0,batch)
            actions.append('查投稿状态')
            if not picker or not picker.selected():
                step = Guide(f'已建 {clip_count} 首 · 批量制作或继续选歌',
                             (batch, *step.commands[:2]), '说「做已建项目歌切」批量补齐小样和封面…')
        if siblings:
            actions.insert(0,'查看图片')
        if t['candidates']:
            actions += ['候选歌曲','试听这首','调整这首','重查这首','查看疑点','勾选推荐','全部候选',
                        '复核待定歌名','补查漏识','撤销调整','撤销合并','试听第1首','调整第1首','第1首开头提前2秒']
            if picker and picker.selected():
                actions += ['建立项目','勾选的歌名重新识别','查看勾选的歌曲','清空勾选']
                if len(picker.selected())>1:
                    actions.append('合并勾选片段')
            if t.get('audio_notes'):
                actions.append('查看复听结果')
    else:
        pics = pictures.items(t)
        step = production(t,pics,cfg)
        workflow = step.commands
        current = next((p for p in pics if p.key==picture), pics[0] if pics else None)
        actions = ['查看历史成片'] if t.get('render_history') else []
        if t['state'] in c.ACTIVE:
            actions += ['项目进度','投稿资料','投稿核验']
        else:
            if t.get('title') or t.get('bv'):actions.append('查投稿状态')
            if c.has_draft(t):
                actions += ['原页续填','登记BV']
            actions += ['生成标题','生成封面','创作声明','投稿资料','选择成片','选择封面','继续制作']
            if t.get('song'):
                actions.append('重新核实原唱' if t.get('original') else '查原唱')
            if t['cover']:
                actions += ['查看封面','换个封面']
            if t['video']:
                actions += ['投稿预检','另存投稿包','上传并填稿']
            if t.get('titles'):
                choices = [f'用第{i+1}个标题' for i in range(len(t['titles']))]
                actions += ['查看候选标题','换一批标题',*choices]
                if choosing_title:
                    step = Guide('选择投稿标题', tuple(choices[:3]), '可说「用第1个标题」或「标题：自定义内容」…')
                    actions = [*choices,'换一批标题',*workflow,*actions]
            if t['kind']=='clip':
                if (not t.get('bv') and not c.has_draft(t) and not t.get('clip_proposal')
                        and (t.get('rendered_mode') or t.get('sample') and not t.get('video'))):
                    actions.append('重做成片')
                    if c.intro_active(t):actions.append('换一段前置')
                actions += ['调整切点','成片设置','自动对词','消除说话声','查看歌切方案','规划歌切形式']
                if t.get('subtitle') and not (t.get('video') or t.get('check') or t.get('clip_proposal') or t.get('locked')):
                    actions.append('微调歌词')
                if t['video_mode']!=c.LIVE:
                    actions += ['自动判断精彩前置','调整精彩前置','关闭精彩前置']
                actions += ['制作小样','导出正片']
                if not t['video']:
                    actions += ['自动歌切','自主制作歌切']
                if t['video_mode'] in c.ILLUSTRATED:
                    actions += ['查看分镜','补画分镜']
                if t['video_mode']==c.STAGE:
                    actions.append('生成背景')
                    if stage.method(t)==stage.BOX and not t.get('video') and not t.get('clip_proposal'):
                        actions.append('AI 重新取景')
                if t.get('sample') and Path(t['sample']).is_file():
                    actions.append('播放小样')
                if t['parent_id']:
                    actions.append('返回录播')
        if t['video'] and Path(t['video']).is_file():
            actions.append('播放成片')
        if current:
            options = []
            editable = not t['locked'] and (current.role=='cover' or not t['video'] or t.get('rendered_mode'))
            if current.previous:
                options.append('对比上一版')
                if editable:
                    options.append('撤销改图')
            if editable and Path(current.path).is_file():
                options += ['这张调亮一点','这张调暖一点']
            if len(pics)>1:
                options += ['下一张图','上一张图']
            if focus and options:
                advance='导出正片' if step.commands[0]=='播放小样' else step.commands[0]
                step = Guide('调整图片' if editable else '查看图片', (*options[:2],advance),
                             '直接说怎么改这张图…' if editable else '可以查看其他图片…')
            actions = [*workflow, *options, *actions] if focus else [*actions, *options]
            actions.append('查看图片')
        if (draft:=t.get('clip_proposal')) and not t['locked'] and not t['video']:
            ready=bool(draft.get('cover_stamp') and Path(t['cover']).is_file())
            first='确认制作' if ready else '自动歌切'
            status='待确认' if ready else '待补封面'
            step=Guide(status+' · '+draft['mode'],(first,'封面换一种形式','换个视频形式'),
                       '可说「换成多图 PV」「封面调暖一点」或「确认制作」…')
            actions=['查看歌切方案','有哪些形式','取消方案','自动歌切',
                     '查看封面','换个封面','这张调亮一点','这张调暖一点','撤销改图','对比上一版']
            if draft['mode']!=c.LIVE:actions[2:2]=['关闭精彩前置','开启精彩前置']
            if draft.get('previous'):actions.insert(0,'上一个方案')
            from . import clip_review
            if draft.get('scope')!=clip_review.scope(t):
                step=Guide('项目已变化 · 旧方案未应用',('更新方案','查看歌切方案','取消方案'),
                           '「查看方案」核对变化，或说「更新方案」按当前切点重新规划…')
                actions=['自动歌切','查看封面','取消方案']
            if t.get('parent_id'):actions.append('返回录播')
    if t:
        if t['kind']=='recording':
            if t['candidates']:actions+=['用粤语转写这首','用粤语重查这首']
            actions.append('整场用粤语转写')
        elif t['kind']=='clip':
            actions.append('用粤语转写')
        actions += ['打开目录','项目进度']
    return step, list(dict.fromkeys([*step.commands,*actions,'新手指引',*general]))
