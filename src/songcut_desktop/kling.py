"""Kling China MCP. OAuth is independent of the host and the Qwen key."""
import base64, hashlib, json, secrets, time, uuid, webbrowser
from threading import Lock
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlencode, urlsplit, parse_qs
from io import BytesIO
from pathlib import Path
import requests
from PIL import Image
from . import core as c

BASE='https://klingai.com'
MCP=BASE+'/mcp/plugin'
AUTH=BASE+'/auth/'
MODEL='kling-image-v4_0'
QWEN='千问 · 百炼'
ASK='可灵 MCP'
LOCK='请在模型与路径设置中重新选择生图服务并保存。'
TOKEN=c.CONFIG/'kling-oauth.bin'
# Only the desktop action grants this per-request token, never a serialized value.
APPROVED=object()

def selected(cfg):
    return cfg.get('image_service',QWEN) == ASK

def valid_service(cfg):
    return cfg.get('image_service',QWEN) in (QWEN,ASK)

def guard(cfg):
    if cfg.get('image_service',QWEN)==QWEN:return
    if not valid_service(cfg):raise ValueError(LOCK)
    if cfg.get('_kling_permission') is not APPROVED:
        raise ValueError('尚未确认本次可灵扣费。')

def save(data):
    from .providers import protect
    TOKEN.parent.mkdir(parents=True,exist_ok=True)
    tmp=TOKEN.with_suffix('.tmp')
    tmp.write_bytes(protect(json.dumps(data).encode()))
    tmp.replace(TOKEN)

def post(url,**kw):
    try:
        with requests.post(url,timeout=(10,50),allow_redirects=False,**kw) as r:
            if r.status_code not in (200,201):
                raise ValueError(f'可灵返回 HTTP {r.status_code}。如授权失效请重新连接。')
            return r.json()
    except requests.RequestException:
        raise ValueError('可灵连接异常，请检查网络。') from None

def exchange(client,**kw):
    obj=post(AUTH+'token',data=dict(client_id=client,resource=MCP,**kw))
    if not obj.get('access_token'):raise ValueError('可灵未返回有效授权。')
    obj.update(client_id=client,expiry=time.time()+int(obj.get('expires_in',3600)))
    if not obj.get('refresh_token'):obj['refresh_token']=kw.get('refresh_token')
    save(obj)
    return obj['access_token']

_refresh_lock=Lock()

def access():
    # Multiple shots can start together. Refresh once and let other workers read the saved result.
    with _refresh_lock:
        return _access()

def _access():
    from .providers import protect
    if not TOKEN.exists():raise ValueError('请在模型与路径设置中连接可灵账号。')
    obj=json.loads(protect(TOKEN.read_bytes(),True))
    if obj['expiry']>time.time()+60:return obj['access_token']
    if not obj.get('refresh_token'):raise ValueError('请重新连接可灵。')
    return exchange(obj['client_id'],grant_type='refresh_token',refresh_token=obj['refresh_token'])

def connect():
    state=secrets.token_urlsafe(32)
    verifier=secrets.token_urlsafe(48)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    result={}
    class Callback(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            u=urlsplit(self.path)
            q=parse_qs(u.query)
            if u.path!='/callback' or q.get('state')!=[state]:
                self.send_error(400)
                return
            result['code']=q.get('code',[''])[0]
            self.send_response(200)
            self.send_header('Content-Type','text/plain; charset=utf-8')
            self.end_headers()
            self.wfile.write('请返回声帧查看授权结果，可关闭此页。'.encode())
    with HTTPServer(('127.0.0.1',0),Callback) as server:
        redirect=f'http://127.0.0.1:{server.server_port}/callback'
        scope='generation.create generation.read account.credit.read'
        client=post(AUTH+'register',json=dict(client_name='Songcut Studio',redirect_uris=[redirect],
            token_endpoint_auth_method='none',grant_types=['authorization_code','refresh_token'],
            response_types=['code'],scope=scope))['client_id']
        url=AUTH+'authorize?'+urlencode(dict(response_type='code',client_id=client,scope=scope,
            redirect_uri=redirect,resource=MCP,state=state,code_challenge=challenge,code_challenge_method='S256'))
        if not webbrowser.open(url):raise ValueError('未能打开系统浏览器。')
        server.timeout=1
        until=time.monotonic()+180
        while not result and time.monotonic()<until:server.handle_request()
    if not result.get('code'):raise ValueError('授权取消或超时。')
    exchange(client,grant_type='authorization_code',code=result['code'],redirect_uri=redirect,code_verifier=verifier)
    return check()

class Client:
    def __init__(self):
        self.headers={'Authorization':'Bearer '+access(),'Accept':'application/json, text/event-stream'}
        self.trace=str(uuid.UUID(int=(int(time.time()*1000)<<80)|(7<<76)|(secrets.randbits(12)<<64)|(2<<62)|secrets.randbits(62)))
        self.seq=0
        init=self.rpc('initialize',dict(protocolVersion='2025-06-18',capabilities={},clientInfo=dict(name='songcut-studio',version='1.0')))
        self.headers['MCP-Protocol-Version']=init['protocolVersion']
        self.rpc('notifications/initialized',{},True)
        self.spec=self.call('who_am_i')
    def rpc(self,method,params,notice=False):
        self.seq+=1
        body=dict(jsonrpc='2.0',method=method,params=params)
        if not notice:body['id']=self.seq
        try:
            with requests.post(MCP,json=body,headers=self.headers,timeout=(12,90),stream=True,allow_redirects=False) as r:
                if r.status_code not in (200,202,204):raise ValueError(f'可灵 MCP 返回 HTTP {r.status_code}，请检查授权。')
                if r.headers.get('Mcp-Session-Id'):self.headers['Mcp-Session-Id']=r.headers['Mcp-Session-Id']
                if notice:return
                if 'text/event-stream' in r.headers.get('Content-Type',''):
                    data=next(json.loads(line[5:]) for line in r.iter_lines(chunk_size=1)
                              if line.startswith(b'data:') and line[5:].strip().startswith(b'{') and json.loads(line[5:]).get('id')==self.seq)
                else:data=r.json()
                if data.get('id')!=self.seq or 'error' in data:raise ValueError('可灵 MCP 请求未通过：'+method)
                return data['result']
        except (StopIteration,requests.RequestException,json.JSONDecodeError):
            raise ValueError('可灵 MCP 响应异常，请在可灵查看记录。') from None
    def call(self,name,**args):
        result=self.rpc('tools/call',dict(name=name,arguments=dict(taskTraceId=self.trace,**args)))
        if result.get('isError'):raise ValueError('可灵调用失败：'+name)
        if result.get('structuredContent'):return result['structuredContent']
        for item in result.get('content',[]):
            if item.get('type')=='text':
                try:return json.loads(item['text'])
                except json.JSONDecodeError:continue
        raise ValueError('无法识别可灵返回数据：'+name)

def check():
    client=Client()
    credits=client.call('query_membership_and_credits')
    supported=MODEL in json.dumps(client.spec)
    return f"可灵已连接，灵感值 {credits['availableRemainCredits']}。Image 4.0 {'可见' if supported else '未检测到'}。生图按可灵实际费率扣费。"


def nodes(x):
    if isinstance(x,dict):
        yield x
        for v in x.values():yield from nodes(v)
    elif isinstance(x,list):
        for v in x:yield from nodes(v)

def parameters(spec,tool,prompt,ratio,*,character=False):
    for d in nodes(spec):
        scope=d.get(tool) or (d if tool in (d.get('name'),d.get('tool'),d.get('toolName')) else None)
        for item in nodes(scope):
            entry=item.get(MODEL,item)
            if not isinstance(entry,dict):continue
            if MODEL in item:entry=dict(entry,model=MODEL)
            if MODEL not in (entry.get('model'),entry.get('name'),entry.get('id'),entry.get('modelName'),entry.get('modelVersion')):continue
            raw=entry.get('arguments') or []
            fields=raw if isinstance(raw,dict) else {a['name']:a for a in raw if isinstance(a,dict) and 'name' in a}
            slots=entry.get('inputs') or []
            if tool=='image_to_image':
                available={i.get('name') if isinstance(i,dict) else i for i in slots if isinstance(i,(dict,str))}
                if 'image_1' not in available or (character and 'image_2' not in available):continue
            args={'prompt':prompt,'aspect_ratio':ratio,'img_resolution':'2k','imageCount':'1'}
            if 'aspect_ratio' not in fields and 'aspectRatio' in fields:args['aspectRatio']=args.pop('aspect_ratio')
            if not args.keys()<=fields.keys():continue
            for k,v in args.items():
                choices=fields[k].get('allowedValues') or fields[k].get('enum')
                if choices and v not in map(str,choices):raise ValueError('可灵当前不支持 '+k+'='+v)
            return [dict(name=k,value=v) for k,v in args.items()]
    if character:raise ValueError('无法确认可灵支持两张输入图，未提交改图。')
    raise ValueError('无法核对可灵 Image 4.0 的参数或参考图槽位，未提交。')

def trusted(url):
    u=urlsplit(url)
    if u.scheme!='https' or u.port not in (443,None) or not any(
        (u.hostname or '').endswith('.'+host) or u.hostname==host
        for host in ('klingai.com','kling.ai','kuaishou.com','kwai.com','kwimgs.com','klingai.cn','ksapisrv.com','gifshow.com','kwai.net','klingai.net','klingai-cdn.com','aigc-cloud.com')):
        raise ValueError('可灵返回的媒体域名尚未核实，已停止。')
    return url

def upload(client,ref):
    with Image.open(ref) as im:
        buf=BytesIO()
        im.save(buf,'PNG')
    raw=buf.getvalue()
    if len(raw)>10*1024*1024:
        if ref.suffix.lower() in ('.png','.jpg','.jpeg'):
            raw=ref.read_bytes()
        else:raise ValueError('参考图转 PNG 后超过 10 MB。')
    mime='image/jpeg' if raw.startswith(b'\xff\xd8') else 'image/png'
    filename='reference.'+('jpg' if mime=='image/jpeg' else 'png')
    ticket=client.call('file_upload',filename=filename,size=len(raw),contentType=mime)
    obj=post(trusted(ticket.get('upload_url') or ticket['uploadUrl']),data={'ticket':ticket['ticket']},
             files={'file':(filename,raw,mime)})
    for item in nodes(obj):
        for k in ('fileUrl','url','file_url'):
            if item.get(k):return trusted(item[k])
    raise ValueError('可灵没有返回参考图地址。')

def download(url):
    with requests.get(trusted(url),timeout=(10,60),stream=True,allow_redirects=False) as r:
        if r.status_code!=200:raise ValueError('图片下载失败。')
        buf=BytesIO()
        for chunk in r.iter_content(65536):
            buf.write(chunk)
            if buf.tell()>48*1024**2:raise ValueError('图片过大。')
        buf.seek(0)
        with Image.open(buf) as im:
            if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>32_000_000:raise ValueError('图片格式或尺寸异常。')
            out=BytesIO()
            im.save(out,'PNG')
            return out.getvalue()

def generate(cfg,prompt,ratio,ref,record,*,character=''):
    guard(cfg)
    if not selected(cfg):raise ValueError('未选择可灵。')
    client=Client()
    tool='image_to_image' if ref else 'text_to_image'
    payload=dict(model=MODEL,arguments=parameters(client.spec,tool,prompt,ratio,character=bool(character)),rationale='声帧 Agent制作单张歌曲配图')
    if ref:
        refs=[ref,character] if character else [ref]
        payload['inputs']=[dict(name=f'image_{n}',inputType='URL',url=upload(client,Path(path)))
                           for n,path in enumerate(refs,1)]
    if float(client.call('query_membership_and_credits')['availableRemainCredits'])<=0:raise ValueError('可灵灵感值不足。')
    gid=None
    try:
        result=client.call(tool,**payload)
        gid=result['generationId']
        record.write_text(json.dumps(dict(generationId=gid,taskTraceId=client.trace,model=MODEL)),encoding='utf8')
        for _ in range(90):
            time.sleep(5)
            state=client.call('query_tasks',generationId=gid)
            if str(state.get('status')).lower() in ('failed','cancelled','canceled','error'):break
            if state.get('works') and state['works'][0].get('url'):
                return download(state['works'][0]['url']),dict(request_id=gid,usage=result.get('creditsConsumed'),taskTraceId=client.trace)
    except Exception:
        pass
    raise ValueError(f'可灵任务未取得成图，请到可灵核对，避免重复扣费。任务 ID {gid or "未知"}')
