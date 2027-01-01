"""单曲任务、本机工具和投稿脚本的边界。"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path
from datetime import datetime

from PIL import Image, ImageOps
from . import video_encoder

from songcut_agent.scan import model_dir
from songcut_agent.storage import ROOT
HOME = ROOT/"projects" if ROOT else Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'SongcutAgent'
CONFIG = ROOT/"config" if ROOT else HOME
CACHE = ROOT/"cache" if ROOT else HOME
UPDATES = ROOT/"updates" if ROOT else HOME/"updates"
MODELS = model_dir()
WHISPER = Path(os.environ.get('SONGCUT_WHISPER_PYTHON') or sys.executable)
WHISPER_MODEL = Path(os.environ.get('SONGCUT_WHISPER_MODEL') or MODELS/'whisper'/'base.pt')
PYTHON = Path(sys.executable)
ARTISTS = []
DEFAULT_COLLECTIONS = {}
PORTRAIT = '千问参考人设画整张封面'
BACKGROUND = '千问画背景，保留人物原图'
COMPOSE = '用已有背景和人物原图合成'
GRADIENT = '渐变底色＋人物'
FIXED = '固定背景图'
LOCAL = '直接使用做好的封面'
LEGACY_ART = {'AI 人物参考图':PORTRAIT, 'AI 无人背景 + 本地人物':BACKGROUND, '纯本地素材':LOCAL}
LIVE, PV, MV = '直播原画', '多图插画 PV', '高级叙事 MV'
STAGE, RADIO, OP = '常规歌切', '复古港风电台', '动漫关键帧 OP'
CONCERT='现场字幕版'
PLAYER,ACTOR,BACKDROP='音乐播放器','人物舞台','固定背景'
AIR,CYCLE,SINGLE='氛围舞台','场景轮换','单图插画'
CHARACTER=(PV,MV,OP,SINGLE)
SCENERY=(AIR,CYCLE)
ILLUSTRATED=(*CHARACTER,*SCENERY)
COVER_GUIDES={
    PORTRAIT:'只发送已授权的人设图，AI 按曲意绘制人物和场景，本机加歌名和歌手。',
    GRADIENT:'从抠像文件夹选透明人物 PNG，搭配单色渐变、歌名和歌手。',
    FIXED:'从固定背景文件夹选一张完整底图，只加歌名和歌手，不再贴人物。',
    BACKGROUND:'AI 只画场景。人物原图不上传，软件在本机加上人物、歌名和演唱者。',
    COMPOSE:'选场景图和透明人物 PNG，在本机排版，不上传图片。',
    LOCAL:'导入带歌名、演唱者的完整 JPG 或 PNG。直接使用，不再加字或生图。'}
VIDEO_GUIDES={
    PLAYER:'用封面制作旋转唱片，搭配柔焦背景、音量条和同步歌词。',
    ACTOR:'本地抠像搭配渐变舞台、粒子和动态灯光，保留人物原貌。',
    BACKDROP:'固定背景图缓慢运镜，下方叠加同步歌词。',
    AIR:'AI 绘制一张无人场景，本机叠加人物抠像与歌词。',
    CYCLE:'三张无人场景跟随乐句切换，本机叠加人物抠像与歌词。',
    SINGLE:'参考人设绘制一张主题插画，缓慢推进并叠加歌词。',
    STAGE:'拖框保留主播和框内原画，框外铺满所选背景，底部加歌词。保留现场动作和声音。',
    LIVE:'从原切点直接播放直播画面，不加精彩前置，可选字幕。',
    CONCERT:'保留现场画面，在下方叠加校时歌词。可用单语或双语。',
    PV:'多张独立插画随乐句切换。穿插远景、人物和道具特写，不要求完整剧情。',
    MV:'用一个意象串起故事，每次副歌推进情节，结尾呼应开场。',
    RADIO:'直播特写与歌名分列两侧，配电台刻度、酒红底和米色字，副歌切大特写。',
    OP:'用多张动作原画做二维分层动画，按节拍换姿势，先做带声短样。'}


def intro_active(t):
    """A saved selection can never prepend footage to a live cut."""
    return t.get('video_mode')!=LIVE and bool(t.get('intro_enabled'))


def video_guide(artist,mode):
    return VIDEO_GUIDES[mode]


def byline(t):
    return t.get('artist_label') or t['artist']


def mentions_artist(t,text):
    return any(name and name in text for name in (t['artist'],byline(t)))


def plan_key(t):
    return [t['artist'],t['song'],t.get('video_mode'),art_policy(t),t['start'],t['end']]


def production_notes(t):
    artist,mode,policy=t['artist'],t['video_mode'],art_policy(t)
    lines=[f"{byline(t)}  《{t['song']}》", f"原唱  {t['original'] or '待核'}"]
    if t['source']:lines+=[f"录播区间  {clock(t['start'])} — {clock(t['end'])}"]
    lines+=['',mode,video_guide(artist,mode)]
    if mode==OP:lines.append('先画起势、经过和落点，再进行本地分层补间，不使用生成式视频和补帧。')
    if mode==RADIO:lines.append('深酒红底、暖米色标题和青绿刻度。逐句对齐现场原音，间奏留白。')
    if t.get('shots') and t.get('shots_key')==plan_key(t):
        lines+=['','分镜建议 · 请按实唱复核',*t['shots']]
    lines+=['','投稿封面  ·  1600 × 1200',policy,COVER_GUIDES[policy]]
    if policy in (COMPOSE,BACKGROUND):lines.append(t['placement'])
    if t['title']:lines+=['','投稿标题',t['title']]
    return '\n'.join(lines)



def policies(artist):
    return [LOCAL, COMPOSE, BACKGROUND, PORTRAIT, GRADIENT, FIXED]


def art_policy(t):
    allowed = policies(t['artist'])
    policy=LEGACY_ART.get(t.get('art_policy'),t.get('art_policy'))
    return policy if policy in allowed else allowed[0]


def default_mode(artist):
    return LIVE


def interval(seg):
    return seg['start'],seg['end']


def credit(song, singer, source='AI 待核', url=''):
    if not song or not isinstance(singer,str) or any(ch in singer for ch in '\r\n\t'):return {}
    singer=singer.strip()
    if not 1<=len(singer)<=80 or singer==song or singer.startswith(('-', '/', '@')):return {}
    if singer.lower() in ('unknown','null','none','n/a','原唱','歌手','未知','不详','无','待核','待确认','不确定','不明'):return {}
    if re.search(r'不确定|可能|疑似|未知|待核|[?？]|://',singer):return {}
    return dict(original=singer,original_source=source,original_url=url)


def inherit_credit(song, row):
    if not row or song!=row.get('song'):return {}
    return credit(song,row.get('original'),row.get('original_source') or '来源待核',row.get('original_url',''))


def clear_credit(row):
    row.update(original='',original_source='',original_url='')


def organize(tasks):
    """Link old cuts only if the recording can be identified unambiguously."""
    roots = {}
    for t in tasks:
        if 'kind' not in t:
            if not t['source']:
                t['kind']='product'
            elif t.get('suggested') or t['video'] or t['locked'] or (t['song'] and not t['candidates']):
                t['kind']='clip'
            else:
                t['kind']='recording'
        if t['kind']=='recording':
            roots.setdefault(encode(t.get('identity') or t['source']),[]).append(t)
        t.setdefault('parent_id','')
        if t.get('video_mode') not in VIDEO_GUIDES:t['video_mode']=default_mode(t['artist'])
        t['art_policy']=art_policy(t)
        t.setdefault('intro_enabled',False)
        t.setdefault('intro_seconds',8)
        t.setdefault('intro_range',None)
        t.setdefault('background','')
        t.setdefault('placement','人物在右')
        t.setdefault('art_custom',t['art_policy']!=policies(t['artist'])[0])
    for t in tasks:
        if t['kind']!='clip':continue
        matches=roots.get(encode(t.get('identity') or t['source']),[])
        if not t['parent_id'] and len(matches)==1:
            t['parent_id']=matches[0]['id']
        seg=t.get('suggested')
        if not seg:continue
        parent=next((r for r in matches if r['id']==t['parent_id']),None)
        candidate=None
        if parent:
            for i,v in enumerate(parent['candidates'],1):
                if interval(v)==interval(seg):
                    if not t.get('number'):t['number']=i
                    candidate=v
                    break
        if t['locked']:continue
        if not t['song'] and not t.get('song_edited'):t['song']=seg.get('song','')
        if not t['original'] and not t.get('original_edited'):
            t.update(inherit_credit(t['song'],candidate) or inherit_credit(t['song'],seg))


def clip_name(t):
    return t['song'] or '待识曲 '+clock(t['start']).replace(':','-')


def timeline(t,mode,pos):
    duration=t['duration']
    if mode==1:
        return max(0,t['start']-5000),min(duration,t['end']+5000)
    if mode in (2,3):
        width=min(duration,60000 if mode==2 else 10000)
        start=max(0,min(duration-width,pos-width//2))
        return start,start+width
    return 0,duration

STATEMENTS = ['请选择创作声明', '含AI生成内容', '内容无需标注']
ACTIVE = ('上传中', '核验中')
DEFAULTS = dict(video_encoder=video_encoder.AUTO,image_service='千问 · 百炼',deep='deepseek-flash', image='qwen-image-3.0', image_workers=3, kling_workers=1, workspace='', region='cn-beijing',
                segmenter='', gpu_python='', ced_mode='自动（优先 GPU）', auto_services=False,
                uid='', output=str(ROOT/'output' if ROOT else Path.home()/'Videos'/'Songcut'), python=str(PYTHON), scripts='')


def auto_services(host):
    """Only explicitly opted-in desktop tasks can skip service prompts."""
    return (host.cfg.get('auto_services') is True
            and not getattr(getattr(host,'mcp',None),'job',None))


def encode(x):
    return json.dumps(x, ensure_ascii=False)


class Store:
    def __init__(self, directory=HOME):
        self.directory = directory
        directory.mkdir(exist_ok=True, parents=True)
        self.conn = sqlite3.connect(directory / 'studio.db')
        self.conn.execute('create table if not exists records (id text primary key, data text)')
        self.conn.execute('create table if not exists removed (id text primary key, data text)')
        self.separate_config = bool(ROOT and directory==HOME)
        if self.separate_config:
            CONFIG.mkdir(exist_ok=True,parents=True)
            self.conn.execute("attach database ? as config",(str(CONFIG/"settings.db"),))
            self.conn.execute("create table if not exists config.prefs (id text primary key, data text)")
            with self.conn:
                self.conn.execute("insert or ignore into config.prefs select id,data from records where id='settings'")
                self.conn.execute("delete from records where id='settings'")
        self.conn.commit()

    def removed_projects(self):
        return [json.loads(row[0]) for row in self.conn.execute(
            'select data from removed order by rowid desc')]

    def removed_count(self):
        return self.conn.execute('select count(*) from removed').fetchone()[0]

    def archive_projects(self, projects):
        # A whole recording and its clips move together or not at all.
        ids={t['id'] for t in projects}
        if any(t['state'] in ACTIVE for t in projects):
            raise ValueError('请等待本次上传或核验结束。')
        with self.conn:
            for t in projects:
                self.conn.execute('insert into removed values (?,?)',(t['id'],encode(t)))
                if self.conn.execute('delete from records where id=?',(t['id'],)).rowcount!=1:
                    raise ValueError('项目已变化，请刷新后重试。')
            parents=self.conn.execute("select json_extract(data,'$.parent_id') from records")
            if any(parent in ids for parent, in parents):
                raise ValueError('录播下还有未选中的单曲，已取消本次删除。')

    def restore_projects(self, ids):
        removed={t['id']:t for t in self.removed_projects()}
        keys=set(ids)
        if not keys.issubset(removed):
            raise ValueError('回收站已变化，请重新选择。')
        keys.update(removed[key]['parent_id'] for key in list(keys)
                    if removed[key]['parent_id'] in removed)
        items=[removed[key] for key in removed if key in keys]
        with self.conn:
            for t in reversed(items):
                restore_posting_state(t)
                self.conn.execute('insert into records values (?,?)',(t['id'],encode(t)))
                self.conn.execute('delete from removed where id=?',(t['id'],))
        return items

    def save(self, key, value):
        self.save_many([(key,value)])

    def save_many(self, rows):
        with self.conn:
            for k,v in rows:
                table = "config.prefs" if self.separate_config and k=='settings' else "records"
                self.conn.execute(f'insert or replace into {table} values (?,?)',(k,encode(v)))

    def load(self):
        items = dict((k, json.loads(v)) for k,v in self.conn.execute('select id,data from records order by rowid desc'))
        cfg = {**DEFAULTS, **items.pop('settings', {})}
        if self.separate_config:
            row = self.conn.execute("select data from config.prefs where id='settings'").fetchone()
            if row:
                cfg.update(json.loads(row[0]))
            if not cfg.get('scripts'):
                cfg['python'] = str(PYTHON)
        if cfg.get('image_service')=='可灵 MCP · 逐次确认扣费':
            cfg['image_service']='可灵 MCP'
        tasks = list(items.values())
        organize(tasks)
        from . import render_history
        for t in tasks:
            render_history.retire_live_intro(t)
            if restore_posting_state(t):
                self.save(t['id'], t)
        return cfg, tasks


def restore_posting_state(t):
    # Old versions kept the whole project read-only even after a failed upload.
    # Only a live background job needs protection across restarts.
    changed=False
    if t['state'] in ACTIVE and not t.get('job'):
        t.update(state='待处理',message='上次填稿中断，可「查投稿状态」。再次上传会新开一页。')
        changed=True
    elif t.get('locked') and t['state']=='待处理':
        t['message']='上次填稿未核验。可检查原页，或点击「上传并填稿」新开一页。'
    active=t['state'] in ACTIVE
    if not active and t.get('job'):
        t['job']=''
        changed=True
    if t.get('locked')!=active:
        t['locked']=active
        changed=True
    return changed


def has_draft(t):
    return bool(t.get('check') and t.get('snap') and t['state'] in ('待处理','待人工发布'))


def task(**kw):
    t=dict(dict(id=uuid.uuid4().hex, state='待编辑', artist='', song='', original='',
                     start=0, end=0, duration=0, source='', transcript='', video='', cover='',
                     title='', notes='', prompt='', ref='', statement=STATEMENTS[0],
                     candidates=[], covers=[], folder='', locked=False, job='', message='', bv='',
                     subtitle='', burn=False, tags='', log=[]), **kw)
    organize([t])
    return t


def stamp(path):
    p = Path(path).resolve(strict=True)
    if not p.is_file():
        raise ValueError('找不到文件，请重新选择。')
    s=p.stat()
    return [str(p),s.st_size,s.st_mtime_ns]


def clock(ms):
    mins,ms=divmod(max(0,int(ms)),60000)
    h,m=divmod(mins,60)
    return f'{h:02}:{m:02}:{ms//1000:02}.{ms%1000:03}'


def parse_time(s):
    s=s.strip().replace(',', '.').replace('：', ':')
    if not re.fullmatch(r'(\d+:){0,2}\d+(\.\d{1,3})?',s):
        raise ValueError('时间请填 00:03:15.500 或秒数。')
    parts = s.split(':')
    val=0
    for i,x in enumerate(parts):
        if i and float(x)>=60:
            raise ValueError('分或秒超出范围。')
        val=val*60+float(x)
    return round(val*1000)


def run(args, timeout=60, progress=None, cwd=None, env=None, observe=None):
    opts=dict(creationflags=subprocess.CREATE_NO_WINDOW, encoding='utf-8', errors='replace', cwd=cwd,env=env,
              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if progress:
        with subprocess.Popen([str(a) for a in args], **opts) as p:
            tail=[]
            try:
                for line in p.stdout:
                    if observe:
                        observe(line)
                    if line.startswith(('PROGRESS','out_time=')):
                        progress(line.strip())
                    else:
                        tail=(tail+[line])[-25:]
            except Exception:
                if p.poll() is None:p.terminate()
                raise
            code=p.wait()
            output=''.join(tail)
    else:
        try:
            r=subprocess.run([str(a) for a in args], timeout=timeout, **opts)
        except subprocess.TimeoutExpired:
            raise ValueError('本地命令超时。若已经上传，请保留并检查原页。') from None
        code,output=r.returncode,r.stdout
    if code:
        raise ValueError((output.strip() or f'本地进程异常退出 {code}')[-650:])
    return output.strip()


def probe(path):
    info=json.loads(run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',path]))
    streams=info.get('streams',[])
    audio=next((s for s in streams if s['codec_type']=='audio'),None)
    video=next((s for s in streams if s['codec_type']=='video' and not s.get('disposition',{}).get('attached_pic')),None)
    if not audio or not video:
        raise ValueError('素材需要包含视频和音轨。')
    duration=round(float(info['format'].get('duration',0))*1000)
    if duration<=0:
        raise ValueError('无法读取时长，请检查录播是否已写完。')
    desc=f"{video['width']} × {video['height']}   ·   {audio['codec_name'].upper()} / {audio.get('sample_rate')} Hz   ·   首条音轨"
    tags={str(k).lower():str(v) for k,v in info['format'].get('tags',{}).items()}
    performer=next((a for a in ARTISTS if a in tags.get('artist','') or a in tags.get('主播名','')),'')
    return dict(duration=duration,info=desc,performer=performer)


def draft(path, t):
    data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if Path(data.get('sourcePath','')).resolve()!=Path(t['source']).resolve() or abs(float(data['duration'])*1000-t['duration'])>1500:
        raise ValueError('草稿来源或时长与录播不符。')
    items=[]
    for row in data['segments']:
        a,b=[round(float(row[k])*1000) for k in ('start','end')]
        if 0<=a<b<=t['duration']+100:
            name=row.get('name','')
            song,_,singer=name.partition(' - ')
            song=song.strip()
            fields=credit(song,row.get('original'),'草稿待核') or credit(song,singer,'草稿待核')
            items.append(dict(start=a,end=min(b,t['duration']),song=song,**fields,
                              reason=f"草稿识曲 {name}  {row.get('recognition_note','')}，待试听"))
    if not items:
        raise ValueError('未找到有效区间。')
    return items


def local_model():
    # Local paths are deliberately outside project files. The bundled build can
    # use a separately installed Python with Whisper and its own CUDA runtime.
    config=CONFIG/'whisper-local.json'
    if config.is_file():
        try:
            data=json.loads(config.read_text('utf-8-sig'))
            exe,model=Path(data['python']),Path(data['model'])
            if exe.is_absolute() and model.is_absolute() and exe.is_file() and model.is_file():
                return exe,model
        except (ValueError,KeyError,TypeError,OSError):
            pass
    if WHISPER.is_file() and WHISPER_MODEL.is_file():
        return WHISPER,WHISPER_MODEL
    return builtin_model()


def builtin_model():
    for name in ('ggml-large-v3-turbo-q5_0.bin','ggml-medium-q5_0.bin'):
        weights=MODELS/'whisper'/name
        if weights.is_file():
            return PYTHON,weights


def whisper_status():
    model=local_model()
    if not model:
        return '未找到 Whisper，请修复安装'
    builtin=builtin_model()
    if model==builtin:
        return '内置 Whisper · '+model[1].stem+' · CPU 离线转写'
    return '本机 Whisper · '+model[1].stem+(' · 内置 CPU 备用' if builtin else '')


def run_whisper(model,audio,output,*,manifest=None,progress=None,timeout=300,language='auto',span=None):
    if language not in ('auto','yue'):
        raise ValueError('不支持此转写语言。')
    def invoke(pair):
        exe,weights=pair
        args=[exe,'-I','-B','-X','utf8',Path(__file__).with_name('lyric_worker.py')]
        if language=='yue':
            args.append('--yue')
        if span is not None:
            args.extend(['--span',*span])
        args.extend([audio,weights])
        if manifest is not None:
            args.append(manifest)
        run([*args,output],progress=progress,timeout=timeout)
        if progress:
            progress('Whisper 正在核对转写结果…')
    try:
        invoke(model)
    except (OSError,ValueError) as exc:
        fallback=builtin_model()
        if not fallback or model==fallback or output.exists() or '已停止' in str(exc):
            raise
        if progress:
            progress('本机外部 Whisper 不可用，改用内置 CPU 转写…')
        invoke(fallback)


def transcribe(t, progress, *, language='auto', span=None):
    model=local_model()
    if not model:
        raise ValueError('未找到 Whisper，请修复安装或运行源码版 Whisper.cmd。')
    if stamp(t['source'])!=t['identity']:
        raise ValueError('录播已改变，请重新导入。')
    folder=HOME/'transcripts'
    folder.mkdir(exist_ok=True,parents=True)
    output=folder/(uuid.uuid4().hex+'.srt')
    run_whisper(model,t['source'],output,progress=progress,language=language,span=span)
    if not output.is_file() or stamp(t['source'])!=t['identity']:
        raise ValueError('未能取得匹配本录播的字幕。')
    return str(output)


def subtitles(filename):
    data=Path(filename).read_text(encoding='utf-8-sig')
    rows=[]
    for block in re.split(r'\n\s*\n',data.strip()):
        m=re.search(r'(\d+:\d+:\d+[.,]\d{1,3})\s*-->\s*(\d+:\d+:\d+[.,]\d{1,3})[^\n]*\n(.+)',block,re.S)
        if m:
            a,b=parse_time(m[1]),parse_time(m[2])
            if a<b:
                rows.append([a,b,m[3].strip()])
    if not rows:
        raise ValueError('没有可用字幕，请重新转写或自动对词。')
    return sorted(rows)


def excerpt(t):
    if not t.get('transcript'):
        return []
    return [[max(0,a-t['start']),min(t['end'],b)-t['start'],x]
            for a,b,x in subtitles(t['transcript']) if a<t['end'] and b>t['start']]


def safe_name(s):
    name=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', s).strip(' .')[:65].rstrip(' .')
    if not name or Path(name).is_reserved():
        raise ValueError('请填可作为文件名的歌名。')
    return name


def export_cut(t, cfg, progress, *, sample=False, original_rate=False):
    """Explicit raw clip exporter. UI dispatches composited video to stage.render."""
    a,b=t['start'],t['end']
    if not 0<=a<b<=t['duration'] or b-a<500:
        raise ValueError('切点超出原片或片段不足半秒。')
    if stamp(t['source'])!=t['identity']:
        raise ValueError('源文件已变化，请重新导入。')
    name=safe_name(clip_name(t))
    lines=excerpt(t) if t['burn'] or Path(t['transcript']).is_file() else []
    if t['burn'] and not lines:
        raise ValueError('所选区间没有字幕，请取消烧录或先在本机转写录播。')
    folder=Path(cfg['output']).resolve()/safe_name(t['artist'])/name
    if sample:folder=folder/'预览'
    folder=folder/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    work=folder/'工程'
    work.mkdir(parents=True)
    if lines:
        def ts(v):
            return clock(v).replace('.',',')
        (work/'lyrics.srt').write_text('\n\n'.join(f'{n}\n{ts(x)} --> {ts(y)}\n{z}' for n,(x,y,z) in enumerate(lines,1)),encoding='utf-8')
    out=folder/(name+(' - 带声小样.mp4' if sample else '.mkv'))
    temp=work/('render'+out.suffix)
    args=['ffmpeg','-nostdin','-n','-loglevel','error','-progress','pipe:1','-ss',f'{a/1000:.3f}',
          '-i',t['source'],'-t',f'{(b-a)/1000:.3f}','-map','0:v:0','-map','0:a:0']
    if t['burn']:
        args+=['-vf',"subtitles=lyrics.srt:force_style='FontName=Microsoft YaHei,FontSize=18,Outline=1,MarginV=25'"]
    def write(codec,label):
        audio=['-c:a','aac','-b:a','192k'] if sample else ['-c:a','flac','-sample_fmt','s32']
        if not original_rate:audio+=['-ar','48000']
        run([*args,*codec,'-pix_fmt','yuv420p',*audio,temp],
            cwd=work,progress=lambda msg:progress(label+' · '+msg))
    try:
        encoder=video_encoder.encode(cfg,progress,temp,write)
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    meta=probe(temp)
    if abs(meta['duration']-(b-a))>500:
        raise ValueError('实际导出时长与所选区间不符，请检查录播时间戳。')
    progress('复查音视频解码')
    from . import inspection
    inspection.verify_render(t,temp,progress)
    if stamp(t['source'])!=t['identity']:
        raise ValueError('导出期间录播发生变化，请重新导入。')
    temp.rename(out)
    (work/'切点.json').write_text(encode(dict({k:t[k] for k in ('source','start','end','artist','song','notes')},encoder=encoder)),encoding='utf-8')
    return str(out)


def cover_copy(file,dest):
    with Image.open(file) as im:
        img=ImageOps.exif_transpose(im).convert('RGB')
        ImageOps.fit(img,(1600,1200),method=Image.Resampling.LANCZOS).save(dest,quality=96)


def posting_template(cfg,key,mention=''):
    return dict(tags=['翻唱'],activity=None,description='翻唱：@'+mention if mention else '')


def tag_list(text):
    return list(dict.fromkeys(s.strip() for s in re.split('[,，]',text) if s.strip()))


def performer_tags(t,cfg):
    prefs=posting(t,cfg)
    return tag_list(prefs['default_tags']) or posting_template(cfg,t['artist'])['tags']


def posting_preview(t,cfg):
    prefs=posting(t,cfg)
    template=posting_template(cfg,t['artist'],prefs['mention'])
    base=tag_list(t['tags']) or performer_tags(t,cfg)
    tags=list(dict.fromkeys(tag for tag in [*base,t['song'].strip(),t['original'].strip()] if tag))
    return dict(collection=prefs['collection'],tags=tags,
                description=prefs.get('description',template['description']),
                activity=prefs.get('activity',template['activity']) or None,
                category=prefs.get('category','音乐'),hires_enabled=prefs.get('hires_enabled',True))


def posting_defaults(cfg,key):
    fields=cfg.get('profiles',{}).get(key,{})
    result=dict(collection=fields.get('collection',DEFAULT_COLLECTIONS.get(key,'')).strip(),
                mention='' if key in ARTISTS else fields.get('mention','').strip(),
                default_tags=fields.get('default_tags','').strip())
    # Absent fields inherit the uploader defaults; an empty activity is an explicit opt-out.
    for field in ('description','activity','category'):
        if field in fields and fields[field] is not None:
            result[field]=str(fields[field]).strip()
    if 'hires_enabled' in fields:result['hires_enabled']=bool(fields['hires_enabled'])
    return result


def posting(t,cfg):
    # An external background job uses its original settings until it finishes.
    if t.get('locked'):
        return t.get('snap',{}).get('posting',posting_defaults({},t['artist']))
    return posting_defaults(cfg,t['artist'])


def can_draft(t,cfg):
    return t['artist'] in ARTISTS or bool(t['artist'] and posting(t,cfg)['mention'])


def save_materials(t, cfg):
    """另存独立投稿目录，不改原件。"""
    name=safe_name(t['song'])
    if not t['title'] or not t['original'] or not t['cover'] or not t['video']:
        raise ValueError('请先准备成片、封面、标题和已核实的原唱。')
    if any(c in t['title']+t['original'] for c in '\r\n'):
        raise ValueError('标题和原唱必须各占一行。')
    folder=Path(cfg['output']).resolve()/safe_name(t['artist'])/name/datetime.now().strftime('投稿-%Y%m%d-%H%M%S-%f')
    folder.mkdir(parents=True)
    video=folder/(name+Path(t['video']).suffix)
    cover=folder/'投稿封面.jpg'
    cover_copy(t['cover'],cover)
    shutil.copy2(t['video'],video)
    prefs=posting(t,cfg)
    notes=[f"首选：{t['title']}",f"原唱：{t['original']}",f"合集：{prefs['collection'] or '不选合集'}"]
    if prefs['mention']:notes.append('翻唱：@'+prefs['mention'])
    tags=t['tags'].strip() or prefs['default_tags']
    if tags:notes.append('普通标签：'+tags)
    preview=posting_preview(t,cfg)
    notes.extend([f"分区：{preview['category']}",f"活动：{preview['activity'] or '不参加'}",
                  f"Hi-Res：{'开启' if preview['hires_enabled'] else '关闭'}",
                  '创作声明：'+t['statement'],'简介：',preview['description']])
    (folder/'投稿标题.txt').write_text('\n'.join(notes)+'\n',encoding='utf-8')
    return dict(folder=str(folder), video=str(video), cover=str(cover))


def import_product(folder):
    p=Path(folder)
    title,original='',''
    txt=p/'投稿标题.txt'
    if txt.is_file():
        lines=txt.read_text(encoding='utf-8-sig').splitlines()
        for n,line in enumerate(lines):
            line=line.strip(' *')
            m=re.match(r'首[选選]\s*[：:]?\s*(.*)',line)
            if m and not title:
                title=m[1] or (lines[n+1].strip() if n+1<len(lines) else '')
            m=re.match(r'原唱(?:歌手)?\s*[：:]\s*(.+)',line)
            if m: original=m[1]
        if not title and len(lines)==1 and not original: title=lines[0].strip()
    song=re.search('《([^》]+)》',title)
    song=song[1] if song else p.name
    match=re.match(r'^[〖【]([^〗】]+)[〗】]', title)
    artist=match[1].strip() if match else next((x for x in ARTISTS if x in title),'')
    if artist and safe_name(artist)!=artist:artist=''
    files=[f for f in p.iterdir() if f.is_file()]
    mkv=[f for f in files if f.suffix.lower()=='.mkv']
    videos=mkv or [f for f in files if f.suffix.lower()=='.mp4']
    covers=[f for f in files if '封面' in f.stem and f.suffix.lower() in ('.jpg','.jpeg','.png')]
    video=next((f for f in mkv if f.stem==song), videos[0] if len(videos)==1 else '')
    return task(folder=str(p),song=song,artist=artist,title=title,original=original,
                video=str(video),cover=str(covers[0]) if len(covers)==1 else '',covers=list(map(str,covers)),
                state='待预检')


def options(t,cfg):
    prefs=posting(t,cfg)
    if not re.fullmatch('[1-9][0-9]*',cfg.get('uid','')):
        raise ValueError('请先在模型与路径设置中填写自己的 B 站 UID。')
    if t['artist'] and not can_draft(t,cfg):
        raise ValueError('请在主播管理中填写 B 站昵称，或另存投稿包后手动上传。')
    if not all(t[k] for k in ('folder','title','video','cover','song','artist','original')) or t['statement']==STATEMENTS[0]:
        raise ValueError('请补齐歌名、演唱者、原唱、成片、封面、标题和创作声明。')
    args=['--account-uid',cfg['uid'],'--creation-statement',t['statement'],'--video',t['video'],
          '--cover',t['cover'],'--song',t['song'],'--title',t['title'],'--performer',t['artist'],
          '--original-singer',t['original']]
    if prefs['mention']:args+=['--mention='+prefs['mention']]
    if prefs['mention'] or prefs['collection']!=DEFAULT_COLLECTIONS.get(t['artist'],''):
        args.append('--collection='+prefs['collection'] if prefs['collection'] else '--no-collection')
    if 'description' in prefs:args+=['--description='+prefs['description']]
    if 'activity' in prefs:args.append('--activity='+prefs['activity'] if prefs['activity'] else '--no-activity')
    if 'category' in prefs:args.append('--category='+prefs['category'])
    if prefs.get('hires_enabled') is False:args.append('--no-hires')
    for tag in re.split('[,，]',t['tags'].strip() or prefs['default_tags']):
        if tag.strip(): args+=['--tag',tag.strip()]
    return args+[t['folder']]


def snapshot(t,cfg):
    snap=dict(args=options(t,cfg),uid=cfg['uid'], video=stamp(t['video']),cover=stamp(t['cover']),
              engine=[cfg['python'],cfg['scripts']])
    prefs=posting(t,cfg)
    if prefs!=posting_defaults({},t['artist']):snap['posting']=prefs
    return snap


def snapshot_matches(t,cfg):
    current=snapshot(t,cfg)
    saved=t.get('snap') or {}
    # The built-in adapter never runs the interpreter path in the saved snapshot.
    # Preserve the original snapshot because older draft records are keyed by it.
    engine=saved.get('engine')
    if not cfg.get('scripts') and isinstance(engine,list) and len(engine)==2 and not engine[1]:
        current=dict(current,engine=engine)
    return current==saved


def script(cfg, name, args, timeout=90):
    if not cfg['scripts']:
        if name!='draft_browser':raise ValueError('该任务需要原有的外部投稿脚本。')
        from . import posting as adapter
        return encode(adapter.browser(cfg['uid'],'--open' in args))
    path=Path(cfg['scripts'])/(name+'.py')
    if not path.is_file() or not Path(cfg['python']).is_file():
        raise ValueError('投稿环境不可用，请核对设置中的 Python 和脚本路径。')
    try:
        return run([cfg['python'],'-X','utf8','-B',path,*args],timeout=timeout)
    except ValueError as e:
        text=str(e)
        if name=='draft_browser' and text.startswith('{'):
            text=json.loads(text).get('message','请检查登录状态。')
        raise ValueError(re.sub(r'https?://\S+', '[链接已省略]', text)) from None


def preflight(t,cfg):
    snap=snapshot(t,cfg)
    if cfg['scripts']:
        result=json.loads(script(cfg,'fast_draft',['--check',*snap['args']]).splitlines()[-1])
    else:
        from . import posting as adapter
        result=adapter.check(t,cfg)
    preview=posting_preview(t,cfg)
    for field,name in [('collection','合集'),('description','简介'),('activity','活动'),
                       ('category','分区'),('hires_enabled','Hi-Res')]:
        if result.get(field)!=preview[field]:
            raise ValueError(f'预检返回的{name}与主播设置不一致，请核对投稿脚本和主播资料。')
    if stamp(result['video'])!=snap['video'] or stamp(result['cover'])!=snap['cover']:
        raise ValueError('实际选择的文件发生变化，请重新预检。')
    probe(result['video'])
    with Image.open(result['cover']) as img:
        result['封面尺寸']=f'{img.width} × {img.height}'
        if img.width*3!=img.height*4:
            result['提示']='封面非 4∶3，可另存投稿包自动居中裁切。'
        img.verify()
    return dict(snap=snap,check=result)


def publish(t,cfg,mode):
    if mode not in ('fill','resume','verify') or not snapshot_matches(t,cfg):
        raise ValueError('文件或配置已变化，停止操作。请检查原页。')
    if t['check'].get('collection')!=posting(t,cfg)['collection']:
        raise ValueError('合集与已预检内容不一致，停止操作。')
    if mode=='fill' and preflight(t,cfg)['check']!=t['check']:
        raise ValueError('预检内容已变化，请人工核对。')
    if not cfg['scripts']:
        from . import posting as adapter
        return adapter.upload(t,cfg,mode)
    text=script(cfg,'fast_draft',['--'+mode,*t['snap']['args']],timeout=1100)
    for line in text.splitlines():
        if line.startswith('{'):
            obj=json.loads(line)
            if obj.get('job_id'):
                return dict(job=obj['job_id'],state='上传中',message='已交后台核验，保留原页。')
    if '已核对，等待手动发布 | ' in text:
        return dict(job='',state='待人工发布',message='核验通过，请在原页复核并亲自发布。')
    raise ValueError('未取得明确结果，请检查原页。')


def status(cfg,job):
    result=json.loads(script(cfg,'draft_jobs',['--status',job],timeout=10))
    if result.get('job_id')!=job: raise ValueError('任务编号不符。')
    state={'starting':'上传中','uploading':'上传中','verifying':'核验中','ready':'待人工发布'}.get(result['state'],'待处理')
    msg=' '.join([result.get('message',''),result.get('progress') or '', '、'.join(result.get('pending',[]))])
    return dict(state=state,message=msg.strip())
