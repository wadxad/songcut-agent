"""Build a single cover scene from this version's storyboard text, never media paths."""
import re
from . import core as c

DIRECTION=(
    '封面只返回一段独立可画的场景描述。以本曲分镜为准，选最有情绪的一瞬，'
    '把地点、时间、动作、表情、目光落点、关键物件及冷暖光的方向写实。'
    '明确前中远景、人物景别和标题留白位置。服装以人设为准。'
    '没有分镜时从曲意和演唱情绪设计新的场面。只画一个时空。'
    '不得复述画幅、歌名、署名、人设清单或排版规则，不得写“与组图一致”等代词。'
)

def frames(t):
    rows=t.get('boards',{}).get(t.get('video_mode'),[])
    return [(i,' '.join(row['prompt'].split())[:450]) for i,row in enumerate(rows,1)
            if isinstance(row.get('prompt'),str) and row['prompt'].strip()]


def visual_context(t):
    if c.art_policy(t)!=c.PORTRAIT:return []
    return [f'第{i}镜 {s}' for i,s in frames(t)]


def generic(text):
    return not text.strip() or any(x in text for x in (
        '与组图一致','与正片一致的配色','代表性道具','横版4:3独立封面','画面只写歌名',
        '保持参考图人物一致','与分镜一致的','以歌曲《'))


def manual(t):
    return bool(t.get('prompt','').strip() and t['prompt']!=t.get('auto_cover_prompt'))


def rank(row):
    _,s=row
    score=0
    for pattern,value in [
        ('女孩|少年|人物|歌手|少女|男孩|主角|女生|女子|她|他',4),
        ('转身|回望|侧身|伸手|望向|凝视|垂眼|奔跑|仰头|抱膝|挥手|低头|闭眼|弹奏|歌唱|轻抚',5),
        ('表情|神情|泪|微笑|视线|眼神|眼眶',3),
        ('中景|半身|近景|侧脸',2),('环境远景|道具特写|空镜|无人|脚部|落脚',-5)]:
        if re.search(pattern,s):score+=value
    return score


def scene(t,number=None):
    """Offline fallback. Select one performance shot, keep its own setting and gesture."""
    rows=frames(t)
    if not rows:return None
    i,raw=next((r for r in rows if r[0]==number),None) or max(rows,key=rank)
    text=re.sub(r'(?:无|不要|禁止|不含|不出现)(?:标题|任何|画面)?(?:文字|字幕|标题|水印|拼图)|同款|同一组','',raw)
    text=re.sub(r'(?:空镜头?|无人场景|无人画面|无人物|无人|没有人物)','环境',text)
    text=re.sub(r'(?:风衣|大衣|外套|裙子)下摆','衣摆',text)
    text=re.sub(r'[，,。；、 ]{2,}','，',text).strip('。，,；、 ')
    if not text or generic(text):return None
    if rank((i,raw))<=0:
        action='沿用该场景的空间和物件，把人物画入中景，侧身注视画面里的关键物件，表情呼应歌曲。'
    else:
        action='以这一刻的面部表情为焦点，视线跟随动作，发丝和衣褶承接场景里的主光和反光。'
    return i,text+'。'+action+'用暗部和虚实层次为歌名留出完整空间。'


def resolve(t):
    """Upgrade old automatic templates, but never replace user-written direction."""
    text=t.get('prompt','').strip()
    if c.art_policy(t)!=c.PORTRAIT or t.get('shot_prompt') or manual(t) or t.get('locked'):
        return text
    outdated=t.get('cover_context') is not None and t['cover_context']!=visual_context(t)
    if not generic(text) and not outdated:return text
    picked=scene(t)
    return picked[1] if picked else ''


def automatic_fields(t,text):
    return dict(prompt=text,auto_cover_prompt=text,cover_context=visual_context(t))


def refresh(t):
    if t.get('locked') or c.art_policy(t)!=c.PORTRAIT:return False
    text=resolve(t)
    if text==t.get('prompt','').strip():return False
    t.update(automatic_fields(t,text))
    return True
