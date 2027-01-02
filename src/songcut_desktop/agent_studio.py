"""Independent Agent application with a single project navigator."""
import os
import json
from pathlib import Path

from PySide6.QtWidgets import QInputDialog, QComboBox
from songcut_agent import SongcutAgent

from . import agent
from . import agent_direction as direction
from . import agent_intro, render_history
from . import audio_review
from . import autocut
from . import clip_review, agenda, director, memory
from . import candidate_commands
from . import song_evidence
from . import core as c
from . import performers
from . import providers
from . import recognition
from . import selection
from . import title_review, song_intent, pictures
from .agent_ui import Chat
from .design import ask
from .studio import ToolHost, main
from .planning import PlannerMixin
from .desktop_requests import DesktopRequests


class AgentStudio(PlannerMixin, ToolHost):
    chat = None
    action = None
    direct_upload = False
    project_batch = None

    def __init__(self, store):
        super().__init__(store)
        self.workflow = SongcutAgent(store.directory/'agent-workflows.sqlite')
        self.step = None
        self.setWindowTitle('声帧 Agent  ·  B 站歌切')
        self.chat = Chat(self)
        self.setCentralWidget(self.chat)
        self.mcp = DesktopRequests(self)
        from .recording_folders import Library
        self.library=Library(self)
        self.settings_window.finished.connect(self.conversation)
        self.conversation()

    def closeEvent(self, event):
        super().closeEvent(event)
        if event.isAccepted():
            self.library.close()
            self.chat.save_checks()
            self.chat.desk.stop_wave()
            self.chat.monitor.reset()
            self.mcp.timer.stop()
            self.workflow.close()

    def advance(self, action, result=True):
        if self.step is None or self.step.action != action:
            raise ValueError('当前步骤已变化，请检查项目进度。')
        self.step = self.workflow.resume(self.step,result)

    def candidate_intervals(self):
        return tuple(c.interval(s) for s in self.t['candidates'])

    def picker_step(self, *, scan=False):
        thread = 'projects:'+self.t['id']
        intervals = () if scan else self.candidate_intervals()
        saved = self.workflow.current(thread)
        if not scan and saved and saved.action=='select' and saved.intervals==intervals:
            self.step = saved
        else:
            self.step = self.workflow.start(thread,'projects',intervals=intervals,replace=True)
        return self.step.action

    def confirm_upload(self,message):
        if not self.chatting():
            return super().confirm_upload(message)
        approved = super().confirm_upload(message)
        self.advance('confirm_upload',approved)
        return self.step.action=='upload_draft'

    def chatting(self):
        return self.chat is not None and not self.settings_window.isVisible()

    def conversation(self):
        if self.busy:
            return
        self.pause_preview()
        self.persist()
        self.settings_window.hide()
        self.chat.refresh()
        self.chat.input.setFocus()

    def edit_cut(self,shift=None):
        t=self.t
        if not t or t['kind']!='clip' or not t['source'] or not 0<=t['start']<t['end']<=t['duration']:
            self.reply='请在有录播的单曲中调整切点。'
            return
        if t['locked'] or t['state'] in c.ACTIVE:
            self.reply='正在上传或核验，当前切点已保留。'
            return
        self.chat.cut_project=t['id']
        self.chat.refresh(rebuild=False)
        desk=self.chat.desk
        if shift:
            from .workbench import check_cut
            tail,delta=shift
            a,b=desk.wave.region
            pos=(b if tail else a)+delta
            check_cut(t,a if tail else pos,pos if tail else b)
            desk.trim(tail,pos)
            self.reply=f'已预填{"终点" if tail else "起点"} **{c.clock(pos)}**。试听后说「保存切点」或「还原切点」。'
            return
        self.reply='**单曲切点**　拖动底部手柄或输入时间，试听后点「保存」。只修改本单曲，录播候选保持不变。'

    def save_clip_trim(self,key,region):
        from .workbench import check_cut
        desk=self.chat.desk
        t=self.t
        if (not desk.single or not t or t['kind']!='clip' or t['locked'] or t['state'] in c.ACTIVE
                or key!=(t['id'],*c.interval(t)) or desk.drafts.get(key)!=region or desk.part is not t):
            raise ValueError('单曲或切点已变化，请重新选择。')
        selection.ensure_source(t)
        a,b=region
        check_cut(t,a,b)
        self.a.setText(c.clock(a))
        self.b.setText(c.clock(b))
        if not self.times():raise ValueError('切点未保存，请核对录播。')
        desk.drafts.pop(key,None)
        desk.notice('已保存 · '+agent.span(t))
        self.reply='**已保存单曲切点**　'+agent.span(t)+'。原录播和封面保留。'
        if t.get('render_history'):self.reply+=' 旧版本可在「历史版本」查看。'
        if t.get('clip_proposal'):self.reply+=' 请说「更新方案」按新切点重新规划。'

    def say(self, text):
        super().say(text)
        if self.chatting():
            prefix = self.project_batch.progress() if self.project_batch else ''
            self.chat.progress.setText(prefix+self.status.text())
            if self.project_batch and self.project_batch.current:
                self.chat.progress.setToolTip(agenda.status_for_batch(self.project_batch)+'\n'+text)
            else:
                self.chat.progress.setToolTip(text)
            if self.chat.picker and not self.action and text:
                self.chat.picker.show_status(text)

    def warn(self, text):
        if self.chatting() and self.action:
            self.finish('操作未完成。\n' + text[:1800])
        else:
            super().warn(text)

    def run(self, msg, fn, done, failed=None, cancellable=False):
        if not self.chatting():
            return super().run(msg, fn, done, failed, cancellable)

        def complete(result):
            done(result)
            if self.action=='publish' and isinstance(result,dict) and result.get('state')=='已预检':
                self.reply=result['message']
            if (not self.busy and self.action=='produce' and self.step and
                    self.step.action=='export' and self.t['video']):
                self.advance('export')
                self.chat.append('assistant','成片已导出并通过解码检查。\n'+self.t['video'])
                self.produce_next()
            if (not self.busy and self.action=='publish' and self.step and
                    self.step.action=='upload_draft'
                    and self.t['state'] in (*c.ACTIVE,'待人工发布')):
                self.advance('upload_draft')
            if not self.busy:
                self.finish()

        def failure(error):
            if failed and failed(error):
                if not self.busy:
                    self.finish()
                return True
            return False

        super().run(msg, fn, complete, failure, cancellable)
        self.chat.running(True)

    def record(self, t, values):
        before = t['state']
        super().record(t, values)
        if self.chat and before != t['state'] and not (self.action and self.t is t):
            self.chat.history.add(t['id'], 'assistant', t['state']+'  ·  '+t['message'])
            if self.chatting() and self.t is t:
                self.chat.refresh()

    def update_task(self, **kw):
        super().update_task(**kw)
        if getattr(self, 'mcp', None) and self.mcp.job:
            if (self.action == 'local_scan' and kw.get('candidates')) or (
                    self.action == 'check' and kw.get('check')):
                self.mcp.saved = True

    def request(self, text, *, approved=None):
        if self.busy or self.action:
            return
        self.action = 'request'
        self.show_proposal = False
        self.chat.picture_focus = False
        self.scope_queue=[]
        self.scope_results=[]
        self.scope_ok=False
        self.automatic_plan = False
        self.focus_number = None
        self.auto_queue = []
        self.lyric_skips = []
        self.auto_batch = False
        self.step = None
        self.reply = ''
        self.previous_video = self.t and self.t['video']
        self.previous_sample = self.t and self.t.get('sample')
        self.previous_subtitle = self.t and self.t.get('subtitle')
        self.previous_cover = self.t and self.t.get('cover')
        self.request_goal = text
        self.after_candidates=None
        self.direct_upload = approved is None and text.strip()=='上传并填稿'
        self.show_candidates = False
        self.picker_flags = {}
        self.retry_picks = ()
        picker = self.chat.picker
        self.checked_spans = {picker.intervals[n-1] for n in picker.selected()} if picker else set()
        self.previous_focus_span=None
        if picker and picker.songs.currentItem():
            index=picker.songs.indexOfTopLevelItem(picker.songs.currentItem())
            if 0<=index<len(picker.parts):
                self.previous_focus_span=c.interval(picker.parts[index])
        self.pause_preview()
        self.say('')
        try:
            if len(text) > 2000:
                raise ValueError('请将消息缩短到 2000 字以内。')
            command = approved or agent.parse(text)
            if not approved and self.t and (not command or command[0] in ('view_cover','art','pictures')):
                picture=pictures.command(text,self.chat.gallery.key)
                if picture:
                    command=('pictures',picture)
            if not approved and self.t and self.t['kind']=='clip':
                if not command and c.re.fullmatch(r'(?:这首的?)?(?:开头|起点|开始|结尾|终点|结束)(?:提前|往前|延后|推迟|往后)(?:半|\d{1,4}(?:\.\d{1,3})?)秒',text.strip()):
                    move=agent.parse('第1首'+c.re.sub(r'^这首的?','',text.strip()))
                    if move and move[0]=='shift_candidate':command=('shift_clip',move[1][1:])
                command=clip_review.route(self.t,text,command)
            if not approved and picker and self.t and self.t['kind']=='recording':
                # Bare batch verbs refer to checked songs. Never widen to the recording.
                verb=c.re.sub(r'\s+','',text).rstrip('。！!')
                if c.re.fullmatch(r'(?:帮我|请)?(?:重新识曲|重新识别歌名|重查歌名|合并|合并成一首)(?:一下)?',verb):
                    if '合并' in verb:
                        command=('join_parts',picker.selected())
                    else:
                        command=agent.parse('勾选的歌名重新识别')
            if (not approved and command and command[0]=='title_target' and command[1][1]=='retry'
                    and c.re.search(candidate_commands.CHECKED,text) and not song_intent.ORDER.search(text)):
                command=('scope_help',None)
            if not approved and self.t and self.t['kind']=='recording' and not (command and command[0]=='pictures'):
                command=song_intent.route(self,text,command)
            if not command and self.t and self.t['kind']=='recording':
                # A failed ID lookup must not become a recording-wide planning request.
                if c.re.search(r'\d',text) and candidate_commands.RECHECK_HINT.search(text):
                    command=('number_help',None)
                else:
                    command=candidate_commands.contextual(self,text)
            if not approved and self.t and self.t['kind']=='recording' and (not command or command[0]=='set' and command[1][0]=='song'):
                command = title_review.follow_up(self,text) or command
            self.title_focus = None
            if self.chat.picker and not command and c.re.fullmatch(r'\d+(?:\s*[,，、 ]\s*\d+)*',text):
                command = agent.parse('选'+text)
            if not approved and not self.mcp.job:
                command=director.route(self,text,command)
            # Navigation and cancelled file pickers should not clutter the old project.
            if text and (not command or command[0] not in ('import','product','editor','settings','people','art','draft','rename')):
                self.chat.append('user', text)
            if command:
                self.execute(*command)
            elif self.chat.authorize_planning():
                if self.t and not self.t['locked']:
                    self.start_plan(text)
                else:
                    self.interpret(text)
            if not self.busy:
                self.finish()
        except Exception as e:
            self.finish(str(e))

    def interpret(self, text):
        self.action = 'interpret'
        previous = self.chat.previous_goals(text)

        def ready(result):
            command, answer = result
            if answer:
                self.reply = answer
            elif ask(self, '确认 Agent 操作', '建议在当前项目执行以下指令\n\n'+command+'\n\n继续？'):
                self.chat.append('assistant','将执行“'+command+'”。')
                self.say('')
                self.execute(*agent.parse(command))
            else:
                self.reply = '已取消，没有执行建议的操作。'
        self.run('DeepSeek 正在理解请求…',
                 lambda _:agent.suggest(self.cfg,self.t,text,previous),ready)

    def finish(self, error=''):
        if not self.action:
            return
        self.mcp.finish(error)
        follow=getattr(self,'after_candidates',None)
        self.after_candidates=None
        if follow and not error and self.t is follow[0] and self.t['candidates'] and not self.t['locked']:
            try:
                self.chat.refresh()
                director.select(self,follow[1])
            except Exception as exc:
                error=str(exc)
        if getattr(self,'scope_queue',None) or getattr(self,'scope_results',None):
            try:
                if candidate_commands.resume(self,error):
                    return
            except Exception as exc:
                self.scope_queue=[]
                error=str(exc)
        if self.plan_loop:
            try:
                if self.observe_plan(error):
                    return
            except Exception as exc:
                self.plan_loop = None
                error = str(exc)
        if self.automatic_plan and not self.project_batch and self.t and self.t.get('sample') and self.t.get('cover'):
            if agenda.read(self,self.t['id']).get('kind')=='sample':
                agenda.save(self,self.t['id'],dict(kind='sample',todo=''))
        if self.project_batch:
            try:
                if self.project_batch.advance(self,error):
                    return
                error = ''
            except Exception as exc:
                error = '批量歌切已停止，已完成部分保留。\n'+str(exc)
            self.project_batch = None
        if not error and self.step and self.step.action=='scan' and self.t['candidates']:
            self.advance('scan',self.candidate_intervals())
        if self.action=='choose_after_scan' and not error and self.t['candidates']:
            self.action = 'produce'
            self.chat.append('assistant',agent.candidates(self.t))
            self.produce_next()
            if self.busy or not self.action:
                return
        if (not error and self.t and self.t.get('clip_proposal') and self.t.get('cover')
                and self.t['cover']!=self.previous_cover):
            try:
                clip_review.show(self)
            except (ValueError,OSError) as exc:
                error='无法预览封面，请检查图片。'+str(exc)
        action, self.action = self.action, None
        if getattr(self,'auto_queue',None):
            remaining = len(self.auto_queue)
            self.auto_queue = []
            message = f'后续 {remaining} 个项目已保留。打开单曲后可发送“自动歌切”继续。'
            if error:
                error += '\n'+message
            else:
                self.reply += '\n'+message
        if getattr(self,'lyric_skips',None):
            note = '以下单曲的歌词待核，已保留项目和素材。\n'+'、'.join(self.lyric_skips)
            if error:error += '\n'+note
            else:self.reply += '\n'+note
            self.lyric_skips = []
        self.auto_batch = self.automatic_plan = False
        if not self.chatting():
            self.chat.running(False)
            return
        t = self.t
        key = t['id'] if t else ''
        if self.chat.project != key and action in ('candidate','cut','parent') and not error:
            self.chat.append('assistant', '已切换到“'+agent.project_name(t)+'”。')
        self.chat.refresh()
        if getattr(self,'show_proposal',False):
            self.chat.picture_focus=False
            self.chat.picture_context.hide()
            self.chat.gallery.select('cover',automatic=True)
            self.chat.update_guide()
        self.chat.running(False)
        msg = error or self.reply
        if not msg and action=='review_lyrics':
            msg = ('已保存校对后的单曲字幕。原文件保留，已导出的歌切需重新导出才能更新歌词。'
                   if t.get('subtitle') and t['subtitle']!=self.previous_subtitle else '未保存新的时间轴，原字幕保留。')
        if not msg and action in ('import','product','rename','people','folder','play','play_sample','play_speech','view_cover'):
            return
        if not msg and action in ('scan','local_scan','refine','choose_after_scan','pick'):
            self.show_candidates = True
            msg = self.status.toolTip()
        if not msg and t and t.get('titles') and (action=='show_titles' or
                action in ('titles','local_title') and self.status.toolTip()):
            self.chat.update_guide(choosing_title=True)
            msg = agent.title_choices(t)
        if not msg and action in ('export','raw') and t['video'] and t['video']!=self.previous_video:
            msg = '成片已导出并通过解码检查。\n'+t['video']
        elif not msg and action in ('export','raw','produce') and t['kind']=='clip':
            msg = '未完成导出，原文件保留。\n'+agent.summary(t)
        if not msg and action in ('publish','resume','verify','register') and t['state'] in (*c.ACTIVE,'待人工发布','已登记发布','待处理'):
            msg = agent.summary(t)
        if not msg and action == 'check' and t.get('check'):
            msg = agent.materials(t,self.cfg)+'\n> 核对无误后，可以说「上传并填稿」。最后由你在 B 站发布。'
        if not msg and action=='reframe' and t.get('sample') and t['sample']!=self.previous_sample:
            msg='**已重新取景** · 本机多帧定位人物，正片会沿用这个取景框。原小样保留在历史版本。'
        if not msg and action == 'sample' and t.get('sample') and t['sample']!=self.previous_sample:
            msg = '已生成带声小样。\n'+t['sample']
            if c.intro_active(t):
                msg += '\n'+agent_intro.describe(t)
        if not error and t and action in ('sample','export','raw','produce'):
            from .speech_edit import render_summary
            path,old=(t.get('sample'),self.previous_sample) if action=='sample' else (t.get('video'),self.previous_video)
            if path and path!=old and (summary:=render_summary(path)):
                msg += '\n'+summary
            from .inspection import receipt
            if path and path!=old and (qc:=receipt(path)):
                msg+='\n'+qc
        if self.show_candidates and not error:
            if action in ('refine','scan','pick','choose_after_scan','local_scan') and self.checked_spans and not self.retry_picks:
                self.retry_picks = [i for i,s in enumerate(t['candidates'],1) if c.interval(s) in self.checked_spans]
            if msg:
                self.chat.append('assistant',msg)
            if self.picker_flags:
                self.chat.append('filtered', json.dumps(self.picker_flags))
            else:
                self.chat.append('picker' if t['candidates'] else 'assistant',agent.candidates(t))
            if self.chat.picker and self.retry_picks:
                self.chat.picker.restore_selection(self.retry_picks)
            self.chat.save_checks()
            if self.chat.picker and not self.focus_number and self.previous_focus_span:
                self.focus_number=next((n for n in self.chat.picker.visible_numbers
                    if c.interval(self.chat.picker.parts[n-1])==self.previous_focus_span),None)
            if self.chat.picker and self.focus_number:
                self.restoring_picks=True
                try:
                    self.chat.picker.songs.setCurrentItem(self.chat.picker.items[self.focus_number-1])
                finally:
                    self.restoring_picks=False
            return
        if self.checked_spans and t and t['kind']=='recording' and self.chat.project==t['id'] and not self.chat.picker:
            preserved=[n for n,p in enumerate(t['candidates'],1) if c.interval(p) in self.checked_spans]
            if preserved and action not in ('build','batch','candidate','join_parts','undo_polish','clear_picks'):
                self.chat.bubble('picker','')
                self.chat.picker.restore_selection(preserved)
        if not msg:
            msg = self.status.toolTip() or '已取消，未继续执行。'
        self.chat.append('assistant',msg)

    def cantonese_transcript(self,number=None):
        t=self.t
        clip=t['kind']=='clip'
        span=c.interval(t) if clip else c.interval(t['candidates'][number-1]) if number else None
        label='当前单曲' if clip else f'第 {number} 首' if number else '整场录播'
        def done(filename):
            if self.t is not t or t['locked'] or (clip and span!=c.interval(t)) or (
                    number and (number>len(t['candidates']) or span!=c.interval(t['candidates'][number-1]))):
                raise ValueError('项目或切点已变化，未应用转写结果。')
            rows=c.subtitles(filename)
            if not number:
                values=dict(transcript=filename,transcript_language='yue',message='已保存粤语转写。')
                if not clip and autocut.awaiting_pick(t):
                    values['auto_pick']=autocut.pick_token(dict(t,**values))
                self.update_task(**values)
            detail='单独保存，未替换整场字幕' if number else '已作为本项目转写草稿，原文件保留'
            preview='\n'.join(f'{c.clock(a)}  {s}' for a,b,s in rows[:6])
            self.reply=(f'## {label} · 本地粤语转写\n共 {len(rows)} 条，{detail}。歌名和切点未改。\n\n'
                        f'**前几句 · 待校对**\n{preview}\n\n字幕文件\n{filename}')
        self.run(label+' · 正在本机用粤语转写…',
                 lambda report:c.transcribe(t,report,language='yue',span=span),done,cancellable=True)

    def retry_titles(self,*,interrupted_only=False):
        root = self.t
        if root['kind']!='recording':
            self.reply = '请在左侧选择原录播，再发送“重新识别未核实歌名片段”。'
            return
        parts = root['candidates']
        if not parts:
            self.reply = '本场还没有候选片段。请先发送“帮我挑歌”或“本地分段”。'
            return
        self.show_candidates = True
        if self.chat.picker:
            self.retry_picks = self.chat.picker.selected()
        indices = recognition.retry_indices(root,self.tasks,self.retry_picks)
        if interrupted_only:
            missed=set(recognition.missed_numbers(parts))
            existing=self.existing()
            indices=[i for i in indices if i+1 in missed and c.interval(parts[i]) not in existing]
            if not indices:
                self.reply='没有因指纹识曲中断而漏查的待核歌曲。已建项目和已确认的歌名保持不变，未联网。'
                return
        if self.plan_loop and self.plan_step.args.get('skip_existing'):
            existing = self.existing()
            indices = [i for i in indices if c.interval(parts[i]) not in existing]
        labels=song_evidence.confirmed_titles(self)
        restored={}
        if labels and indices:
            import copy
            existing=self.existing()
            for i in indices:
                part=copy.deepcopy(parts[i])
                if song_evidence.restore(root,[part],labels,existing):
                    restored[i]=part
            if restored:
                selection.ensure_source(root)
                merged=[restored.get(i,s) for i,s in enumerate(parts)]
                payload=dict(root,candidates=merged)
                if root.get('music')==parts:
                    payload['music']=merged
                if autocut.awaiting_pick(root):
                    payload['auto_pick']=autocut.pick_token(payload)
                self.store.save(root['id'],payload)
                root.update(payload)
                parts=merged
                self.plan_saved=True
                indices=[i for i in indices if i not in restored]
                self.chat.append('assistant','沿用同一录播已确认的歌名 · '+'、'.join(
                    f"第 {i+1} 首《{s['song']}》" for i,s in restored.items()))
                if not indices:
                    self.reply='所需歌名已从本机历史恢复，未调用联网识曲。'
                    return
        if not indices:
            if self.plan_loop:
                self.plan_unavailable = '没有符合条件的待核片段'
            self.reply = '没有可复核的片段。已跳过高把握、手改、已预检或正在上传的项目，以及未被选用的“不选”片段。未联网识曲。'
            return
        selection.ensure_source(root)
        targets = [parts[i] for i in indices]
        tools = recognition.fingerprint_tools(self.cfg)
        if interrupted_only and not tools:
            self.reply='指纹工具暂不可用。已保留漏查记录，修复安装后可再说「补查漏识」。'
            return
        try:
            rows = c.subtitles(root['transcript']) if root['transcript'] else []
        except (OSError,ValueError):
            rows = []
        groups = selection.evidence(targets,rows,context_ms=0)
        deep = bool(groups and ((c.CONFIG/'deep.bin').is_file() or os.getenv(providers.ENV['deep'])))
        can_probe = tools and any(s['end']-s['start']>=12000 for s in targets)
        number_list = '、'.join(str(i+1) for i in indices)
        notes = [f'本场 {len(parts)} 段，只复核 {len(indices)} 段（编号 {number_list}）。',
                 '保留切点和选曲建议。仅在多次指纹命中或多种线索一致时更新歌名，并同步未手改、未制作的单曲。']
        if can_probe:
            notes.append('改换采样位置，向网易云发送本机提取的音频指纹，'+recognition.PROBE_NOTICE)
        if deep:
            notes.append(f'向 DeepSeek 发送目标区间、语音提示、段内字幕和指纹结果，最多 {len(groups)} 次，可能计费。')
        if groups:
            notes.append('向 LRCLIB 查询候选歌名，在本机比对歌词。')
        else:
            notes.append('没有现成的片段字幕。')
        if song_evidence.deep_ready():notes.append(song_evidence.CREDIT_NOTICE)
        fallback=song_evidence.available(self.cfg)
        if fallback:notes.append(song_evidence.NOTICE)
        can_check_lyrics = any(targets[b['id']]['song'] and len(b['lines'])>=2
                               for group in groups for b in group)
        if not (deep or can_probe or can_check_lyrics or fallback):
            if self.plan_loop:
                self.plan_unavailable = '无可用识曲线索，保留原歌名'
            self.reply = f'找到 {len(indices)} 段待核歌名，暂时没有可用的识曲线索。可先说「本地转写」，再到「模型与路径设置」配置 DeepSeek。未联网识曲。'
            return
        if not c.auto_services(self) and not ask(self,'重新识别未核实歌名','\n\n'.join(notes)+'\n\n确认联网复核？'):
            self.reply = '已取消，未联网识曲，原有歌名和切点已保留。'
            return

        if interrupted_only:
            self.chat.append('assistant',f'只补查指纹中断的第 {number_list} 首，切点保持不变。')

        def done(result):
            checked,issues = result
            merged = list(parts)
            confident = []
            pending = []
            for i,seg in zip(indices,checked,strict=True):
                merged[i] = seg
                if recognition.title_verified(seg):
                    old = parts[i]['song'] or '待识曲'
                    name = seg['song'] if seg['song']==old else old+' → '+seg['song']
                    confident.append(f"{i+1:02}  {name}  ·  {seg['recognition']}")
                else:
                    pending.append(str(i+1))
            synced = self.save_selection(merged,issues,rechecked=checked)
            lines = [f'复核了 {len(checked)} 段，{len(confident)} 段高把握，{len(pending)} 段仍待核。同步了 {synced} 个单曲项目。']
            lines.extend(confident)
            if pending:
                lines.append('仍待核的编号为 '+'、'.join(pending)+'。已保留原歌名，请试听确认。')
            if notice:=recognition.interruption_report(merged):
                lines.append(notice)
            self.reply = '\n'.join(lines+issues)
        self.run('正在复核待定歌名…',lambda p:song_evidence.recheck(
            root,indices,groups,self.cfg,p,deep,tools),done,cancellable=True)

    def build_selected(self, numbers, *, production=None):
        t = self.t
        self.show_candidates = True
        if not numbers:
            self.reply = '请先勾选要做的歌。' if t['candidates'] else ''
            return
        if any(n<1 or n>len(t['candidates']) for n in numbers):
            self.reply = '有编号超出本场候选范围，本次没有建项目。'
            return
        if not self.mcp.job and self.chat.picker and set(numbers) - self.chat.picker.visible_numbers:
            self.retry_picks=self.chat.picker.selected()
            self.chat.desk.search.clear()
            self.chat.desk.tabs[0].click()
            self.reply = '部分目标在筛选范围外，已显示全部候选并保留勾选。请核对后再说“建立项目”。'
            return
        existing = self.existing()
        indices = [n-1 for n in numbers if c.interval(t['candidates'][n-1]) not in existing]
        if not indices:
            self.reply = '这些片段已建过项目，保留原有的切点和成片。'
            self.chat.expand_project = t['id']
            return
        if not self.choose_artist():
            self.reply = '未选择主播，没有建立项目。'
            return
        self.picker_step()
        self.advance('select',numbers)
        created = self.batch(indices=[n-1 for n in self.step.selected],mode=c.LIVE)
        self.advance('build')
        self.show_candidates = False
        self.chat.search.clear()
        self.chat.expand_project = t['id']
        names = '、'.join(agent.project_name(clip) for clip in created)
        self.reply = f'已在左侧“{agent.project_name(t)}”下新建 {len(created)} 个单曲项目。\n{names}'
        if len(created)<len(numbers):
            self.reply += '\n已跳过重复片段。'
        self.reply += '\n点左侧歌名就能继续制作。其他候选仍可在“候选歌曲”里选择。'
        if production is not False:
            autocut.continue_after_pick(self,t,created,explicit=production is True)

    def choose_artist(self):
        if self.t['artist']:
            return True
        if not self.performers:
            val,ok = QInputDialog.getText(self,'添加主播','输入演唱者名称，稍后可在主播管理中补充资料。')
            if ok and val.strip():
                self.set_field('artist',val.strip())
                self.reply = ''
            return bool(self.t['artist'])
        val, ok = QInputDialog.getItem(self,'选择主播','请先指定演唱者',
                                      [performers.profile(self.cfg,k)['name'] for k in self.performers],0,False)
        if ok and val:
            self.set_field('artist',val)
            self.reply = ''
        return bool(self.t['artist'])

    def set_field(self, field, value):
        if field == 'project_name':
            if not value or len(value)>90 or '\n' in value:
                raise ValueError('项目名请使用 1 至 90 个字符。')
            self.t[field] = value
            self.persist()
            self.reply = '项目已改名为“'+value+'”。'
            return
        if self.t['locked']:
            raise ValueError('正在上传或核验，请稍后再试。')
        if self.t['kind']=='recording' and field!='artist':
            raise ValueError('请先选一段建立单曲，再修改歌曲资料。')
        if field=='title' and len(value)>80:
            raise ValueError('投稿标题请控制在 80 字以内。')
        widget = self.fields[field]
        if isinstance(widget,QComboBox):
            index = widget.findText(value)
            if field == 'artist':
                if index<0:
                    index = widget.findData(value)
                if index<=0 or not widget.itemData(index):
                    values=performers.new_profile(value)
                    performers.validate(self.cfg,self.performers,'',values)
                    if not ask(self,'添加主播',f'创建并选用「{value}」？默认使用直播原画，形象生图关闭。\n'
                               f'B 站昵称默认同名，可在主播管理修改。标签为 {values["default_tags"]}。'):
                        self.reply='已取消添加。'
                        return
                    self.save_performer(value,values,True)
                    self.reply=f'已选择主播「{value}」。'
                    return
            elif value not in (c.STATEMENTS[1:] if field=='statement' else c.VIDEO_GUIDES):
                raise ValueError('可选值有 '+ '、'.join(c.STATEMENTS[1:] if field=='statement' else c.VIDEO_GUIDES))
            widget.setCurrentIndex(index)
            if self.t[field] != (widget.itemData(index) if field=='artist' else value):
                self.reply = '未修改。'
                return
        else:
            widget.setText(value)
        self.persist()
        name = next(label for label,key in agent.FIELDS.items() if key==field)
        self.reply = '已保存'+name+'。\n'+agent.summary(self.t)

    def select_clip(self, action, arg):
        t = self.t
        if action=='candidate':
            number, export = arg
            if t['kind'] != 'recording' or not 1 <= number <= len(t['candidates']):
                raise ValueError('请在录播项目里查看候选歌曲，并选择列表中的编号。')
            seg = t['candidates'][number-1]
            start, end, song = seg['start'], seg['end'], ''
        else:
            start, end, song, export = arg
            number = None
            seg = dict(start=start,end=end,song=song,origin='手动切点',reason='请试听确认')
        if not 0 <= start < end <= t['duration'] or end-start < 500:
            raise ValueError(f"请核对起止时间。录播时长为 {c.clock(t['duration'])}，片段至少需要半秒。")
        created = None
        if t['kind'] == 'recording':
            if not self.choose_artist():
                return
            old = self.existing().get((start,end))
            if old:
                self.open_segment(seg,number)
                if (self.t['start'],self.t['end'])!=(start,end) or (song and self.t['song']!=song):
                    self.reply = '这段已建过单曲，保留先前调整的切点和歌名。请核对后再导出。\n'+agent.summary(self.t)
                    return
            else:
                clip = self.make_clip(seg,number)
                # Quick cuts start with the source picture. The editor still offers all seven modes.
                clip['video_mode'] = c.LIVE
                self.new(clip)
                created = clip
        else:
            self.a.setText(c.clock(start))
            self.b.setText(c.clock(end))
            if not self.times():
                raise ValueError('切点未保存，请核对时间。')
            if song:
                self.set_field('song',song)
        if self.t['locked']:
            self.reply = agent.summary(self.t)
            return False
        if export:
            self.enter_clip()
            self.action = 'export'
            self.reply = ''
            self.export()
        else:
            self.reply = agent.summary(self.t)+'\n可以制作小样，或核对切点后导出正片。'
            if created and action=='candidate' and self.action=='candidate':
                autocut.continue_after_pick(self,t,[created])
        return True

    def enter_clip(self):
        if self.chat.project!=self.t['id']:
            self.chat.append('assistant','已切换到“'+agent.project_name(self.t)+'”。')
            self.chat.refresh()
        self.previous_video = self.t['video']

    def produce(self):
        t = self.t
        recording = t['kind']=='recording'
        thread = 'produce:'+t['id']
        saved = self.workflow.current(t.get('agent_run') or thread)
        if not recording and saved and saved.action=='materials' and t['video'] and (
                t.get('agent_checkpoint')==saved.checkpoint):
            self.step = saved
        else:
            self.step = self.workflow.start(thread,'produce',recording=recording,
                intervals=self.candidate_intervals() if recording else (),
                has_video=bool(t['video']) or t['kind']=='product',replace=True)
        self.produce_next()

    def produce_next(self):
        if self.step.action=='scan':
            self.action = 'choose_after_scan'
            return self.hybrid()
        if self.step.action=='select':
            parts = self.t['candidates']
            options = [f"{i}. {part['song'] or '待识曲'}    {agent.span(part)}"
                       for i,part in enumerate(parts,1)]
            choice,ok = QInputDialog.getItem(self,'选一首歌','选择要制作并投稿的片段',options,0,False)
            if not ok:
                return
            self.advance('select',[options.index(choice)+1])
        if self.step.action=='open_clip':
            if not self.select_clip('candidate',(self.step.selected[0],False)):
                return
            self.enter_clip()
            self.advance('open_clip',bool(self.t['video']))
        self.reply = ''
        self.t['agent_run'] = self.step.thread
        self.persist()
        if self.step.action=='export':
            if self.choose_artist():
                self.export()
            return
        if self.step.action=='materials':
            self.guided_post()

    def guided_post(self):
        self.action = 'publish'
        t = self.t
        t['agent_checkpoint'] = self.step.checkpoint
        self.persist()
        self.reply = '已暂停，资料保存在本机。回复“继续制作”可接着准备投稿。'
        if not self.choose_artist():
            return
        if not t['video']:
            self.pick_video()
            if not t['video']:
                return
        if not t['original']:
            self.reply=agent.materials(t,self.cfg)+'\n> 补齐资料后可发送「继续制作」。'
            return
        for key,label in (('song','歌名'),('title','投稿标题')):
            if t[key]:
                continue
            default = ''
            if key=='title':
                default = next(iter(t.get('titles',[])),providers.title_prefix(t))
            value,ok = QInputDialog.getText(self,'准备投稿','请填写'+label,text=default)
            if not ok or not value.strip():
                return
            self.set_field(key,value.strip())
            self.reply = '已暂停。回复“继续制作”可接着准备投稿。'
        if not t['cover']:
            self.pick_cover()
            if not t['cover']:
                return
        if t['statement'] not in c.STATEMENTS[1:]:
            self.execute('statement',None)
            if t['statement'] not in c.STATEMENTS[1:]:
                return
        self.action = 'publish'
        self.reply = ''
        self.prepare_post(True)

    def raw_export(self):
        t = self.t
        if not self.choose_artist():
            return
        if not ask(self,'原画导出',f"{c.byline(t)}  ·  {c.clip_name(t)}\n{agent.span(t)}\n"
                   '直接截取录播画面和原音，不加字幕、前置或音轨处理。成功后设为当前成片，保留旧文件。继续？'):
            return

        def done(path):
            self.invalidate()
            self.update_task(video=path, rendered_mode=c.LIVE, folder=str(Path(path).parent),
                             state='待预检', message='已按原画导出，保留原制作参数。')
        self.run('正在剪辑录播原画…',lambda p:c.export_cut(dict(t,burn=False),self.cfg,p),done,cancellable=True)

    def prepare_post(self, publish):
        t = self.t
        needed = agent.missing(t)
        if needed:
            self.reply = ('投稿还缺'+'、'.join(needed)+'。\n'
                          '可输入“歌名：曲名”“查原唱”“原唱：歌手名”“生成标题”“选择封面”或“创作声明”。'
                          '发送「投稿资料」可查看当前内容。')
            return
        if not publish:
            return self.check()
        if self.step is None:
            self.step = self.workflow.start('produce:'+t['id'],'produce',
                                            recording=False,has_video=True,replace=True)
        self.advance('materials')

        def ready(result):
            self.update_task(**result,state='已预检',message='预检通过，请核对资料。')
            self.advance('preflight')
            self.reply = '本次预检通过，尚未开始上传。'
            if self.direct_upload:
                self.advance('confirm_upload',True)
            self.send('fill',direct=self.direct_upload)
            if self.busy:
                self.reply = ''
        self.invalidate()
        self.persist()
        self.run('正在核对成片、音轨和投稿资料…',lambda _:c.preflight(t,self.cfg),ready)

    def execute(self, action, arg):
        self.action = action
        t = self.t
        common = {'import':self.add_source, 'product':self.add_product, 'people':lambda:self.manage_performers(create=arg=='new'),
                  'settings':self.open_settings, 'folder':self.open_dir}
        if action=='recording_folder':
            if arg:
                self.reply=self.library.add(arg)
            else:
                self.library.show()
                self.reply=f'已添加 {len(self.library.roots)} 个录播文件夹，后台会自动查找新录播。' if self.library.roots else '尚未添加录播文件夹。'
            return
        if action=='refresh_folders':
            if not self.library.roots:
                self.reply='先点左侧「添加文件夹」，或发送「添加文件夹」加完整路径。'
                return
            self.library.refresh()
            self.reply='正在扫描录播文件夹。新录播会出现在左侧项目中。'
            return
        if action in common:
            return common[action]()
        if action=='confirm_services':
            cfg=dict(self.cfg,auto_services=False)
            self.store.save('settings',cfg)
            self.cfg=cfg
            self.auto_services_box.setChecked(False)
            self.chat.cloud_allowed=False
            self.chat.goals.clear()
            self.reply='已恢复逐次确认。新任务联网和调用付费服务前会先询问。'
            return
        if action=='stop_planning':
            self.chat.cloud_allowed=False
            self.chat.planning_revoked=True
            self.chat.goals.clear()
            self.reply='已撤回本次云端规划授权并清除临时上下文，下一次需要使用时会重新询问。'
            return
        if action=='walkthrough':
            self.reply=self.chat.walkthrough()
            return
        if action=='help':
            self.reply = '## 可以直接告诉我目标\n- 挑出完整、没插话的歌，建好项目\n- 剩下几首都做了，每首风格尽量不同\n- 封面不动，换成电台，不要精彩前置\n- 记住主播：眼镜严格参考人设图\n- 查看任务、继续任务、质量检查\n\n'+agent.HELP
            return
        if action=='memory':
            return memory.execute(self,arg or ('list',0,''))
        if action=='task_status' and t:
            self.reply=agenda.status(self)
            return
        if action in ('status','progress'):
            self.reply = self.chat.progress_report() if t and action=='progress' else agent.summary(t)
            if t and t['locked'] and t['state'] in c.ACTIVE:
                self.reply += '\n上传完成后会自动核验，请保持原页面打开。'
            return
        if not t:
            self.reply = agent.summary(None)
            return
        if action=='submission':
            from . import submission_status
            return submission_status.run(self)
        if action=='credit_help':
            self.reply='在单曲中发送「查原唱」联网核对并补齐空缺。只想查看可问「原唱是谁」。'
            return
        if action=='lookup_credit':
            from . import original_credit
            return original_credit.run(self,readonly=arg=='read')
        if t.get('clip_proposal') and not t.get('video') and action in clip_review.BLOCKED:
            self.reply='请先查看并确认单曲方案。'+clip_review.HELP
            return
        if action=='editor':
            if t['kind']=='clip':return self.edit_cut()
            if t['kind']=='recording':
                self.reply='在歌曲工作台选择歌曲，双击展开底部波形。' if t['candidates'] else '发送「自动歌切」开始选曲。'
                return
            action='materials'
        if action=='clip_trim':return self.save_clip_trim(*arg)
        if action=='shift_clip':return self.edit_cut(arg)
        if action in ('save_trim','reset_trim'):
            desk=self.chat.desk
            if t['kind']=='clip' and not desk.single and (t['id'],*c.interval(t)) in desk.drafts:
                self.edit_cut()
            if not desk.wave or desk.key not in desk.drafts:
                self.reply='没有待保存的切点。'
                return
            if action=='reset_trim':
                desk.revert()
                self.reply='已还原本次修改前的切点。'
                return
            if desk.single:return self.save_clip_trim(desk.key,desk.wave.region)
            return self.execute('desk_trim',(desk.index,desk.key,desk.wave.region))
        if (t['kind']=='clip' and (t['id'],*c.interval(t)) in self.chat.desk.drafts and
                action in ('make','produce','sample','export','raw','autocut','auto_clip','clip_review') and
                (action!='clip_review' or arg=='confirm')):
            self.edit_cut()
            self.reply='切点尚未保存。请先说「保存切点」或「还原切点」，再继续制作。'
            return
        if action in ('art','pictures','autocut','auto_clip','plan_video','refresh_proposal'):
            self.chat.cut_project=None
        if action=='art':
            self.reply='## 标题与封面\n**标题**　'+(t['title'] or '未填写')+'\n**封面**　'+('已就绪' if t['cover'] else '待制作')
            self.reply+='\n\n可说「生成标题」「标题：新标题」「查看封面」或「生成封面」。'
            if t['cover']:self.chat.gallery.select('cover',automatic=True)
            return
        if action=='draft' and t['kind']!='recording':
            self.reply=agent.materials(t,self.cfg)
            if t.get('message'):self.reply+='\n\n**最近进度**　'+t['message']
            return
        if action=='materials':
            self.reply=agent.materials(t,self.cfg)
            return
        if action=='pictures':
            request=arg or pictures.command(self.request_goal,self.chat.gallery.key)
            if not request:
                self.reply='请先打开有图片的单曲。'
                return
            return pictures.execute(self,request)
        if action=='rename':
            value,ok = QInputDialog.getText(self,'重命名项目','只修改 Agent 中的项目名',text=agent.project_name(t))
            if ok:
                self.set_field('project_name',value.strip())
            return
        if action=='set':
            return self.set_field(*arg)
        if action=='parent':
            if t['parent_id'] not in self.nodes:
                raise ValueError('这个项目没有关联的录播。')
            self.go_parent()
            self.reply = agent.summary(self.t)
            return
        if action=='render_history':
            self.reply=render_history.describe(t)
            return
        if action=='play_history':
            key,number=arg
            rows=t.get('render_history',[])
            if not 1<=number<=len(rows) or not render_history.available(rows[number-1],key):
                self.reply='这个编号没有可用的对应文件，请发送「查看历史成片」。'
                return
            self.open_media(rows[number-1][key])
            self.reply='已请求播放历史'+('小样' if key=='sample' else '成片')+f' {number:02}，当前项目保持不变。'
            return
        if action=='play_speech':
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            result=t.get('speech_result',{})
            path=Path(result.get('path',''))
            if (not path.is_file() or path.suffix.lower()!='.wav' or
                    (result.get('start'),result.get('end'))!=c.interval(t) or result.get('identity')!=t.get('identity')):
                self.reply='当前切点还没有修复音轨。可以发送「消除说话声」。'
            elif not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                self.reply='未能启动播放器。音轨已保存在 '+str(path)
            return
        if action in ('play','play_sample','view_cover'):
            return self.open_file({'play':'video','play_sample':'sample','view_cover':'cover'}[action])
        if action=='account':
            return self.browser('open')
        if t['locked'] or t['state'] in c.ACTIVE:
            self.reply = '正在上传或核验，请稍后再试。\n'+agent.summary(t)
            return
        if action=='intro_help':
            self.reply=('**可以只换前置**　发送「换一段前置」会避开原选段，先出新小样，正片内容不变。'
                        '要重新调整整首请说「重做成片」。旧文件会保留。' if c.intro_active(t) else agent_intro.describe(t))
            return
        if action=='redo_help':
            self.reply=('当前没有待确认的操作。要退回制作请直接说「重做成片」，只换开头可说「换一段前置」。'
                        if t.get('video') else '当前没有待放弃的成片。可说「自动歌切」查看方案。')
            return
        if action in ('redo_clip','replace_intro'):
            if self.mcp.job or self.plan_loop:
                self.reply='请在单曲中直接发送重做要求。'
                return
            if action=='replace_intro':
                return agent_intro.replace_preview(self)
            render_history.reopen(t)
            self.persist()
            self.load()
            self.reply=('**已回到制作阶段**　旧成片或小样已存入「历史版本」，保留切点、封面、字幕和制作设置。\n\n'
                        '可直接修改，或发送「自动歌切」查看方案。')
            return
        if action=='clip_review':
            return clip_review.execute(self,arg)
        if action=='refresh_proposal':
            if t['kind']=='clip' and t.get('clip_proposal'):
                return autocut.start_clip(self,preview=True)
            self.reply='没有待更新的单曲方案。请先在单曲中发送「自动歌切」。'
            return
        if action=='resume_task':
            return agenda.resume(self)
        if action=='delegate':
            return director.delegate(self,arg)
        if action in ('inspect','inspect_art'):
            from . import inspection
            return inspection.start(self,action)
        if action in ('resume','verify','register'):
            if not c.has_draft(t):
                self.reply='当前资料没有待核验的稿件。'
                return
            return self.register() if action=='register' else self.send(action)
        if action=='artist':
            self.reply = '在右上角选择主播，或回复“主播：名字”。'
            return
        if action=='desk_trim':
            from . import candidate_editor,polish
            index,key,(a,b)=arg
            picker=self.chat.picker
            if (not picker or picker.parts is not t['candidates'] or
                    key!=(t['id'],*c.interval(t['candidates'][index])) or key[1:] in self.existing()):
                raise ValueError('当前候选已变化，请重新选择。')
            selection.ensure_source(t)
            name=t['candidates'][index]['song']
            data=candidate_editor.revise(t,index,name,a,b)
            selected=picker.selected()
            polish.commit(self,data,f'第 {index+1} 首切点已保存，可撤销。',automatic=autocut.awaiting_pick(t))
            self.chat.desk.drafts.pop(key,None)
            self.focus_number=index+1
            self.retry_picks=selected
            return
        if action=='candidate_scope':
            return candidate_commands.start(self,arg)
        if action=='understand_scope':
            return song_intent.understand(self,arg)
        if action=='number_help':
            self.reply='未执行操作。请指定歌曲和动作，例如“06重新识曲”或“勾选06、07”。'
            return
        if action=='scope_help':
            self.show_candidates=bool(t['candidates'])
            picker=self.chat.picker
            self.retry_picks=picker.selected() if picker else []
            self.picker_flags=picker.flags if picker else {}
            count=len(self.retry_picks)
            self.reply=f'已勾选 {count} 首。未发起识曲或建项。可以说“查看勾选的歌曲”或“只重查勾选的歌名”。'
            return
        if action=='cut_projects':
            return autocut.cut_projects(self)
        if action=='autocut':
            if t['kind']=='recording':
                if not self.choose_artist():
                    self.reply = '请先指定主播，未开始自动歌切。'
                    return
                return autocut.AutoRun(self).start()
            if t['kind']=='clip':
                return autocut.start_clip(self,preview=True)
            self.reply = '请选择录播或单曲项目。已有成品可发送“投稿预检”。'
            return
        if action.startswith('yue_'):
            if action=='yue_recording' and t['kind']=='recording':
                return self.cantonese_transcript()
            if action=='yue_transcribe' and t['kind']=='clip' and arg is None:
                return self.cantonese_transcript()
            if action not in ('yue_transcribe','yue_retry') or t['kind']!='recording':
                self.reply='单曲可说「用粤语转写」。录播里可说「第2首用粤语转写」「第2首用粤语重查」或「整场用粤语转写」。'
                return
        if action in ('adjust_candidate','shift_candidate','edit_current','audition','stop_audition','recheck_current',
                      'yue_transcribe','yue_retry',
                      'mark_recommended','clear_picks','listen_selected'):
            if t['kind']=='clip' and (action=='edit_current' or action=='adjust_candidate' and arg is None):
                return self.edit_cut()
            if t['kind']!='recording' or not t['candidates']:
                self.reply='请在录播项目里先发送“自动歌切”找到候选歌曲。'
                return
            picker=self.chat.picker
            number=arg[0] if action=='shift_candidate' else arg
            if number is None and picker and picker.songs.currentItem():
                number=picker.songs.indexOfTopLevelItem(picker.songs.currentItem())+1
            self.show_candidates=True
            self.picker_flags=picker.flags if picker else {}
            self.retry_picks=picker.selected() if picker else []
            if action=='stop_audition':
                self.focus_number=number
                self.reply='已停止试听。'
                return
            if action=='listen_selected':
                if not self.retry_picks:
                    self.reply='还没有勾选歌曲。可以说“勾选第2、4首”。'
                    return
                self.action='listen'
                candidate_commands.remember(self,self.retry_picks)
                return audio_review.review(self,approved_numbers=self.retry_picks)
            if action in ('mark_recommended','clear_picks'):
                self.retry_picks=[]
                if action=='mark_recommended':
                    from .agent_ui import recommended
                    self.retry_picks=sorted(recommended(self,self.picker_flags))
                self.reply=(f'已勾选 {len(self.retry_picks)} 首推荐歌曲。' if action=='mark_recommended' else '已清空勾选。')
                return
            if not number or not 1<=number<=len(t['candidates']):
                self.reply='请按候选原编号指定一首，例如“调整第2首”或“试听第2首”。'
                return
            self.focus_number=number
            if picker and number not in picker.visible_numbers:
                self.picker_flags={}
            if action=='yue_transcribe':
                return self.cantonese_transcript(number)
            if action=='yue_retry':
                return title_review.review(self,number,'retry','',language='yue')
            if action=='recheck_current':
                return title_review.review(self,number,'retry','')
            if action=='audition':
                from .candidate_editor import audition
                return audition(self,number)
            from .candidate_editor import adjust
            try:
                return adjust(self,number,shift=arg[1:] if action=='shift_candidate' else None)
            except (ValueError,OSError) as exc:
                self.reply='未调整候选。'+str(exc)
                return
        if action=='title_target':
            if t['kind']=='recording' and arg[1]=='retry' and arg[0] and 1<=arg[0]<=len(t['candidates']):
                candidate_commands.remember(self,[arg[0]])
            return title_review.review(self,*arg)
        if action=='retry_titles':
            return self.retry_titles()
        if action=='retry_interrupted':
            return self.retry_titles(interrupted_only=True)
        if action in ('polish','undo_polish','join_parts','repair_speech'):
            from . import polish, speech_edit
            if action=='repair_speech':
                if t['kind']!='clip':
                    self.reply = '单曲制作时默认自动消除停唱插话。打开单曲后也可以直接发送「消除说话声」生成处理后的音轨。'
                    return
                return speech_edit.start(self)
            if t['kind']!='recording':
                self.reply = '请先选择原录播。'
                return
            if action=='undo_polish':
                self.show_candidates=bool(t['candidates'])
                self.reply='已取消撤销。'
                return polish.undo(self)
            if action=='join_parts':
                self.show_candidates=bool(t['candidates'])
                self.retry_picks=self.chat.picker.selected() if self.chat.picker else []
                self.reply='已取消合并，切点保持原样。'
                return polish.manual_join(self,arg)
            return polish.start(self)
        if action in ('listen','listen_issues'):
            if arg and (t['kind']!='recording' or any(n<1 or n>len(t['candidates']) for n in arg)):
                self.reply='请核对候选原编号。本次未发送音频。'
                self.show_candidates=t['kind']=='recording'
                return
            self.action = 'listen'
            if arg:
                candidate_commands.remember(self,arg)
            return audio_review.review(self, attention_only=action=='listen_issues', approved_numbers=arg)
        if action=='make':
            action = self.action = {'recording':'scan','clip':'export','product':'check'}[t['kind']]
        if action=='produce':
            return self.produce()
        if action in ('cut','candidate') and t['kind']!='product':
            return self.select_clip(action,arg)
        if t['kind']=='recording':
            if action=='local_transcript':
                selection.ensure_source(t)
                return self.transcribe()
            if action in ('review_issues','review_clean','reviewed'):
                key = {'review_issues':'attention_only','review_clean':'clean_only','reviewed':'listened_only'}[action]
                self.picker_flags = {key:True}
                if not t['candidates']:
                    self.reply = agent.candidates(t)
                    return
                self.picker_step()
                self.show_candidates = True
                self.reply = '按原编号展示。发送“候选歌曲”查看全部。'
                self.retry_picks=self.chat.picker.selected() if self.chat.picker else []
                return
            if action=='pick' and self.picker_step(scan=not any(s.get('verdict') for s in t['candidates']))=='select':
                self.show_candidates = True
                self.reply = '已找到本场的选曲结果。要重新分析可以说“自动选曲”。'
                return
            if action in ('scan','pick'):
                if action=='scan':
                    self.picker_step(scan=True)
                return self.hybrid()
            if action=='local_scan':
                self.picker_step(scan=True)
                return self.local_music(False)
            if action=='refine':
                self.picker_step(scan=True)
                return self.local_music(True,local_only=True)
            if action=='candidates':
                self.picker_step()
                self.show_candidates = True
                self.retry_picks=self.chat.picker.selected() if self.chat.picker else []
                return
            if action in ('batch','build'):
                numbers = arg if action=='build' else self.chat.picker.selected() if self.chat.picker else []
                return self.build_selected(numbers)
            self.reply = '请先从录播里选一首歌。\n'+agent.candidates(t)
            return
        if t['kind']=='clip':
            if action in ('frame_box','edit_lyrics','burn_on','burn_off'):
                if t.get('check') or t.get('video') or t.get('clip_proposal'):
                    self.reply='请先在未导出、已确认方案的单曲中调整。'
                elif action=='frame_box':
                    if t['video_mode']==c.STAGE:return self.edit_frame()
                    self.reply='手动取景适用于常规歌切。'
                elif action=='edit_lyrics':
                    if t.get('subtitle'):return self.edit_lyrics(audition=True)
                    self.reply='请先自动对词。'
                elif t['video_mode']==c.LIVE:
                    self.fields['burn'].setChecked(action=='burn_on')
                    self.persist()
                    self.reply='已开启字幕。' if t['burn'] else '已关闭字幕。'
                else:
                    self.reply='当前视频形式使用同步歌词。'
                return
            if action=='reframe':
                from . import stage as framing_stage
                if t.get('video') or t.get('check') or t.get('clip_proposal') or framing_stage.method(t)!=framing_stage.BOX:
                    self.reply='请在已确认、尚未导出的常规歌切中使用「AI 重新取景」。原项目保留。'
                    return
                if framing_stage.needs_lyrics(t) and not direction.has_lyrics(t):
                    self.reply='请先「自动对词」或完成自动歌切，再重新取景。'
                    return
                return self.render_sample(reframe=True)
            if action=='restore_mode':
                if t['video_mode']==arg and (t.get('video') or t.get('sample')):
                    self.reply='已在使用'+arg+'。'
                elif t.get('video') and not t.get('rendered_mode'):
                    self.reply='已保留手动关联的成片。可以发送「查看历史成片」。'
                elif not render_history.matching(t,arg):
                    self.reply='没有与当前切点、素材和设置一致的「'+arg+'」版本。已保留当前项目，可说「查看历史成片」。'
                elif t['video_mode']==arg:
                    self.reply=render_history.reconnect(t)
                    self.persist()
                    self.summary()
                else:
                    self.set_field('video_mode',arg)
                    if t.get('video') or t.get('sample'):
                        self.reply=t['message']+'\n'+agent.summary(t)
                return
            if action=='production_settings':
                self.production_settings()
                if t.get('speech'):
                    self.reply='制作时使用手填插话区间。'
                elif t.get('auto_speech',True) and not t.get('repair_parent'):
                    self.reply='制作时自动复查停唱插话，疑似与歌声重叠的区间会保留。'
                else:
                    self.reply='自动去插话已关闭。'
                return
            if action=='auto_clip':
                return autocut.start_clip(self,preview=True)
            if action in ('auto_intro','intro_on','intro_off','edit_intro','show_intro'):
                return agent_intro.adjust(self,action)
            if action=='plan_video':
                return direction.plan_video(self, self.plan_goal if self.plan_loop else self.request_goal,
                                            local_only=self.automatic_plan and not self.remote_direction)
            if action=='direction':
                self.reply = direction.plan_text(t)
                return
            if action=='draw_board':
                return direction.draw_board(self)
            if action=='board':
                if t['video_mode'] not in c.ILLUSTRATED:
                    self.reply = '当前形式不使用分镜。可说“规划歌切形式”。'
                    return
                self.storyboard()
                self.reply = '当前分镜可在“查看分镜”中继续编辑。'
                return
            if action in ('review_lyrics','lyrics','find_lyrics'):
                if self.choose_artist():
                    if action=='find_lyrics':return self.lyric_library(fresh=True)
                    return direction.review_lyrics(self)
                return
            if action=='raw':
                return self.raw_export()
            if action in ('export','sample','background'):
                if self.choose_artist():
                    return {'export':self.export,'sample':self.render_sample,
                            'background':self.draw_scene}[action]()
                return
        if action in ('check','publish'):
            return self.prepare_post(action=='publish')
        if action=='statement':
            value,ok = QInputDialog.getItem(self,'创作声明','按本曲实际使用的画面、封面等素材选择',
                                          c.STATEMENTS[1:],0,False)
            if ok:
                self.set_field('statement',value)
            return
        if action=='show_titles':
            if not t.get('titles'):
                self.reply='还没有候选标题。可以发送「生成标题」。'
            return
        if action=='title_choice':
            if not 1 <= arg <= len(t.get('titles',[])):
                raise ValueError('没有这个编号，请先生成标题。')
            return self.set_field('title',t['titles'][arg-1])
        if action in ('cover','replace_cover','redraw_cover') and t['kind']=='clip':
            if self.automatic_plan and action=='cover':
                return autocut.automatic_cover(self)
            if not t.get('cover') and not t.get('clip_proposal'):
                from . import strategy
                if strategy.profile(self)['autodirect']:
                    return autocut.automatic_cover(self,style=strategy.covers(self,t['video_mode'])[0])
            if t.get('frame_only') or c.art_policy(t) in (c.COMPOSE,c.BACKGROUND,c.GRADIENT,c.FIXED):
                return autocut.automatic_cover(self,alternate=bool(t['cover']))
        if action=='replace_cover':
            return direction.replace_cover(self,self.plan_goal if self.plan_loop else '')
        if action=='redraw_cover':
            return direction.replace_cover(self)
        if action=='cover':
            if t['kind']=='clip' and not t['cover'] and c.art_policy(t)==c.LOCAL:
                return autocut.automatic_cover(self)
            if c.art_policy(t)==c.LOCAL and t['cover']:
                return direction.replace_cover(self)
            if c.art_policy(t) in (c.PORTRAIT,c.LOCAL) or (direction.permitted(t,self.cfg) and
                    (self.plan_loop or direction.current(t))):
                return direction.generate_cover(self)
            self.prepare_art()
            return self.generate()
        actions = {'titles':self.copywriting, 'local_title':self.local_title,
                   'art_plan':self.art_plan,
                   'pick_cover':self.pick_cover,'pick_video':self.pick_video,'package':self.package}
        if action in actions:
            return actions[action]()
        self.reply = '当前项目不适用这项操作。\n'+agent.summary(t)


if __name__ == '__main__':
    main(AgentStudio)
