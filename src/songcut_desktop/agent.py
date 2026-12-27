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

    def add(self, project, role, body):
        with self.conn:
            self.conn.execute('insert into agent_chat(project,role,body) values(?,?,?)',
                              (project, role, body))

    def recent(self, project, limit=60):
        return self.conn.execute('select role,body from agent_chat where project=? '
                                 'order by seq desc limit ?', (project, limit)).fetchall()[::-1]


ACTIONS = {
    '导入录播': 'import', '新建项目': 'import', '导入成品': 'product', '导入已有成品': 'product',
    '帮助': 'help', '你能做什么': 'help', '项目工具': 'editor', '剪辑工具': 'editor',
    '录播选曲': 'editor', '切点与正片': 'editor', '标题与封面': 'art',
    '设置': 'settings', '主播管理': 'people', '项目进度': 'status', '进度': 'status',
    '下一步': 'status', '打开目录': 'folder', '重命名项目': 'rename',
    '自动选曲': 'scan', '综合选曲': 'scan', '识别歌曲': 'scan',
    '自动歌切':'autocut', '自动切歌':'autocut', '一键歌切':'autocut',
    '精修分段':'refine', '本地精修分段':'refine', '精修切点':'refine',
    '智能精修':'polish', '一键智能精修':'polish', '自主精修':'polish', '复听并精修':'polish',
    '撤销智能精修':'undo_polish', '撤销合并':'undo_polish', '合并勾选片段':'join_parts',
    '处理插话':'repair_speech', '去除插话':'repair_speech', '消除中途说话':'repair_speech',
    '去除说话声':'repair_speech', '剪掉中间聊天':'repair_speech',
    'CED 分段':'refine', 'CED分段':'refine', 'ced分段':'refine', 'CED 复查':'refine',
    '重新识别未核实歌名片段': 'retry_titles', '复核待定歌名': 'retry_titles',
    'AI 复听': 'listen', 'AI复听': 'listen', '复听候选': 'listen', '复听疑点': 'listen_issues',
    '查看疑点': 'review_issues', '复听推荐': 'review_clean', '查看复听结果': 'reviewed',
    '挑歌': 'pick', '选歌': 'pick', '推荐歌曲': 'pick', '挑选歌曲': 'pick',
    '自动挑歌': 'pick', '智能选歌': 'pick', '帮我选歌': 'pick',
    '本地分段': 'local_scan', '候选歌曲': 'candidates', '查看候选': 'candidates',
    '一键建曲': 'batch', '建立项目': 'batch', '确认建曲': 'batch', '返回录播': 'parent', '选择主播': 'artist',
    '制作小样': 'sample', '生成小样': 'sample', '播放小样': 'play_sample',
    '导出正片': 'export', '导出视频': 'export', '导出': 'export', '制作歌切': 'make',
    '做歌切': 'make', '原画导出': 'raw', '播放成片': 'play', '预览成片': 'play',
    '生成背景': 'background', '一键对歌词': 'lyrics', '对歌词': 'lyrics',
    '核对歌词时间轴':'review_lyrics', '校对歌词时间轴':'review_lyrics', '核对歌词':'review_lyrics',
    '换个封面':'replace_cover', '换封面':'replace_cover', '更换封面':'replace_cover', '重画封面':'redraw_cover',
    '规划歌切形式':'plan_video', '自主选形式':'plan_video', '查看歌切方案':'direction',
    '补画分镜':'draw_board', '查看分镜':'board', '自主制作歌切':'auto_clip',
    '自动判断精彩前置':'auto_intro', '判断精彩前置':'auto_intro', '自动精彩前置':'auto_intro',
    '开启精彩前置':'intro_on', '打开精彩前置':'intro_on', '加精彩前置':'intro_on',
    '关闭精彩前置':'intro_off', '不要精彩前置':'intro_off', '取消精彩前置':'intro_off',
    '调整精彩前置':'edit_intro', '精彩前置选段':'edit_intro', '查看精彩前置':'show_intro',
    '投稿资料': 'art', '生成标题': 'titles', '拟标题': 'titles', '本地标题': 'local_title',
    '生成封面': 'cover', '选择封面': 'pick_cover', '导入封面': 'pick_cover',
    '选择成片': 'pick_video', '查看封面': 'view_cover', '创作声明': 'statement',
    '另存投稿包': 'package', '投稿预检': 'check', '预检': 'check', '准备投稿': 'check',
    '投稿': 'publish', '上传并填稿': 'publish', '发布视频': 'publish', '发布到B站': 'publish',
    '发布': 'publish', '上传': 'publish', '投稿核验': 'draft', '核验原页': 'verify',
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
    if re.search(r'不要|别再|别重|别查|先别|取消|不用|无需|先不|不想|暂不|算了|停止|是否|能否|如何|为什么|怎么|[？?]|吗$',s):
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


def parse(text):
    """Full matches only. A question or a negation must never run an embedded command."""
    s = re.sub(r'^(?:请帮我|麻烦帮我|请|帮我)\s*', '', text.strip(), count=1)
    if s.rstrip('。！!') in ACTIONS:
        return ACTIONS[s.rstrip('。！!')], None
    if re.fullmatch(r'(?:原唱|主播|演唱者|歌名|标题)(?:是|叫)?(?:谁|什么)[？?]?', s):
        return 'status', None
    target = title_request(s)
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
    if t['original']:
        info.append('原唱  '+t['original'])
    if t['title']:
        info.append('标题  '+t['title'])
    if t['locked']:
        info.append(t['bv'] or t['message'] or '已锁定，请核验原投稿页。')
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
自动歌切　·　分段、识曲补查、复核，选歌后建项目并准备小样
智能精修　·　合并第1、2段　·　撤销智能精修
帮我挑歌，让我选　·　选第 1、3 首建项目
第二首重新识别歌名　·　第2首改成《正确歌名》
重新识别未核实歌名片段
勾选候选后发送“AI 复听”　·　查看疑点　·　复听推荐
自动选曲　·　本地分段　·　精修分段　·　第 1 首并导出
剪 01:20 到 04:30《歌名》并导出
说“做歌切并发布视频”可以从当前步骤继续制作和准备投稿。

单曲可以说
处理插话（先对比试听，再另建副本）
自主制作歌切　·　规划歌切形式　·　查看分镜　·　补画分镜
自动判断精彩前置　·　开启精彩前置　·　关闭精彩前置　·　调整精彩前置
换个封面　·　核对歌词时间轴
主播：示例主播　·　原唱：歌手名　·　歌名：曲名
制作小样　·　原画导出　·　播放成片
生成标题　·　用第 1 个标题　·　选择封面

准备发布时可以说
创作声明　·　投稿预检　·　发布视频
上传会先请你确认，最后由你在 B 站网页发布。"""


def suggest(cfg, t, text, previous):
    """Only text supplied in chat and a small non-file project summary leave the machine."""
    payload = {'本次请求': text, '近期用户消息': previous}
    if t:
        payload['项目'] = dict(类型=t['kind'], 主播=c.byline(t), 歌名=t['song'], 状态=t['state'],
                              候选数=len(t['candidates']), 待补=missing(t), 形式=t['video_mode'])
    guide = ('你是声帧的歌切助手。理解本次请求，历史仅用于消歧。返回 {"command":"单条指令","answer":""}。'
             '只在用户明确要求操作时给出指令。若为咨询、否定、缺少信息或无法完成，command 留空，answer 简短说明。'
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
