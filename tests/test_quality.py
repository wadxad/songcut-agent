"""Offline quality assurance and review policy tests. No media or network required."""
import copy
import unittest
from songcut_agent import ced, quality as q, song_planner
from songcut_agent.listening import note_key


def part(a,b,**attrs):
    return dict(dict(start=a,end=b,song="Demo",recognition="高把握 · 指纹命中 2 次",
                     reason="test",ced={"vocals":[[a+1000,b-1000]]}),**attrs)


class Quality(unittest.TestCase):
    def setUp(self):
        self.left = part(10000,90000,integrity="可能缺段")
        self.right = part(105000,205000)
        self.root = dict(identity=["demo",1,0],duration=300000,candidates=[self.left,self.right],audio_notes={})

    def test_consensus_merge_keeps_the_gap_and_inputs(self):
        before = copy.deepcopy(self.root)
        changes = q.plan(self.root,[],[],set())
        self.assertEqual(len(changes),1)
        result = q.apply(self.root["candidates"],changes,300000)
        self.assertEqual(result[0]["pieces"],[[10000,90000],[105000,205000]])
        self.assertEqual(q.span(result[0]), (10000,205000))
        self.assertEqual(q.speech_windows(result[0],[]),[(90000,105000,"合并间隔",False)])
        self.assertEqual(self.root,before)

    def test_decline_same_title_without_support_and_block_repeat(self):
        for attr in [dict(song="Other"),dict(recognition="待核"),dict(integrity="疑似完整"),
                     dict(matches=[{"song":"Other"}]),dict(ced={})]:
            with self.subTest(attr=attr):
                root = dict(self.root,candidates=[self.left,dict(self.right,**attr)])
                self.assertEqual(q.plan(root,[],[],set()),[])
        for text in ("下一首","重新唱","再来一遍"):
            self.assertFalse(q.plan(self.root,[(92000,93000,text)],[],set()))
        self.left.pop("integrity")
        self.assertFalse(q.plan(self.root,[],[],set()))

    def test_no_changes_to_locked_or_manual_intervals(self):
        for tag in (dict(picked=True),dict(song_edited=True),dict(origin="INA 分段草稿")):
            t = dict(self.root,candidates=[self.left,dict(self.right,**tag)])
            self.assertFalse(q.plan(t,[],[],q.protected(t,())))
        self.assertFalse(q.plan(self.root,[],[],{(93000,95000)}))
        with self.assertRaises(ValueError):
            q.apply([self.left, self.left],[],300000)

    def test_multiple_edges_bounded_and_note_invalidation(self):
        t = self.root
        t["audio_notes"][note_key(t,self.left)] = dict(voice="有演唱",integrity="可能缺段")
        frames = [[.7,.8,.01]]*75
        for _ in range(5):
            p = q.plan(t,[],frames,set(),merge=False)
            t["candidates"] = q.apply(t["candidates"],p,t["duration"])
        left,right = t["candidates"]
        self.assertFalse(q.note(t,left))
        self.assertLessEqual(left["end"],right["start"])
        self.assertLessEqual(right["end"],220000)
        self.assertGreaterEqual(left["start"],0)

    def test_fresh_review_rejects_regression(self):
        t = self.root
        old = t["candidates"]
        merged = q.join(old)
        t["candidates"] = [merged]
        t["audio_notes"][note_key(t,merged)] = {"voice":"说话为主"}
        self.assertEqual(q.regressions(t,{q.span(merged):old}),1)
        self.assertEqual(t["candidates"],old)

    def test_speech_vs_overlapping_vocals(self):
        frames = [[.6,.8,.0],[.0,.8,.9],[.7,.8,.8],[.8,.9,.0]]
        p = part(0,16000,ced=ced.describe(frames,0,16000))
        hints = q.speech_windows(p,[(4800,7000,"谢谢大家"),(8300,10600,"谢谢大家")])
        self.assertTrue(hints[0][-1])
        self.assertFalse(hints[1][-1])
        self.assertFalse(any(x[-1] for x in q.speech_windows(p,[])))

    def test_auto_speech_keeps_music_and_protected_lyrics(self):
        p=part(1000,20000,pieces=[[1000,4000],[13000,20000]],
               ced=dict(vocals=[[1500,3500],[14000,19000]],speech=[[7000,9600]],overlap=[]))
        self.assertEqual(q.automatic_speech(p,[]),[(7000,9600,"合并间隔")])
        self.assertFalse(q.automatic_speech(p,[],[(9400,10700)]))
        p["ced"]["overlap"]=[[7500,8100]]
        self.assertFalse(q.automatic_speech(p,[]))
        p["ced"]["overlap"]=[]
        p["ced"]["vocals"].pop()
        self.assertFalse(q.automatic_speech(p,[]))
        p.pop("pieces")
        self.assertFalse(q.automatic_speech(p,[]))

    def test_budget(self):
        for b in (q.Budget(1,90),q.Budget(2,45),q.Budget(5,120,30,20)):
            self.assertTrue(b.reserve(35000))
            self.assertFalse(b.reserve(35000))
            self.assertEqual((b.used,b.ms),(1,35000))
        self.assertFalse(q.Budget(3,1000).reserve(601000))
        self.assertFalse(q.Budget(2,100,10,0).reserve(1000))

    def test_planner_cannot_grant_consent(self):
        loop = song_planner(lambda *_:{"tool":"polish","args":{"upload":True}})
        with self.assertRaises(ValueError):
            loop.start("智能精修",{},tools=["polish"])
        for tool in ("polish","repair_speech"):
            loop = song_planner(lambda *_:{"tool":tool})
            self.assertEqual(loop.start("精修",{},tools=[tool]).action,tool)
