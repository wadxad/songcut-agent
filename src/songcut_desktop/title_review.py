"""A numbered title dispute never broadens to a recording-wide retry."""
import copy
import os

from . import agent, autocut, core as c, providers, recognition, selection
from .design import ask
from . import song_evidence


def review_group(host,numbers):
    """Recheck only explicit targets, even previously confident machine guesses."""
    from . import candidate_commands, polish
    root=host.t
    parts=root['candidates']
    selection.ensure_source(root)
    token=polish.signature(root)
    existing=host.existing()
    indices=[n-1 for n in numbers if c.interval(parts[n-1]) not in existing]
    omitted=[n for n in numbers if n-1 not in indices]
    if not indices:
        host.reply='所选歌曲均已建项目。未更改歌名或发起识曲。'
        return
    chosen=[parts[i] for i in indices]
    try:
        rows=c.subtitles(root['transcript']) if root.get('transcript') else []
    except (ValueError,OSError):
        rows=[]
    groups=selection.evidence(chosen,rows,context_ms=0)
    deep=bool(groups and autocut.deep_enabled(host))
    tools=recognition.fingerprint_tools(host.cfg)
    label='第 '+candidate_commands.format_numbers([i+1 for i in indices])+' 首'
    fallback=song_evidence.available(host.cfg)
    if not (tools or deep or fallback or (groups and any(p.get('song') for p in chosen))):
        host.reply=f'{label} 缺少可用识曲工具或字幕，原歌名已保留。'
        return
    detail=(f'只重查{label}。向网易云发送音频指纹，{recognition.PROBE_NOTICE}'
            '有字幕时按歌名查询歌词。新证据一致时更新机器识别的歌名，手填资料和切点保留。')
    if deep:
        detail+=f'向 DeepSeek 发送所选片段的字幕、时间和匹配信息，最多 {len(groups)} 次，可能计费。'
    if song_evidence.deep_ready():detail+='\n'+song_evidence.CREDIT_NOTICE
    if fallback:
        detail+='\n'+song_evidence.NOTICE
    if not c.auto_services(host) and not ask(host,'重新识别指定歌曲',detail):
        host.reply='已取消，未联网，歌名保持不变。'
        return
    host.chat.append('assistant',f'正在重新识别{label}，共 {len(indices)} 首。')
    def done(value):
        selection.ensure_source(root)
        if (host.t is not root or root['locked'] or token!=polish.signature(root)
                or existing.keys()!=host.existing().keys()):
            raise ValueError('候选、切点或已建项目发生变化，未写入本次识曲结果。')
        checked,issues=value
        revised=list(parts)
        lines=[]
        updated=0
        for i,item in zip(indices,checked,strict=True):
            old=parts[i]
            if c.interval(item)!=c.interval(old):
                raise ValueError('识曲区间已变化，未更新歌名。')
            a,b=c.interval(old)
            manual=(old.get('song_edited') or old.get('original_edited') or old.get('original_url')
                    or f'{a}-{b}' in root.get('song_edits',{})
                    or old.get('recognition','').startswith(('手动','已核实','已有资料')))
            previous=old['song'] or '待识曲'
            hits=list(dict.fromkeys(m['song'] for m in item.get('matches',())))
            if not recognition.title_verified(item) or len(set(map(recognition.song_key,hits)))>1:
                host.scope_unresolved.append(i+1)
                clue='、'.join(hits)
                detail=('不同位置结果冲突' if len(hits)>1 else '证据不足')+(' · '+clue if clue else '')+'，保留原记录'
            elif manual:
                if recognition.normalized(item['song'])!=recognition.normalized(old['song']):
                    host.scope_unresolved.append(i+1)
                if not old.get('original') and not old.get('original_edited') and not old.get('original_url'):
                    revised[i]=dict(old,**c.inherit_credit(old['song'],item))
                detail=f"新线索《{item['song']}》，保留手动或已核实资料"
            else:
                changed=recognition.normalized(old['song'])!=recognition.normalized(item['song'])
                result=dict(old,recognition=item['recognition'],probe_count=item.get('probe_count',0))
                for field in ('probe_note','probe_log','title_detail','title_source'):
                    result.pop(field,None)
                    if field in item:result[field]=item[field]
                result.pop('matches',None)
                if item.get('matches'):
                    result['matches']=item['matches']
                if changed:
                    result['song']=item['song']
                    c.clear_credit(result)
                    updated+=1
                if not result.get('original'):
                    result.update(c.inherit_credit(result['song'],item))
                revised[i]=result
                detail=(f"→ {item['song']} · " if changed else '仍为原歌名 · ')+result['recognition']
            diagnostic=recognition.diagnostics(item)
            lines.append(f'{i+1:02}  {previous}  {detail}'+(' · '+diagnostic if diagnostic else ''))
            if revised[i].get('original'):
                lines[-1]+=' · 原唱 '+revised[i]['original']
        if omitted:
            lines.append('已跳过已建项目的第 '+candidate_commands.format_numbers(omitted)+' 首。')
        summary=f'仅复核{label}，更新了 {updated} 个歌名。切点保持不变。'
        if host.scope_unresolved:
            summary+='本次仍待核的编号为 '+candidate_commands.format_numbers(host.scope_unresolved)+'。'
        if revised!=parts:
            data=dict(root,candidates=revised)
            if root.get('music')==parts:
                data['music']=revised
            # Reuse the candidate editor's undo and selection bookkeeping.
            polish.commit(host,data,summary,automatic=autocut.awaiting_pick(root))
            host.retry_picks=host.scope_checked
        if root['candidates']!=revised or any(
                c.interval(before)!=c.interval(after) or (i not in indices and before!=after)
                for i,(before,after) in enumerate(zip(parts,revised,strict=True))):
            raise ValueError('识曲结果与选定范围不一致，已停止后续操作。')
        host.scope_reviewed=[i+1 for i in indices]
        candidate_commands.remember_lookup(host,host.scope_reviewed,host.scope_unresolved)
        host.plan_saved=True
        host.scope_ok=not issues and not (host.scope_unresolved and host.scope_queue
                                         and host.scope_queue[0] in ('build','preview'))
        host.reply='\n'.join([summary,*lines,*issues])
        host.show_candidates=True
    host.run('只重查'+label+'…',lambda report:song_evidence.recheck(
        root,indices,groups,host.cfg,report,deep,tools,focused=True),done,cancellable=True)


def reference(root, number):
    if not root or root['kind']!='recording' or not 1<=number<=len(root['candidates']):
        return None
    seg=root['candidates'][number-1]
    return root['id'],number,c.interval(seg),seg['song']


def follow_up(host, text):
    focus = getattr(host,'title_focus',None)
    if agent.TARGET.search(text):
        return None
    request=agent.title_request(text,follow=True)
    if not request or request[1] not in ('correct','retry'):
        return None
    if not focus:
        if request[1]=='correct' and not text.strip().startswith(('我听','我觉得','歌名','改成','改为','应该是','不是')):
            return None
        if request[1]=='retry' and not c.re.search('歌名|识别|识曲|重查',text):
            return None
        return 'title_target',(None,'missing','')
    if reference(host.t,focus[1])!=focus:
        return 'title_target',(None,'stale','')
    return 'title_target',(focus[1],*request[1:])


def review(host, number, intent, title, *, language='auto'):
    root=host.t
    if intent=='missing':
        host.reply='要核对哪一首？请告诉我候选编号，比如“第二首重新识别歌名”或“第2首改成《正确歌名》”。'
        return
    if intent=='multiple':
        host.reply='请一次指定一首，例如“重新识别第 2 首”。未执行批量复核。'
        return
    if intent=='stale':
        host.reply='录播或片段已变化，请按当前候选编号重新指定。没有修改歌名。'
        return
    if root['kind']!='recording':
        host.reply='请先打开所属录播，按候选列表中的原编号指定要复核的歌曲。'
        return
    parts=root['candidates']
    if not reference(root,number):
        host.reply=f'本场有 {len(parts)} 段候选，找不到第 {number} 段。请核对原编号，未执行批量复核。'
        return
    seg=parts[number-1]
    old=seg['song']
    key=f"{seg['start']}-{seg['end']}"
    host.title_focus=reference(root,number)
    host.show_candidates=True
    host.focus_number=number
    host.retry_picks=host.chat.picker.selected() if host.chat.picker else []
    label=f"第 {number} 首 · {agent.span(seg)} · "+(f'《{old}》' if old else '待识曲')
    instructions=f'可以说“第{number}首重新识别歌名”，或“第{number}首改成《正确歌名》”。'
    if intent in ('clarify','info'):
        host.reply=label+'\n'+(seg.get('recognition') or '待核')+'。未联网或修改。\n'+instructions
        if intent=='info':
            host.title_focus=None
        return
    snapshot=copy.deepcopy(seg)
    token=host.title_focus

    def current():
        if (host.t is not root or root.get('locked') or reference(root,number)!=token
                or root['candidates'][number-1]!=snapshot):
            raise ValueError('候选或项目已变化，未修改歌名，请重新指定编号。')

    def store_result(result,updates,manual=False):
        current()
        changed=list(root['candidates'])
        changed[number-1]=result
        data=dict(root,candidates=changed)
        if root.get('music')==root['candidates']:data['music']=copy.deepcopy(changed)
        if manual:
            data['song_edits']={**root.get('song_edits',{}),key:result['song']}
        if autocut.awaiting_pick(root):
            data['auto_pick']=autocut.pick_token(data)
        host.store.save_many([(t['id'],dict(t,**values)) for t,values in updates]+[(root['id'],data)])
        for t,values in updates:
            t.update(values)
            host.update_node(t)
        root.update(data)
        host.title_focus=reference(root,number)
        host.load()

    def apply(result,manual):
        current()
        new=result['song']
        if manual:
            result.update(recognition='手动确认',song_edited=True)
            result.pop('matches',None)
            result.pop('probe_count',None)
            for field in ('probe_log','probe_note','title_source','title_detail'):
                result.pop(field,None)
            if old!=new:
                c.clear_credit(result)
                result['original_edited']=False
        updates=recognition.child_updates(root,[result],host.tasks,recheck=True,focused=True)
        linked=[t for t in host.tasks if t.get('parent_id')==root['id'] and t.get('suggested')
                and c.interval(t['suggested'])==c.interval(seg)]
        retained=len(linked)-len(updates)
        note=f'只修改第 {number} 首，切点和其他候选保持不变。'
        if updates:
            note+=f'\n同步 {len(updates)} 个未制作的关联单曲。'
        if retained:
            note+=f'\n另有 {retained} 个受保护的关联单曲保留原资料，需要时请在单曲中单独核对。'
        if not ask(host,'确认更正歌名',host.reply+f'\n\n采用《{new}》？\n'+note):
            host.reply+='\n未更改原歌名。'
            return
        current()
        store_result(result,updates,manual)
        host.reply+=f'\n第 {number} 首已确认为《{new}》。'+note

    if intent=='correct':
        title=selection.clean_title(title)
        if not title:
            host.reply=label+'\n请提供单首歌名，暂未修改。'
            return
        host.reply=label+f'\n你提供的歌名是《{title}》。本次不联网。'
        return apply(dict(seg,song=title),True)

    selection.ensure_source(root)
    tools=recognition.fingerprint_tools(host.cfg)
    try:
        rows=c.subtitles(root['transcript']) if root['transcript'] and language=='auto' else []
    except (ValueError,OSError):
        rows=[]
    groups=selection.evidence([seg],rows,context_ms=0)
    lines=groups[0][0]['lines'] if groups else []
    deep=bool(groups and ((c.CONFIG/'deep.bin').is_file() or os.getenv(providers.ENV['deep'])))
    points=recognition.spread_starts(seg,lines) if tools else []
    fallback=song_evidence.available(host.cfg)
    if not points and not deep and not fallback and not (old and len(lines)>=2):
        host.reply=label+'\n可用的识曲线索不足，未检查其他歌曲。'+instructions
        return
    notes=[label,'只复核这一段，忽略上次命中次数。']
    lookup=root
    if language=='yue':
        lookup=dict(root,transcript='',transcript_language='yue')
        notes.append('指纹不足时用粤语转写实唱，不复用旧字幕。')
    if song_evidence.deep_ready():notes.append(song_evidence.CREDIT_NOTICE)
    if fallback:
        notes.append(song_evidence.NOTICE)
    if points:
        notes.append('分散提取 12 秒采样点，向网易云发送音频指纹，'+recognition.PROBE_NOTICE+'首次使用会下载指纹工具。')
    if deep:
        notes.append('向 DeepSeek 发送该段字幕、时间、说话提示和指纹结果，可能计费。')
    if groups:
        notes.append('按候选歌名查询 LRCLIB，在本地核对歌词。')
    if not c.auto_services(host) and not ask(host,f'只重查第 {number} 首','\n\n'.join(notes)+'\n\n确认联网复核？'):
        host.reply=label+'\n已取消，未联网，保留原歌名。'
        return
    current()

    def done(value):
        from . import candidate_commands
        current()
        checked,issues=value
        result,=checked
        if c.interval(result)!=c.interval(snapshot):
            raise ValueError('识曲返回的区间不匹配，未更改任何歌名。')
        hits=result.get('matches',[])
        names={recognition.song_key(h['song']) for h in hits}
        report=[label, f"仅复核第 {number} 首，本次采样 {result.get('probe_count',0)} 处。"]
        if summary:=recognition.vote_summary(result):
            report.append(summary)
        for h in sorted(result.get('probe_log') or hits,key=lambda v:v.get('at',0)):
            if 'at' not in h:continue
            desc=f"《{h['song']}》" if h.get('song') else h.get('status','无匹配')
            if h.get('extra'):desc+=' · 补查'
            if h.get('status')=='疑似误识':desc+=' · 疑似误识'
            report.append(f"{c.clock(h['at']).split('.')[0]}  ·  {desc}")
        report.extend(issues)
        detail=result.get('title_detail','')
        if diagnostic:=recognition.diagnostics(dict(result,title_detail='')):
            report.append(diagnostic)
        if detail and detail not in report:report.append(detail)
        protected=(key in root.get('song_edits',{}) or seg.get('song_edited') or seg.get('original_edited')
                   or seg.get('original_url') or seg.get('title_source')=='history')
        if len(names)>1:
            runs=recognition.different_songs(result)
            odd=recognition.singleton(hits)
            if runs:
                x,y=runs[0][-1]['at'],runs[1][0]['at']+12000
                report.append(f"疑似连唱 · 两首歌各有多处连续命中，请试听 {c.clock(x)[:8]}–{c.clock(y)[:8]}。")
            elif odd:
                report.append(f"异名待核 · {c.clock(odd['at'])[:8]}《{odd['song']}》只出现一次，证据不足以排除误识。")
            else:
                report.append('异名待核 · 命中结果交错或过少，不能确定是否换歌。')
            report.append('不同位置命中了不同歌曲，已保留原记录，切点未变。')
        elif recognition.title_verified(result):
            if recognition.normalized(result['song'])!=recognition.normalized(old):
                report.append(f"新线索指向《{result['song']}》 · {result['recognition']}")
                if not protected:
                    host.reply='\n'.join(report)
                    apply(result,False)
                    accepted=root['candidates'][number-1]['song']==result['song']
                    candidate_commands.remember_lookup(host,[number],[] if accepted else [number])
                    return
                report.append('已有手动确认或原唱资料，重查不会覆盖。')
            else:
                report.append('新证据仍指向原歌名，不能排除伴奏或连唱误判。')
        else:
            report.append('新证据不足，暂时无法确认歌名。')
        confirmed=(len(names)<=1 and recognition.title_verified(result)
                   and recognition.normalized(result['song'])==recognition.normalized(old))
        if confirmed and not seg.get('original') and not seg.get('original_edited') and not seg.get('original_url'):
            fields=c.inherit_credit(old,result)
            if fields:
                updated=dict(seg,**fields)
                eligible=[t for t in host.tasks if t.get('song')==old and not t.get('original')]
                updates=recognition.child_updates(root,[result],eligible,recheck=True,focused=True)
                store_result(updated,updates)
                report.append('原唱 · '+fields['original']+'（AI 待核）')
        candidate_commands.remember_lookup(host,[number],[] if confirmed else [number])
        host.reply='\n'.join(report+[f'保留原歌名。听出歌名后，直接说“第{number}首改成《正确歌名》”。'])

    host.run(f'只重查第 {number} 首…',lambda progress:song_evidence.recheck(
        lookup,[number-1],groups,host.cfg,progress,deep,tools,focused=True),done,cancellable=True)
