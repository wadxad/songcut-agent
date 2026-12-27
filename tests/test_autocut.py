"""The automatic command must terminate, respect handoffs, and bound network use."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from songcut_agent.autocut import recording_loop, clip_loop

desktop = all(importlib.util.find_spec(k) for k in ("PySide6","cv2","PIL","numpy","requests"))


class AutoPolicyTests(unittest.TestCase):
    def test_unresolved_titles_do_not_loop_forever(self):
        loop = recording_loop()
        state = dict(count=2,pending=2,fresh=True,online=True,retry=True)
        step = loop.start("自动歌切",{})
        actions = []
        while not step.done:
            actions.append(step.action)
            step = loop.resume(step,{},state)
        self.assertEqual(actions,["scan","identify","retry_titles","review"])
        self.assertEqual(step.action,"finish")

    def test_recording_with_no_candidates_stops(self):
        loop = recording_loop()
        step = loop.start("自动歌切",{})
        self.assertTrue(loop.resume(step,{},{"count":0}).done)

    def test_clip_order_and_no_publishing(self):
        loop = clip_loop()
        tools = ["cover","plan_video","review_lyrics","draw_board","sample"]
        ctx = {"需要歌词":True,"缺图数":3}
        step = loop.start("自动歌切",ctx,tools=tools)
        for tool in ["plan_video","draw_board","review_lyrics","sample","cover"]:
            self.assertEqual(step.action,tool)
            tools.remove(tool)
            if tool=="draw_board":ctx["缺图数"]=0
            if tool=="review_lyrics":ctx["已有单曲字幕"]=True
            if tool=="sample":ctx["已有小样"]=True
            step = loop.resume(step,{},ctx,tools=tools)
        self.assertEqual(step.action,"finish")
        self.assertTrue(step.done)


@unittest.skipUnless(desktop,"desktop dependencies are optional")
class AutoRecordingTests(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import autocut, core, polish
        self.auto = autocut
        source = Path(self.enterContext(TemporaryDirectory()))/"fixture"
        source.write_bytes(b"synthetic")
        self.root = core.task(kind="recording",source=str(source),identity=core.stamp(source),
                              artist="Test",duration=600000,end=600000)
        self.host = SimpleNamespace(t=self.root,cfg={},checked_spans=set(),existing=lambda:{},
            store=Mock(),load=Mock(),picker_step=Mock(),chat=Mock(),
            run=lambda msg,fn,done,**kw:done(fn(lambda _:None)))
        self.host.chat.mode.currentIndex.return_value = 0
        self.parts = [dict(start=n*200000,end=n*200000+180000,song="",reason="test") for n in range(3)]
        self.parts[2].update(song="手工歌名",song_edited=True,recognition="手动确认")
        for module, name, result in (
                (autocut.selection,"local_segments",self.parts),
                (polish.cut_review,"review",(self.parts,"")),
                (polish.ced_runtime,"analyze",([],"")),
                (autocut.audio_review,"available",False),
                (autocut.recognition,"fingerprint_tools",("node",None))):
            self.enterContext(patch.object(module,name,return_value=result))
        self.enterContext(patch.object(core,"WHISPER_MODEL",source.parent/"unavailable"))
        self.enterContext(patch.object(autocut.providers,"chat",side_effect=AssertionError("cloud")))
        self.ask = self.enterContext(patch.object(autocut,"ask",return_value=True))

    def test_first_hits_then_retry_only_unresolved_and_preserve_manual(self):
        hits = []
        def fingerprint(source, start, tools):
            hits.append(start)
            if start < 200000:
                return dict(song="一次识别",artist="")
            second = [p for p in hits if p>=200000]
            if len(second) in (1,4):
                return dict(song="补查成功",artist="")
        with patch.object(self.auto.recognition,"fingerprint",side_effect=fingerprint):
            self.auto.AutoRun(self.host).start()
        self.assertEqual([p["song"] for p in self.root["candidates"]],["一次识别","补查成功","手工歌名"])
        self.assertEqual(sum(p<200000 for p in hits),2)
        self.assertEqual(sum(p>=200000 for p in hits),4)
        self.assertTrue(all(b-a>=12000 for a,b in zip(sorted(hits),sorted(hits)[1:])))
        self.assertTrue(self.auto.awaiting_pick(self.root))
        self.root["candidates"][0]["start"] += 1
        self.assertFalse(self.auto.awaiting_pick(self.root))
        self.ask.assert_called_once()

    def test_no_evidence_remains_pending_and_capped(self):
        with patch.object(self.auto.recognition,"fingerprint",return_value=None) as network:
            self.auto.AutoRun(self.host).start()
        self.assertLessEqual(network.call_count,10)
        self.assertGreater(network.call_count,6)
        self.assertEqual(self.root["candidates"][0]["song"],"")
        self.assertIn("待核歌名",self.host.reply)

    def test_existing_candidates_skip_fixed_and_never_repeat_initial_lookup(self):
        self.parts[0]["verdict"]="待核"
        self.root["candidates"]=self.parts
        self.host.checked_spans.add((0,180000))
        with patch.object(self.auto.recognition,"complete",side_effect=AssertionError("no full scan")), \
                patch.object(self.auto.recognition,"fingerprint",return_value=None) as network:
            self.auto.AutoRun(self.host).start()
        self.assertTrue(network.called)
        self.assertTrue(all(200000<=call.args[1]<380000 for call in network.call_args_list))

    def test_refusal_keeps_local_results_without_remote_calls(self):
        self.ask.return_value = False
        with patch.object(self.auto.audio_review,"available",return_value=True), \
                patch.object(self.auto.audio_review,"listen") as listen, \
                patch.object(self.auto.recognition,"fingerprint") as network:
            self.auto.AutoRun(self.host).start()
        listen.assert_not_called()
        network.assert_not_called()
        self.assertEqual(len(self.root["candidates"]),3)
        self.assertTrue(self.host.show_candidates)

    def test_command_matching_is_exact(self):
        from songcut_desktop import agent
        for command in ("自动歌切","请帮我自动切歌！","一键歌切"):
            self.assertEqual(agent.parse(command),("autocut",None))
        for command in ("不要自动歌切","可以自动歌切吗？"):
            self.assertIsNone(agent.parse(command))
        self.assertEqual(agent.parse("自动选曲"),("scan",None))
