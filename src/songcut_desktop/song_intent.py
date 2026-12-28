"""Scoped language planning. A policy may compose tools, never supply row IDs."""
import re

from . import agent, candidate_commands as cc, core as c, providers, recognition


ORDER = re.compile(r'然后|顺便|接着|最后|之后|查完|查到的|查出来的|认出来的|没查到|成功的|并且|再把|再将|以及')
QUESTION = re.compile(r'怎么|为什么|为啥|依据|原因|凭什么|靠什么|能否|是否|[?？]|吗$|么$|只想知道|说说|解释|有多少|有几|有哪些|是哪些|哪几首|查过没')
LOOKUP = re.compile(r'识曲|识别|辨认|找找歌名|重找|查完|再核对|唱的是啥|换个地方|查查|查歌|查一下|重查|再查|复核|核实|换个位置|认一下|认一遍|认认|听出来|搜搜|搜一下|查一遍|弄清楚|搞清楚|查下')
MARK = re.compile(r'勾选|打个?[勾钩]|勾上|选上|勾起来|选中|只勾|打上[勾钩]|打对[勾钩]')
UNMARK = re.compile(r'取消勾选|去掉勾选|取消选中|取消打勾|去掉[勾钩]|去勾|反选掉|撤掉[勾钩]')
PENDING = re.compile(rf'{cc.PENDING}|不确定|没把握|失败|没成功|没查出|没找到|没结果|没对上|不靠谱|不准|没能|未查到|没认到')
VERIFIED = re.compile(r'识别成功|核实的|已核实|已确认|已经确认|已识别|有把握|查到的|查出来的|成功|认出来的|认出的|识别出来|确认的|能确定|有结果')
DENY = re.compile(r'不要|不用|无需|先别|先不|不想|暂不|不准|不许|不需要|不重新|不识别|不复听|停止|跳过|除了|排除|不再|不查|以外|之外|除去|别动|别查|别再|别重|不动|不改|还是精修|算了|取消识曲|别识曲|别识别|别核实|不识曲|别帮我|不处理|别处理|不用管|不去|(?<!识)别给')
AMBIGUOUS = re.compile(r'除了|以外|之外|除去|排除|剩下的|另一个|另外的|反过来|改成|改为|删除|删掉')
RELATIVE = re.compile(r'(?:下|后|上|前)一首')
EXPLICIT = re.compile(rf'(?:第|编号|#)?(?:\d+|{agent.INDEX}(?=首|段|号))(?:首|段|号)?(?:[、,，和及到至\-~～]{cc.NUMBER})*')
SCOPE = re.compile(rf'{cc.SCOPE_HINT.pattern}|当前行|正在听的|高亮行|点中的|当前列表|可见的|当前筛选|屏幕上|前一首|后一首|下一首|上一首|上一个|刚查的|刚识别的')
READ = ('show','explain')
PROMPT = """你是歌切工作台的选曲助手。只为当前 goal 编排最短操作，previous_goals 仅帮助理解指代。不要添加 show 或 explain 作为额外步骤。仅要求重查就只返回 retry。
目标编号已锁定，不可传编号、歌名、路径或新增目标。返回 JSON {"steps":["retry","pending_mark"],"where":"all"}。
steps 从 allowed 中按用户明确要求选取，最多三步。不要补充无关步骤。where 必须从 where_options 选择，仅代表开始前的筛选。all 代表锁定的全部目标，pending 待核，verified 已核实，issues 有疑点。没有明确筛选条件必须用 all。
show 查看资料，explain 解释已有识曲证据及疑点，retry 重新识别，listen 读已有疑点，audition 本地试听。
mark 勾选，unmark 取消勾选，build_only 只建项目，preview 建项目制作小样，join 合并。
先重查再按结果处理时 where 用 all，重查后的动作加 pending_ 或 verified_ 前缀，只处理本次仍待核或核实的行。
例：重新查一下，把没认出来的勾上 → {"steps":["retry","pending_mark"],"where":"all"}。
圈选的曲名换个地方再查 → {"steps":["retry"],"where":"all"}。仅查看上次已认出来的歌 → {"steps":["show"],"where":"verified"}。只重查没认出来的 → {"steps":["retry"],"where":"pending"}。
提问只读。无法表达、范围不明、重复操作或不在允许范围，返回 {"steps":[]}。绝不猜测已执行的结果。"""


def local_scope(host, text):
    """Resolve references using the current recording, independent of model output."""
    s=re.sub(r'(?<=\d)\s+(?=\d)','、',text)
    s=re.sub(r'\s+','',s).rstrip('。！!')
    if re.search(r'\d[:：.]\d',s):
        return None
    quoted=re.findall('《[^》]+》',s)
    if quoted:
        return quoted[0] if len(quoted)==1 and not EXPLICIT.search(s.replace(quoted[0],'')) else None
    # A count such as “这两首” is not a new row number.
    s=re.sub(rf'这(?:{agent.INDEX}|两)(?:首|段)','这几首',s)
    s=re.sub(r'(?<=\d)跟(?=\d)','和',s)
    relative=RELATIVE.search(s)
    if relative:
        if len(RELATIVE.findall(s))!=1 or EXPLICIT.search(s.replace(relative[0],'')):
            return None
        picker=host.chat.picker
        current=picker.songs.currentItem() if picker else None
        if not current:
            return None
        pos=picker.songs.indexOfTopLevelItem(current)+1
        return str(pos+(1 if relative[0] in ('下一首','后一首') else -1))
    ids=EXPLICIT.findall(s)
    if ids:
        return ids[0] if len(ids)==1 else None
    if re.search(r'(?:上次|刚才|刚刚|刚)(?:你)?(?:查|重查|复核|识别|识曲|认出)',s) and getattr(host,'last_lookup',None):
        return '最近识曲结果'
    for name in sorted({p['song'] for p in host.t['candidates'] if len(p.get('song',''))>=2},
                       key=len,reverse=True):
        if name in s and not SCOPE.search(s):
            return '《'+name+'》'
    found=SCOPE.search(s)
    if found:
        value=found[0]
        if value in ('打过勾的','选择的','圈选的','打了对勾的','选出来的','勾起来的'):
            return '勾选'
        if value in ('当前这首','当前行','高亮行','点中的','正在听的'):
            return '这首'
        if value in ('当前筛选','屏幕上'):
            return '当前列表'
        if value in ('上一个','刚查的','刚识别的'):
            return '刚才那几首'
        return value
    if re.search('候选|列表|全场|整场|所有|全部',s) and (PENDING.search(s) or VERIFIED.search(s) or '疑点' in s):
        return '当前列表'
    return None


def route(host,text,command):
    """Keep exact local commands fast. Resolve broader phrasing before whole-project planning."""
    if RELATIVE.search(text) and (not command or command[0] in ('title_target','candidate_scope','audition')):
        target=local_scope(host,text)
        if not target or DENY.search(text):
            return 'number_help',None
        if not QUESTION.search(text) and not ORDER.search(text):
            if LOOKUP.search(text) and not MARK.search(text):
                return 'title_target',(int(target),'retry','')
            if re.search('试听|听听|播放',text):
                return 'audition',int(target)
        return 'understand_scope',target
    if command and command[0]!='title_target':
        return command
    if command and command[1][1] in ('multiple','correct'):
        return command
    if not host.t.get('candidates') or len(text)>300:
        return command
    if command and command[1][1]=='retry' and not (ORDER.search(text) or MARK.search(text) or DENY.search(text)):
        return command
    if not command:
        direct=cc.contextual(host,text)
        if direct and direct[0]=='candidate_scope':
            return direct
    scope=local_scope(host,text)
    if not scope:
        if (command and command[0]=='title_target' and command[1][1]=='retry'
                or re.search(r'\d',text) and (MARK.search(text) or LOOKUP.search(text))):
            return 'number_help',None
        return command
    if AMBIGUOUS.search(text) or (DENY.search(text) and not QUESTION.search(text)):
        return ('number_help',None)
    if re.search('怎么|为啥|为什么|依据|原因|凭什么|解释',text) and (cc.RECHECK_HINT.search(text) or re.search('依据|原因|疑点|认出来|待核|插话',text)):
        return 'candidate_scope',cc.Request(scope,('explain',))
    if command and command[1][1]=='info' and not (PENDING.search(text) or VERIFIED.search(text)):
        return command
    if not command and not (SCOPE.search(text) or LOOKUP.search(text) or
            re.search('歌名|曲名|什么歌|候选|勾|打钩|试听|疑点|合并|项目|小样|播放|唱的|原唱|有没有|看看|查询|听听',text)):
        return None
    if re.search(r'[,，、]?\d+[:：.]\d|一首歌的第|歌词时间|第\d+秒',text):
        return 'number_help',None
    return 'understand_scope',scope


def allowed_tools(goal, count):
    allowed=list(READ)
    if QUESTION.search(goal) or DENY.search(goal):
        return allowed
    action=VERIFIED.sub('',PENDING.sub('',goal))
    if LOOKUP.search(action):
        allowed.append('retry')
    if '复听' in goal or '疑点' in goal:
        allowed.append('listen')
    if count==1 and re.search('试听|播放|听听|放一下',goal):
        allowed.append('audition')
    if UNMARK.search(goal):
        allowed.append('unmark')
    elif MARK.search(re.sub(r'(?:我|已|刚才|当前)?(?:勾选|选中|打勾|勾上)(?:的|里|中|里面|这几首|那几首)','',goal)):
        allowed.append('mark')
    if re.search(r'建.{0,4}项目|建项|建成单曲|创建单曲',goal):
        allowed.append('build_only')
    if re.search(r'(?:出|做|制作|生成).{0,4}小样',goal):
        allowed.append('preview')
    if count>=2 and re.search('合并|拼成一首|拼在一起',goal):
        allowed.append('join')
    if 'retry' in allowed:
        for prefix,condition in (('verified_',VERIFIED.search(PENDING.sub('',goal))),('pending_',PENDING.search(goal))):
            if not condition:
                continue
            allowed.extend(prefix+op for op in tuple(allowed) if op in (*READ,'mark','unmark','listen','build_only'))
    return allowed


def where_options(goal):
    result=['all']
    if PENDING.search(goal):
        result.append('pending')
    if VERIFIED.search(PENDING.sub('',goal)):
        result.append('verified')
    if re.search('疑点|问题|插话|异常',goal):
        result.append('issues')
    return result


def validate(answer,allowed,goal):
    """Reject the entire proposed sequence on unknown fields or ungrounded actions."""
    if not isinstance(answer,dict) or set(answer)-{'steps','where','pending_only'}:
        return
    if type(answer.get('pending_only',False)) is not bool or ('pending_only' in answer and 'where' in answer):
        return
    where=answer.get('where','pending' if answer.get('pending_only') else 'all')
    steps=answer.get('steps')
    if (where not in where_options(goal) or not isinstance(steps,list)
            or not 1<=len(steps)<=3 or not all(isinstance(op,str) and op in allowed for op in steps)):
        return
    if len(set(steps))!=len(steps) or 'retry' in steps[1:]:
        return
    # A redundant read is safe to omit. All actual operations are still checked.
    if len(steps)>1 and steps[0]=='show':
        steps=steps[1:]
    if any(op not in ('retry','listen','mark','unmark') for op in steps[:-1]):
        return
    for op in steps:
        if '_' in op and op!='build_only' and steps[0]!='retry':
            return
    # Result filters cannot be silently moved before recognition, or vice versa.
    if any(op.startswith(('verified_','pending_')) for op in steps):
        if len(steps)!=2 or steps[0]!='retry':
            return
    if 'retry' in allowed and any(op not in READ for op in steps) and 'retry' not in steps:
        return
    if 'retry' in steps and len(steps)>1 and where!='all':
        condition=PENDING.search(goal) if where=='pending' else VERIFIED.search(goal)
        lookup=LOOKUP.search(goal)
        if lookup and condition and lookup.start()<condition.start():
            return
    if where=='all' and any(op not in READ for op in steps):
        if ('疑点' in goal or '有问题的' in goal) and any(op in ('mark','unmark','build_only','preview') for op in steps):
            return
        if PENDING.search(goal) and not any(op.startswith('pending_') for op in steps):
            return
        if VERIFIED.search(PENDING.sub('',goal)) and not any(op.startswith('verified_') for op in steps):
            return
    return tuple(steps),where


def understand(host,value):
    """Plan once, then evaluate result-dependent steps locally against actual outcomes."""
    picker=host.chat.picker
    root=host.t
    goal=host.request_goal
    picks=cc.resolve(host,cc.Request(value,()))
    amount=re.search(rf'这({agent.INDEX}|两)(?:首|段)',goal)
    if amount and amount[1]!='一' and agent.ordinal(amount[1].replace('两','二'))!=len(picks):
        host.reply='候选数与指定数量不符，请核对勾选。'
        return
    if not host.chat.authorize_planning():
        return
    def state():
        return (host.candidate_intervals(),c.encode(root['candidates']),tuple(picker.selected()) if picker else (),
                tuple(sorted(host.existing())),tuple(sorted(picker.visible_numbers)) if picker else ())
    snapshot=state()
    allowed=allowed_tools(goal,len(picks))
    current=picker.songs.currentItem() if picker else None
    payload=dict(goal=goal,allowed=allowed,where_options=where_options(goal),目标编号=picks,
                 已勾选编号=list(snapshot[2]),候选数=len(snapshot[0]),
                 当前行=picker.songs.indexOfTopLevelItem(current)+1 if current else None,
                 previous_goals=host.chat.previous_goals(goal))
    if len(payload['where_options'])>1:
        payload['目标中待核']=cc.filtered(host,picks,'pending')
    def done(answer):
        if (host.t is not root or root['locked'] or host.chat.picker is not picker or state()!=snapshot
                or cc.resolve(host,cc.Request(value,()))!=picks):
            raise ValueError('歌单或操作范围已变化，未执行。请按当前列表重新指定。')
        plan=validate(answer,allowed,goal)
        if not plan:
            host.reply=f'已定位第 {cc.format_numbers(picks)} 首，操作或条件不明确，未执行。请说明要查看、重查还是勾选。'
            return
        steps,where=plan
        targets=cc.filtered(host,picks,where)
        if not targets:
            host.reply='指定范围中没有符合条件的歌曲，未执行。'
            return
        if steps==('retry',) and len(targets)==1:
            return host.execute('title_target',(targets[0],'retry',''))
        return cc.start(host,cc.Request('、'.join(map(str,targets)),steps))
    def work(report):
        report('正在理解第 '+cc.format_numbers(picks[:10])+' 首的操作…')
        result=providers.chat(host.cfg,PROMPT,payload)
        report('正在核对歌曲范围和执行条件…')
        return result
    host.run('正在理解选曲要求…',work,done,cancellable=True)
