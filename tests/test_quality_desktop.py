"""Optional desktop tests run without a cloud account or any external media."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch
from songcut_agent.quality import Budget

desktop = all(importlib.util.find_spec(name) for name in ("PySide6","cv2","PIL","numpy","requests"))


@unittest.skipUnless(desktop, "desktop dependencies are optional")
class DesktopQuality(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import core as c, polish, speech_edit, agent
        self.ui, self.speech, self.agent = polish, speech_edit, agent
        path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"sample.bin"
        path.write_bytes(b"fixture")
        parts = [dict(start=a,end=b,song="Demo",reason="test",recognition="高把握 · 指纹命中 2 次")
                 for a,b in [(10000,100000),(120000,210000)]]
        root = dict(kind="recording",id="record",candidates=parts,duration=220000,source=str(path),
                    identity=c.stamp(path),locked=False)
        self.host = SimpleNamespace(t=root, cfg={}, checked_spans=set(), existing=lambda:{},
            store=Mock(), load=Mock(), picker_step=Mock(), run=lambda msg,fn,done,**kw: done(fn(lambda _:None)))

    def test_review_after_merge_and_undo(self):
        q = self.ui
        host = self.host
        frames = [[.8,.9,.0]]*55
        def listen(root,part,*_):
            return dict(voice="有演唱",sound="清晰",talk="未见明显",
                        integrity="疑似完整" if part.get("pieces") else "可能缺段",cue_sec=None)
        with patch.object(q.cut_review,"review",return_value=(host.t["candidates"],"")), \
                patch.object(q.ced_runtime,"analyze",return_value=(frames,"")), \
                patch.object(q.audio_review,"listen",side_effect=listen) as remote, \
                patch.object(q,"choose_changes",side_effect=lambda h,p,n:p),patch.object(q,"ask",return_value=True):
            run = q.QualityRun(host,(3,False,Budget(3,600),True))
            run.start()
            self.assertEqual(remote.call_count,3)
            self.assertEqual(len(host.t["candidates"]),1)
            self.assertEqual(run.round,1)
            self.assertEqual(len(host.t["audio_notes"]),3)
            q.undo(host)
            self.assertEqual(len(host.t["candidates"]),2)
            self.assertEqual(len(host.t["audio_notes"]),3)

    def test_decline_remote_and_keep_local(self):
        q = self.ui
        host = self.host
        with patch.object(q.cut_review,"review",return_value=(host.t["candidates"],"")), \
                patch.object(q.ced_runtime,"analyze",return_value=([],"")), \
                patch.object(q.audio_review,"listen") as remote, \
                patch.object(q,"ask",side_effect=[False,True]):
            q.QualityRun(host,(1,False,Budget(2,600),True)).start()
            remote.assert_not_called()
            self.assertTrue(host.plan_saved)

    def test_commands_and_guard_modified_state(self):
        self.assertEqual(self.agent.parse("合并第1、2段"),("join_parts",[1,2]))
        self.assertEqual(self.agent.parse("处理插话"),("repair_speech",None))
        self.assertEqual(self.agent.parse("成片设置"),("production_settings",None))
        self.assertIsNone(self.agent.parse("不要合并第1、2段"))
        q = self.ui
        with patch.object(q,"ask",return_value=True):
            q.manual_join(self.host,[1,2])
            self.host.t["candidates"][0]["song"]="user edit"
            q.undo(self.host)
            self.assertEqual(len(self.host.t["candidates"]),1)
            self.assertEqual(self.host.t["candidates"][0]["song"],"user edit")

    def test_cut_ranges_and_subtitle_sync(self):
        s = self.speech
        spans = s.parse("9-21, 00:28-00:29",32000)
        remaining = s.kept(32000,spans)
        result = s.retime([(2000,5500,"a"),(9200,12900,"b"),(23000,27000,"c"),
                           (30000,31000,"d")],remaining)
        self.assertEqual(result,[(2000,5500,"a"),(11000,15000,"c"),(17000,18000,"d")])
        for bad in ("0-40","5-7, 6-8","1-1.01","10-9",""):
            with self.assertRaises(ValueError):
                s.parse(bad,32000)
