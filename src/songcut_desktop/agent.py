"""对话指令、项目摘要与本机消息记录。模型只能建议同一套受限指令。"""
import re
from pathlib import Path

from . import core as c
from . import providers
from songcut_agent.selection import parse_selection


class History:
    def __init__(self, store):
        self.conn = store.conn
        with self.conn:
            self.conn.execute('create table if not exists agent_chat '
                              '(seq integer primary key, project text, role text, body text)')
            self.conn.execute('create index if not exists chat_project on agent_chat(project, seq)')
            self.conn.execute('create table if not exists agent_checks (project text primary key, spans text)')

    def remember_checks(self,project,spans):
        with self.conn:
            if spans:
                self.conn.execute('insert or replace into agent_checks values(?,?)',(project,c.encode(sorted(spans))))
            else:
                self.conn.execute('delete from agent_checks where project=?',(project,))

    def checked(self,project):
        import json
        row=self.conn.execute('select spans from agent_checks where project=?',(project,)).fetchone()
        if not row:
            return set()
        try:
            return {(x,y) for x,y in json.loads(row[0]) if type(x) is int and type(y) is int and 0<=x<y}
        except (ValueError,TypeError):
            return set()

    def add(self, project, role, body):
        with self.conn:
            self.conn.execute('insert into agent_chat(project,role,body) values(?,?,?)',
                              (project, role, body))

    def recent(self, project, limit=60):
        return self.conn.execute('select role,body from agent_chat where project=? '
                                 'order by seq desc limit ?', (project, limit)).fetchall()[::-1]


ACTIONS = {
    '查看记忆':'memory','查看任务':'task_status','质量检查':'inspect','检查人设一致性':'inspect_art','继续任务':'resume_task',
    '更新方案':'refresh_proposal',
    '查看图片':'pictures','这张调亮一点':'pictures','这张调暖一点':'pictures','上一张图':'pictures','下一张图':'pictures','对比上一版':'pictures','撤销改图':'pictures',
    '添加文件夹':'recording_folder','录播文件夹':'recording_folder','刷新录播文件夹':'refresh_folders',
    '导入录播': 'import', '新建项目': 'import', '导入成品': 'product', '导入已有成品': 'product',
    '帮助': 'help', '你能做什么': 'help', '项目工具': 'editor', '剪辑工具': 'editor',
    '录播选曲': 'editor', '切点与正片': 'editor', '标题与封面': 'art',
    '全部候选':'candidates','显示全部候选':'candidates','打开候选列表':'candidates',
    '勾选推荐':'mark_recommended','全选推荐':'mark_recommended','清空勾选':'clear_picks',
    '取消勾选':'clear_picks','清空选择':'clear_picks','清空':'clear_picks',
    '停止云端规划':'stop_planning','撤销调整':'undo_polish',
    '恢复逐次确认':'confirm_services','关闭自动扣费':'confirm_services',
    '复听':'listen','复听勾选片段':'listen_selected','复听勾选的歌曲':'listen_selected',
    '复听选中的':'listen_selected','复听我选的':'listen_selected','复听勾选项':'listen_selected','查看全部候选':'candidates',
    '听这首':'audition','试听':'audition','试听这首':'audition','试听10秒':'audition',
    '停止试听':'stop_audition','重查这首':'recheck_current','重新识别这首歌':'recheck_current',
    '编辑这首':'adjust_candidate','调整这首':'adjust_candidate','调整切点':'edit_current','编辑单曲':'editor','打开剪辑':'editor',
    '打开封面':'art','打开标题与封面':'art','打开剪辑窗口':'editor','打开切点与正片':'editor',
    '调整封面':'art','编辑封面':'art','编辑标题':'art','打开投稿资料':'materials','打开投稿核验':'draft',
    '设置': 'settings', '主播管理': 'people', '项目进度': 'progress', '进度': 'progress',
    '下一步': 'walkthrough', '新手指引':'walkthrough', '打开目录': 'folder', '重命名项目': 'rename',
    '自动选曲': 'scan', '综合选曲': 'scan', '识别歌曲': 'scan',
    '自动歌切':'autocut', '自动切歌':'autocut', '一键歌切':'autocut',
    '精修分段':'refine', '本地精修分段':'refine', '精修切点':'refine',
    '智能精修':'polish', '一键智能精修':'polish', '自主精修':'polish', '复听并精修':'polish',
    '撤销智能精修':'undo_polish', '撤销合并':'undo_polish', '撤销拆分':'undo_polish', '合并勾选片段':'join_parts',
    '处理插话':'repair_speech', '去除插话':'repair_speech', '消除中途说话':'repair_speech',
    '成片设置':'production_settings', '查看历史成片':'render_history', '历史成片':'render_history', '查看历史版本':'render_history',
    '重做成片':'redo_clip','放弃成片':'redo_clip','换一段前置':'replace_intro','换一段精彩前置':'replace_intro',
    '消除说话声':'repair_speech', '去除说话声':'repair_speech', '剪掉中间聊天':'repair_speech',
    'CED 分段':'refine', 'CED分段':'refine', 'ced分段':'refine', 'CED 复查':'refine',
    '重新识别未核实歌名片段': 'retry_titles', '复核待定歌名': 'retry_titles',
    '补查漏识':'retry_interrupted', '补查漏识歌曲':'retry_interrupted', '补查中断的识曲':'retry_interrupted',
    'AI 复听': 'listen', 'AI复听': 'listen', '复听候选': 'listen', '复听疑点': 'listen_issues',
    '查看疑点': 'review_issues', '复听推荐': 'review_clean', '查看复听结果': 'reviewed',
    '挑歌': 'pick', '选歌': 'pick', '推荐歌曲': 'pick', '挑选歌曲': 'pick',
    '自动挑歌': 'pick', '智能选歌': 'pick', '帮我选歌': 'pick',
    '本地分段': 'local_scan', '本地转写':'local_transcript','候选歌曲': 'candidates', '查看候选': 'candidates',
    '手动取景':'frame_box','手动调整取景':'frame_box','微调歌词':'edit_lyrics','试听调整歌词':'edit_lyrics',
    '试听调整':'edit_lyrics','歌词试听':'edit_lyrics','试听歌词':'edit_lyrics',
    '烧录字幕':'burn_on','关闭烧录字幕':'burn_off','保存切点':'save_trim','还原切点':'reset_trim',
    '一键建曲': 'batch', '建立项目': 'batch', '确认建曲': 'batch', '返回录播': 'parent', '选择主播': 'artist',
    '制作小样': 'sample', '生成小样': 'sample', '播放小样': 'play_sample', '播放修复音轨':'play_speech', '试听修复音轨':'play_speech',
    '导出正片': 'export', '导出成品':'export', '导出成片':'export',
    '播放成品':'play', '打开成品目录':'folder', '打开成片目录':'folder', '导出视频': 'export', '导出': 'export', '制作歌切': 'make',
    '做歌切': 'make', '原画导出': 'raw', '播放成片': 'play', '预览成片': 'play',
    '生成背景': 'background', '一键对歌词': 'lyrics', '对歌词': 'lyrics',
    '自动对词':'review_lyrics','重新对词':'review_lyrics','自动找歌词':'review_lyrics','自动对歌词':'review_lyrics','重新找歌词':'find_lyrics',
    '核对歌词时间轴':'review_lyrics', '校对歌词时间轴':'review_lyrics', '核对歌词':'review_lyrics',
    '换个封面':'replace_cover', '换封面':'replace_cover', '更换封面':'replace_cover', '重画封面':'redraw_cover','重新生成封面':'redraw_cover',
    '规划歌切形式':'plan_video', '自主选形式':'plan_video', '查看歌切方案':'direction',
    '补画分镜':'draw_board', '查看分镜':'board', '自主制作歌切':'auto_clip',
    '自动判断精彩前置':'auto_intro', '判断精彩前置':'auto_intro', '自动精彩前置':'auto_intro',
    '开启精彩前置':'intro_on', '打开精彩前置':'intro_on', '加精彩前置':'intro_on',
    '关闭精彩前置':'intro_off', '不要精彩前置':'intro_off', '取消精彩前置':'intro_off',
    '调整精彩前置':'edit_intro', '精彩前置选段':'edit_intro', '查看精彩前置':'show_intro',
    '查原唱': 'lookup_credit', '重新核实原唱': 'lookup_credit',
    '投稿资料': 'materials', '查看候选标题':'show_titles', '生成标题': 'titles', '重新生成标题':'titles', '换一批标题':'titles', '重新拟标题':'titles', '生成画面建议':'art_plan', '拟标题': 'titles', '本地标题': 'local_title',
    '生成封面': 'cover', '选择封面': 'pick_cover', '导入封面': 'pick_cover',
    '选择成片': 'pick_video', '查看封面': 'view_cover', '创作声明': 'statement',
    '另存投稿包': 'package', '投稿预检': 'check', '预检': 'check', '准备投稿': 'check',
    '投稿': 'publish', '上传并填稿': 'publish', '发布视频': 'publish', '发布到B站': 'publish',
    '发布': 'publish', '上传': 'publish', '投稿核验': 'draft', '核验原页': 'submission', '查投稿状态':'submission', '稿件管理':'submission', '查上传状态':'submission',
    '原页续填': 'resume', '登记BV': 'register', '检查账号': 'account',
    '做歌切并发布视频': 'produce', '做歌切并发布': 'produce', '制作并投稿': 'produce',
    '剪好并投稿': 'produce', '继续制作': 'produce',
}
FIELDS = {'主播': 'artist', '演唱者': 'artist', '歌名': 'song', '原唱': 'original',
          '标题': 'title', '声明': 'statement', '创作声明': 'statement',
          '形式': 'video_mode', '标签': 'tags', '项目名': 'project_name'}
TIME = r'(?:\d+[:：]){0,2}\d+(?:\.\d{1,3})?'
EXPORT = r'(?:[，, ]*(?:并|再|然后)?导出(?:正片|视频)?)?'
RANGE = re.compile(rf'(?:剪辑?|切出?|截取|从|切点)?\s*({TIME})\s*(?:至|到|[-~—～])\s*({TIME})'
                   rf'(?:秒)?\s*(?:剪成|做成|命名为)?(?:《([^《》\n]+)》)?({EXPORT})')
NUMBER = re.compile(rf'(?:打开|选|剪|切|制作)?第?\s*(\d+|[一二三四五六七八九十])\s*(?:首|段)({EXPORT})')


def ordinal(s):
    if s.isdecimal():
        return int(s)
    digits='零一二三四五六七八九'
    if '十' in s:
        a,b=s.split('十')
        return (digits.index(a) if a else 1)*10+(digits.index(b) if b else 0)
    return digits.index(s)


INDEX = r'(?:\d+|[一二三四五六七八九]?十[一二三四五六七八九]?|[零一二三四五六七八九])'
TARGET = re.compile(rf'(?:第\s*({INDEX})\s*(?:首|段|个|条|号)|(?:编号|候选|#)\s*({INDEX})\s*(?:首|段|号)?|({INDEX})\s*(?:首|段))')
RECHECK = r'(?:重(?:新|来)?|再|再重新|从新|换个位置再?|再帮我)?(?:识别|识曲|复核|核实|核对|确认|查|听|检测)(?:一下|一遍|一次|下)?'
WRONG = r'(?:被?识别|认|搞|写|听|猜|标|判断|弄)?(?:错(?:误|了)?|不(?:对|准|正确)|有误|有问题)(?:了)?'


def short_recheck(text):
    """Accept a bare table ID only in an unambiguous song lookup, never a timestamp."""
    from . import candidate_commands as commands
    s=re.sub(r'\s+','',text).rstrip('。！!')
    s=re.sub(r'[,，]?(?:别动其[他它]的?|(?:不|别|不用|不要)(?:改切点|动切点|调整切点|精修|重新分段))$','',s)
    if len(s)>300 or commands.NEGATIVE.search(s):
        return
    # Do not strip digits from song names or join two space-separated IDs.
    if re.search(r'\d\s+\d',text):
        return
    action=rf'(?:{commands.TITLE})?{commands.RETRY}(?:的?{commands.TITLE}|歌曲|歌)?'
    prefix=r'(?:只|仅|帮我|麻烦|请|给我|把|将|对|就|先)*'
    number=r'(?:第|编号|候选|#)?(\d{1,6})(?:号|段|首)?'
    match=(re.fullmatch(rf'{prefix}{number}(?:的|这首歌?|这段)?[,，、]?{prefix}{action}[吧呀啊]?',s)
           or re.fullmatch(rf'{prefix}{action}[,，、]?{number}(?:的?{commands.TITLE}|这首歌?|这段)?[吧呀啊]?',s))
    if match and (commands.RECHECK_HINT.search(s) or re.search('再查|换个位置再?查|重新查|辨认',s)):
        return ordinal(match[1]),'retry',''


def title_request(text, *, follow=False):
    """Bind explicit candidate numbers locally before planning or applying any filters."""
    s=text.strip().rstrip('。！!').strip()
    targets=list(TARGET.finditer(s))
    number=None
    if targets:
        m=targets[0]
        number=ordinal(next(v for v in m.groups() if v))
        rest=s[:m.start()]+s[m.end():]
    elif follow:
        rest=s
    else:
        return None
    rest=re.sub(r'^(?:请|麻烦|帮我|给我|你|把|对|只|就|将|这首歌?|这一首|它|这段|那首|[,，、\s])+','',rest)
    compact=re.sub(r'[\s，,。！!]','',rest)
    if not compact:
        return None
    scope=(number,'clarify','')
    if len(targets)>1 or re.search(rf'{INDEX}\s*[、,，和及]\s*第?\s*{INDEX}',s):
        return (None,'multiple','') if re.search('识别|歌名|识曲|重查|复核',compact) else None
    if re.search(r'不要|(?<!识)别(?:再|重|查|识别|复核)|先别|取消|不用|无需|先不|不想|暂不|不重新|不识别|算了|停止|是否|能否|如何|为什么|怎么|[？?]|吗$',s):
        if re.search('识别|歌名|识曲|复核|重查|改成|改为|更正',compact):
            return (number,'info','')
        return None
    # A supplied title is a user correction, never evidence from an audio service.
    correction=re.sub(r'[，,]\s*(?:不是|结果识别(?:成|是)|识别成了)[^，,。]+$','',rest)
    change=re.fullmatch(r'(?:的?歌名|的?曲名|的?歌)?\s*(?:不是[^，,。]{1,80}[，,]\s*|(?:歌名)?识别错了[，,]\s*)?'
                        r'(?:我?听(?:着|到|起来)?(?:应该)?是|我觉得是|应该是|其实是|改(?:成|为)|更正为|叫做?|是|[：:])\s*'
                        r'(?:《([^《》\n]{1,80})》|([^《》\n,，。！？?]{1,80}))',correction)
    if change:
        title=(change[1] or change[2]).strip()
        if title and not re.search('什么|哪首|不对|识别|复核|重查|错了|不确定|不是',title):
            return number,'correct',title
    if (number is not None and re.search('重新识别|重查|重新识曲|再识别',compact)
            and not re.search('待核|未核实|全部|所有|其他|跳过|除了|歌词|不重|不再|别识别|别复核',compact)):
        return number,'retry',''
    stripped=re.sub(r'我想|我需要|可以|歌曲名|歌名|曲名|歌曲|这首歌|名字|的|一下|帮我|请|给我|这段|这首|^歌|歌$','',compact)
    if re.fullmatch(rf'(?:{WRONG})?{RECHECK}(?:一遍|下|一次)?|{WRONG}',stripped):
        return number,'retry',''
    if re.search('识别|歌名|曲名|识曲|重查|复核|认错|不对|不是',compact):
        return scope
    return None


def candidate_action(text):
    compact=re.sub(r'\s+','',text).rstrip('。！!').replace('ai','AI').replace('Ai','AI')
    if compact in ACTIONS:
        return ACTIONS[compact],None
    number=rf'第?({INDEX})(?:首|段|号|条)?(?:歌曲|歌|候选)?'
    move=re.fullmatch(rf'(?:把|将)?{number}的?(开头|起点|开始|结尾|终点|结束)(提前|往前|延后|推迟|往后)(半|\d{{1,4}}(?:\.\d{{1,3}})?)秒',compact)
    if move:
        delta=500 if move[4]=='半' else c.parse_time(move[4])
        return 'shift_candidate',(ordinal(move[1]),move[2] in ('结尾','终点','结束'),
                                 -delta if move[3] in ('提前','往前') else delta)
    for pattern,action in ((r'(?:打开|编辑|调整|修改|精调)(?:一下)?','adjust_candidate'),
                           (r'(?:试听|听听|播放|听一下)(?:一下)?','audition')):
        m=re.fullmatch(rf'{pattern}{number}(?:的?(?:切点|时间轴|调整窗口))?',compact)
        if m and (action!='adjust_candidate' or not compact.startswith('打开') or compact.endswith(('切点','时间轴','调整窗口'))):
            return action,ordinal(m[1])
    m=re.fullmatch(rf'{number}(?:试听|听听)(?:一下)?',compact)
    if m:
        return 'audition',ordinal(m[1])
    m=re.fullmatch(rf'(?:把)?{number}(?:的)?(?:调整切点|调整时间轴|改切点|调整一下|打开调整窗口)',compact)
    if m:
        return 'adjust_candidate',ordinal(m[1])
    m=re.fullmatch(r'(?:用)?(?:AI)?复听(?:一下)?(.+?)|(.+?)(?:用)?(?:AI)?复听(?:一下)?',compact)
    if m:
        values=m[1] or m[2]
        if values in ('勾选的','勾选','选中的','我选的','勾选的片段','勾选的歌曲','选中歌曲','选中片段'):
            return 'listen_selected',None
        if re.fullmatch(rf'第?{INDEX}(?:首|段)?(?:[、,，和及]第?{INDEX}(?:首|段)?)*(?:歌|歌曲)?',values):
            return 'listen',list(dict.fromkeys(ordinal(x) for x in re.findall(INDEX,values)))
    m=re.fullmatch(r'(?:把)?(.+?)合并(?:成一首歌?)?|合并(?:一下)?(.+?)(?:为一首歌?|成一首歌?)?',compact)
    if m:
        values=m[1] or m[2]
        if values in ('勾选','勾选的','勾选的片段','选中的片段','选中片段','勾选的歌曲'):
            return 'join_parts',None
        if re.fullmatch(rf'第?{INDEX}(?:首|段)?(?:[、,，和及]第?{INDEX}(?:首|段)?)+',values):
            return 'join_parts',list(dict.fromkeys(ordinal(x) for x in re.findall(INDEX,values)))
    return None


def parse(text):
    """Full matches only. A question or a negation must never run an embedded command."""
    s = re.sub(r'^(?:请帮我|麻烦帮我|请|帮我)\s*', '', text.strip(), count=1)
    folder=re.fullmatch(r'(?:添加|导入)(?:录播)?文件夹[：:\s]*([^\r\n]+)',s)
    if folder:return 'recording_folder',folder[1].strip()
    credit=re.sub(r'\s+','',s).rstrip('。！!？?')
    if re.fullmatch(r'(?:这首歌?|当前歌曲)?的?原唱(?:是|叫)?谁(?:啊|呢)?',credit):
        return 'lookup_credit','read'
    if re.fullmatch(r'(?:怎么|如何)(?:查|查询|找|核实)原唱',credit):
        return 'credit_help',None
    if re.fullmatch(r'(?:给我|帮忙)?(?:重新|再|自动|联网)?(?:查一查|查找|查询|查|找|补查|核实|核对|复核|识别|补齐|补全)'
                    r'(?:一下|下|一遍)?(?:这首歌曲?|这首|当前歌曲|当前单曲)?的?原唱(?:歌手)?(?:是谁|一下|并填入投稿资料)?',credit):
        return 'lookup_credit',None
    if re.fullmatch(r'(?:去|在)?(?:B站)?(?:稿件管理里?)?(?:帮我)?(?:查一下|查查|查询|查下|查|看看|搜一下|搜索|搜|核验|检查)?'
                    r'(?:本场|全部|这首歌?|当前单曲|稿件)?(?:是否|有没有)?(?:投稿|上传|发布|审核)(?:状态|进度|结果|情况|成功了?吗?|通过了?吗?|了吗|了没)',credit):
        return 'submission',None
    if s in ('查看制作','查看导出','查看投稿'):
        return 'progress',None
    if s.rstrip('。！!') in ACTIONS:
        return ACTIONS[s.rstrip('。！!')], None
    if re.fullmatch(r'(?:看一下|查看|看看|查一下)?(?:现在|当前|这场|本场|这首歌?|整个)?(?:项目|录播|歌切|制作|整体|全部)?'
                    r'(?:进度(?:如何|怎么样|到哪了|到哪一步了|总览)?|做(?:到哪(?:一?步)?了|完几首了|了几首)|还差什么|卡在哪了)'
                    r'[呢啊]?[。？！?!]*', re.sub(r'\s+','',s)):
        return 'progress', None
    if re.fullmatch(r'(?:那|新手|现在|接下来|然后)?我?(?:不知道|不清楚|不懂)?(?:该|要|应该)?'
                    r'(?:下一步(?:该|要|应该)?(?:怎么做|做什么|干什么|怎么办|点什么|点哪里|点哪个|怎么操作|怎么走|是什么)?'
                    r'|怎么下一步|怎么用|怎么开始|怎么继续|怎么操作|怎么做|做什么|使用流程|新手教程|新手指引)'
                    r'(?:呢|啊)?[。？?!！]*',re.sub(r'\s+','',s)):
        return 'walkthrough',None
    if re.fullmatch(r'(?:用)?(?:AI|智能|自动)?(?:重新|调整|校正|修正)?(?:人物)?取景(?:一下)?|(?:人物|主播|人脸)(?:取景)?(?:歪了|偏了|居中|没居中)',re.sub(r'\s+','',s).rstrip('。！!'),re.I):
        return 'reframe',None
    if s.rstrip('。！!') in ('添加主播','新建主播'):
        return 'people','new'
    if re.fullmatch(r'(?:原唱|主播|演唱者|歌名|标题)(?:是|叫)?(?:谁|什么)[？?]?', s):
        return 'status', None
    speech = r'(?:(?:这首歌|歌曲|唱歌|演唱|歌唱|歌|曲)(?:的)?(?:过程中|中间|中途|中|里)?|中间|中途)?的?(?:说话(?:的声音|声音|声)?|聊天(?:声)?|插话|讲话声?)'
    verb = r'(?:消除|消掉|去掉|去除|清除|处理|移除|清理|删掉)(?:一下)?'
    if re.fullmatch(rf'(?:要|给我|麻烦)?(?:自动)?(?:{verb}{speech}|把?{speech}(?:自动)?{verb})(?:吧|掉)?',
                    re.sub(r'\s+', '', s).rstrip('。！!')):
        return 'repair_speech', None
    compact=re.sub(r'\s+','',s).rstrip('。！!').upper()
    scope=rf'(?:第?{INDEX}(?:首|号|段)?|这首歌?|当前歌曲|整场录播|整场|整个录播)'
    yue=r'(?:用|按|使用)?(?:粤语|廣東話|广东话|粵語)'
    verb=r'(?:重新转写|转写|重查|重新识曲|重新识别歌名)(?:一下)?'
    m=re.fullmatch(rf'(?:把|给)?({scope})?{yue}({verb})({scope})?',compact)
    if m and not (m[1] and m[3]):
        target=m[1] or m[3] or '这首'
        if target.startswith('整'):
            return ('yue_recording',None) if '转写' in m[2] else ('yue_help',None)
        n=re.fullmatch(rf'第?({INDEX})(?:首|号|段)?',target)
        return ('yue_transcribe' if '转写' in m[2] else 'yue_retry',ordinal(n[1]) if n else None)
    if re.search('粤语|广东话|粵語|廣東話',compact) and re.search('转写|重查|重新识曲',compact):
        return 'yue_help',None
    built = r'(?:已(?:经)?建(?:好|立|立好)?|已有|现有)的?(?:单曲|歌曲)?项目'
    if re.fullmatch(rf'(?:(?:批量|全部|一键)?(?:做|制作|继续做|开始)?{built}的?'
                    rf'|(?:把|给|对)?{built}(?:都|全部|批量)(?:做成|做|制作|进行)?'
                    rf'|批量(?:做|制作)?)(?:自动)?(?:歌切|切歌)(?:一下|吧)?',compact):
        return 'cut_projects',None
    if re.fullmatch(r'(?:查看|显示|看看|看一下|打开|展示)?(?:一下)?(?:本曲|这首歌)?的?投稿(?:资料|信息|内容|预览)',compact):
        return 'materials',None
    history=re.fullmatch(r'(?:播放|预览)历史(成片|正片|小样)(?:第?([0-9]{1,5})版?)?',compact)
    if history:
        return 'play_history',('sample' if history[1]=='小样' else 'video',int(history[2] or 1))
    restore=re.fullmatch(r'(?:恢复到?|切回|换回|回到)(.+)',compact)
    if restore:
        modes={k.replace(' ',''):k for k in c.VIDEO_GUIDES}
        modes.update(PV=c.PV,MV=c.MV,OP=c.OP,多图插画=c.PV)
        if restore[1] in modes:
            return 'restore_mode',modes[restore[1]]
    specific=candidate_action(s)
    if specific:
        return specific
    from . import candidate_commands
    scoped=candidate_commands.parse(s)
    if scoped:
        return 'candidate_scope',scoped
    target = short_recheck(s) or title_request(s)
    if target:
        return 'title_target',target
    m = re.fullmatch(r'(' + '|'.join(FIELDS) + r')\s*(?:[:：=]|改为|设为|是|叫|\s)\s*(.+)', s)
    if m and m[2].strip():
        return 'set', (FIELDS[m[1]], m[2].strip())
    if s in c.STATEMENTS[1:]:
        return 'set', ('statement', s)
    s = s.rstrip('。！!')
    pending = r'(?:还?没(?:有)?核实|未核实|未确认|待核实?|待确认|不确定)'
    if re.fullmatch(rf'(?:只)?(?:重新识别|重识别|再识别|重新识曲|复核|重查)(?:一下|一次)?'
                    rf'(?:所有|全部)?(?:{pending}的?歌名|歌名{pending})(?:的?(?:片段|段落|歌曲))?',
                    re.sub(r'\s+','',s)):
        return 'retry_titles', None
    if re.fullmatch(r'(?:从(?:这场|这段)?录播(?:中|里)?)?(?:挑选?|选|推荐)(?:出|一下|几首|一挑|一选)?'
                    r'(?:适合(?:做)?歌切的)?歌(?:曲)?(?:[，, ]*(?:并|再|然后)?(?:给我选|让我选|让我挑)(?:择)?(?:一下)?'
                    r'(?:[，, ]*(?:再|然后)?建(?:好|立)?(?:左侧)?项目)?)?',s):
        return 'pick', None
    m = re.fullmatch(r'(?:选|用|采用)(?:第)?\s*(\d+)\s*(?:个|条)?标题', s)
    if m:
        return 'title_choice', int(m[1])
    m = NUMBER.fullmatch(s)
    if m:
        return 'candidate', (ordinal(m[1]), bool(m[2]))
    join = re.fullmatch(r'(?:合并|拼接)(.+?)(?:为一首歌|为一首)?',s)
    if join:
        picks = parse_selection('选'+join[1])
        if picks and len(picks)>1:
            return 'join_parts',picks
    selected = parse_selection(s)
    if selected:
        return 'build', selected
    m = RANGE.fullmatch(s)
    if m:
        return 'cut', (c.parse_time(m[1]), c.parse_time(m[2]), (m[3] or '').strip(), bool(m[4]))
    return None


def project_name(t):
    if not t:
        return '新对话'
    if t.get('project_name'):
        return t['project_name']
    if t['kind'] == 'recording':
        return re.sub(r'^录制-\d+-20\d{6}-\d{6}-\d{3}-', '', Path(t['source']).stem)
    return c.clip_name(t) + (' · '+t['version_label'] if t.get('version_label') else '')


def span(t):
    return f"{c.clock(t['start']).removesuffix('.000')} – {c.clock(t['end']).removesuffix('.000')}"


def missing(t):
    fields = [('artist','主播'), ('song','歌名'), ('original','原唱'), ('video','成片'),
              ('title','标题'), ('cover','封面')]
    items = [label for k,label in fields if not t[k]]
    if t['statement'] not in c.STATEMENTS[1:]:
        items.append('创作声明')
    return items


def materials(t, cfg):
    """Read the current form and any matching preflight without initiating an upload."""
    if t['kind']=='recording':
        return '请先在左侧选一首已建单曲，再查看「投稿资料」。'
    from . import next_steps
    active=t['state'] in c.ACTIVE
    checked=active or next_steps.checked(t,cfg)
    check=(t.get('check') or {}) if checked else {}
    data={**c.posting_preview(t,cfg),**check}
    def file_label(key):
        path=data.get(key) or t[key]
        if not path:return '未选择'
        return Path(path).name+('' if Path(path).is_file() else '（找不到文件）')
    missing_fields=missing(t)
    if active or (checked and t['state'] in ('待人工发布','已登记发布','待处理')):
        status=(t.get('manager_status') or t['state']) if c.has_draft(t) else t['state']
        if t['state']=='已登记发布' and t.get('bv'):status+=' · '+t['bv']
    elif checked:
        status='预检通过，尚未上传'
    elif missing_fields:
        status='待补 · '+'、'.join(missing_fields)
    else:
        status='上次预检已失效，需重新预检' if t.get('check') else '待预检'
    original=data.get('original_singer') or t['original'] or '待核'
    if t.get('original_source') and t['original'] and original==t['original']:
        original+='（'+t['original_source']+'）'
    statement=data.get('creation_statement') or t['statement']
    if statement==c.STATEMENTS[0]:statement='待选择'
    tags=data.get('tags') or []
    lines=['## 投稿资料 · '+(data.get('song') or t['song'] or '未命名单曲'),
           '> '+status, '### 标题',data.get('title') or t['title'] or '待填写',
           '### 简介',data.get('description') or '未填写',
           '### 标签','，'.join(tags) or '未填写',
           '### 投稿设置',
           '- **演唱**　'+(c.byline(t) or '未选择')+'　·　**原唱**　'+original,
           '- **分区**　'+(data.get('category') or '未选择')+'　·　**合集**　'+(data.get('collection') or '不选合集'),
           '- **活动**　'+(data.get('activity') or '不参加')+'　·　**创作声明**　'+statement,
           '- **成片**　'+file_label('video'),
           '- **封面**　'+file_label('cover')+('　'+check['封面尺寸'] if check.get('封面尺寸') else '')]
    audio=check.get('audio') or {}
    spec='　·　'.join(str(audio[k])+unit for k,unit in [('codec_name',''),('sample_rate',' Hz'),
                     ('bits_per_raw_sample',' bit')] if audio.get(k))
    lines.append('- **Hi-Res**　'+('开启' if data.get('hires_enabled',True) else '关闭')+('　·　'+spec if spec else ''))
    if check.get('提示'):lines.append('! '+check['提示'])
    if check.get('hires_flac') is False and data.get('hires_enabled',True):
        lines.append('! 音轨不符合 48 kHz / 24-bit FLAC 预设。')
    if not active:
        if len(tags)+bool(data.get('activity'))>10:
            lines.append('! 标签和活动合计超过 10 个，请删减。')
        if not t['original']:lines.append('> 原唱尚未确定。发送「查原唱」自动核对，或发「原唱：歌手名」手动填写。')
        if not t['title']:lines.append('> '+('发送「查看候选标题」选用已有标题。' if t.get('titles') else '可发送「生成标题」。'))
        if c.has_draft(t):lines.append('> 已在 B 站提交？点「查投稿状态」查询稿件管理。')
        if not missing_fields and not checked:lines.append('> 可发送「投稿预检」检查文件和音轨。')
    return '\n'.join(lines)


def title_choices(t):
    rows = ['## 投稿标题']
    for i,title in enumerate(t['titles'],1):
        prefix,sep,hook=title.partition('｜')
        rows.append(f'**{i:02}**　{prefix}'+(sep+'**'+hook+'**' if sep else ''))
    if t['titles']==[providers.title_prefix(t)]:
        rows.append('> 当前为基础标题。可以先自动对词，或在备注中补充听感。')
    else:
        rows.append('> 发送「用第1个标题」选用，或说「换一批标题」。')
    return '\n'.join(rows)


def summary(t):
    if not t:
        return '先导入一场录播，或选择已有成品目录。'
    if t['kind'] == 'recording':
        return f"录播时长 {c.clock(t['duration'])}，共 {len(t['candidates'])} 段候选。\n" + (
            '输入“候选歌曲”试听勾选，或说“选 1、3 建项目”。' if t['candidates'] else
            '可以自动选曲，也可以输入“剪 01:20 到 04:30《歌名》”。')
    info = [f"{t['state']}  ·  {c.byline(t) or '待选主播'}  ·  {c.clip_name(t)}"]
    if t['kind'] == 'clip':
        info.append(span(t) + '  ·  ' + t['video_mode'])
        if t.get('render_history') and not t.get('video'):
            info.append('已保留旧版本，发送「查看历史成片」可回看。')
    if t['original']:
        info.append('原唱  '+t['original'])
    if t['title']:
        info.append('标题  '+t['title'])
    if t['state'] in (*c.ACTIVE,'待人工发布','已登记发布') or c.has_draft(t):
        info.append(t['message'] or '可点「查投稿状态」核对稿件管理。')
    else:
        items = missing(t)
        info.append('投稿还缺' + '、'.join(items) if items else
                    '资料已齐，可以上传并填稿。' if t.get('check') else '资料已齐，可以做投稿预检。')
    return '\n'.join(info)


def candidates(t):
    if not t['candidates']:
        return '还没有歌曲候选，可以先自动选曲，或直接告诉我起止时间。'
    lines = [f"找到 {len(t['candidates'])} 段。勾选后建立项目，或回复“选 1、3 建项目”。"]
    for i, item in enumerate(t['candidates'], 1):
        lines.append(f"{i:02}    {item['song'] or '待识曲'}    {span(item)}    {item.get('verdict','待试听')}")
    return '\n'.join(lines)


HELP = """导入录播后可以说
青绿色下划线可直接打开，金色下划线先填入输入框，发送后执行。
自动歌切　·　分段、识曲补查、复核，选歌后建项目并准备小样
做已建项目歌切　·　在录播下批量补齐已有单曲的小样和封面
智能精修　·　合并第1、2段　·　撤销智能精修
帮我挑歌，让我选　·　选第 1、3 首建项目
06重新识曲　·　第二首重新识别歌名　·　第2首改成《正确歌名》
第2首用粤语转写　·　用粤语重查这首　·　整场用粤语转写
重新识别未核实歌名片段
试听第2首　·　双击歌曲展开底部波形　·　第2首开头提前2秒　·　撤销调整
勾选推荐　·　勾选第2、4首　·　清空勾选　·　勾选后发送“建立项目”
勾选的歌名重新识别　·　查看刚才那几首
查看疑点　·　查看勾选的歌曲
合并勾选片段　·　全部候选　·　录播选曲
自动选曲　·　本地分段　·　精修分段　·　第 1 首并导出
剪 01:20 到 04:30《歌名》并导出
说“做歌切并发布视频”可以从当前步骤继续制作和准备投稿。

单曲可以说
自动歌切　·　先看封面和形式，再说「确认制作」或「取消方案」
换一个形式　·　改成多图 PV　·　封面调暖一点　·　有哪些形式
调整切点　·　生成标题　·　查看封面　·　投稿资料
微调歌词　·　播放小样　·　查看图片　·　导出正片
消除说话声　·　播放修复音轨（原录播保留）　·　成片设置
自主制作歌切　·　规划歌切形式　·　查看分镜　·　补画分镜
直播原画不加精彩前置。其他形式可说「自动判断精彩前置」「开启精彩前置」「关闭精彩前置」「调整精彩前置」。
已导出后可说「换一段前置」先做小样，或「重做成片」回到制作阶段。旧文件保留在历史版本。
查看图片　·　这张调亮一点　·　撤销改图　·　自动对词
主播：示例主播　·　查原唱　·　重新核实原唱　·　原唱：歌手名　·　歌名：曲名
制作小样　·　原画导出　·　播放成片　·　查看历史成片　·　恢复多图插画 PV
生成标题　·　用第 1 个标题　·　选择封面

准备发布时可以说
投稿资料　·　创作声明　·　投稿预检　·　上传并填稿
发送「上传并填稿」上传一次。再次发送会新开一页，最后由你在 B 站网页发布。
在「设置」中可允许自动调用付费服务。发送「恢复逐次确认」即可关闭。"""


def suggest(cfg, t, text, previous):
    """Only text supplied in chat and a small non-file project summary leave the machine."""
    payload = {'本次请求': text, '近期用户消息': previous}
    if t:
        payload['项目'] = dict(类型=t['kind'], 主播=c.byline(t), 歌名=t['song'], 状态=t['state'],
                              候选数=len(t['candidates']), 待补=missing(t), 形式=t['video_mode'])
    guide = ('你是声帧的歌切助手。理解本次请求，历史仅用于消歧。返回 {"command":"单条指令","answer":""}。'
             '只在用户明确要求操作时给出指令。若为咨询、否定、缺少信息或无法完成，command 留空，answer 简短说明。多项内容用 Markdown 列表，关键结论用双星号加粗。'
             '禁止声称已执行任务、已发布或虚构素材。最终发布由用户手动完成。可用指令为'
             + '、'.join(ACTIONS) + '。只重查待核或空白歌名时用“重新识别未核实歌名片段”，不要重新选曲。'
             '请求挑歌或推荐歌曲时用“挑歌”，让用户自己选。只按用户明确给出的编号用“选1、3建项目”。'
             '还可以给出 剪 01:20 到 04:30《歌名》并导出、第1首并导出、用第1个标题，'
             '其中歌名和并导出可省略。字段修改用 字段：值，可用字段为' + '、'.join(FIELDS) +
             '。不得猜测切点、原唱、创作声明。')
    result = providers.chat(cfg, guide, payload)
    cmd = result.get('command')
    if isinstance(cmd, str) and cmd.strip():
        if len(cmd) > 500 or not parse(cmd):
            raise ValueError('没有匹配到可执行的操作，请换个说法或输入“帮助”。')
        return cmd.strip(), ''
    answer = result.get('answer')
    return '', answer[:2000] if isinstance(answer, str) and answer.strip() else '请再描述一下想做的歌切。'
