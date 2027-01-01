"""Read the creator's video list in a temporary tab. Never touch an upload form."""
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

from . import core as c, posting

MANAGER = 'https://member.bilibili.com/platform/upload-manager/article'
EMPTY = '一个稿件都没有'
CARD = '.article-card:visible'
GROUPS = ('全部稿件','进行中','已发布','未通过')


def key(title):
    return re.sub(r'\s+', ' ', title).strip()


def keyword(t):
    song = re.split(r'[(（]', t.get('song',''), 1)[0].strip()
    return (song or t.get('title','').strip() or t.get('bv',''))[:20]


def read_list(page, query):
    from playwright.sync_api import Error
    # A fresh document avoids reading cards left over from the preceding search.
    page.goto(MANAGER+'?'+urlencode(dict(keyword=query,page=1)),
              wait_until='domcontentloaded',timeout=22000)
    if page.url.split('?')[0]!=MANAGER:
        raise ValueError('未打开稿件管理，请在专用 Chrome 核对登录状态。')
    try:
        page.locator(CARD).or_(page.get_by_text(EMPTY,exact=False)).first.wait_for(timeout=9000)
    except Error:
        raise ValueError('未读到稿件列表，请在专用 Chrome 检查登录或验证提示。') from None
    if (page.url.split('?')[0]!=MANAGER or
            page.get_by_placeholder('搜索稿件',exact=True).input_value(timeout=2000)!=query):
        raise ValueError('网页没有应用搜索条件，未判断投稿状态。')
    counts={}
    for label in page.locator('.txt-item:visible').all_inner_texts():
        match=re.fullmatch(r'(全部稿件|进行中|已发布|未通过)\s*([0-9]+)',label.strip())
        if match:counts[match[1]]=int(match[2])
    cards=page.locator(CARD).evaluate_all("""cards=>cards.map(card=>{
        const name=card.querySelector('.meta-title .name')
        return {title:name?.innerText || '', href:name?.href || '',
                duration:card.querySelector('.duration')?.innerText || '',
                date:card.querySelector('.date')?.innerText || '',
                success:!!card.querySelector('.pubdate.is-success'),
                status:card.querySelector('.meta-status')?.innerText || ''}
    })""")
    if (not all(g in counts for g in GROUPS) or counts['全部稿件']!=sum(counts[g] for g in GROUPS[1:])
            or counts['全部稿件']!=len(cards) or any(not key(r['title']) for r in cards)):
        raise ValueError('稿件结果较多或列表不完整，请在稿件管理核对，未自动登记。')
    if not cards and not page.get_by_text(EMPTY,exact=False).first.is_visible():
        raise ValueError('列表仍在加载，请稍后再查。')
    return counts,cards


def bvid(row):
    url=urlsplit(row['href'])
    match=re.fullmatch(r'/video/(BV[A-Za-z0-9]{10})/?',url.path)
    return match[1] if match and url.scheme=='https' and url.hostname in ('www.bilibili.com','bilibili.com') else ''


def status(row,counts):
    text=row['status']
    if '未通过' in text or '退回' in text or counts['未通过']==counts['全部稿件']:
        return '未通过'
    for label in ('审核中','转码中','定时发布','待发布','进行中','已锁定','已下架'):
        if label in text:return label
    if counts['进行中']==counts['全部稿件']:return '进行中'
    if row['success'] and counts['已发布'] and not counts['进行中'] and not counts['未通过']:
        return '已发布'
    return '待核对'


def match(t,counts,cards):
    """Return a report and optional local progress update for one unambiguous version."""
    saved=t.get('bv','')
    rows=[r for r in cards if (bvid(r)==saved if saved else key(r['title'])==key(t['title']))]
    if not cards:
        return '暂未查到。仅上传或保存草稿不会出现在已投稿列表，刚提交请稍后再查。',{}
    if len(rows)!=1:
        return ('有多条同名稿件' if rows else '仅找到相关稿件，标题或 BV 不一致')+'，请在稿件管理核对。',{}
    row=rows[0]
    bv=bvid(row)
    state=status(row,counts)
    report=state+(' · '+bv if bv else '')
    if saved:return report+'，保留原登记。',{}
    if not c.has_draft(t) or not t.get('title','').strip() or not t['snap'].get('uid'):
        return '同标题稿件'+report+'，缺少本次填稿记录，未自动登记。',{}
    try:
        stamp=c.stamp(t['video'])
        if list(stamp)!=t['snap']['video'] or key(t['check']['title'])!=key(t['title']):
            raise ValueError
        h,m,s=map(int,row['duration'].strip().split(':'))
        if not (0<=m<60 and 0<=s<60) or abs((h*3600+m*60+s)*1000-c.probe(t['video'])['duration'])>1500:
            raise ValueError
        date=datetime.strptime(row['date'].strip(),'%Y年%m月%d日 %H:%M:%S')
        if date.replace(tzinfo=timezone(timedelta(hours=8))).timestamp()+1 < stamp[2]/1e9:
            raise ValueError
    except (OSError,ValueError,KeyError,TypeError,RuntimeError):
        return '同标题稿件'+report+'，未能核实成片版本，请核对时长和投稿时间。',{}
    if state=='已发布' and bv:
        return report+'，已登记。',dict(state='已登记发布',bv=bv,manager_status='')
    if state in ('进行中','审核中','转码中','定时发布','待发布','未通过','已锁定','已下架'):
        return report+'，请在稿件管理查看详情。',dict(manager_status=state)
    return '已找到稿件，发布状态或 BV 待核对，未自动登记。',{}


def lookup(tasks,uid,progress):
    from playwright.sync_api import Error
    def search(ctx):
        page=ctx.new_page()
        results=[]
        try:
            for i,t in enumerate(tasks,1):
                progress(f'正在查稿件管理 {i}/{len(tasks)}')
                if (t.get('snap') or {}).get('uid',uid)!=uid:
                    results.append(('投稿账号与当前设置不一致，已跳过。',{}))
                    continue
                try:
                    results.append(match(t,*read_list(page,keyword(t))))
                except (ValueError,Error) as exc:
                    results.append((str(exc) if isinstance(exc,ValueError) else '未读到稿件，请检查专用 Chrome 后再查。',{}))
                    if page.is_closed():break
                if i<len(tasks):page.wait_for_timeout(650)
        finally:
            if not page.is_closed():page.close()
        return results
    return posting.browser(uid,open_window=True,action=search)


def run(host):
    parent=host.t['kind']=='recording'
    tasks=([x for x in host.tasks if x['kind']=='clip' and x['parent_id']==host.t['id'] and c.has_draft(x)]
           if parent else [host.t])
    tasks=[t for t in tasks if t['state'] not in c.ACTIVE and keyword(t) and (t.get('title') or t.get('bv'))]
    if not tasks:
        host.reply='本场没有待查的填稿记录。' if parent else '请等上传结束，并确认本曲已填写投稿标题。'
        return
    uid=host.cfg['uid']
    copies=[dict(t) for t in tasks]
    def done(results):
        lines=['## B 站稿件管理']
        found=Counter(change.get("bv") for _,change in results)
        for t,old,(msg,changes) in zip(tasks,copies,results):
            if t not in host.tasks or host.cfg['uid']!=uid or any(
                    t.get(k)!=old.get(k) for k in ('title','video','state','snap','bv','draft_attempt')):
                msg='项目或账号已变化，未更新。'
            elif changes.get('bv') and (found[changes['bv']]>1 or any(
                    x.get('bv')==changes['bv'] and x is not t for x in host.tasks)):
                msg='该 BV 匹配多个项目，请核对版本。'
            elif changes:
                host.record(t,dict(changes,message='稿件管理 · '+msg))
            lines.append('- **'+(old['song'] or '本曲')+'**　'+msg)
        if len(results)<len(tasks):lines.append('查询中断，其余项目未更改。')
        host.reply='\n'.join(lines)+'\n\n只查询了投稿记录，没有上传或发布。'
    host.run('正在核对 B 站账号并查询稿件管理…',lambda progress:lookup(copies,uid,progress),done)
