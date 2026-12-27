"""A numbered title dispute never broadens to a recording-wide retry."""
import copy
import os

from . import agent, autocut, core as c, providers, recognition, selection
from .design import ask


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


def review(host, number, intent, title):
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

    def apply(result,manual):
        current()
        new=result['song']
        if manual:
            result.update(recognition='手动确认',song_edited=True)
            result.pop('matches',None)
            result.pop('probe_count',None)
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
        changed=list(root['candidates'])
        changed[number-1]=result
        data=dict(root,candidates=changed)
        if manual:
            data['song_edits']={**root.get('song_edits',{}),key:new}
        if root.get('auto_pick') and autocut.awaiting_pick(root):
            data['auto_pick']=autocut.pick_token(data)
        host.store.save_many([(t['id'],dict(t,**values)) for t,values in updates]+[(root['id'],data)])
        for t,values in updates:
            t.update(values)
            host.update_node(t)
        root.update(data)
        host.title_focus=reference(root,number)
        host.load()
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
        rows=c.subtitles(root['transcript']) if root['transcript'] else []
    except (ValueError,OSError):
        rows=[]
    groups=selection.evidence([seg],rows,context_ms=0)
    lines=groups[0][0]['lines'] if groups else []
    deep=bool(groups and ((c.CONFIG/'deep.bin').is_file() or os.getenv(providers.ENV['deep'])))
    points=recognition.spread_starts(seg,lines) if tools else []
    if not points and not deep and not (old and len(lines)>=2):
        host.reply=label+'\n可用的识曲线索不足，未检查其他歌曲。'+instructions
        return
    notes=[label,'只复核这一段，忽略上次命中次数。不会发送原声或视频。']
    if points:
        notes.append(f'分散提取最多 {len(points)} 个 12 秒采样点，向网易云发送音频指纹。首次使用会下载指纹工具。')
    if deep:
        notes.append('向 DeepSeek 发送该段字幕、时间、说话提示和指纹结果，可能计费。')
    if groups:
        notes.append('按候选歌名查询 LRCLIB，在本地核对歌词。')
    if not ask(host,f'只重查第 {number} 首','\n\n'.join(notes)+'\n\n确认联网复核？'):
        host.reply=label+'\n已取消，未联网，保留原歌名。'
        return
    current()

    def done(value):
        current()
        checked,issues=value
        result,=checked
        hits=result.get('matches',[])
        names={recognition.normalized(h['song']) for h in hits}
        report=[label, f"仅复核第 {number} 首，本次采样 {result.get('probe_count',0)} 处。"]
        report.extend(f"{c.clock(h['at']).split('.')[0]}  ·  《{h['song']}》" for h in hits if 'at' in h)
        report.extend(issues)
        protected=(key in root.get('song_edits',{}) or seg.get('song_edited') or seg.get('original_edited')
                   or seg.get('original_url'))
        if len(names)>1:
            report.append('不同位置命中了不同歌曲，可能有连唱或背景音乐。请按上面的时间试听，切点未变。')
        elif recognition.title_verified(result):
            if recognition.normalized(result['song'])!=recognition.normalized(old):
                report.append(f"新线索指向《{result['song']}》 · {result['recognition']}")
                if not protected:
                    host.reply='\n'.join(report)
                    return apply(result,False)
                report.append('已有手动确认或原唱资料，重查不会覆盖。')
            else:
                report.append('新证据仍指向原歌名，不能排除伴奏或连唱误判。')
        else:
            report.append('新证据不足，暂时无法确认歌名。')
        host.reply='\n'.join(report+[f'保留原记录。听出歌名后，直接说“第{number}首改成《正确歌名》”。'])

    host.run(f'只重查第 {number} 首…',lambda progress:recognition.retry_titles(
        root,[number-1],groups,host.cfg,progress,deep,tools,focused=True),done,cancellable=True)
