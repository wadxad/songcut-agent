"""Candidate audio review. Keep annotations separate from names, cuts and drafts."""
import os
from pathlib import Path
import tempfile

import requests
from songcut_agent.listening import MAX_MS, MODEL, audio_request, concerns, read_review, note_key

from . import core as c
from . import providers
from . import selection
from .design import ask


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


def targets(root, existing, numbers, attention_only=False):
    seen = set(existing)
    result = []
    for n, part in enumerate(root['candidates'], 1):
        interval = c.interval(part)
        if n not in numbers or interval in seen or note_for(root, part):
            continue
        if attention_only and not concerns(part):
            continue
        seen.add(interval)
        result.append(n)
    return result


def extract(root, part):
    a, b = c.interval(part)
    if not 0 <= a < b <= root['duration'] or b-a > MAX_MS:
        raise ValueError('复听区间超出录播或超过 10 分钟，请先核对切点。')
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


def listen(root, part, cfg, report, *, identify=False):
    endpoint = providers.base('image', cfg).removesuffix('/api/v1') + '/compatible-mode/v1/chat/completions'
    auth = {'Authorization':'Bearer '+providers.key('image')}
    if identify and part['end']-part['start']>24000:
        raise ValueError('识曲片段不能超过 24 秒。')
    payload = audio_request(extract(root, part),identify=identify)
    selection.ensure_source(root)
    purpose='识曲' if identify else '复听'
    report(f'正在发送千问{purpose}片段…')
    try:
        with requests.post(endpoint, headers=auth, json=payload, stream=True,
                           timeout=(12, 180), allow_redirects=False) as response:
            if response.status_code != 200:
                raise ValueError(f'千问{purpose}返回 HTTP {response.status_code}。请检查百炼地域、密钥及模型权限。')
            def events():
                for line in response.iter_lines():
                    report(f'千问正在{purpose}，等待结果…')
                    yield line
            return read_review(events(), part['end']-part['start'],identify=identify)
    except requests.RequestException:
        raise ValueError(f'千问{purpose}请求中断，请先检查服务商用量。不会自动重试。') from None


def review(host, attention_only=False, approved_numbers=None):
    root = host.t
    if root['kind'] != 'recording' or not root['candidates']:
        host.reply = '请先选择录播，发送“本地分段”或“帮我挑歌”，再对候选复听。'
        return
    parts = root['candidates']
    picker = host.chat.picker
    picks = approved_numbers if approved_numbers is not None else picker.selected() if picker else []
    visible = picker.visible_numbers if picker else set(range(1, len(parts)+1))
    host.retry_picks = picks
    host.show_candidates = True
    host.picker_flags = picker.flags if picker else {}
    if not available(host.cfg):
        host.reply = '千问复听未配置，已跳过。没有提取或发送音频，仍可用本地 CED 精修分段。'
        if host.plan_loop:
            host.plan_unavailable = '千问复听未配置'
        return
    if approved_numbers is not None and not picks:
        host.reply='还没有勾选歌曲，未发送音频。'
        return
    pending = targets(root, host.existing(), set(picks) or visible, attention_only)
    if not pending:
        host.reply = '当前范围没有需要复听的新片段。已跳过建过项目或已有复听意见的片段，未发送音频。'
        if picks and all(note_for(root,parts[n-1]) for n in picks):
            host.scope_ok=True
        if host.plan_loop:
            host.plan_unavailable = '当前范围没有可复听的新片段'
        return
    if len(pending) > 10:
        host.reply = f'还有 {len(pending)} 段可复听。请先勾选最多 10 段，再发送“AI 复听”。未发送音频。'
        return
    chosen = [(n, parts[n-1]) for n in pending]
    if any(p['end']-p['start'] > MAX_MS or not 0 <= p['start'] < p['end'] <= root['duration']
           for _, p in chosen):
        host.reply = '有区间超过 10 分钟或越界。请先核对切点，或只勾选其他候选。未发送音频。'
        return
    selection.ensure_source(root)
    cfg = host.cfg.copy()
    seconds = sum(p['end']-p['start'] for _,p in chosen)/1000
    rows = '\n'.join(f"{n:02}   {c.clock(p['start'])} – {c.clock(p['end'])}" for n,p in chosen)
    message = (f'将向阿里云百炼（{cfg["region"]}）的 {MODEL} 发送以下片段的完整原声音频，'
               '包含片段内的说话声。只发单声道 MP3，不发画面、路径或字幕。\n\n'
               f'{rows}\n\n共 {seconds:.1f} 秒，最多 {len(chosen)} 次请求，可能计费。'
               '只保存复听意见，不改歌名、切点或项目。确认发送？')
    if not c.auto_services(host) and not ask(host, '确认联网复听', message):
        host.reply = '已取消复听，未发送音频。'
        return
    host.listen_stopped = False
    completed = []

    def run_one(i):
        n, part = chosen[i]
        def done(note):
            if host.listen_stopped:
                host.reply = '已停止复听，先前保存的意见已保留。'
                return
            selection.ensure_source(root)
            notes = {**root.get('audio_notes', {}), note_key(root, part):note}
            host.store.save(root['id'], dict(root, audio_notes=notes))
            root['audio_notes'] = notes
            completed.append(f'{n:02}  {describe(note)}')
            if i+1 < len(chosen):
                run_one(i+1)
                return
            host.plan_saved = True
            host.reply = '已复听并保存意见。双击候选试听，或发送“试听第2首”。\n' + '\n'.join(completed)

        def failed(error):
            detail = '已提交的请求仍可能计费。' if host.listen_stopped else error
            host.reply = f'复听到第 {n} 段时停止，已保存 {len(completed)} 段意见。\n{detail}'
            return True
        host.run(f'AI 复听 {i+1}/{len(chosen)} · 正在提取第 {n} 段…',
                 lambda report:listen(root,part,cfg,report), done, failed, cancellable=True)
    run_one(0)
