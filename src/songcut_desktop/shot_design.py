"""Storyboard routing shared by planning, the confirmation dialog and both image services."""
import re
from . import core as c

ACTION='人物动作'
ENV='环境空镜'
PROP='道具特写'
DETAIL='局部动作'
DISTANT='远景背影'
KINDS=(ACTION,ENV,PROP,DETAIL,DISTANT)


def allowed(t):
    if t.get('video_mode') in c.SCENERY:return (ENV,)
    if t.get('video_mode')==c.SINGLE:return (ACTION,)
    return KINDS if c.PORTRAIT in c.policies(t['artist']) else (ENV,PROP)


def infer(text):
    if re.search('道具特写|静物|物件特写|物品特写',text):return PROP
    if re.search('落脚|脚步|足部|脚部|手部特写|指尖特写|鞋袜|脚踝|鞋底',text):return DETAIL
    if re.search('无人|空镜|没有人|无人物|空无一人|只剩.{0,6}空椅',text):return ENV
    if re.search('远景|远处|远方|广角',text) and re.search('背影|人影|独行|剪影',text):return DISTANT
    if re.search('女孩|男孩|少女|主角|人物|侧脸|表情|转身|双眼|演唱者|半身|回望',text):return ACTION
    if re.search('环境远景|环境镜头|空旷|空街|长街|远景|风景|空椅|空座|风光',text):return ENV
    return ACTION


def kind(t,row):
    options=allowed(t)
    name=row.get('kind')
    if name not in KINDS:name=infer(row.get('prompt',''))
    return name if name in options else ENV


def needs_ref(t,row):
    return kind(t,row)==ACTION


def request(t,row,ref):
    typ=kind(t,row)
    if typ!=ACTION:ref=''
    # A prompt-only legacy row without a reference used to be an empty scene.
    if typ==ACTION and not ref:
        if row.get('kind')==ACTION:raise ValueError('人物动作镜头请先选人设图，或改为环境空镜。')
        typ=ENV
    text=row['prompt'].strip()
    if not ref and c.mentions_artist(t,text):
        raise ValueError('不传人设的镜头请去掉主播名，仅描述镜头里的景物或动作。')
    return dict(t,art_policy=c.PORTRAIT if ref else c.BACKGROUND,ref=ref,
                prompt=text,shot_prompt=text,shot_kind=typ)


def prompt(t):
    typ=t.get('shot_kind') or (ACTION if t.get('ref') else ENV)
    text=t['shot_prompt'].strip().rstrip('。')
    directions={
        ACTION:'按描述重新绘制人物正在动作中的一瞬。参考图用于核对五官、发型、服饰和标志性配饰。眼镜、头饰、耳饰如有出现，沿用参考图的款式与佩戴位置。不复刻姿势和背景。'
               '人物偏离画面中央，视线跟随动作，肩颈、手势与重心自然连贯。环境光和投影贴合人物，避免正面站桩、直视镜头或贴纸白边。',
        ENV:'只画空间、景物和光线。画面内完全无人，禁止人物、剪影、人形倒影、动物、玩偶和立绘。',
        PROP:'静物是唯一主体，近距离取景，清楚表现材质、光影和使用痕迹。画外不伸入手，不出现人物、人影、动物或玩偶。',
        DETAIL:'镜头紧贴动作局部，裁切到动作发生的位置，只出现指定部位，画外身体不入镜，不画脸、全身、旁人、动物或玩偶。动作处于进行中，避免对称摆拍。',
        DISTANT:'环境占绝大部分。只出现一个远去的小背影，位于画面远端，高度不到画面十分之一，背朝镜头，不画正面或近处人物，不出现其他人或动物。'
    }
    rule=directions[typ]
    ratio='竖幅9:16' if t.get('portrait') else '横幅16:9'
    return f'单帧动画原画，{ratio}，{typ}。{text}。{rule}底部留低对比度字幕空间，画面无文字、无标志、无拼图。'


def plan_rule(t):
    names='、'.join(allowed(t))
    return ('每镜为一个对象，包含 kind 和 prompt，kind 只能取'+names+'。'
            'prompt 是独立可画的一帧，写清机位、裁切范围、主体在画面的位置、空间关系、道具、光源和色调。'
            '同组重复写明相同的画风、配色和核心意象，不能用“同款”代替。禁止文字、拼图。'
            '环境空镜和道具特写必须完全无人。只有人物动作会用人设图，必须指明正在做的动作、手势、重心和目光落点，避免居中站立面对观众。'
            '局部动作只写指定部位和受力过程。远景背影只写极远处的小背影。禁止把主播名写进描述。')


def parse_plan(t,values,number):
    if not isinstance(values,list) or len(values)!=number:
        raise ValueError('分镜数量不符，已保留现有分镜。')
    rows=[]
    for item in values:
        row={'prompt':item} if isinstance(item,str) else item
        if not isinstance(row,dict) or not isinstance(row.get('prompt'),str) or not row['prompt'].strip():
            raise ValueError('分镜格式不符，已保留现有分镜。')
        rows.append(dict(kind=kind(t,row),prompt=row['prompt'].strip()))
    return rows
