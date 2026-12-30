"""Project-bound picture selection, non-destructive edits and version history."""
import copy
from dataclasses import dataclass
from pathlib import Path
import re
import uuid

from PIL import Image, ImageEnhance, ImageOps
from . import agent, agent_direction, core as c, kling, providers, scenes, stage
from .design import ask


@dataclass(frozen=True)
class Picture:
    key: str
    label: str
    path: str
    generated: bool
    history: tuple = ()

    @property
    def role(self):
        return 'shot' if self.key.startswith('shot') else self.key

    @property
    def previous(self):
        return next(((p,g) for p,g in reversed(self.history)
                     if p!=self.path and Path(p).is_file()),None)


def items(t):
    if not t or t['kind']=='recording':
        return []
    result=[]
    cover=t.get('cover')
    if cover:
        ai=t.get('ai_covers',[])
        result.append(Picture('cover','封面',cover,cover in ai,
                              tuple((p,p in ai) for p in t.get('covers',[]))))
    if t['kind']=='clip':
        bg=stage.scene(t)
        if bg and t['video_mode']==c.STAGE:
            result.append(Picture('scene','正片背景',bg,bg in t.get('ai_backgrounds',[]),
                                  tuple(map(tuple,t.get('scene_history',[])))))
        for i,shot in enumerate(scenes.boards(t),1):
            if shot.get('path'):
                result.append(Picture(f'shot{i}',f'第 {i} 镜',shot['path'],bool(shot.get('generated')),
                                      tuple(map(tuple,shot.get('history',[])))))
    return result


def siblings(host):
    t=host.t
    root=t['id'] if t['kind']=='recording' else t.get('parent_id')
    return sorted((v for v in host.tasks if root and v.get('parent_id')==root and items(v)),
                  key=lambda v:v['start'])


N=agent.INDEX
SHOT=rf'(?:第?({N})(?:个|张)?(?:分镜|镜头|镜)|分镜(?:第)?({N})(?!\d))'
TARGET=re.compile(rf'{SHOT}|第({N})张(?:图(?:片)?)?|封面(?:图)?|正片背景(?:图)?|背景图|这张(?:图(?:片)?)?|当前(?:图(?:片)?|分镜)')
VIEW=re.compile(r'(?:我想|我要|让我|给我|帮我|请)?(?:看一下|看看|看下|查看|预览|打开|展示|显示|看)?(?:一下)?(?:全部|所有|这首歌的)?(?:已?生成的?)?(?:图片|配图|画廊|图库|图集|所有图|分镜图|原画|图)(?:给我看)?')
CHANGE=re.compile(r'改|换|调|重画|重绘|变成|变为|变得|做成|优化|增加|减少|移到|移除|去掉|删掉|加上|放大|缩小|挪|往[上下左右]|[亮暗暖冷大小深浅淡浓高低清晰]一点|[亮暗暖冷大小深浅淡浓高低]点|太[亮暗冷暖大小]|更[亮暗暖冷]|修[改复]|添加|加[一上个点只些几]|移[除动]|放到|写上|放[一上]|去除|拿掉|去掉|删[除掉]|变[亮暗暖冷]|换成|不要[有出现]|提[亮升]|降低|饱和度|对比度')
UNDO=re.compile(r'(?:撤销(?:上次)?(?:改图|修改|修图|调色)?|回到上一版|还原|恢复(?:到)?(?:上一版|原图)?|换回(?:上一版|原图)|用回上一版)')
HELP='可以说「封面调亮一点」「第 3 镜换成雪夜」，或选图后说「这张把人物移到左边」。'


SHEET=re.compile(r'人设(?:图|稿)?|设定图|角色参考|人物参考|形象参考|原设|立绘|参考图')
ACCESSORY=re.compile(r'眼镜|镜框|镜腿|镜片|墨镜|护目镜|头饰|发饰|发卡|发夹|耳环|耳饰|耳坠|项链|胸针|发色|瞳色|发型')
CORRECT=re.compile(r'重新参考|参考一下|参照|照着|还原|按照|按.*(?:人设|参考图|原设)|补[上回全齐]?|缺[了少]|少了|漏了|画错|修正|纠正|不一致|不一样|不像|不对')


def needs_character(text):
    s=re.sub(r'\s+','',text)
    if re.search(r'(?:不必|别|不|不要|不用|无需|无需再)(?:再|重新)?(?:参考|参照|用|看|发|上传|按照|按)',s):
        return False
    if re.search(r'(?:不要|不用|别|禁止|无需|不).{0,5}(?:人设|参考图|立绘)',s) and not re.search(r'重新参考|参照|按照|按人设',s):
        return False
    if SHEET.search(s):return True
    return bool(ACCESSORY.search(s) and not re.search(r'去掉|摘掉|删除|拿掉|移除|不要|去除',s))


def command(text,current=''):
    """Return only a scoped request. A missing or ambiguous target cannot become a paid plan."""
    s=re.sub(r'\s+','',text).strip('。！!')
    if s in ('看生成的图片','生成的图片我要看','查看全部图片','查看分镜原画','预览素材','查看素材','看看生成的图','看图','图片预览','看一下图片') or VIEW.fullmatch(s):
        return 'view','',''
    if s in ('换个封面','换封面','更换封面','重画封面','重新生成封面'):
        return
    if s in ('查看背景','看看背景','预览背景','查看正片背景'):
        return 'view','scene',''
    if current and s in ('撤销改图','恢复上一版','恢复原图','用回上一版','上一张图','下一张图','对比上一版'):
        return {'上一张图':'prev','下一张图':'next','对比上一版':'compare'}.get(s,'undo'),current,''
    if s in ('生成封面','生成背景','补画分镜','标题与封面','打开标题与封面','选择封面','导入封面','查看分镜'):
        return
    reference_request=bool((SHEET.search(s) or ACCESSORY.search(s)) and (CHANGE.search(s) or CORRECT.search(s)))
    if (SHEET.search(s) or ACCESSORY.search(s)) and re.search(r'为什么|为啥|怎么|有没有|吗|[?？]|是否|别改|不改|不要改',s):
        return 'help',current,''
    matches=list(TARGET.finditer(s))
    if not matches:
        if current and (reference_request or tone(s) or re.match(r'^(?:再|帮我|把|请)*(?:人物|字体|光线|色调|构图|背景|画面|天空|颜色|字|脸|饱和度|对比度|去掉图中|去掉图上)',s) and CHANGE.search(s)):
            key=current
        else:
            return
    else:
        m=matches[0]
        a,b,n=m.groups()
        key=(f'shot{agent.ordinal(a or b)}' if a or b else f'index{agent.ordinal(n)}' if n else
             'cover' if '封面' in m[0] else 'scene' if '背景' in m[0] else current)
        rest=(s[:m.start()]+s[m.end():]).strip('，,：:的')
        if re.fullmatch(r'(?:帮我|给我|让我|请|我要|我想)?把?(?:看一下|查看|看看|看下|看|打开|预览|显示|展示|给我看|放大查看)?(?:一下|看看|看下|给我看)?',rest):
            return 'view',key,''
        if re.fullmatch(r'(?:帮我|给我|让我|请|我要|我想)?把?(?:放大|大图|看大图|查看大图|放大看)(?:一下|看看|看下|给我看)?',rest):
            return 'zoom',key,''
        if not rest or rest=='改':
            return 'view',key,''
        if UNDO.fullmatch(rest.strip('的')):
            return 'undo',key,''
        if rest in ('对比上一版','对比','查看上一版'):
            return 'compare',key,''
        if rest in ('调整','编辑','修改','改一下','修改一下','调整一下'):
            return 'view',key,''
        if len(matches)==2 and matches[0][0] in ('这张','这张图') and matches[1].start()==matches[0].end():
            return command(s[matches[0].end():],current)
        if (len(matches)>1 and not (len(matches)==2 and matches[1][0]=='背景图'
                                    and re.search(r'换个|的背景图|换成|改成',s))) or re.search(
                rf'(?:{N})[、,，和及到至-](?:第)?{N}|全部(?:的图|分镜)|所有(?:图|分镜)|这几张|批量|第.{0,4}首|《.+》的?(?:封面|第)',s):
            return 'help',key,''
    check=re.sub(r'(?:其他|其它|其余|别的)(?:部分|地方|内容)?(?:保持)?(?:不改|不动|不变)','',s)
    if re.search(r'怎么|如何|为什么|是不是|可不可以|能不能|能否|吗|[?？]|好不好|哪[张个]|为何|有没有|如果|假如|是否'
                 r'|^(?:请|麻烦|先)?(?:别|不要|不用|不想|暂不|不必|先不|取消|停止)'
                 r'|(?:别|不要|不用|不想|不必|暂不|先不|不|禁止|取消|停止)(?:再|继续)?(?:给我|把|修|改|调|换|画|编辑|重)',check):
        return 'help',key,''
    if reference_request or CHANGE.search(s) or re.search(r'(?:这张|镜|封面|背景(?:图)?)[：:].+',s) or tone(s):
        return 'edit',key,text.strip()
    if matches:
        return 'help',key,''


def tone(text):
    # Only whole-image adjustments with no extra instructions qualify for local processing.
    s=re.sub(r'\s+','',text).strip('。！!')
    s=TARGET.sub('',s).strip('，,：:')
    s=re.sub(r'^(?:请|帮我|把|给我|再|稍微|整体|画面|颜色|色调|的|，|,|：|:|稍|调得|调|变|更|加|太)+','',s)
    m=re.fullmatch(r'(提亮|亮|暗|暖|冷|加深|鲜艳|淡)(?:一点点|一些|一点|点|了)?(?:吧)?',s)
    if not m:return
    kind=m[1]
    if '太' in text:
        kind={'亮':'暗','暗':'亮','暖':'冷','冷':'暖','鲜艳':'淡','淡':'鲜艳'}.get(kind,kind)
    return kind


def adjust(t,cfg,pic,kind):
    with Image.open(pic.path) as original:
        im=ImageOps.exif_transpose(original).convert('RGB')
    if kind in ('暖','冷'):
        red,green,blue=im.split()
        ratio=1.07 if kind=='暖' else 1/1.07
        im=Image.merge('RGB',(red.point(lambda v:v*ratio),green,blue.point(lambda v:v/ratio)))
    elif kind in ('淡','鲜艳'):
        im=ImageEnhance.Color(im).enhance(.83 if kind=='淡' else 1.17)
    else:
        im=ImageEnhance.Brightness(im).enhance(.89 if kind in ('暗','加深') else 1.12)
    folder=Path(cfg['output'])/c.safe_name(t['artist'])/c.safe_name(t['song'])/'图片调整'
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(uuid.uuid4().hex+'.png')
    im.save(path)
    return str(path)


def apply(host,pic,path,generated):
    t=host.t
    if t['locked'] or pic not in items(t):
        raise ValueError('图片已变化或正在上传，未应用修改。')
    with Image.open(path) as im:
        im.load()
    if pic.key=='cover':
        # Keep the most recently replaced cover last, even after several restores.
        styles=t.setdefault('cover_styles',{})
        if path not in styles and pic.path in styles and all(path!=old for old,_ in pic.history):
            styles[path]=styles[pic.path]
        key=styles.get(path)
        if not key and Path(path).name.startswith('录播封面-'):key='frame'
        if key and t.get('clip_proposal'):
            t['clip_proposal'].update(cover_style=key,cover_explicit=True)
            t['clip_proposal'].pop('cover_note',None)
        t['covers']=[p for p in t['covers'] if p not in (pic.path,path)]
        host.assign_cover(path,generated and path not in t.get('ai_covers',[]))
        return '已有小样和成片会保留原唱片画面，重新制作时使用新封面。' if t.get('video_mode')==c.PLAYER else '成片和小样保持不变。'
    history=[list(pair) for pair in pic.history if pair[0]!=path]+[[pic.path,pic.generated]]
    host.reset_render()
    if pic.key=='scene':
        if generated and path not in t.get('ai_backgrounds',[]):
            t.setdefault('ai_backgrounds',[]).append(path)
        t.update(stage_scene=path,scene_history=history)
    else:
        row=scenes.boards(t)[int(pic.key[4:])-1]
        row.update(path=path,generated=generated,history=history)
    if generated:
        t['statement']='含AI生成内容'
    host.invalidate()
    host.update_task(message='画面已更新，旧文件保留。')
    return '旧文件保留。发送「制作小样」或「导出正片」可使用新画面。'


def execute(host,request):
    action,key,instruction=request
    t=host.t
    gallery=host.chat.gallery
    if t['kind']=='recording':
        children=siblings(host)
        if not children:
            host.reply='还没有图片。选歌建项并完成制作后，单曲里会显示封面、背景和分镜。'
            return
        if action not in ('view','zoom'):
            host.reply='请先点左侧要修改的单曲。'+HELP
            return
        host.select_project(children[0]['id'])
        host.enter_clip()
        t=host.t
    pics=items(t)
    if not pics:
        host.reply='这首歌还没有图片。发送「自动歌切」可继续制作。'
        return
    if key.startswith('index'):
        i=int(key[5:])
        key=pics[i-1].key if 1<=i<=len(pics) else 'missing'
    if action=='help':
        host.reply='未修改图片。'+HELP
        return
    if action=='view' and not key:key=pics[0].key
    pic=next((p for p in pics if p.key==key),None)
    if not pic:
        host.reply='找不到指定图片，未修改。当前有 '+'、'.join(p.label for p in pics)+'。'
        return
    if action in ('prev','next'):
        pic=pics[(pics.index(pic)+(1 if action=='next' else -1))%len(pics)]
        action='view'
    gallery.select(pic.key)
    if action in ('view','zoom'):
        if action=='zoom':gallery.zoom()
        host.reply=f'《{t["song"]}》共 {len(pics)} 张，正在看{pic.label}。'+HELP
        return
    if action=='compare':
        gallery.compare.setChecked(bool(pic.previous))
        host.reply='正在对比上一版和当前图。' if pic.previous else '这张图还没有可对比的旧版。'
        return
    if t['locked'] or host.mcp.job:
        host.reply='当前只能查看图片，未修改。'
        return
    if pic.role!='cover' and t.get('video') and not t.get('rendered_mode'):
        host.reply='当前成片来自外部文件，请在原单曲项目里修改画面。'
        return
    if action=='undo':
        if not pic.previous:
            host.reply='没有可恢复的上一版。'
            return
        host.reply=f'已恢复{pic.label}上一版。'+apply(host,pic,*pic.previous)
        return
    if not Path(pic.path).is_file():
        host.reply='当前图片文件已移动，未改图。'
        return
    kind=tone(instruction)
    cfg=host.cfg.copy()
    character=''
    if not kind:
        from . import strategy
        p=strategy.profile(host)
        if pic.path in t.get('local_composites',[]):
            host.reply='这张封面含本地人物抠像，未上传。可以换封面或在本机调整色调。'
            return
        scenery=pic.role=='scene' or pic.role!='cover' and t.get('video_mode') in c.SCENERY
        if not strategy.remaining(t,p) or (scenery and not p['ai_background']):
            host.reply='制作策略未允许此类绘图，未上传。'
            return
        if not pic.generated:
            host.reply='这张是本地图片，未上传。可以直接说「这张调亮一点」或「这张调暖一点」在本机调色。'
            return
        if not scenery and not agent_direction.permitted(t,cfg):
            host.reply='主播未授权 Agent 形象生图，未发送图片。可在主播管理中开启授权。'
            return
        if not scenery and not agent_direction.reference(t,cfg):
            host.reply='已授权但找不到有效人设图，未提交改图。请在「资料与人设」重新选择图片。'
            return
        if needs_character(instruction):
            if scenery:
                host.reply='正片背景是无人场景，未发送人设图。请选封面或人物分镜。'
                return
            character=agent_direction.reference(t,cfg)
            if not character:
                host.reply='未找到已授权的人设图，未提交改图。请在主播管理中检查参考图。'
                return
        if not kling.valid_service(cfg):raise ValueError(kling.LOCK)
        service='可灵' if kling.selected(cfg) else '千问'
        extra='、主播人设图' if character else ''
        if not c.auto_services(host) and not ask(host,'修改'+pic.label,
                f'将当前{pic.label}{extra}和修改要求发给{service}，生成 1 张，可能计费。保留原图。继续？'):
            host.reply='未修改图片。'
            return
        if kling.selected(cfg):cfg['_kling_permission']=kling.APPROVED
    snapshot=copy.deepcopy(t)
    from . import memory
    snapshot['_preferences']=memory.brief(host,t)
    stamp=c.stamp(pic.path)
    def work(report):
        if kind:return adjust(snapshot,cfg,pic,kind)
        return providers.edit_image(snapshot,cfg,pic.path,instruction,pic.role,character=character)
    def done(path):
        if (host.t is not t or agent_direction.scope(t)!=agent_direction.scope(snapshot)
                or c.stamp(pic.path)!=stamp or pic not in items(t) or t['locked']):
            raise ValueError('项目或原图已变化，未替换。新图已另存到 '+path)
        if not kind:strategy.record(t,1)
        if kind and pic.path in t.get('local_composites',[]):t['local_composites'].append(path)
        note=apply(host,pic,path,pic.generated or not kind)
        method='在本机调整' if kind else '用当前图和主播人设图生成新版' if character else '生成新版'
        host.reply=f'已{method}{pic.label}。{note}\n可对比上一版，或说「撤销改图」。'
    host.run(('正在对照主播人设图修改' if character else '正在调整')+pic.label+'…',work,done)
