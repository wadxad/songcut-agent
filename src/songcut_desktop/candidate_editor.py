"""Local, non-destructive adjustments to one numbered recording candidate."""
from songcut_agent import quality
from . import audio_review, core as c, selection


def review_cue(part,note):
    cue=part.get('cue',part.get('ced',{}).get('cue'))
    if note and note.get('cue_sec') is not None:
        cue=part['start']+round(note['cue_sec']*1000)
    if isinstance(cue,int) and part['start']<=cue<=part['end']:
        return cue


def cue_window(part,cue):
    start=part['start'] if cue is None else max(part['start'],min(cue-4000,part['end']-10000))
    return start,min(start+10000,part['end'])


def check_interval(root,index,start,end):
    parts=root['candidates']
    a,b=c.interval(parts[index])
    if not 0<=start<end<=root['duration'] or end-start<500:
        raise ValueError('切点需在录播内，终点至少比起点晚 0.5 秒。')
    if end<=a or start>=b:
        raise ValueError('调整的区间要和原候选有重叠。选另一首歌时，请先返回列表。')
    if index and start<parts[index-1]['end']:
        raise ValueError('起点早于上一段的终点 '+c.clock(parts[index-1]['end']))
    if index+1<len(parts) and end>parts[index+1]['start']:
        raise ValueError('终点晚于下一段的起点 '+c.clock(parts[index+1]['start']))


def revise(root, index, name, start, end):
    """Build a new list before touching the live project or its undo record."""
    parts=root['candidates']
    before=parts[index]
    a,b=c.interval(before)
    name=name.strip()
    if name and (len(name)>80 or '\n' in name):
        raise ValueError('请将歌名控制在 80 个字以内。')
    check_interval(root,index,start,end)
    item=dict(before,start=start,end=end,song=name)
    edits=dict(root.get('song_edits',{}))
    if (a,b)!=(start,end):
        item.update(origin='手动调整',reason='切点已调整，请重新试听。',verdict='待核',integrity='待核',talk='待核')
        for k in ('cue','ced','refinement','raw_span','matches','probe_count','probe_log','probe_note','title_detail','title_source'):
            item.pop(k,None)
        if not (before.get('song_edited') or before.get('original_url') or f'{a}-{b}' in edits):
            item['recognition']='切点已调整 · 歌名待核'
        item['speech']=[[max(x,start),min(y,end)] for x,y in before.get('speech',[]) if x<end and y>start]
        if f'{a}-{b}' in edits:
            edits[f'{start}-{end}']=edits.pop(f'{a}-{b}')
    if name!=before['song']:
        c.clear_credit(item)
        item.update(song_edited=True,original_edited=False,recognition='手动确认' if name else '手动留空')
        item.pop('matches',None)
        item.pop('probe_count',None)
        for k in ('probe_log','probe_note','title_detail','title_source'):
            item.pop(k,None)
        edits[f'{start}-{end}']=name
    revised=quality.apply(parts,[(index,index+1,item)],root['duration'])
    return dict(root,candidates=revised,music=revised,song_edits=edits)


def audition(host,number):
    selection.ensure_source(host.t)
    part=host.t['candidates'][number-1]
    note=audio_review.note_for(host.t,part)
    start,end=cue_window(part,review_cue(part,note))
    host.seek(start)
    host.limit=end
    host.play_preview()
    host.reply=f'从 {c.clock(start)} 试听第 {number} 首。发送“停止试听”可提前停止。'


def adjust(host,number,*,shift=None):
    root=host.t
    if root['kind']!='recording' or not 1<=number<=len(root['candidates']):
        raise ValueError('请在录播的候选列表中指定有效的原编号。')
    part=root['candidates'][number-1]
    child=host.existing().get(c.interval(part))
    if child:
        if shift:
            raise ValueError('该候选已有单曲，请在左侧单曲项目里调整实际切点。')
        host.show_candidates=False
        host.select_project(child['id'])
        host.chat.refresh()
        host.editor()
        return
    selection.ensure_source(root)
    desk=host.chat.desk
    host.show_candidates=False
    desk.edit(number)
    if shift:
        tail,delta=shift
        pos=desk.wave.region[int(tail)]+delta
        a,b=desk.wave.region
        check_interval(root,number-1,a if tail else pos,pos if tail else b)
        desk.trim(tail,pos)
        host.reply=f'第 {number} 首已预填{"终点" if tail else "起点"} **{c.clock(pos)}**。试听后点底部「保存」生效。'
    else:
        host.reply=f'已定位第 {number} 首。拖动底部青色起点或金色终点，试听后点「保存」。'
