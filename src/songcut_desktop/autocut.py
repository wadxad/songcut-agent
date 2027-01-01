"""Desktop handoffs for automatic recording review and single-clip production."""
import copy
import hashlib
import os
from pathlib import Path

from songcut_agent import quality as q
from songcut_agent import ced
from songcut_agent.autocut import recording_loop
from songcut_agent.listening import concerns
from . import agent_direction, core as c, cut_review, kling, polish, providers, recognition, selection
from .design import ask
from . import song_evidence, agenda


def pick_token(root):
    return hashlib.sha256(polish.signature(root).encode()).hexdigest()


def awaiting_pick(root):
    return bool(root.get("auto_pick") and root["auto_pick"] == pick_token(root))


def deep_enabled(host):
    return bool(
        (c.CONFIG/"deep.bin").is_file() or os.getenv(providers.ENV["deep"], "").strip())


def image_ready(host):
    if not kling.valid_service(host.cfg):
        return False
    if kling.selected(host.cfg):
        return kling.TOKEN.is_file()
    return bool((c.CONFIG/"image.bin").is_file() or os.getenv(providers.ENV["image"], "").strip())


def can_draw(host):
    return image_ready(host) and bool(agent_direction.reference(host.t,host.cfg))


def stage_ready(host):
    from . import stage
    from . import strategy
    return Path(stage.scene(host.t)).is_file() or (strategy.profile(host)['ai_background'] and image_ready(host))


def automatic_cover(host, *, design=None, alternate=False, style=None, explicit=False, notice=''):
    """Use the same cover preferences for single proposals and recording batches."""
    from . import cover_design, performers, stage, strategy
    t=host.t
    draft=t.get('clip_proposal') if design else agent_direction.current(t)
    draft=draft or {}
    profile=performers.profile(host.cfg,t['artist'])
    if t.get('cover') and not alternate:
        host.reply='已保留现有封面。'
        return
    mode=(design or t)['video_mode']
    requested=style is not None
    style=style or draft.get('cover_style')
    policy=strategy.COVERS.get(style,c.art_policy(t))
    auto=profile['autodirect'] and not (explicit or not requested and draft.get('cover_explicit'))
    if auto and not notice and (style in ('keep','frame') or not style and
                                (policy==c.LOCAL or getattr(host,'automatic_plan',False) and policy!=c.COMPOSE)):
        choices=strategy.covers(host,mode)
        style='frame' if t.get('frame_only') and not {'gradient','fixed'}.intersection(choices) else choices[0]
        policy=strategy.COVERS[style]
    def mark(key,path):
        t.setdefault('cover_styles',{})[path]=key
        if draft:
            draft.update(cover_style=key,cover_drawn=key in ('portrait','background'),
                         cover_explicit=not auto,image_limit=strategy.limit(profile),
                         image_count=t.get('images_made',0)+strategy.pending(t,mode))
            draft.pop('cover_note',None)
            if notice:draft['cover_note']=notice
        if not design:
            t.update(art_policy=strategy.COVERS[key],frame_only=key=='frame')
            host.reply='已制作封面 · '+strategy.LABELS[key]+'。'+notice
    def fallback(reason):
        if not auto:
            raise ValueError(reason+'，已保留原方案。')
        choices=strategy.covers(host,mode)
        key=next((k for k in ('gradient','fixed','frame') if k in choices and k!=style),None)
        if not key or notice:
            raise ValueError(reason+'，已保留原封面。')
        message=reason+'，改用'+strategy.LABELS[key]+'。'
        if getattr(host,'project_batch',None):
            host.chat.append('assistant',f"《{t['song']}》"+message)
        return automatic_cover(host,design=design,alternate=alternate,style=key,notice=message)
    if style in ('portrait','background') and strategy.remaining(t,profile)<=strategy.pending(t,mode):
        return fallback('已为正片预留绘图额度')
    if style=='frame' or policy==c.LOCAL and t.get('frame_only'):
        return local_cover(host,alternate=alternate,on_ready=lambda path:mark('frame',path))
    if policy in (c.LOCAL,c.PORTRAIT):
        if strategy.remaining(t,profile) and can_draw(host):
            return agent_direction.generate_cover(host,design=design,on_ready=lambda path:mark('portrait',path))
        if policy==c.PORTRAIT:return fallback('整张绘制缺少生图服务或授权人设图')
        return local_cover(host,alternate=alternate)
    fixed=policy==c.FIXED
    folder=profile.get('backgrounds' if fixed else 'cutouts')
    seed=t['artist']+'|'+t['song']
    chosen=cover_design.material(folder,cutout=not fixed,seed=seed,
                                 previous=t.get('cover_material','') if alternate else '')
    if fixed:
        if not chosen:return fallback('固定背景文件夹中没有可用图片')
        ref=''
    elif chosen:
        ref=chosen
    else:
        legacy=() if folder else (profile.get('cutout'),'' if policy==c.GRADIENT else t.get('ref'))
        ref=next((p for p in legacy if cover_design.usable(p,cutout=True)),'')
        if not ref:return fallback('缺少有效的透明人物 PNG')
    request=dict(design or t,ref=ref,art_policy=policy)
    def compose(path,generated):
        out=cover_design.compose(request,path,host.cfg['output'],overlay=not fixed)
        mark(next(k for k,v in strategy.COVERS.items() if v==policy),out)
        if not fixed:t.setdefault('local_composites',[]).append(out)
        t['cover_material']=chosen
        host.assign_cover(out,generated)
    if fixed:return compose(chosen,chosen in t.get('ai_backgrounds',[]))
    if policy==c.GRADIENT:return compose('',False)
    if policy==c.COMPOSE:
        bg=t.get('background') or stage.scene(t)
        if not Path(bg).is_file():bg=cover_design.find_background(t,host.cfg['output'])
        if not bg or not Path(bg).is_file():return fallback('缺少本地背景')
        return compose(bg,bg in t.get('ai_backgrounds',[]))
    if not profile['ai_background'] or not strategy.remaining(t,profile):return fallback('背景绘图未授权或额度已用完')
    if not image_ready(host):return fallback('生图服务未配置')
    def painted(path,description,source):
        if host.t is not t or t['locked'] or t.get('cover')!=request.get('cover'):
            raise ValueError('项目已变化，背景已另存，未替换封面。')
        t.setdefault('ai_backgrounds',[]).append(path)
        strategy.record(t,1)
        compose(path,True)
    # Keep the local cutout out of the generated image request and project background.
    prompt=agent_direction.current(request).get('cover','') if style=='background' and not alternate else ''
    def failed(error):
        if (not auto or host.t is not t or t['locked'] or t.get('cover')!=request.get('cover')
                or host.worker.isInterruptionRequested() or getattr(host,'plan_cancelled',False)):
            return False
        fallback('AI 背景未生成，未重复请求')
        return True
    if c.mentions_artist(t,prompt):prompt=''
    return host.generate_art(dict(request,ref='',art_policy=c.BACKGROUND,prompt=prompt),painted,failed=failed)


def local_cover(host, *, alternate=False,on_ready=None):
    from . import cover_design, stage
    t = host.t
    request = copy.deepcopy(t)
    output = host.cfg["output"]
    def work(report):
        report("正在从录播选取封面画面…")
        frames = []
        for fraction in ((.18,.55,.81) if alternate else (.45,.65,.28)):
            pos = request["start"] + int((request["end"]-request["start"])*fraction)
            image,_,_ = stage.framing_preview(request,pos)
            frames.append(image)
            report("正在比较录播帧的亮度与对比度…")
        best = max(frames,key=lambda frame:frame.std()-abs(frame.mean()-115)*.18)
        return cover_design.recording_cover(request,best,output)
    def done(path):
        if (t is not host.t or t["locked"] or t.get("cover")!=request.get("cover") or
                agent_direction.scope(t)!=agent_direction.scope(request)):
            raise ValueError("项目已变化，未替换封面。")
        selection.ensure_source(t)
        if on_ready:on_ready(path)
        host.assign_cover(path)
    host.run("正在本地制作录播封面…",work,done,cancellable=True)


def recommendations(data, rows, existing):
    """Use original numbers. Name confidence alone does not establish singing."""
    priority, audition, speech = [], [], []
    for i, s in enumerate(data["candidates"], 1):
        if q.span(s) in existing:
            continue
        note = q.note(data, s)
        verified = recognition.title_verified(s)
        if q.speech_windows(s, rows) or (note or s).get("talk") in ("短句","频繁"):
            speech.append(i)
        if (s.get("verdict") == "不选" or (note and note.get("voice") != "有演唱")
                or i in speech):
            continue
        if verified and not concerns(s, note) and (note or s.get("verdict") == "优先试听"):
            priority.append(i)
        elif verified and (s.get("ced",{}).get("vocals") or s.get("verdict") == "优先试听"):
            audition.append(i)
    lines = []
    for title, numbers in (("优先试听",priority),("歌名有依据，完整度请试听",audition),
                           ("疑似插话，制作时自动复查",speech)):
        if numbers:
            lines.append(title+" · 第 "+"、".join(map(str,numbers[:12]))+" 段"+
                         (f" 等 {len(numbers)} 段" if len(numbers)>12 else ""))
    return "\n".join(lines)


def split_performance(part, source, pauses, frames):
    runs = recognition.different_songs(part)
    if not runs:
        return
    a,b = q.span(part)
    # A 12 s probe can straddle the transition. Let a real pause inside
    # the probe win, then remove any straddling hits from the new clips.
    lo = max(a+60000,runs[0][-1]['at'])
    hi = min(b-60000,runs[1][0]['at']+12000)
    if lo>=hi:
        return
    # Never discard a conversation, an intro or an instrumental on an
    # approximate boundary. Both new ranges meet at the same source time.
    events=part.get('ced',{})
    gaps=[(x,y) for x,y in pauses if lo<=x<y<=hi]
    talks=[(x,y) for x,y in [*part.get('speech',()),*events.get('speech',())]
           if lo<=x<y<=hi and y-x>=2000]
    if gaps:
        x,y=max(gaps,key=lambda span:span[1]-span[0])
        point=(x+y)//2
        why='停顿'
    elif talks:
        x,y=max(talks,key=lambda span:span[1]-span[0])
        point=(x+y)//2
        why='说话区间'
    else:
        point=cut_review.sound_change(source,lo,hi)
        why='音色变化'
        if point is None:
            vocals=events.get('vocals',())
            rests=[(x,y) for (_,x),(y,_) in zip(vocals,vocals[1:]) if lo<=x<y<=hi and y-x>=8000]
            if not rests:
                return
            x,y=max(rests,key=lambda span:span[1]-span[0])
            point=(x+y)//2
            why='歌声间隔'
    result=[]
    for (start,end),hits in zip(((a,point),(point,b)),runs):
        hits=[h for h in hits if start<=h['at'] and h['at']+12000<=end]
        if len(hits)<2:
            return
        name=hits[0]['song']
        item=dict(start=start,end=end,origin=part.get('origin','INA 音乐分段'),song=name,
                  matches=hits,probe_count=len(hits),raw_span=[a,b],verdict='待核',
                  integrity='待核',talk='待核',
                  recognition=f'高把握 · 指纹命中 {len(hits)} 次',
                  refinement='连唱拆分 · 不同歌名指纹与'+why,
                  reason='同一音乐段识别出两首歌，已拆分，请试听交界处。',
                  speech=[[max(start,x),min(end,y)] for x,y in part.get('speech',()) if x<end and y>start])
        if frames:
            item['ced']=ced.describe(frames,start,end)
        result.append(item)
    return result


class AutoRun(polish.QualityRun):
    auto_merge = True

    def __init__(self, host):
        super().__init__(host,(3,True,True))
        self.loop = recording_loop()
        self.session = recognition.LookupSession()
        self.history_titles=song_evidence.confirmed_titles(host)
        self.deep = deep_enabled(host)
        self.credits = self.deep or c.auto_services(host)
        self.online = False
        self.tools = None
        self.fresh = not any(s.get("verdict") or s.get("probe_count") for s in self.data["candidates"])

    def start(self):
        self.guard()
        self.step = self.loop.start("自动歌切", {})
        notice=("按设置自动识曲并保存候选，可撤销。指纹不足时每首最多发送 24 秒原声辅助识曲，可能计费。"
                if c.auto_services(self.host) else "联网识曲会先征求确认。")
        self.host.chat.append("assistant","正在检查首尾和漏歌，拆分连唱、合并同次演唱片段。"+notice+"选歌后才建项目。")
        super().start()

    def pending(self):
        pending=set(recognition.retry_indices(self.data,[],()))
        for i,s in enumerate(self.data['candidates']):
            a,b=q.span(s)
            if (q.intersects((a,b),self.fixed) or s.get('pieces') or q.note(self.data,s) or s.get('title_source')=='history'):
                continue
            # A legacy high-confidence title can describe only half of a long
            # performance. Check both ends once if it has an internal break.
            if (b-a>=300000 and not self.fresh and s.get('verdict')!='不选'
                    and not any('at' in h for h in s.get('matches',()))
                    and any(a+90000<x<y<b-90000 and y-x>=1500 for x,y in self.pauses)):
                pending.add(i)
            if recognition.different_songs(s) and (a,b) in self.session.samples:
                pending.add(i)
        return [i for i in sorted(pending) if not q.intersects(q.span(self.data['candidates'][i]),self.fixed)]

    def split_songs(self, report):
        parts=self.data['candidates']
        revised=[]
        for part in parts:
            if (q.intersects(q.span(part),self.fixed) or part.get('pieces') or
                    q.note(self.data,part) or not recognition.different_songs(part)):
                revised.append(part)
                continue
            report('正在定位两首歌的交界处…')
            split=split_performance(part,self.data['source'],self.pauses,self.frames)
            if split:
                if self.before_merge is None:
                    self.before_merge=copy.deepcopy(parts)
                revised.extend(split)
            else:
                part.update(recognition='待核 · 疑似多首歌',verdict='待核',
                            reason='指纹提示多首歌，尚未找到可靠分界，请试听。')
                part.setdefault('integrity','待核')
                part.setdefault('talk','待核')
                revised.append(part)
        self.data['candidates']=q.apply(revised,[],self.data['duration'])

    def after_scan(self, _):
        self.guard()
        parts = self.data["candidates"]
        q.apply(parts,[],self.data["duration"])
        self.fixed |= q.protected(self.data,self.children)
        self.restore_history()
        targets = self.pending()
        if targets or (self.credits and any(map(song_evidence.needs_credit,self.credit_candidates()))):
            self.tools = recognition.fingerprint_tools(self.cfg) if targets else None
            groups = selection.evidence([parts[i] for i in targets],self.rows,context_ms=0)
            self.deep = bool(self.deep and groups)
            notes = [f"共 {len(parts)} 段候选，其中 {len(targets)} 段可识曲。补查待核歌名和疑似混入多首歌的长段。"]
            if self.tools:
                notes.append("向网易云发送本地音频指纹，"+recognition.PROBE_NOTICE+"服务异常时在原位置延迟重试，3 次仍失败就跳过此曲，继续识别下一首。首次使用会下载指纹工具。")
            if groups:
                notes.append("按歌名向 LRCLIB 查询歌词，在本机与字幕比对。")
            if self.deep:
                notes.append(f"向 DeepSeek 发送候选区间、段内字幕、说话提示、歌名及匹配线索，最多 {2*len(groups)} 次请求，可能计费。")
            if self.credits:notes.append(song_evidence.CREDIT_NOTICE)
            fallback=bool(targets and song_evidence.available(self.cfg))
            if fallback:
                notes.append(song_evidence.NOTICE)
            if self.tools or self.credits or fallback or (groups and any(parts[i].get("song") for i in targets)):
                notes.append("取消则仅做本地复核。")
                self.online = c.auto_services(self.host) or ask(self.host,"自动歌切 · 确认联网识曲","\n\n".join(notes))
                if not self.online:
                    self.logs.append("已跳过联网识曲。")
            else:
                self.logs.append("没有可用识曲工具或歌名线索，保留待核。")
        self.advance()

    def restore_history(self):
        found=song_evidence.restore(self.data,self.data['candidates'],self.history_titles,self.fixed)
        if found:
            self.fixed.update(q.span(self.data['candidates'][i-1]) for i in found)
            self.logs.append('沿用同一录播手动确认的歌名 · 第 '+'、'.join(map(str,found))+' 首。')

    def crosscheck(self,_=None):
        self.guard()
        self.restore_history()
        parts=self.data['candidates']
        targets=[parts[i] for i in self.pending() if not recognition.title_verified(parts[i])]
        if not (self.online and targets and song_evidence.available(self.cfg)):
            return self.verify()
        def work(report):
            song_evidence.recover(self.data,targets,self.cfg,report,self.rows,cache=self.session.lyrics)
            self.logs.append(f'补查 {len(targets)} 段，交叉核实 {sum(map(recognition.title_verified,targets))} 个歌名。')
        self.host.run("正在用实唱片段交叉识曲…",work,self.verify,cancellable=True)

    def advance(self, _=None):
        self.guard()
        parts = self.data["candidates"]
        targets = self.pending()
        state = dict(count=len(parts),pending=len(targets),fresh=self.fresh,online=self.online,
                     retry=bool((self.tools and not self.session.health.stopped) or
                                (not self.fresh and (self.deep or self.rows))))
        self.step = self.loop.resume(self.step,{"pending":len(targets)},state)
        action = self.step.action
        if action == "finish":
            if not parts:
                self.host.reply = self.step.message+"".join(self.logs)
                return
            candidates=self.credit_candidates()
            if self.online and self.credits and any(map(song_evidence.needs_credit,candidates)):
                def credit_work(report):
                    song_evidence.fill_credits(candidates,self.cfg,report,self.logs,check_catalog=True)
                return self.host.run("正在核对原唱…",credit_work,self.save_picks,cancellable=True)
            return self.save_picks()
        if action == "review":
            self.host.chat.append("assistant", f"正在复核 {len(parts)} 段，检查同曲碎片、缺失首尾和插话。")
            if any(recognition.different_songs(p) for p in parts):
                return self.host.run("正在检查连唱分界…",self.split_songs,self.crosscheck,cancellable=True)
            return self.crosscheck()
        if action not in ("identify","retry_titles"):
            raise ValueError("自动歌切已停止，原候选未修改。")
        retry = action == "retry_titles"
        if retry and self.fresh:
            targets = [i for i in targets if self.session.retry_starts(parts[i])]
            if not targets:
                self.logs.append("没有新的独立采样区间，保留待核。")
                return self.advance()
        title = "换位置补查待核歌名" if retry else "初筛和识曲"
        self.host.chat.append("assistant", f"{title} · {len(targets)} 段")
        def work(report):
            selected = [parts[i] for i in targets]
            groups = selection.evidence(selected,self.rows,context_ms=0)
            if retry:
                results, issues = recognition.retry_titles(self.data, targets, groups, self.cfg,
                    report, self.deep and not self.fresh, self.tools, session=self.session)
            else:
                results, issues = recognition.complete(self.data,selected,groups,self.cfg,
                    report,self.deep,self.tools,{},session=self.session)
            for index, item in zip(targets,results,strict=True):
                if item.get('probe_note')==recognition.SKIPPED:
                    # Only this run: no automatic second pass, splitting or paid fallback.
                    self.fixed.add(q.span(item))
                if (recognition.title_verified(parts[index]) and not recognition.title_verified(item)
                        and not any(h.get('at') is not None for h in item.get('matches',()))):
                    continue
                parts[index] = item
            self.logs.append(f"{title} {len(targets)} 段，其中 {sum(map(recognition.title_verified,results))} 段达到高把握。")
            self.logs.extend(issues)
        self.host.run(title+"…",work,self.advance,cancellable=True)

    def finish(self):
        self.advance()

    def credit_candidates(self):
        protected=set(self.children) | set(self.host.checked_spans)
        return [p for p in self.data['candidates'] if not q.intersects(q.span(p),protected)]

    def save_picks(self,_=None):
        self.guard()
        parts = self.data["candidates"]
        # Report final boundaries only after edge adjustments and any rollbacks.
        previous={q.span(p) for p in self.root['candidates']}
        for left,right in zip(parts,parts[1:]):
            if (left.get('raw_span') and left['raw_span']==right.get('raw_span')
                    and any(p.get('refinement','').startswith('连唱拆分') for p in (left,right))
                    and (q.span(left) not in previous or q.span(right) not in previous)):
                self.logs.append(f"自动拆分 · {left.get('song') or '前一首'}结束 {c.clock(left['end'])}，"
                                 f"{right.get('song') or '后一首'}开始 {c.clock(right['start'])}。")
        summary = self.summary()
        if notice:=recognition.interruption_report(parts):
            summary+='\n'+notice
        summary+=''.join(f"\n异名复核 · {i:02} {p.get('song') or '待核'} · {votes} · {p.get('recognition','')}"
                         for i,p in enumerate(parts,1) if (votes:=recognition.vote_summary(p)))
        known=[p for p in parts if recognition.title_verified(p)]
        if known:
            summary+=f"\n**原唱**　已填 {sum(bool(p.get('original')) for p in known)} / {len(known)} 首已确认歌名"
        automatic=c.auto_services(self.host)
        if self.root["candidates"] and parts != self.root["candidates"]:
            if not automatic and not ask(self.host,"保存自动歌切结果",summary+"\n\n应用到这场录播？可撤销，不覆盖已建项目。"):
                self.host.reply = "已保留原候选，未应用本次调整。"
                return
        self.guard()
        hints = recommendations(self.data,self.rows,self.children)
        next_step=("已保存候选，可发“撤销调整”。选歌建项后会自动制作小样和封面，可能计费。导出和上传仍需确认。"
                   if automatic else "试听后勾选并建立项目，或回复“第 1 首”。可继续制作小样，导出和投稿需另行确认。")
        msg = "\n".join(s for s in [summary,hints,next_step] if s)
        polish.commit(self.host,dict(self.data,music=copy.deepcopy(parts)),msg,automatic=True,
                      before_merge=self.before_merge)


def skip_reason(t):
    if t['locked'] or t['state'] in c.ACTIVE:
        return '上传或核验中'
    if t.get('video'):
        return '已有成片'
    if t.get('clip_proposal'):
        return '单曲方案待确认'
    if t.get('check') or t.get('bv') or t['state'] in ('待人工发布','已登记发布'):
        return '已有投稿记录'
    if not t['song'].strip():
        return '待补歌名'
    if not t['artist']:
        return '待选主播'
    for key,label in (('sample','小样'),('cover','封面')):
        if t.get(key) and not Path(t[key]).is_file():
            return f'原{label}文件找不到，请检查路径'
    if t.get('sample') and t.get('cover'):
        return '已有小样和封面'
    return ''


def cut_projects(host, *, clips=None, styles=None, goal='', skipped=(), approved=False):
    root = host.t
    if root['kind']!='recording':
        host.reply = '请在左侧选择录播，再说「做已建项目歌切」。只做当前单曲可以说「自动歌切」。'
        return
    if host.mcp.job:
        host.reply = '请在录播对话中直接发送「做已建项目歌切」。'
        return
    if clips is None:
        clips = sorted((t for t in host.tasks if t['kind']=='clip' and t['parent_id']==root['id']),
                       key=lambda t:t['start'])
    if not clips:
        host.reply = '这场录播还没有单曲项目。请勾选歌曲并发送「建立项目」。'
        return
    batch = ProjectBatch(root,clips)
    batch.styles=styles or {}
    batch.goal=goal
    batch.skipped.extend(skipped)
    if batch.queue:
        message = (f'本场已建 {len(clips)} 首，将依次为 {len(batch.queue)} 首补齐小样和封面。'
                   '不会导出或上传。付费调用会另行确认。')
        if not approved and not c.auto_services(host) and not ask(host,'批量歌切',message):
            host.reply = '已取消批量歌切，原项目保留。'
            return
        host.chat.append('assistant',f'**批量歌切**　待制作 {len(batch.queue)} 首，跳过 {len(batch.skipped)} 首。')
    host.project_batch = batch
    agenda.checkpoint(host,batch)
    host.auto_batch = True
    host.plan_cancelled = False


class ProjectBatch:
    """Run the single-clip planner serially, returning results to the recording."""
    def __init__(self,root,clips):
        self.root = root
        self.queue = []
        self.skipped = []
        self.completed = []
        self.pending = []
        self.current = None
        self.retry=[]
        self.paused=False
        self.styles={}
        self.notes={}
        self.goal=''
        self.original={t['id']:agenda.stamp(t) for t in clips}
        for t in clips:
            reason = skip_reason(t)
            if reason:
                self.skipped.append(f'{c.clip_name(t)} · {reason}')
            else:
                self.queue.append((t,agent_direction.scope(t)))
        self.total = len(self.queue)

    def progress(self):
        if self.current:
            return f'{len(self.completed)+len(self.pending)+1}/{self.total} 《{self.current["song"]}》 · '
        return ''

    def advance(self,host,error):
        if self.current:
            t = self.current
            detail = error or host.reply
            if detail:
                host.chat.append('assistant',detail)
            if not error and all(Path(t.get(k,'')).is_file() for k in ('sample','cover')):
                from . import songbook
                self.completed.append(t['song']+('（无歌词小样）' if songbook.uncaptioned(t) else ''))
            else:
                reason = '已停止' if host.plan_cancelled else (detail.strip() or '请打开单曲检查素材').splitlines()[-1]
                self.pending.append(f'{t["song"]} · {reason[:90]}')
                self.retry.append(t)
            self.current = None
        while self.queue and not (host.plan_cancelled or self.paused):
            t,scope = self.queue.pop(0)
            if (host.nodes.get(t['id']) is not t or t['parent_id']!=self.root['id']
                    or t['kind']!='clip' or agent_direction.scope(t)!=scope or skip_reason(t)
                    or agenda.stamp(t)!=self.original[t['id']]):
                self.skipped.append(f'{c.clip_name(t)} · 项目状态有变化')
                continue
            host.select_project(t['id'])
            host.enter_clip()
            self.current = t
            agenda.checkpoint(host,self)
            host.chat.append('assistant','**批量歌切**　'+self.progress()+'开始制作')
            host.reply = ''
            try:
                start_clip(host)
            except Exception as exc:
                host.plan_loop = None
                host.reply = str(exc)
            if host.busy:
                return True
            detail = host.reply or '未能启动制作'
            host.chat.append('assistant',detail)
            self.pending.append(f'{t["song"]} · {detail[:90]}')
            self.retry.append(t)
            self.current = None
        agenda.checkpoint(host,self)
        if host.t is not self.root:
            host.select_project(self.root['id'])
        host.chat.expand_project = self.root['id']
        host.action = 'cut_projects'
        host.reply = self.report(host.plan_cancelled)
        if self.paused and self.queue:
            host.reply=host.reply.replace('批量歌切结果','批量歌切已暂停')
        if self.retry or self.queue:
            host.reply+='\n> 已保存进度。说「继续任务」只处理未完成的歌曲。'
        return False

    def report(self,stopped):
        lines = ['## 批量歌切已停止' if stopped else '## 批量歌切结果',
                 f'**完成 {len(self.completed)} 首**　跳过 {len(self.skipped)} 首　待处理 {len(self.pending)} 首']
        for label,items in (('小样和封面已就绪',self.completed),('待处理',self.pending),
                            ('已跳过',self.skipped),('未开始',[t['song'] for t,_ in self.queue])):
            if items:
                lines.append('### '+label)
                lines.extend('- '+name for name in items)
        lines.append('> 点左侧单曲查看素材或发送「自动歌切」。本次未导出或上传。')
        return '\n'.join(lines)


def continue_after_pick(host, root, clips, *, explicit=False):
    """Never start production for an older child, an external request or stale picks."""
    if (not clips or host.mcp.job or (not explicit and not awaiting_pick(root)) or
            any(t.get("parent_id")!=root["id"] for t in clips)):
        return
    ready = [t for t in clips if t["song"]]
    if not ready:
        host.reply += "\n请打开单曲，回复“歌名：曲名”后再发“自动歌切”。"
        return
    names = "、".join(t["song"] for t in ready[:6])
    goal = '先看封面和歌切方案，确认后再做小样' if len(ready)==1 else '依次制作小样和封面'
    text = (f"已新建 {len(clips)} 个项目。为 {len(ready)} 首有歌名的单曲{goal}？\n{names}"
            +("…" if len(ready)>6 else ""))
    if len(ready)<len(clips):
        text += f"\n另有 {len(clips)-len(ready)} 首未识曲，保留项目，补全歌名后可单独制作。"
    if not c.auto_services(host) and not ask(host, "自动歌切 · 继续制作",text+"\n付费调用会另行确认，不会自动导出或上传。"):
        return
    if len(ready)>1:
        return cut_projects(host,clips=clips,approved=True)
    host.auto_queue = [(t,agent_direction.scope(t)) for t in ready]
    host.auto_batch = len(ready)>1
    next_clip(host)


def next_clip(host):
    clip,scope = host.auto_queue.pop(0)
    if (clip["locked"] or agent_direction.scope(clip)!=scope or clip["id"] not in host.nodes
            or clip.get("video") or clip.get("check")):
        raise ValueError("待制作单曲已变化，已停止批量制作。")
    if host.t is not clip:
        host.select_project(clip['id'])
    if host.t is not clip:
        raise ValueError("单曲已变化，未开始制作。")
    host.enter_clip()
    host.show_candidates = False
    host.reply = ""
    if host.auto_batch:
        host.chat.append("assistant",f"正在制作《{clip['song']}》，后面还有 {len(host.auto_queue)} 首。")
    start_clip(host,preview=not host.auto_batch)


def start_clip(host, *, preview=False):
    t = host.t
    if t.get("video") or t.get("check") or t["locked"]:
        host.reply = "已保留成片和投稿资料。要回到制作阶段请说「重做成片」，旧文件会放进历史版本。"
        if c.intro_active(t):host.reply+=" 只改开头可直接说「换一段前置」。"
        return
    if not host.choose_artist():
        host.reply = "请先指定主播。"
        return
    if not t["song"]:
        host.reply = "单曲已保留。请先回复“歌名：曲名”，再发送“自动歌切”。"
        return
    for key, label in (("sample","小样"),("cover","封面")):
        if t.get(key) and not Path(t[key]).is_file():
            host.reply = f"原{label}文件找不到了，请发送“打开目录”检查路径或重新制作。"
            return
    selection.ensure_source(t)
    if preview:
        from . import clip_review
        return clip_review.prepare(host,force=getattr(host,'action','')=='refresh_proposal')
    from . import songbook
    if songbook.uncaptioned(t) and not t.get('sample'):
        host.use_recording()
    batch=host.project_batch
    goal="自动歌切，按主播授权与已有素材选择形式，判断精彩前置，制作小样和封面。"
    if batch:
        mode=batch.styles.get(t['id'])
        goal+=batch.goal
        if batch.notes.get(t['id']):
            goal+='。本曲要求：'+batch.notes[t['id']]
        if batch.goal:
            goal+='。已做形式供参考：'+'、'.join(s['video_mode'] for s in host.tasks
                if s['parent_id']==batch.root['id'] and (s.get('sample') or s.get('video')))[:250]
        if mode and mode!=t['video_mode'] and (t.get('sample') or agent_direction.current(t) or t.get('boards',{}).get(t['video_mode'])):
            raise ValueError('已有方案或小样，请在单曲中确认换形式。')
        if mode==c.STAGE and not stage_ready(host):
            raise ValueError('指定的常规歌切需要背景，请准备背景或连接生图服务。')
    else:
        agenda.save(host,t['id'],dict(kind='sample',todo=agenda.sample_key(t)))
    host.start_plan(goal,
                    clip_creation=True, automatic=True)
