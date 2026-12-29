"""Durable project-scoped queue. A model may choose styles but never file paths or IDs."""
import json
import re

from songcut_agent.direction import MODES
from . import core as c


def stamp(t):
    return c.encode([t['id'],t['parent_id'],t['source'],t.get('identity'),t['artist'],t['song'],t['start'],t['end']])


def save(host,project,data):
    db=host.store.conn
    with db:
        db.execute('insert or replace into agent_tasks values(?,?)',(project,c.encode(data)))


def read(host,project):
    row=host.store.conn.execute('select data from agent_tasks where project=?',(project,)).fetchone()
    return json.loads(row[0]) if row else {}


def checkpoint(host,batch):
    left=[t for t,_ in batch.queue]
    if batch.current:
        left.insert(0,batch.current)
    todo=[*batch.retry,*left]
    save(host,batch.root['id'],dict(
        kind='batch', todo=[dict(id=t['id'],stamp=batch.original[t['id']],song=t['song'],
                                mode=batch.styles.get(t['id'],''),note=batch.notes.get(t['id'],'')) for t in todo],
        goal=batch.goal, done=batch.completed, skipped=batch.skipped, issues=batch.pending))


def status(host):
    data=read(host,host.t['id'])
    if not data:
        return '当前项目没有未完成的任务。'
    if data['kind']=='sample':
        return '## 单曲任务\n'+('小样制作中断。说「继续任务」从已保存的素材接着做。' if data['todo'] else '小样任务已结束。')
    lines=['## 批量歌切 · 任务记录']
    for key,label in [('done','已完成'),('skipped','已跳过'),('issues','需检查')]:
        if data[key]:
            lines.append(f'**{label}**　'+'、'.join(data[key]))
    if data['todo']:
        lines+=['**可续做**　'+'、'.join(r['song'] for r in data['todo']),
                '> 说「继续任务」，只尝试原队列中未完成的歌曲。']
    return '\n'.join(lines)


def sample_key(t):
    from . import agent_direction, render_history
    return c.encode([stamp(t),agent_direction.scope(t),t.get('intro_policy'),t.get('intro_enabled'),
                     t.get('intro_range'),t.get('intro_seconds'),render_history.stamp(t.get('cover'))])


def resume(host):
    from . import autocut
    t=host.t
    data=read(host,t['id'])
    if not data.get('todo'):
        host.reply='没有可继续的任务。'
        return
    if data['kind']=='sample':
        if (t['kind']!='clip' or data['todo']!=sample_key(t) or t.get('clip_proposal')
                or t.get('sample') or autocut.skip_reason(t)):
            host.reply='单曲或素材已变化。请重新查看「自动歌切」方案。'
            return
        return autocut.start_clip(host)
    clips=[]
    styles={}
    skipped=[]
    for row in data['todo']:
        child=host.nodes.get(row['id'])
        if (not child or child.get('kind')!='clip' or child.get('parent_id')!=t['id']
                or stamp(child)!=row['stamp']):
            skipped.append(row['song']+' · 已移动或修改')
            continue
        clips.append(child)
        if row['mode'] in MODES.values():
            styles[child['id']]=row['mode']
    if not clips:
        data.update(todo=[],skipped=data['skipped']+skipped)
        save(host,t['id'],data)
        host.reply='原队列中的单曲均已变化，未开始制作。'
        return
    autocut.cut_projects(host, clips=clips, styles=styles, goal=data['goal'], skipped=skipped)
    if host.project_batch:
        host.project_batch.notes={r['id']:r.get('note','') for r in data['todo']}
        checkpoint(host,host.project_batch)


def steer(host,text):
    """Only future items can be changed. No arbitrary messages are replayed as approvals."""
    from .clip_review import ALIASES
    b=host.project_batch
    if not b:
        return
    s=re.sub(r'\s','',text).strip('。！!')
    note='只调整尚未开始的歌曲。可说「暂停任务」「跳过《歌名》」「《歌名》用现场字幕版」。'
    if s in ('暂停','暂停任务','做完这首暂停','这首做完先停','做完这首就停'):
        b.paused=True
        note='当前歌曲做完后暂停。回到录播说「继续任务」即可续做。'
    elif s in ('继续','继续任务','取消暂停'):
        b.paused=False
        note='已取消暂停，继续队列。'
    elif s in ('停止','停止任务','取消任务'):
        host.plan_cancelled=True
        host.cancel_work()
        note='已请求停止，已提交的服务可能仍计费。'
    elif s in ('查看任务','任务进度','还有几首'):
        note=status_for_batch(b)
    else:
        matches=[]
        for t,scope in b.queue:
            name=re.sub(r'\s','',t['song'])
            for target in ('《'+name+'》',name):
                if s in ('跳过'+target,target+'跳过',target+'不做',target+'先别做',target+'先不做',target+'不要做'):
                    matches.append((t,scope,''))
                elif s.startswith(target):
                    arg=re.fullmatch(r'(?:用|换成|改为|改成|做成)(.+)',s[len(target):].upper())
                    if arg and arg[1] in ALIASES:
                        matches.append((t,scope,ALIASES[arg[1]]))
                    elif arg and re.fullmatch(r'[\u4e00-\u9fff]{1,12}(?:插画|插画PV|多图PV)',arg[1]) and not re.search('不要|不用|别|不做',s):
                        matches.append((t,scope,c.PV))
        if len(matches)==1:
            t,scope,mode=matches[0]
            if mode:
                b.styles[t['id']]=mode
                b.notes[t['id']]=s
                note='《'+t['song']+'》将使用'+mode+'，已记下这次的画面要求。'
            else:
                b.queue.remove((t,scope))
                b.total-=1
                b.skipped.append(t['song']+' · 按要求跳过')
                note='已从后续队列移除《'+t['song']+'》，原项目保留。'
        elif len(matches)>1:
            note='队列中有同名单曲，未修改。'
    checkpoint(host,b)
    if host.chat.project!=b.root['id']:
        host.chat.history.add(b.root['id'],'user',text[:240])
        host.chat.history.add(b.root['id'],'assistant',note)
    host.chat.append('user',text[:240])
    host.chat.append('assistant',note)
    host.chat.show_task()


def status_for_batch(b):
    return '\n'.join([f'已完成 {len(b.completed)} 首 · 待做 {len(b.queue)} 首 · 待检查 {len(b.pending)} 首',
                      *[t['song']+'  ·  '+(b.styles.get(t['id']) or '待规划') for t,_ in b.queue]])
