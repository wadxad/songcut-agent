"""Submission titles. Keep model prose separate from attribution and quoted text."""
from difflib import SequenceMatcher
import re
import subprocess
import unicodedata

from . import core as c, songbook, sound


RULES = """你是给 B 站音乐区写标题的中文编辑。读完本曲素材，写出让人想点开听的那一句。只写固定前缀后的内容。
先找到这首歌独有的物件、动作或一句话里的矛盾。把普通细节和没说出口的情绪搭在一起，让人读到后半句才明白前半句。
写得像发给朋友的一句话，短、顺口、有余味，不用大词，不替演唱者编故事。每条约 8 到 16 字。去掉署名后仍能认出这首歌。
尝试五种不同角度，最有记忆点的排第一。重点写具体细节和情绪反差，另可写本场听感、听众独白、问句。素材不足可以少写。
只有用户明确提供听感时才能提唱法、音色或乐器。本场强弱变化来自混音，只能描述整体起伏，不能推断人声、技巧或某句变化。
至少两条短评独立成句。其他可搭配一句可选唱词，短评和唱词需互相补充，不能同一件事说两遍。唱词必须独立读通。
不要复述歌词或旧标题。禁用歌名、演唱者、歌切、MV、画面描述、栏目名、版本标签、夸张吹捧或素材说明。
只返回 JSON，格式为 {"titles":[{"text":"原创短评","line":0}],"original":""}。
line 填可选唱词的整数编号，由程序追加原句。无合适唱词时填 0。text 内不放歌词、引号、竖线和编号。转写只作语境。"""


def normalized(text):
    return re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',text).casefold())


def user_notes(t):
    notes = t.get('notes','').strip()
    if notes.startswith('待核 · '):
        # make_clip puts the scan report and its reason before any user additions.
        notes = notes.partition('\n')[2].removeprefix((t.get('suggested') or {}).get('reason') or '请试听核实。')
    return '\n'.join(line for line in notes.splitlines() if not re.search(
        r'INA 音乐分段|歌声窗|指纹命中|区间内没有可用字幕|识曲状态|CED ·',line)).strip()[:600]


def lines_for(t):
    """Keep review indices relative to the original SRT, even when trimming a take."""
    try:
        if not songbook.available(t):
            return []
        if t.get('lyric_key') and t['lyric_key']!=songbook.signature(t):
            return []
        rows = c.subtitles(t['subtitle'])
    except (OSError,ValueError):
        return []
    offset = t.get('lyric_offset',0)
    length = t['end']-t['start']
    skip = set(t.get('lyric_review',[]))
    lines = {}
    for i,(a,b,text) in enumerate(rows):
        if i in skip or b+offset<=0 or a+offset>=length:
            continue
        line = text.splitlines()[0].strip()
        key = normalized(line)
        if not 4<=len(key)<=24 or len(line)>48 or SYNTAX.search(line) or re.search(
                r'作[词曲]|编曲|制作人|出品|混音|演唱[:：]|原唱[:：]|字幕|https?://|[<>{}\[\]｜|]|^\w+[:：]',line):
            continue
        lines.setdefault(key,line)
    result = list(lines.values())
    return result if len(result)<=32 else [result[round(i*(len(result)-1)/31)] for i in range(32)]


def dynamics(t):
    """Measure only the matching source cut, never send audio or infer vocal technique."""
    if t.get('kind')!='clip' or not t.get('identity') or not t.get('source'):
        return ''
    duration = t['end']-t['start']
    if not (30000<=duration<=900000 and t['start']>=0):
        return ''
    try:
        if c.stamp(t['source'])!=t['identity']:
            return ''
        env,_ = sound.energy(t['source'],span=c.interval(t))
        if len(env)*50<duration*.95:
            return ''
        # Exclude opening and ending silence or spoken introductions.
        levels = [float(env[len(env)*a//100:len(env)*b//100].mean())
                  for a,b in ((12,32),(40,60),(68,88))]
        if levels[2]-levels[0]>=.17:
            return '前段较轻，后段明显更强'
        if levels[0]-levels[2]>=.17:
            return '前段较强，后段明显更轻'
        if levels[1]-max(levels[0],levels[2])>=.17:
            return '中间一段比前后都强，随后回落'
        if min(levels[0],levels[2])-levels[1]>=.17:
            return '中间轻下来，后段又强起来'
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return ''


def context(t,prefix):
    lines = lines_for(t)
    usable = bool(t.get('lyric_key')) and t.get('video_mode')!=c.MV
    payload = dict(固定前缀=prefix,歌名=t['song'],演唱者=c.byline(t),原唱=t.get('original',''),
                   用户备注=user_notes(t),本场强弱变化=dynamics(t),
                   可选唱词={str(i):x for i,x in enumerate(lines,1)} if usable else {})
    if not payload['可选唱词']:
        if not lines:
            try:
                lines = [x for _,_,x in c.excerpt(t)]
            except (OSError,ValueError):
                pass
        payload['转写仅作语境']=' '.join(lines)[:900]
    if t.get('titles'):
        payload['避开旧标题']=[x.split('｜',1)[-1][:80] for x in t['titles'][:5] if '｜' in x]
    return payload


EMPTY = re.compile(r'听觉|手记|片段|随笔|碎片|实录|录播|插画|分镜|歌切|翻唱|纯享|封面|画面|剪辑|'
                   r'前[段面].{0,8}后[段面]|现场版|直播版|演唱版|视听|音乐分享|听歌日记|开口跪|封神|天花板|全网|'
                   r'神级|一开口就|听哭了|单曲循环|建议戴耳机|氛围感|破防了|mv|pv',re.I)
VOCAL = re.compile(r'嗓子|嗓音|开口|收着唱|放开唱|压着唱|轻声唱|一口气|真假声|高音|低音|转音|尾音|颤音|气声|气音|哭腔|咬字|音色|声线|假声|真声|清唱|换气|耳语|沙哑|夹子音|钢琴|吉他|弦乐')
SYNTAX = re.compile(r'[\r\n\t｜|《》〖〗【】#*\x60<>“”「」"{}]|https?://|^\s*\d+[.、]')


def select(t,payload,items):
    prefix = payload['固定前缀']
    options = payload['可选唱词']
    old = {normalized(part) for x in payload.get('避开旧标题',[]) for part in (x,x.split('｜')[0]) if part}
    names = [normalized(s) for s in (t['song'],t['artist'],c.byline(t)) if s]
    def allowed(line):
        key = normalized(line)
        return not (EMPTY.search(line) or SYNTAX.search(line) or
                    any(n and (n==key or len(n)>1 and n in key) for n in names))
    candidates = []
    for item in items[:32] if isinstance(items,list) else []:
        if not isinstance(item,dict):
            continue
        text,index = item.get('text',''),item.get('line',0)
        if not isinstance(text,str) or type(index)!=int or (index and str(index) not in options):
            continue
        quote = options.get(str(index),'')
        text = text.strip().rstrip('。')
        key = normalized(text)
        if text and (not 5<=len(key)<=32 or not allowed(text)
                     or any(word not in payload['用户备注'] for word in VOCAL.findall(text))):
            continue
        if text and (any(key in normalized(x) or normalized(x) in key for x in options.values())
                     or key in normalized(payload.get('转写仅作语境',''))):
            continue
        if quote and (not allowed(quote) or key and
                      SequenceMatcher(None,key,normalized(quote)).find_longest_match().size>=2):
            quote = ''
        suffix = '｜'.join(filter(None,(text,quote)))
        whole = normalized(suffix)
        if not whole or whole in old or key in old:
            continue
        title = prefix+'｜'+suffix
        if len(title)>80 or any(quote and quote==q or key and k and SequenceMatcher(None,key,k).ratio()>=.72
                                for _,k,q in candidates):
            continue
        candidates.append((title,key,quote))
    if candidates:
        # Respect the strongest idea while retaining short and paired alternatives.
        paired = [row for row in candidates if row[1] and row[2]]
        standalone = [row for row in candidates if row[1] and not row[2]]
        ranked = candidates[:1]+paired[:1]+standalone[:1]+candidates
        return list(dict.fromkeys(title for title,_,_ in ranked))[:3]
    # Never present a fabricated description when the model supplied no usable choices.
    for line in options.values():
        key = normalized(line)
        if key not in old and allowed(line) and len(prefix)+1+len(line)<=80:
            return [prefix+'｜'+line]
    if len(prefix)>80:
        raise ValueError('歌名与演唱者超出投稿标题长度，请先缩短署名或歌名。')
    return [prefix]
