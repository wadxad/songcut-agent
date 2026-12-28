"""Optional desktop tests run without a cloud account or any external media."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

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

    def test_local_merge_edge_recheck_and_undo(self):
        q = self.ui
        host = self.host
        frames = [[.8,.9,.0]]*55
        for part in host.t["candidates"]:
            part["integrity"]="可能缺段"
        host.t["audio_notes"]={"previous":{"cue_sec":3}}
        with patch.object(q.cut_review,"review",return_value=(host.t["candidates"],"")), \
                patch.object(q.ced_runtime,"analyze",return_value=(frames,"")), \
                patch("requests.sessions.Session.request",side_effect=AssertionError("network")) as remote, \
                patch.object(q,"choose_changes",side_effect=lambda h,p,n:p),patch.object(q,"ask",return_value=True):
            run = q.QualityRun(host,(3,False,True))
            run.start()
            remote.assert_not_called()
            self.assertEqual(len(host.t["candidates"]),1)
            # Continuous singing across both outer edges triggers two local
            # extensions after the merge. There is no cloud verdict to stop them.
            self.assertEqual(run.round,3)
            merged=host.t["candidates"][0]
            self.assertEqual((merged["start"],merged["end"]),(0,220000))
            self.assertEqual(merged["pieces"],[[10000,100000],[120000,210000]])
            self.assertEqual(host.t["audio_notes"],{"previous":{"cue_sec":3}})
            q.undo(host)
            self.assertEqual(len(host.t["candidates"]),2)
            self.assertEqual(host.t["audio_notes"],{"previous":{"cue_sec":3}})

    def test_only_local_check_without_history(self):
        q = self.ui
        host = self.host
        with patch.object(q.cut_review,"review",return_value=(host.t["candidates"],"")), \
                patch.object(q.ced_runtime,"analyze",return_value=([],"")), \
                patch("requests.sessions.Session.request",side_effect=AssertionError("network")) as remote, \
                patch.object(q,"ask",return_value=True):
            q.QualityRun(host,(1,False,True)).start()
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

    def test_speech_command_phrasing(self):
        for text in ("消除说话声","要自动消除唱歌过程中的说话","把中间的聊天去掉","请帮我自动去掉插话"):
            self.assertEqual(self.agent.parse(text),("repair_speech",None))
        for text in ("不要消除说话声","怎么去除说话声？","会自动消除说话声吗"):
            self.assertIsNone(self.agent.parse(text))

    def test_speech_recheck_protects_singing_and_manual_intro(self):
        from songcut_desktop import speech_scan as scan
        p=dict(start=120000,end=150000,ced=dict(speech=[[125000,140000]],overlap=[],
                                             vocals=[[120000,124000],[140000,150000]]))
        slots,_=scan.cues(p,[],[(6000,8500,"谢谢你")],(10000,14000))
        self.assertEqual(slots,[(4120,5820),(8680,10000),(14000,19880)])
        p["ced"].update(speech=[],overlap=[[126000,131000]])
        self.assertEqual(scan.cues(p,[],[],None)[0],[])
        self.assertEqual(scan.confident_runs([(300,1000),(1100,1400),(1500,2100)],
            [(0,.01,.75),(500,.01,.8),(1000,.25,.63),(1500,.01,.65),(2000,.01,.61)]),
            [(300,1000),(1500,2100)])
        self.assertFalse(scan.confident_runs([(0,1200)],[(0,.01,.9),(500,.01,.8),(1000,.08,.9)]))

    def test_model_unavailable_offline_or_bad_digest(self):
        from songcut_desktop import accompaniment as m
        import io
        root=Path(self.host.t["source"]).parent
        with patch.object(m.urllib.request,"urlopen",return_value=io.BytesIO(b"broken")) as fetch:
            self.assertIsNone(m.prepare(root,False,lambda _:None))
            fetch.assert_not_called()
            with self.assertRaises(ValueError):
                m.prepare(root,True,lambda _:None)
            self.assertFalse((root/"mdx"/m.NAME).exists())

    def test_speech_result_discarded_on_project_change(self):
        t=self.host.t
        t.update(kind="clip",start=0,end=60000,suggested={},subtitle="")
        def changed(*args):
            t["end"]-=100
            return t,None
        with patch.object(self.speech,"automatic",side_effect=changed),self.assertRaisesRegex(ValueError,"有变化"):
            self.speech.start(self.host)
        self.assertNotIn("speech_result",t)
