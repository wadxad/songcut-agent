import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from songcut_agent import ced, scan, ced_inference as model
from songcut_agent.listening import concerns
from songcut_agent.refinement import refine_intervals,sample_windows


VOICE = [.35,.8,.03]
TALK = [.01,.25,.8]
BGM = [.02,.9,.01]
SILENT = [.001,.1,.01]


class CedTests(unittest.TestCase):
    def test_independent_segmentation(self):
        frames=[TALK]*5+[VOICE]*16+[SILENT]*3+[BGM]*10+[TALK]*5
        items=ced.music_intervals(frames,len(frames)*4000)
        self.assertEqual(len(items),2)
        self.assertLess(items[0]["end"],items[1]["start"])
        self.assertFalse(items[0]["ced"]["risk"])
        self.assertTrue(items[1]["ced"]["risk"])
        self.assertIn("CED 提醒复听",concerns(items[1]))
        self.assertFalse(ced.music_intervals([TALK]*30,120000))
        self.assertFalse(ced.music_intervals([SILENT]*30,120000))

    def test_voice_only_without_transcript(self):
        frames=[TALK]*4+[[.6,.08,.02]]*10+[TALK]*4
        result=refine_intervals([],[],[],72000,frames=frames)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["origin"],"CED 补查")
        self.assertEqual(result[0]["song"],"")
        self.assertFalse(refine_intervals([],[],[],72000,frames=[BGM]*18))
        self.assertFalse(refine_intervals([],[],[],72000,frames=[TALK]*18))
        self.assertFalse(refine_intervals([],[],[(0,72000)],72000,frames=frames))

    def test_temporal_padding_on_both_sides_of_silence(self):
        frames=[SILENT]+[BGM]*21+[SILENT]*3+[BGM]*22+[SILENT]*4
        items=ced.music_intervals(frames,202000)
        parts=refine_intervals(items,[],[(0,6000),(86000,104000),(184000,202000)],202000,frames=frames)
        self.assertEqual([(s["start"],s["end"]) for s in parts],[(5650,86650),(103650,184650)])

    def test_speech_alone_does_not_split(self):
        frames=[VOICE]*32+[TALK]*5+[VOICE]*33
        items=[dict(start=0,end=280000,song="")]
        rows=[[start+i*5000,start+i*5000+3000,f"样例转写内容{start+i}"] for start in (70000,155000) for i in range(7)]
        def review(**kw):
            return refine_intervals(items,rows,[],280000,frames=frames,**kw)
        self.assertEqual(len(review()),1)
        rows.append([130000,135000,"接下来唱下一首"])
        parts=review()
        self.assertEqual(len(parts),2)
        self.assertEqual(parts[0]["raw_span"],[0,280000])
        self.assertLess(parts[0]["end"],parts[1]["start"])
        self.assertEqual(len(review(protected={(0,280000)})),1)
        self.assertNotIn("ced",items[0])

    def test_recover_fragmented_song_outside_manual_cut(self):
        soft=[.17,.83,.05]
        frames=[VOICE]*30+[BGM]*4+([soft]*4+[TALK]+[BGM])*6+[TALK]*5+[BGM]*25
        fixed=dict(start=0,end=121000,origin="手动调整",song="前曲")
        quiet=[(123000,124000),(130000,131000),(278000,280000)]
        def review(parts):
            return refine_intervals(parts,[],quiet,400000,protected={(0,121000)},frames=frames)
        parts=review([fixed])
        self.assertEqual([(s["start"],s["end"]) for s in parts],[(0,121000),(130650,278650)])
        self.assertEqual(parts[1]['origin'],'CED 补查')
        self.assertEqual(parts[1]['song'],'')
        self.assertEqual(len(review(parts)),2)
        for bg in (TALK,BGM):
            self.assertEqual(list(ced.recover_singing([bg]*100,[(0,400000)],[],quiet)),[])

    def test_clustered_pauses_between_songs_and_trailing_bgm(self):
        frames=[VOICE]*50+[BGM]*6+[VOICE]*46+[TALK]*5+[BGM]*18
        quiet=[(204000,204800),(207000,208100),(210600,211600),
               (214000,215000),(422000,423800)]
        item=dict(start=0,end=500000,song="")
        def review(pauses):
            return refine_intervals([item],[],pauses,500000,frames=frames)
        self.assertEqual(len(review(quiet[2:])),1)
        self.assertEqual([(s["start"],s["end"]) for s in review(quiet)],
                         [(0,211150),(214650,422650)])

    def test_probe_avoids_talk(self):
        points=sample_windows(0,160000,vocals=[[60000,96000]],talking=[[0,60000],[108000,160000]])
        self.assertTrue(60000<=points[0]<=84000)
        self.assertTrue(all(abs(a-b)>=12000 for i,a in enumerate(points) for b in points[i+1:]))

    def test_restart_without_transcript_and_interlude_guard(self):
        item=dict(start=0,end=400000,song='旧识曲',matches=[dict(song='旧识曲')],
                  original='旧资料',probe_count=3,quality_base=[0,400000])
        def review(middle,quiet,**kw):
            return refine_intervals([item],[],quiet,400000,frames=[VOICE]*48+middle+[VOICE]*48,**kw)
        quiet=[(195000,201000)]
        for mid in ([BGM]*4,[VOICE]*4):
            self.assertEqual(len(review(mid,quiet)),1)
        self.assertEqual(len(review([SILENT]*4,quiet,protected={(0,400000)})),1)
        parts=review([SILENT]*4,quiet)
        self.assertEqual(len(parts),2)
        self.assertLess(parts[0]['end'],parts[1]['start'])
        for s in parts:
            self.assertFalse(s['song'])
            self.assertFalse({'original','matches','probe_count','quality_base'} & s.keys())
            self.assertEqual(s['raw_span'],[0,400000])
        self.assertEqual(len(review([TALK]*4,[])),1)
        self.assertEqual(len(review([TALK]*4,[(190000,190800),(211000,211800)])),2)

    def test_device_fallback_and_verified_download(self):
        with patch.dict("sys.modules",{"torch":None}):
            self.assertEqual(scan.choose_device("auto"),"cpu")
            with self.assertRaises(ValueError):
                scan.choose_device("gpu")
        with tempfile.TemporaryDirectory() as root:
            with patch("urllib.request.urlopen",return_value=io.BytesIO(b"invalid model")):
                with self.assertRaisesRegex(ValueError,"校验"):
                    scan.install("cpu",Path(root),lambda _:None)
            self.assertFalse(scan.weights("cpu",Path(root))[0].exists())
            with patch.object(scan,"choose_device",return_value="cuda:0"),patch.object(scan,"install",return_value=Path(root)/"file"), \
                    patch.object(model,"analyze",side_effect=[RuntimeError("GPU unavailable"),([VOICE]*10,40000,[])]) as predict:
                items,device=scan.scan_file(__file__,progress=lambda _:None)
                self.assertEqual(device,"cpu")
                self.assertEqual(len(items),1)
                self.assertEqual(predict.call_count,2)
