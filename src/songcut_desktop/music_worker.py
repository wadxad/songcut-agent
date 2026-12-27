"""Isolated Windows GPU worker, launched from the configured external INA project."""
import json
import logging
from pathlib import Path
import sys
import threading
import time


def main():
    source = Path(sys.argv[1]).resolve(strict=True)
    duration = int(sys.argv[2])/1000
    sys.path.insert(0, str(Path.cwd()))
    from src import bilisegment_webui as web
    from src.bilisegment_core import run_ina_segmentation, extract_music_segments

    settings = web.effective_settings()
    start = time.monotonic()
    stop = threading.Event()

    def heartbeat():
        while not stop.wait(3):
            print('PROGRESS INA 正在分析音乐边界，已用 %d 秒' % (time.monotonic()-start), flush=True)

    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        raw = run_ina_segmentation(source, batch_size=settings['batch-size'],
                                   energy_ratio=settings['energy-ratio'],
                                   max_segment_seconds=settings['max-segment-length'])
        cuts = extract_music_segments(raw, min_music_seconds=settings['min-music-length'],
                                      final_min_seconds=settings['final-min-length'],
                                      connect_seconds=settings['connect-gap'],
                                      start_padding_seconds=settings['start-padding'],
                                      end_padding_seconds=settings['end-padding'])
        segments = web.serialize_segments(cuts, duration, source)
        # Speech predictions can be vocals. Send these as uncertain cues only.
        speech = [[round(a*1000), round(b*1000)] for kind,a,b in raw if kind=='speech' and b-a>=1.0]
        items = []
        for segment in segments:
            a,b = (round(segment[k]*1000) for k in ('start','end'))
            cues = [[max(a,x),min(b,y)] for x,y in speech if y>a and x<b]
            items.append(dict(start=a,end=b,song='',speech=cues,origin='INA 音乐分段 · GPU',
                              reason='本地检测到音乐，需试听实唱、插话和首尾。'))
    finally:
        stop.set()
        thread.join()
    print('\nSONGCUT_RESULT '+json.dumps(items,ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
