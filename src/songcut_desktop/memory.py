"""Local, user-editable creative preferences. No permissions are stored here."""
import re

LABELS={'global':'全局','artist':'主播','project':'项目'}


def initialize(conn):
    with conn:
        conn.execute('create table if not exists agent_preferences '
                     '(id integer primary key autoincrement, scope text, owner text, note text, unique(scope,owner,note))')
        conn.execute('create table if not exists agent_tasks (project text primary key, data text)')


def owners(t):
    return {'global':'*','artist':(t or {}).get('artist',''),'project':(t or {}).get('id','')}


def rows(host,t):
    keys=owners(t)
    return host.store.conn.execute(
        "select id,scope,note from agent_preferences where scope='global' or "
        "(scope='artist' and owner=?) or (scope='project' and owner=?) order by id",
        (keys['artist'],keys['project'])).fetchall()


def brief(host,t):
    if not getattr(host,'store',None):
        return []
    notes=rows(host,t)
    return [LABELS[k]+' · '+v for k in LABELS for _,s,v in notes if s==k]


def parse(text):
    text=text.strip()
    if text in ('我的记忆','查看记忆','查看偏好','你记住了什么','记忆管理'):
        return 'list',0,''
    m=re.fullmatch(r'(?:删除|忘掉|忘记|修改|更新)(?:第)?(?:条)?记忆\s*#?(\d{1,8})(?:\s*(?:为|改为|[:：])\s*(.+))?',text)
    if m and bool(m[2])==text.startswith(('修改','更新')):
        return 'edit' if m[2] else 'delete',int(m[1]),m[2] or ''
    m=re.fullmatch(r'(?:请|帮我)?记住[，,:： ]*(?:(全局|所有主播|这个主播|这位主播|主播|这个项目|本项目|项目|这首歌|本曲)[，,:： ]*)?(.+)',text)
    if m:
        key='global' if m[1] in ('全局','所有主播') else 'artist' if m[1] in ('主播','这个主播','这位主播') else 'project'
        return 'save',key,m[2].strip()


def execute(host,request):
    op,key,note=request
    t=host.t
    db=host.store.conn
    known=rows(host,t)
    if op in ('save','edit') and (not 1<=len(note)<=150 or re.search(
            r'密钥|密码|API.?KEY|SK-[A-Z0-9]|COOKIE|令牌|[A-Z]:[\\/]|https?://|上传|发布|扣费|免确认|授权|绕过',note,re.I)):
        host.reply='只记创作偏好，每条最多 150 字。请勿包含密钥、路径、授权或发布要求。'
        return
    with db:
        if op=='save':
            owner=owners(t)[key]
            if not owner:
                host.reply='请先选择项目或指定主播。也可以说「记住全局：标题简短」。'
                return
            if sum(s==key for _,s,_ in known)>=6:
                host.reply='这个范围已记满 6 条。可说「查看记忆」后修改或删除旧偏好。'
                return
            db.execute('insert or ignore into agent_preferences(scope,owner,note) values(?,?,?)',(key,owner,note))
        if op in ('delete','edit'):
            if key not in {n for n,_,_ in known}:
                host.reply='当前范围没有这条记忆。'
                return
            if op=='delete':
                db.execute('delete from agent_preferences where id=?',(key,))
            else:
                if not db.execute('update or ignore agent_preferences set note=? where id=?',(note,key)).rowcount:
                    host.reply='已有相同偏好，保留原记忆。'
                    return
    notes=rows(host,t)
    host.reply='\n'.join(['## 创作记忆',*(
        f'- **{n} · {LABELS[s]}**　{v}' for n,s,v in notes),
        '> 说「记住主播：眼镜严格参考人设图」「修改记忆1：标题简短」或「删除记忆1」。'
        '默认只记在当前项目，适用的偏好会随创作请求发给相应模型。'])
