"""Desktop adapter for the bounded LangGraph planner. All UI work stays on the GUI thread."""

from songcut_agent import song_planner
from songcut_agent.songs import FILTERS, LABELS

from . import agent
from . import agent_direction as direction
from . import agent_intro
from . import audio_review
from . import core as c
from . import providers
from . import recognition, memory, songbook


LIMIT = 6


def matching(root, existing, flags):
    result = []
    for n, s in enumerate(root['candidates'], 1):
        note = audio_review.note_for(root, s)
        issues = audio_review.concerns(s, note)
        if flags.get('complete_only') and (
                (note or s).get('integrity') != '疑似完整' or s.get('verdict') == '不选'):
            continue
        if flags.get('skip_existing') and c.interval(s) in existing:
            continue
        if flags.get('verified_only') and not recognition.title_verified(s):
            continue
        if flags.get('priority_only') and s.get('verdict') != '优先试听':
            continue
        if flags.get('attention_only') and not issues:
            continue
        if flags.get('listened_only') and not note:
            continue
        if flags.get('singing_only') and (not note or note['voice'] != '有演唱'):
            continue
        if flags.get('no_talk_only') and (not note or note['talk'] != '未见明显'):
            continue
        if flags.get('clean_only') and (not note or issues):
            continue
        result.append(n)
    return result


def snapshot(t, tasks, existing, picks, cfg=None):
    """No media, filenames, free-form tool output or project identifiers in policy input."""
    if t['kind'] == 'recording':
        parts = t['candidates']
        retry = recognition.retry_indices(t, tasks, picks)
        new = sum(c.interval(parts[i]) not in existing for i in retry)
        context = dict(类型='录播', 候选数=len(parts), 已勾选编号=list(picks), 已勾选数=len(picks),
                       勾选中待核编号=[n for n in picks if n-1 in retry],
                       可复核=len(retry), 未建且可复核=new,
                       已建=sum(c.interval(s) in existing for s in parts),
                       已评估=sum(bool(s.get('verdict')) for s in parts),
                       CED分析数=sum(bool(s.get('ced')) for s in parts),
                       CED提示复听=sum(bool(s.get('ced',{}).get('risk')) for s in parts),
                       疑似完整=len(matching(t, existing, {'complete_only': True})),
                       已复听=len(matching(t, existing, {'listened_only': True})),
                       复听有演唱=len(matching(t, existing, {'singing_only': True})),
                       复听无明显插话=len(matching(t, existing, {'no_talk_only': True})),
                       复听推荐=len(matching(t, existing, {'clean_only': True})),
                       有疑点=len(matching(t, existing, {'attention_only': True})))
        tools = ['count_candidates', 'show_candidates'] if parts else ['scan', 'local_scan']
        tools.extend(('refine','polish'))
        if parts and not context['已评估'] and (any(s.get('refinement') for s in parts) or
                [c.interval(s) for s in parts] == [c.interval(s) for s in t.get('music',[])]):
            tools.append('scan')
        if retry:
            tools.append('retry_titles')
        return context, tools
    missing = agent.missing(t)
    context = dict(类型='单曲' if t['kind']=='clip' else '已有成品', 待补=missing,
                   已预检=bool(t.get('check')), 已有小样=bool(t.get('sample')),
                   可选标题数=len(t.get('titles', [])))
    tools = []
    if t['kind']=='clip':
        details, tools = direction.clip_status(t,cfg or {})
        context.update(details)
        if not t.get('repair_parent'):
            tools.append('repair_speech')
    if t['song'] and not t['title'] and not t.get('titles'):
        tools.append('titles')
    if t['cover']:
        tools.append('replace_cover')
    elif c.art_policy(t)!=c.PORTRAIT or direction.reference(t,cfg or {}):
        tools.append('cover')
    if not missing:
        tools.append('check')
    return context, tools


class PlannerMixin:
    plan_loop = None
    automatic_plan = False

    def start_plan(self, goal, *, clip_creation=False, automatic=False):
        if not self.t or self.t['locked']:
            self.reply = ('正在上传或核验，请稍后再试。\n' if self.t else '') + agent.summary(self.t)
            return
        self.plan_project = self.t['id']
        self.plan_goal = goal
        self.clip_creation = clip_creation
        self.automatic_plan = automatic
        self.plan_picks = self.chat.picker.selected() if self.chat.picker else []
        self.plan_used = set()
        self.plan_step = None
        self.plan_cancelled = False
        self.plan_log=[]
        self.plan_inspection=''
        prefs=memory.brief(self,self.t)
        cfg = self.cfg.copy()
        if automatic:
            from songcut_agent.autocut import clip_loop
            from . import autocut
            self.remote_direction = autocut.deep_enabled(self)
            self.remote_art = self.remote_direction and autocut.can_draw(self)
            def choose(request):
                try:
                    data=providers.chat(cfg,'根据当前歌曲素材、用户偏好和已完成步骤选择下一项独立任务。'
                        'cover 做封面，sample 做小样，background 制作背景，draw_board 补画分镜。'
                        '只从 tools 里选一个，返回 {"tool":"名称"}。',dict(request,preferences=prefs))
                    return data.get('tool') if set(data)=={'tool'} else None
                except (OSError,ValueError):
                    return None
            enabled=self.remote_direction and c.auto_services(self) and not self.chat.planning_revoked
            self.plan_loop = clip_loop(choose if enabled else None)
        else:
            previous = self.chat.previous_goals(goal)
            def decide(guide,request):
                return providers.chat(cfg,guide,dict(request,previous_goals=previous,preferences=prefs))
            self.plan_loop = song_planner(decide,max_turns=LIMIT)
        self.next_plan()

    def plan_state(self):
        if not self.t or self.t['id'] != self.plan_project or self.t['locked']:
            raise ValueError('项目已改变或正在处理，已停止规划。')
        context, tools = snapshot(self.t, self.tasks, self.existing(), self.plan_picks, self.cfg)
        target=agent.TARGET.search(self.plan_goal)
        if self.t['kind']=='recording':
            from . import candidate_commands
            if candidate_commands.SCOPE_HINT.search(self.plan_goal):
                tools=[k for k in tools if k in ('count_candidates','show_candidates')]
        if self.t['kind']=='recording' and target and (target[1] or target[2] or
                c.re.search('识别|歌名|重查|复核|识曲',self.plan_goal)):
            # A per-song request must never fall through to a recording-wide tool.
            tools=[name for name in tools if name in ('show_candidates','count_candidates')]
        if self.t['kind']=='recording':
            from . import song_intent
            goal=self.plan_goal
            if song_intent.QUESTION.search(goal) or song_intent.DENY.search(goal):
                tools=[name for name in tools if name=='count_candidates']
            elif self.t.get('candidates'):
                # Name lookups must never introduce segmentation or change IDs.
                if (song_intent.LOOKUP.search(goal) or candidate_commands.RECHECK_HINT.search(goal)):
                    tools=[name for name in tools if name in ('show_candidates','count_candidates','retry_titles')]
                if (c.re.search(r'\d',goal) or song_intent.SCOPE.search(goal)
                        or not c.re.search('分段|精修|合并|补齐|切点|漏歌|连唱|自动歌切|切歌|选曲|拆分|边界',goal)):
                    tools=[name for name in tools if name not in ('scan','local_scan','refine','polish')]
                if not c.re.search('整场|全场|所有|全部|待核|待定|未核实|没识别|未识别|未确认',goal) or not song_intent.LOOKUP.search(goal):
                    tools=[name for name in tools if name!='retry_titles']
        if not self.clip_creation:
            from .director import QUESTION, BLOCK
            read=['inspect','task_status']
            if self.t['kind']!='recording':
                read.append('materials')
                if self.t.get('song') and c.re.search(r'查|找|核实|核对|确认|补齐|补上|识别',self.plan_goal) and '原唱' in self.plan_goal:
                    tools.append('lookup_credit')
            if self.t['kind']=='clip':
                read.append('render_history')
                # Creative requests must return a proposal, never bypass the review.
                tools=[k for k in tools if k not in ('plan_video','export','sample','draw_board','background')]
                if not self.t.get('video') and not self.t.get('check'):
                    tools.append('proposal')
            if QUESTION.search(self.plan_goal) or BLOCK.search(self.plan_goal) or c.re.search(
                    '不要|不需要|别改|不改|不动|不要动|不能|不用|不允许|别再|不准|无需',self.plan_goal):
                tools=[k for k in tools if k in ('show_candidates','count_candidates')]
            if self.t.get('clip_proposal'):
                tools=[]
            tools.extend(read)
        if self.clip_creation:
            allowed = {'plan_video','draw_board','cover','review_lyrics','sample','background','auto_intro'}
            tools = [name for name in tools if name in allowed]
            if self.automatic_plan:
                if not self.t['cover'] and 'cover' not in tools:
                    tools.append('cover')
                if not self.remote_art:
                    from . import autocut
                    tools = [name for name in tools if (name!='draw_board' or
                             self.t['video_mode'] in c.SCENERY and autocut.image_ready(self)) and
                             (name!='background' or autocut.stage_ready(self))]
                if self.t.get('sample'):
                    tools = [name for name in tools if name=='cover']
            if 'plan_video' in tools and 'plan_video' not in self.plan_used:
                tools = ['plan_video']
            elif 'auto_intro' in tools and 'auto_intro' not in self.plan_used:
                tools = ['auto_intro']
            elif (context.get('需要歌词') and not context.get('已有单曲字幕')
                  and 'review_lyrics' in tools and 'review_lyrics' not in self.plan_used):
                tools = ['review_lyrics']
        return context, tools

    def next_plan(self, result=None):
        context, available = self.plan_state()
        tools = [k for k in available if k not in self.plan_used]
        if self.plan_used & {'polish','retry_titles'}:
            tools = [k for k in tools if k in ('show_candidates','count_candidates')]
        if self.plan_used & {'scan','refine'}:
            tools = [k for k in tools if k not in ('scan','refine','local_scan')]
        loop, step, goal = self.plan_loop, self.plan_step, self.plan_goal
        self.plan_step = None
        self.action = 'planning'
        self.reply = ''
        self.show_candidates = False
        self.step = None
        limit = 9 if self.automatic_plan else LIMIT
        turn = 1 if not step else min(limit, step.turn + 1)
        msg = f'自主规划 {turn}/{limit} · 正在判断下一步…'

        def work(report):
            report(msg)
            decision = (loop.resume(step, result, context, tools=tools) if step
                        else loop.start(goal, context, tools=tools))
            report('已收到规划结果')
            return decision

        def ready(decision):
            if self.plan_cancelled:
                return
            if (context, available) != self.plan_state():
                raise ValueError('项目状态已变化，请重新发起规划。')
            self.handle_plan(decision)
            if self.plan_loop and self.plan_step and not self.busy:
                # Some tools finish synchronously (including declined actions).
                self.observe_plan('')
        self.run(msg, work, ready, cancellable=True)

    def handle_plan(self, step):
        name, flags = step.action, step.args
        if step.done:
            self.plan_loop = None
            if self.clip_creation and name=='finish':
                from . import pictures
                count=len(pictures.items(self.t))
                if count:
                    self.chat.append('assistant',f'《{self.t["song"]}》有 {count} 张图片。点缩略图查看，选中后说「这张调亮一点」。')
            self.reply = {'ask':'需要你确认 · ', 'finish':'规划助手 · ', 'limit':''}[name] + step.message
            if name=='finish' and self.clip_creation and songbook.uncaptioned(self.t):
                mode='录播直出 · 原画原声' if songbook.recording_only(self.t) else self.t['video_mode']
                self.reply='**无歌词小样已就绪** · '+mode+'。先播放小样，满意后点「导出正片」保存完整版。'
            if self.automatic_plan and name=='finish' and self.auto_queue:
                from . import autocut
                self.chat.append('assistant',self.reply)
                autocut.next_clip(self)
            return
        self.plan_step = step
        self.previous_cover = self.t.get('cover')
        self.previous_subtitle = self.t.get('subtitle')
        label = LABELS[name]
        if flags:
            label += '（' + '、'.join(FILTERS[k] for k in flags) + '）'
        self.plan_log.append(label)
        self.say('正在执行 · '+label)
        if name in ('materials','task_status','render_history','proposal','lookup_credit'):
            self.plan_loop=None
            if name=='proposal':
                from . import clip_review,selection
                if not self.t['artist'] or not self.t['song']:
                    self.reply='请先选择主播并填写歌名。'
                    return
                selection.ensure_source(self.t)
                return clip_review.prepare(self,goal=self.plan_goal)
            return self.execute(name,None)
        if name in ('show_candidates', 'count_candidates'):
            numbers = matching(self.t, self.existing(), flags)
            summary = f'符合条件的片段有 {len(numbers)} 段。'
            if name == 'count_candidates':
                self.chat.append('assistant', summary)
                self.next_plan({'匹配数':len(numbers)})
                return
            self.plan_loop = None
            if not numbers:
                self.reply = summary + '没有调整筛选条件。发送“候选歌曲”可查看全部。'
                return
            self.picker_flags = flags
            self.reply = summary + '请按原编号试听、勾选后建立项目。发送“候选歌曲”可查看全部。'
            self.execute('candidates', None)
            return
        self.plan_used.add(name)
        self.plan_saved = False
        self.plan_unavailable = ''
        self.say('')
        if name == 'scan' and self.t['candidates']:
            self.action = 'scan'
            self.analyze_music()
        else:
            self.execute(name, None)

    def save_selection(self, *args, **kwargs):
        value = super().save_selection(*args, **kwargs)
        if self.plan_loop:
            self.plan_saved = True
        if getattr(self, 'mcp', None) and self.mcp.job:
            self.mcp.saved = True
        return value

    def cancel_work(self):
        if self.plan_loop:
            self.plan_cancelled = True
        super().cancel_work()

    def observe_plan(self, error):
        """Return True when another worker was launched. Never send raw UI messages."""
        step = self.plan_step
        if error or self.plan_cancelled or not step:
            self.plan_loop = None
            self.show_candidates = False
            if self.plan_cancelled:
                self.reply = '已停止规划，保留已完成的部分。'
            return False
        name = step.action
        t = self.t
        if name in ('refine','scan','local_scan','polish'):
            self.plan_picks = [i for i,s in enumerate(t['candidates'],1)
                               if c.interval(s) in self.checked_spans]
        context, _ = self.plan_state()
        detail = self.reply or self.status.toolTip()
        if name=='inspect':
            self.chat.append('assistant',detail)
            self.next_plan({'已完成':name,'检查结果':self.plan_inspection})
            return True
        if self.plan_unavailable:
            self.chat.append('assistant', detail)
            self.next_plan({'未执行':name, '原因':self.plan_unavailable})
            return True
        success = {
            'polish': self.plan_saved,
            'repair_speech': self.plan_saved,
            'scan': self.plan_saved,
            'local_scan': bool(t['candidates']),
            'refine': self.plan_saved,
            'retry_titles': self.plan_saved,
            'plan_video': self.plan_saved,
            'auto_intro': self.plan_saved,
            'background': bool(context.get('已有正片背景')),
            'draw_board': self.plan_saved,
            'review_lyrics': bool(t.get('subtitle') and self.previous_subtitle!=t['subtitle']),
            'replace_cover': bool(t.get('cover') and self.previous_cover!=t['cover']),
            'sample': bool(t.get('sample')),
            'export': bool(t['video']),
            'titles': bool(t.get('titles')),
            'cover': bool(t['cover']),
            'check': bool(t.get('check')),
        }[name]
        if not success:
            if (name=='review_lyrics' and self.automatic_plan and getattr(self,'clip_creation',False)
                    and getattr(self,'lyrics_pending',False) and songbook.recording_only(t)):
                # The alignment callback already saved the fallback. Keep the resume
                # checkpoint consistent with the new mode, even across a restart.
                from . import agenda
                if not self.project_batch:
                    agenda.save(self,t['id'],dict(kind='sample',todo=agenda.sample_key(t)))
                self.chat.append('assistant',detail+' 不再补画正片背景或分镜。')
                self.next_plan({'未执行':'review_lyrics','原因':'时间轴不可靠，改做无歌词小样'})
                return True
            self.plan_loop = None
            if name=='review_lyrics' and getattr(self,'lyrics_pending',False):
                self.reply=detail
                if self.automatic_plan and self.auto_batch and not getattr(self,'project_batch',None):
                    self.lyric_skips.append('《'+t['song']+'》')
                    if self.auto_queue:
                        from . import autocut
                        self.chat.append('assistant',detail+' 继续制作下一首。')
                        autocut.next_clip(self)
                        return self.busy
                return False
            self.reply = (detail + '\n' if detail else '') + LABELS[name] + '未完成，规划已停止。'
            return False
        if name == 'review_lyrics':
            detail = detail or '已另存并应用校对后的字幕。'
        elif name == 'titles':
            detail = agent.title_choices(t)
        elif name == 'check':
            detail = '投稿预检通过，尚未上传。\n'+self.report_text(t)+'\n如需上传，请发送“上传并填稿”。'
        elif name in ('sample','export','cover'):
            detail = t[{'sample':'sample','export':'video','cover':'cover'}[name]]
            if name in ('sample','export'):
                from .speech_edit import render_summary
                from .inspection import receipt
                qc=receipt(detail)
                if summary := render_summary(detail):
                    detail += '\n'+summary
                if qc:
                    detail+='\n'+qc
            if name=='sample' and c.intro_active(t):
                detail += '\n'+agent_intro.describe(t)
        elif name in ('refine','polish'):
            detail = t['message']
        elif name == 'local_scan':
            detail = f"找到 {len(t['candidates'])} 个音乐区间。"
        self.chat.append('assistant', LABELS[name]+'已完成。\n'+detail)
        if name=='repair_speech':
            context['本次处理插话数']=self.speech_count
        self.next_plan({'已完成':name, '结果':context})
        return True
