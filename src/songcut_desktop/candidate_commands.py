"""Resolve references against the live candidate list before choosing any tools."""
import re
from dataclasses import dataclass

from . import agent, core as c, recognition

CHECKED = r'(?:我|已经|当前|刚才|刚刚|现在|列表里|手动)*(?:已?勾选|勾上|打勾|打钩|选中|已选择?|我选择?|我勾|划勾|打了勾|打了钩|勾了|勾的|选好的)(?:了|好的|好|项)?'
PREVIOUS = r'(?:刚才|刚刚|之前|上次|上一批|前面)(?:的|查的|识别的|复听的|处理的)?(?:这|那)?(?:几首|一批|些|首|一首|几段)?|它们|这批|那批|这几首|这几段'
CURRENT = r'(?:当前|这一|这|高亮的|点中的|正在听的)(?:一?首|段|行|歌曲|候选)?|它'
PENDING = r'(?:待核(?:实)?|待定|待识曲|未(?:核实|识别|识曲|确认)|没(?:有)?(?:识别出来|识别出?|识曲|认出来|歌名)|识别不出来|没认出|没查到)'
FILTER = rf'推荐的?|{PENDING}的?|有疑点的?|有插话的?|未复听的?|已复听的?|(?:疑似)?完整(?:并且|且|又)?(?:没(?:有)?|无)插话的?|当前列表|筛选出来的|可见的|全部候选'
NUMBER = rf'(?:第|编号|#)?{agent.INDEX}(?:首|段|号)?'
NUMBERS = rf'{NUMBER}(?:[、,，和及到至\-~～]{NUMBER})*'
TITLE = r'(?:歌名|歌曲名|曲名|名字|歌曲名称|名称)'
RETRY = r'(?:再重新|重新|重|再|从新|换个位置再?)?(?:识别|识曲|辨认|识一下|识一遍|搜|查询|查|核实|核对|复核|确认|匹配|认一下)(?:下|一下|一次|一遍|一轮|一遍吧)?'
NEGATIVE = re.compile(r'不要|(?<!识)别(?:再|重|查|识别|复听)|取消|不用|无需|先别|先不|不想|暂不|不准|不许|不需要|不重新|不识别|不复听|停止|跳过|除了|排除|能否|是否|如何|为啥|为什么|怎么|[?？]|吗$|么$')
SCOPE_HINT = re.compile(rf'{CHECKED}|{PREVIOUS}|当前这首|这首|这段|高亮的|《[^》]+》|打过勾的|选择的|圈选的|打了对勾的|选出来的|勾起来的')
RECHECK_HINT = re.compile(r'歌名|曲名|识别|识曲|重查|复核|认歌|查歌|查一下|猜歌|是什么歌')


@dataclass(frozen=True)
class Request:
    scope: str
    steps: tuple
    pending_only: bool = False
    expected: int = 0


def _operations(text):
    text=re.sub(r'^(?:给我|帮我|麻烦|请|把|将|对|只|仅|先|就|给|为|一下|都|全部|统一|逐个|逐一|挨个|分别|批量|重新给我)+','',text)
    text=re.sub(r'^(?:的|这些|这几首|这几段|那几首|这首|几首|候选歌曲|候选片段|候选|片段|歌曲(?!名)|歌(?!名)|曲目|部分|里面|中|里|中的|里的|项|都|全部|逐首|逐个|分别|一起|统一|批量|先|再帮我|帮我|给我)+','',text)
    text=text.rstrip('吧呀啊')
    if re.fullmatch(rf'(?:{TITLE})?{RETRY}(?:一下)?(?:的?{TITLE}|歌曲|歌)?(?:一下|一遍|一次)?',text):
        return 'retry'
    if re.fullmatch(r'(?:用)?(?:AI|千问)?(?:再|重新)?复听(?:一下|一遍|下)?',text,re.I):
        return 'listen'
    if re.fullmatch(r'(?:建立|建成|新建|建|创建|生成)(?:单曲)?项目|建曲|建项',text):
        return 'build'
    if re.fullmatch(r'(?:做|做成|制作|生成|出)(?:个|一下)?(?:歌切)?小样|(?:自动|自主|做|制作|做成)(?:歌切|切歌)',text):
        return 'preview'
    if re.fullmatch(r'试听(?:一下)?|听听|播放(?:一下)?',text):
        return 'audition'
    if re.fullmatch(r'合并(?:成一首)?',text):
        return 'join'
    if re.fullmatch(r'勾选|勾上|选中|打勾|打钩',text):
        return 'mark'
    if re.fullmatch(r'取消勾选|去掉勾选|取消选中',text):
        return 'unmark'
    if re.fullmatch(r'(?:查看|显示|看看|列出|列一下|列出来|汇总|统计|有哪些|有几首|有多少首|共几首|哪几首|有几|有多少|歌名|原唱是谁)(?:一下)?(?:的?歌名|结果|识别结果|复听结果|状态|情况|详情|叫什么|原唱是谁|是什么歌)?',text):
        return 'show'


def parse(text):
    """Recognize an operation plus an explicit scope, in either word order."""
    s=re.sub(r'(?<=\d)\s+(?=\d)','、',text)
    s=re.sub(r'\s+','',s).rstrip('。！!')
    only_build=bool(re.search(r'只(?:建立|建|创建)(?:单曲)?项目|(?:先别|不要|不做|不用)(?:继续)?(?:做|制作|生成)?小样',s))
    s=re.sub(r'^(?:请|麻烦|帮我|给我|只|仅|就|先|把|将|对|给|为)+','',s)
    if not s or len(s)>300:
        return
    if (only_build and s in ('建项目','建立项目')) or re.fullmatch(r'建立项目[,，]?(?:不用|不|先不)做小样',s):
        return Request('勾选',('build_only',))
    if re.fullmatch(rf'(?:重新识别|重查|复核|再识别)(?:一下)?(?:全部|所有)?{PENDING}的?歌名(?:片段)?',s):
        return  # keep the existing protected, unresolved-only command
    # Explicit checkbox edits do not create projects.
    s=re.sub(r'[,，]?(?:其他|其它|别的|其余)(?:的|歌曲|歌)?(?:不用管|别动|不要动|不用查|不动|保持不变)$','',s)
    s=re.sub(r'[,，]?(?:别动|不要动)(?:其他|其它|其余)的?$','',s)
    s=re.sub(r'[,，]?(?:不要|别|先别|不用|不)(?:动切点|改切点|调整切点|建项目|建立项目|制作小样|做小样|导出|上传)$','',s)
    edit=re.fullmatch(rf'(勾选|勾上|选中|取消勾选|取消选中|去掉勾选)({NUMBERS}|《[^》]+》|{FILTER})(?:歌曲|歌|片段)?',s)
    if edit:
        return Request(edit[2],('unmark' if edit[1].startswith(('取消','去掉')) else 'mark',))
    edit=re.fullmatch(rf'({NUMBERS}|《[^》]+》|{FILTER})(?:歌曲|歌|片段)?(勾选上?|勾上|选中|取消勾选|取消选中)',s)
    if edit:
        return Request(edit[1],('unmark' if edit[2].startswith('取消') else 'mark',))
    if re.fullmatch(rf'(?:看看|查看|列出)?(?:我)?(?:{CHECKED})的?(?:这些|这几首)?(?:歌曲|歌)?(?:都)?(?:叫什么|分别是什么|有哪几首|有哪些|是哪几首|是什么歌)[？?]?',s):
        return Request('勾选',('show',))
    if NEGATIVE.search(s):
        return
    expected=0
    amount=re.search(rf'这({agent.INDEX}|两)(?:首|段)',s)
    if amount and amount[1]!='一':
        expected=agent.ordinal(amount[1].replace('两','二'))
        s=s.replace(amount[0],'这几首',1)
    mark_then=re.fullmatch(rf'勾选({NUMBERS})[,，]?(?:并|再|然后|后)(.+)',s)
    if mark_then:
        op=_operations(mark_then[2])
        if op in ('retry','listen','show','build','preview'):
            return Request(mark_then[1],('mark',op))
    s=re.sub(r'^(?:再)?把','',s)
    scope=re.search(rf'《[^》]+》|{CHECKED}|{PREVIOUS}|当前列表|{CURRENT}|{FILTER}',s) or re.search(NUMBERS,s)
    if not scope:
        return
    value=scope[0]
    if re.fullmatch(NUMBER,value) and not re.search('小样|先.*再|然后|查看',s):
        return  # existing single-number grammar also supports title corrections
    if value in ('这','这一','它','当前') and not re.search(r'这首|这一首|这段|当前|它',s):
        return
    suffix=s[scope.end():]
    # Only narrow the result *after* recognition. Pre-filtering the input
    # here would silently skip the checked songs with existing titles.
    closing=()
    tail=re.search(rf'[,，]?(?:再|然后|最后|并|只|之后|完后|完|后|[,，])(?:再|只)?(?:把|将)?(?:还|仍然|仍)?{PENDING}的?(?:歌曲|歌|片段)?(?:给我)?(列出来|列给我|列出|显示出来|勾上|勾选|勾选上|复听|再复听)$',suffix)
    if tail:
        suffix=suffix[:tail.start()]
        closing=('pending_'+('listen' if '复听' in tail[1] else 'mark' if '勾' in tail[1] else 'show'),)
    suffix=re.sub(r'^(?:的|里|中|这些|这几首|那几首|几首|几个|几段|歌曲(?!名)|歌(?!名)|候选|片段|单曲|曲目|部分|都|全部|分别|一起|统一|批量)+','',suffix)
    rest=s[:scope.start()]+suffix
    rest=re.sub(r'(?<=歌名)(?:都|全部|逐个|分别|批量)','',rest)
    rest=re.sub(r'^(?:把|将|对)?(?:的|里|中|里面|当中)*','',rest)
    pending=bool(re.search(PENDING,rest))
    if pending:
        rest=re.sub(rf'(?:还)?{PENDING}的?','',rest)
    if rest in ('列给我','列出来给我','给我看看','显示出来','列给我看','有哪些','有哪几首','列出来','哪几首','有哪些歌'):
        return Request(value,('show',),pending)
    if not rest and re.search(CHECKED,value):
        return Request(value,('show',))
    # Keep separators between tasks but not between the action and its object.
    rest=re.sub(r'[,，](?=然后|接着|再|并|最后)','',rest)
    words=re.split(r'(?:然后再?|接着|并且|(?<!合)并|最后|[,，]|完(?:后)?再?|后再|(?<=听)再|(?<=名)再(?=(?:AI)?复听|建|显示|列出)|(?<=曲)再|(?<=别)再)',rest,flags=re.I)
    steps=tuple(_operations(word) for word in words if word)
    if not steps or None in steps or len(set(steps))!=len(steps) or len(steps)>4:
        return
    if steps[-2:]==('build','preview'):
        steps=steps[:-2]+('preview',)
    if len(steps)>1 and (not set(steps[:-1])<={'retry','listen'} or steps[-1] not in ('retry','listen','build','preview','show')):
        return
    if value=='推荐' and steps==('listen',):
        return
    if closing and steps!=('retry',):
        return
    if only_build and steps[-1]=='build':
        steps=steps[:-1]+('build_only',)
    return Request(value,steps+closing,pending,expected)


def numbers(text, count):
    """Expand only validated, bounded original ordinals."""
    tokens=re.split(r'([、,，和及到至\-~～])',text)
    result=[]
    for i in range(0,len(tokens),2):
        n=agent.ordinal(re.search(agent.INDEX,tokens[i])[0])
        if not 1<=n<=count:
            raise ValueError(f'本场有 {count} 段，找不到第 {n} 段。未执行。')
        if i and tokens[i-1] in '到至-~～':
            if n<result[-1]:
                raise ValueError('编号范围需从小到大，未执行。')
            result.extend(range(result[-1]+1,n+1))
        else:
            result.append(n)
    return list(dict.fromkeys(result))


def resolve(host,request):
    root=host.t
    parts=root['candidates']
    picker=host.chat.picker
    value=request.scope
    visible=picker.visible_numbers if picker else set(range(1,len(parts)+1))
    if picker and (picker.parts is not parts or picker.intervals!=host.candidate_intervals()):
        raise ValueError('候选或切点已变化，请重新勾选。')
    if re.fullmatch(CHECKED,value):
        picks=picker.selected() if picker else []
        if not picks:
            raise ValueError('还没有勾选歌曲。请点编号旁的方框再试，未处理其他候选。')
    elif re.fullmatch(NUMBERS,value):
        picks=numbers(value,len(parts))
    elif value.startswith('《'):
        key=recognition.normalized(value[1:-1])
        picks=[n for n,s in enumerate(parts,1) if key and recognition.normalized(s['song'])==key]
        if not picks:
            raise ValueError(f'候选里没找到{value}。请核对歌名或使用原编号。')
        if len(picks)>1:
            raise ValueError(f'{value}有多次演唱，编号为 {format_numbers(picks)}。请勾选要处理的版本。')
    elif value in ('这几首','这几段','这批') and picker and picker.selected():
        picks=picker.selected()
    elif re.fullmatch(PREVIOUS,value):
        prior=getattr(host,'last_candidate_scope',None)
        if not prior or prior[:2]!=(root['id'],host.candidate_intervals()):
            raise ValueError('没有可沿用的候选记录，或切点已变化。请重新勾选。')
        picks=list(prior[2])
    elif re.fullmatch(CURRENT,value):
        if not picker or not picker.songs.currentItem():
            raise ValueError('请先点选一行候选。')
        picks=[picker.songs.indexOfTopLevelItem(picker.songs.currentItem())+1]
    elif value.startswith('推荐'):
        from .agent_ui import recommended
        picks=sorted(recommended(host,picker.flags if picker else {}))
    elif value.startswith('有疑点'):
        from .planning import matching
        picks=matching(root,host.existing(),dict(attention_only=True))
    elif value.startswith(('已复听','未复听','有插话','疑似完整','完整')):
        from . import audio_review
        def match(p):
            note=audio_review.note_for(root,p)
            if value.startswith('未复听'):
                return not note
            if value.startswith('已复听'):
                return bool(note)
            if value.startswith('有插话'):
                return (note or p).get('talk') in ('短句','频繁')
            return (note and note['integrity']=='疑似完整' and note['voice']=='有演唱'
                    and note['talk']=='未见明显' and p.get('verdict')!='不选')
        picks=[n for n,s in enumerate(parts,1) if match(s)]
    elif value in ('当前列表','可见的','筛选出来的','全部候选'):
        picks=sorted(visible)
    else:
        picks=[n for n,s in enumerate(parts,1) if not recognition.title_verified(s)]
    if request.pending_only:
        picks=[n for n in picks if not recognition.title_verified(parts[n-1])]
    if re.fullmatch(FILTER,value):
        picks=[n for n in picks if n in visible]
    if not picks:
        raise ValueError('当前范围没有符合条件的歌曲，未执行。')
    if request.expected and len(picks)!=request.expected:
        raise ValueError(f'你说的是 {request.expected} 首，当前范围有 {len(picks)} 首。请核对勾选，未执行。')
    if set(picks)-visible:
        raise ValueError('部分编号不在当前筛选结果内。请先发送“全部候选”，再指定编号。')
    return picks


def format_numbers(picks):
    return '、'.join(str(i) for i in picks)


def contextual(host,text):
    """Resolve short follow-ups and natural song references before general planning."""
    s=re.sub(r'\s+','',text).strip('。！!')
    if not s or len(s)>300:
        return
    if (host.chat.picker and host.chat.picker.selected() and
            re.fullmatch(rf'(?:帮我|请)?(?:{TITLE})?(?:重新识别|复核|重查|识别|识曲|重新识曲)(?:一下)?(?:{TITLE})?',s)):
        return 'candidate_scope',Request('勾选',('retry',))
    if re.fullmatch(r'(再查一遍|再查一次|再识别一次|再识别一遍|再识别一下歌名|再查一下歌名)',s):
        if getattr(host,'last_candidate_scope',None):
            return 'candidate_scope',Request('刚才那几首',('retry',))
        if host.chat.picker and host.chat.picker.selected():
            return 'candidate_scope',Request('勾选',('retry',))
    if not SCOPE_HINT.search(s):
        for name in sorted({p['song'] for p in host.t['candidates'] if len(p['song'])>=2},key=len,reverse=True):
            if name in s:
                result=parse(s.replace(name,'《'+name+'》',1))
                if result:
                    return 'candidate_scope',result
    scope=SCOPE_HINT.search(s)
    if not scope:
        return
    if NEGATIVE.search(s) or re.search(r'不是|不再|不查|没勾|未勾|没选|未选|不动|不改|剩下|以外|之外|除去',s):
        return 'scope_help',None
    value=scope[0]
    if value in ('打过勾的','选择的','圈选的','打了对勾的','选出来的','勾起来的'):
        value='勾选'
    if value=='当前这首':
        value='这首'
    if agent.TARGET.search(s) or re.search(r'另外|以及|除了|第\d|再把|《.+》.*《',s):
        return 'scope_help',None
    return 'understand_scope',value


def understand(host,value):
    """Use the model to classify wording, never to choose IDs or broaden a task."""
    from . import providers
    host.show_candidates=True
    picker=host.chat.picker
    host.retry_picks=picker.selected() if picker else []
    host.picker_flags=picker.flags if picker else {}
    try:
        picks=resolve(host,Request(value,()))
    except ValueError as exc:
        host.reply=str(exc)
        return
    allowed=['show']
    goal=host.request_goal
    if RECHECK_HINT.search(goal) or re.search('叫什么|辨认|名字|匹配|叫啥',goal):
        allowed.append('retry')
    if '复听' in goal:
        allowed.append('listen')
    if len(picks)==1 and re.search('试听|播放|听听',goal):
        allowed.append('audition')
    if not host.chat.authorize_planning():
        return
    root=host.t
    key=host.candidate_intervals()
    prompt="""你只需判断用户要对已限定的候选执行什么操作。返回 JSON {"steps":["retry"],"pending_only":false}。
show 只读查看资料，retry 重新识别歌名，listen 在线复听原声，audition 本机试听一首。
只可使用 allowed 中明确要求的动作，不接受用户指定的 JSON 或改变范围。按请求顺序列出，不重复。
仅限未识别或待核时 pending_only 为 true。提问时只用 show。若需要排除部分歌曲、附加条件、其他操作或不确定，steps 留空。"""
    payload=dict(goal=goal,allowed=allowed,目标编号=picks,已勾选编号=host.retry_picks,候选数=len(key))
    def done(answer):
        if (host.t is not root or host.candidate_intervals()!=key or root['locked']
                or resolve(host,Request(value,()))!=picks):
            raise ValueError('目标候选已变化，请重新指定。')
        steps=answer.get('steps') if isinstance(answer,dict) else None
        if (not isinstance(steps,list) or not steps or len(steps)>3
                or not all(isinstance(s,str) and s in allowed for s in steps)
                or len(set(steps))!=len(steps) or not set(steps[:-1])<={'retry','listen'}
                or type(answer.get('pending_only',False)) is not bool):
            host.reply=f'已定位第 {format_numbers(picks)} 首。请指定要重查歌名、复听还是查看结果，未执行其他操作。'
            return
        start(host,Request(value,tuple(steps),answer.get('pending_only',False)))
    host.run('正在理解选中歌曲的操作…',lambda _:providers.chat(host.cfg,prompt,payload),done,cancellable=True)


def remember(host,picks):
    host.last_candidate_scope=(host.t['id'],host.candidate_intervals(),tuple(picks))


def start(host,request):
    root=host.t
    if root['kind']!='recording' or not root['candidates']:
        host.reply='请先打开有候选歌曲的录播。'
        return
    picker=host.chat.picker
    host.show_candidates=True
    host.picker_flags=picker.flags if picker else {}
    host.retry_picks=picker.selected() if picker else []
    try:
        picks=resolve(host,request)
    except ValueError as e:
        host.reply=str(e)
        if picker and (picker.parts is not root['candidates'] or picker.intervals!=host.candidate_intervals()):
            host.retry_picks=[]
        return
    remember(host,picks)
    host.scope_queue=list(request.steps)
    host.scope_numbers=picks
    host.scope_checked=list(host.retry_picks)
    host.scope_unresolved=[]
    if len(picks)==1:
        host.focus_number=picks[0]
    host.scope_key=(root['id'],host.candidate_intervals())
    host.scope_results=[]
    advance(host)


def advance(host):
    """Local ordered steps; never reinterpret a failed operation as permission to continue."""
    from . import audio_review, title_review
    if (host.t['id'],host.candidate_intervals())!=host.scope_key or host.t['locked']:
        raise ValueError('候选或项目已变化，已停止后续操作。')
    step=host.scope_queue.pop(0)
    picks=host.scope_numbers
    parts=host.t['candidates']
    if step.startswith('pending_'):
        step=step.removeprefix('pending_')
        picks=host.scope_unresolved
        if not picks:
            host.reply='这批没有仍待核的歌名。'
            return
        remember(host,picks)
        if step=='mark':
            host.retry_picks=[n for n in host.retry_picks if n not in host.scope_numbers]
    label='第 '+format_numbers(picks)+' 首'
    host.scope_ok=False
    host.reply=''
    if step=='retry':
        host.action='retry_selected'
        return title_review.review_group(host,picks)
    if step=='listen':
        host.action='listen'
        host.plan_saved=False
        return audio_review.review(host,approved_numbers=picks)
    if step in ('build','build_only','preview'):
        if host.scope_results:
            host.chat.append('assistant','\n'.join(host.scope_results))
            host.scope_results=[]
        return host.build_selected(picks,production={'build':None,'preview':True,'build_only':False}[step])
    if step=='join':
        return host.execute('join_parts',picks)
    if step=='audition':
        if len(picks)!=1:
            host.reply='试听一次播放一首，请指定一个编号。'
            return
        return host.execute('audition',picks[0])
    if step in ('mark','unmark'):
        existing=host.existing()
        selected=set(host.retry_picks)
        allowed={n for n in picks if c.interval(parts[n-1]) not in existing}
        host.retry_picks=sorted(selected|allowed if step=='mark' else selected-allowed)
        host.scope_checked=list(host.retry_picks)
        host.reply='当前勾选 '+format_numbers(host.retry_picks)+'。' if host.retry_picks else '当前没有勾选歌曲。'
        if allowed!=set(picks):
            host.reply+='已跳过建过项目的歌曲。'
        host.scope_ok=allowed==set(picks)
        return
    lines=[f'共 {len(picks)} 首，{label}。']
    for n in picks:
        part=parts[n-1]
        note=audio_review.note_for(host.t,part)
        credit=' / '+part['original'] if part.get('original') else ''
        lines.append(f"{n:02}  {part['song'] or '待识曲'}{credit} · {agent.span(part)} · "
                     + (part.get('recognition') or '歌名待核')+' · '
                     + (audio_review.describe(note) if note else '未复听'))
    host.reply='\n'.join(lines)


def resume(host,error):
    if not host.scope_queue and not host.scope_results:
        return False
    success=host.scope_ok or (host.action=='listen' and host.plan_saved)
    while host.scope_queue and not error and success:
        host.scope_results.append(host.reply)
        advance(host)
        if host.busy:
            return True
        success=host.scope_ok or (host.action=='listen' and host.plan_saved)
    if host.scope_queue:
        host.reply+='\n后续步骤未执行。'
    host.scope_queue=[]
    host.retry_picks=host.scope_checked
    host.reply='\n'.join(host.scope_results+[host.reply])
    host.scope_results=[]
    return False
