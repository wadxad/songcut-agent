"""Local, read-only projection of current project milestones. No stored counters."""
from dataclasses import dataclass
from pathlib import Path

from . import agenda, agent, core as c, next_steps as ns, songbook


def resumable(host,t,rows):
    """Ignore obsolete checkpoints, without mutating the recorded queue."""
    data=agenda.read(host,t['id'])
    todo=data.get('todo')
    if not todo:
        return 0
    if data.get('kind')=='sample':
        from .autocut import skip_reason
        return int(t['kind']=='clip' and not t.get('sample') and not skip_reason(t)
                   and todo==agenda.sample_key(t))
    eligible={r.key for r in rows if r.batch}
    return sum(item['id'] in eligible and item['id'] in host.nodes
               and item.get('stamp')==agenda.stamp(host.nodes[item['id']]) for item in todo)


@dataclass(frozen=True)
class Entry:
    key: str
    name: str
    phase: int
    label: str
    stage: str
    finished: bool = False
    batch: bool = False
    product: bool = False

    def state(self, index):
        if self.product and index in (1,2,3):
            return 'skip'
        if self.finished or index < self.phase:
            return 'done'
        return 'now' if index==self.phase else 'later'


def song(t, cfg):
    from .autocut import skip_reason
    step,_=ns.guide(t,cfg=cfg)
    phase=ns.guidance(t,step)[0]
    finished=t['state']=='已登记发布'
    label=step.stage
    if finished:
        label='已登记发布'
    elif phase==4:
        if step.commands[0]=='查投稿状态':
            label=t.get('manager_status') or ('待网页发布' if t['state']=='待人工发布' else '待核验')
        elif step.commands[0]=='播放成片':
            label=('待上传' if '投稿资料' in step.commands and '上传并填稿' in step.commands
                   else '待预检' if '投稿预检' in step.commands else '待补资料')
        elif step.commands[0] in ('打开目录','选择成片'):
            label='待关联成片'
    elif phase==3:
        label='待导出'
    elif t.get('clip_proposal'):
        label='待更新方案' if step.commands[0]=='更新方案' else label.split(' · ')[0]
    elif t.get('sample') and not Path(t['sample']).is_file():
        label='小样已移动'
    elif step.commands[0]=='自动歌切':
        label='待制作'
    return Entry(t['id'],agent.project_name(t),phase,label,step.stage,finished,
                 t['kind']=='clip' and not skip_reason(t),t['kind']=='product')


def children(t,tasks,cfg):
    if not t or t['kind']!='recording':
        return ()
    return tuple(song(child,cfg) for child in sorted(
        (x for x in tasks if x['kind']=='clip' and x['parent_id']==t['id']),key=lambda x:x['start']))


def group(rows,phase):
    return [r for r in rows if r.phase==phase]


def counts(rows):
    return '  ·  '.join(f'{label} {n}' for label,n in (
        ('制作',len(group(rows,2))),('待导出',len(group(rows,3))),
        ('待投稿',sum(r.phase==4 and not r.finished for r in rows)),
        ('已登记',sum(r.finished for r in rows))) if n)


def recording(t,rows):
    phase=min((r.phase for r in rows if not r.finished),default=4 if rows else 1)
    n=len(rows)
    complete=bool(n and all(r.finished for r in rows))
    label=(f'已登记 {n} 首' if complete else f'已建 {n} 首' if n else
           '待选歌' if t['candidates'] else '待分段')
    return Entry(t['id'],agent.project_name(t),phase,label,counts(rows) or label,complete)


def family_guide(t,rows,step):
    n=len(rows)
    phase=recording(t,rows).phase
    batch=sum(r.batch for r in rows)
    if phase==2 and batch:
        tip=f'批量补齐 {batch} 首的小样或封面，可能计费。点上方阶段可逐首查看。'
        return ns.Guide(f'已建 {n} 首 · 可批量处理 {batch} 首',step.commands,step.placeholder),phase,tip,0
    command={2:'查看制作',3:'查看导出',4:'查看投稿'}[phase]
    desc={2:'打开单曲核对方案或补齐素材。',3:'打开单曲试听小样，满意后导出正片。',
          4:'打开单曲核对投稿资料，最后在 B 站网页发布。'}[phase]
    if all(r.finished for r in rows):
        desc='本场已建单曲均已登记发布，可回看记录或继续选歌。'
    new=ns.Guide(f'已建 {n} 首 · '+('已全部登记' if all(r.finished for r in rows) else
                 {2:'待逐首确认',3:'待试听导出',4:'待核对投稿'}[phase]),
                 (command,'项目进度','候选歌曲'),'问我「项目进度」，或继续选歌…')
    return new,phase,desc,0


def details(t,rows,selected=()):
    if not t:
        return ns.ROUTE
    if t['kind']=='recording':
        info=[f'已导入录播  ·  {c.clock(t["duration"])[:8]}',
              f'候选 {len(t["candidates"])} 首  ·  勾选 {len(selected)} 首  ·  已建 {len(rows)} 首']
        for i in range(2,5):
            subset=group(rows,i)
            if subset:
                label=f'{len(subset)} 首待处理'
                if i==4:
                    done=sum(r.finished for r in subset)
                    label=f'待投稿 {len(subset)-done} 首  ·  已登记 {done} 首'
                info.append(label+'　点歌名进入单曲')
            else:
                info.append('当前没有本阶段的单曲。'+ns.ROUTE[i])
        return tuple(info)
    product=t['kind']=='product'
    source='已导入成品' if product else '来自录播'
    name=Path(t['video'] if product else t['source']).name
    draft=t.get('clip_proposal') or {}
    cover='封面已就绪' if Path(t['cover']).is_file() else '待补封面'
    mode=draft.get('mode') or t.get('rendered_mode') or t['video_mode']
    if songbook.recording_only(t) and not draft:
        mode='录播原画原声'
    sample=('小样已就绪' if Path(t.get('sample','')).is_file() else
            '小样已移动' if t.get('sample') else '尚无小样')
    video=('成片已就绪' if Path(t['video']).is_file() else
           '成片已移动，请重新关联' if t['video'] else '尚未导出正片')
    missing=agent.missing(t)
    post=('已登记发布  '+t.get('bv','') if t['state']=='已登记发布' else
          '待补'+'、'.join(missing) if missing else
          '封面已移动' if not Path(t['cover']).is_file() else video if not Path(t['video']).is_file()
          else '资料已齐  ·  '+(t.get('manager_status') or t['state']))
    skip='已导入成品，跳过此步骤。'
    return (source+'  ·  '+name,skip if product else c.clip_name(t)+'  ·  '+agent.span(t),
            skip if product else '  ·  '.join([mode,cover,sample]),
            skip if product else video+('  ·  '+Path(t['video']).name if t['video'] else ''),post)


def report(t,rows,guide,selected=()):
    step,phase,tip,primary=guide
    lines=['## 项目进度 · '+agent.project_name(t),f'**{ns.PHASES[phase]}**　{step.stage}']
    info=details(t,rows,selected)
    if t['kind']=='recording':
        lines.append(info[1])
        for i in range(2,5):
            subset=group(rows,i)
            if subset:
                lines.append(f'### {ns.PHASES[i]} · {len(subset)} 首')
                lines.extend(f'- {r.name}　·　{r.label}' for r in subset)
        if any(row.phase==4 and not row.finished for row in rows):
            lines.append('已在 B 站提交？点「查投稿状态」一次核对本场待查稿件。')
    else:
        lines.extend(f'- **{name}**　{detail}' for i,(name,detail) in enumerate(zip(ns.PHASES,info))
                     if t['kind']!='product' or i in (0,4))
    lines.extend(['',f'**建议操作**　{step.commands[primary]}',tip])
    return '\n'.join(lines)
