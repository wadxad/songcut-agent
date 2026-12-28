"""Short title lookup and read-only local candidate checks."""
import os
from pathlib import Path
import tempfile

import requests
from songcut_agent.listening import title_request, concerns, read_title, note_key

from . import core as c
from . import providers
from . import selection


def available(cfg):
    """Check configuration locally, before offering a paid multimodal action."""
    try:
        providers.base('image',cfg)
        return (providers.HOME/'image.bin').is_file() or bool(os.getenv(providers.ENV['image'],'').strip())
    except (OSError,ValueError,KeyError):
        return False


def note_for(root, part):
    return root.get('audio_notes', {}).get(note_key(root, part))


def describe(note):
    return ' · '.join(note[k] for k in ('voice', 'integrity', 'talk', 'sound'))


def extract(root, part):
    a, b = c.interval(part)
    if not 0 <= a < b <= root['duration'] or b-a > 24000:
        raise ValueError('识曲区间超出录播或超过 24 秒，请先核对切点。')
    selection.ensure_source(root)
    with tempfile.TemporaryDirectory(prefix='songcut-review-') as folder:
        path = Path(folder)/'review.mp3'
        c.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-ss', f'{a/1000:.3f}',
               '-i', root['source'], '-t', f'{(b-a)/1000:.3f}', '-map', '0:a:0',
               '-map_metadata', '-1', '-map_chapters', '-1', '-vn', '-ac', '1',
               '-ar', '24000', '-c:a', 'libmp3lame', '-b:a', '64k', path], timeout=120)
        seconds = c.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                         '-of', 'csv=p=0', path])
        if not abs(float(seconds)*1000 - (b-a)) <= 300:
            raise ValueError('提取的音频时长与候选不符，已停止发送。')
        return path.read_bytes()


def identify_title(root, part, cfg, report):
    endpoint = providers.base('image', cfg).removesuffix('/api/v1') + '/compatible-mode/v1/chat/completions'
    auth = {'Authorization':'Bearer '+providers.key('image')}
    if part['end']-part['start']>24000:
        raise ValueError('识曲片段不能超过 24 秒。')
    payload = title_request(extract(root, part))
    selection.ensure_source(root)
    report('正在发送千问识曲片段…')
    try:
        with requests.post(endpoint, headers=auth, json=payload, stream=True,
                           timeout=(12, 180), allow_redirects=False) as response:
            if response.status_code != 200:
                raise ValueError(f'千问识曲返回 HTTP {response.status_code}。请检查百炼地域、密钥及模型权限。')
            def events():
                for line in response.iter_lines():
                    report('千问正在识曲，等待结果…')
                    yield line
            return read_title(events(), part['end']-part['start'])
    except requests.RequestException:
        raise ValueError('千问识曲请求中断，请先检查服务商用量。不会自动重试。') from None


def review(host, attention_only=False, approved_numbers=None):
    """Legacy chat commands show local findings only, never start an audio job."""
    root=host.t
    if root['kind']!='recording' or not root.get('candidates'):
        host.reply='请先选择录播并完成本地分段。'
        return
    picker=host.chat.picker
    picks=approved_numbers if approved_numbers is not None else (picker.selected() if picker else [])
    visible=picker.visible_numbers if picker else range(1,len(root['candidates'])+1)
    numbers=picks if picks or approved_numbers is not None else sorted(visible)
    rows=[]
    for n in numbers:
        part=root['candidates'][n-1]
        note=note_for(root,part)
        flags=concerns(part,note)
        if attention_only and not flags:
            continue
        detail='、'.join(flags) or '未发现明显疑点'
        if note:
            detail+=' · 历史记录 '+describe(note)
        rows.append(f"{n:02}  {part.get('song') or '待识曲'}  {detail}")
    host.reply='千问复听已移除。以下为本地已有线索，未发送音频。\n'+('\n'.join(rows) or '当前范围没有匹配的候选。')
    host.show_candidates=True
    host.retry_picks=list(picker.selected() if picker else picks)
    host.scope_ok=True
