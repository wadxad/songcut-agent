"""No external services or recordings are used by these checks."""
from importlib.util import find_spec
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from songcut_agent import listening


class TitleMessages(unittest.TestCase):
    def test_title_mode_never_changes_quality_mode(self):
        def stream(value):
            delta={"content":json.dumps(value)}
            yield 'data: '+json.dumps(dict(choices=[dict(delta=delta,finish_reason='stop')]))
        answer={'song':'演示曲'}
        self.assertEqual(listening.read_review(stream(answer),20000,identify=True),answer)
        with self.assertRaises(ValueError):
            listening.read_review(stream(answer),20000)
        for bad in ({'song':'甲','action':'publish'}, {'song':'x'*81}, {'song':123}):
            with self.assertRaises(ValueError):
                listening.read_review(stream(bad),20000,identify=True)
        request=listening.audio_request(b'abc',identify=True)
        self.assertEqual(request['messages'][0]['content'][0]['text'],listening.TITLE_PROMPT)


@unittest.skipUnless(find_spec('PySide6') and find_spec('requests'),"optional desktop")
class EvidenceTests(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import song_evidence as e
        self.e=e
        self.folder=Path(self.enterContext(TemporaryDirectory()))
        source=self.folder/'sample'
        source.write_bytes(b'fixture')
        self.s=dict(song='',start=120000,end=320000,recognition='待核',reason='test',
                    ced=dict(vocals=[[180000,235000],[266000,316000]],speech=[[120000,160000],[240000,260000]]))
        self.root=dict(id='new',kind='recording',identity=e.c.stamp(source),source=str(source),
                       candidates=[self.s],duration=350000)
        self.enterContext(patch('requests.sessions.Session.request',side_effect=AssertionError('unexpected request')))
        self.enterContext(patch.object(e,'local_model',return_value=None))
        self.enterContext(patch.object(e,'deep_ready',return_value=False))
        self.enterContext(patch.object(e.audio_review,'available',return_value=False))

    def test_history_identity_manual_only_and_tolerance(self):
        e=self.e
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        host=SimpleNamespace(t=self.root,store=SimpleNamespace(conn=db))
        for table in ('records','removed'):
            db.execute(f'create table {table}(id text,data text)')
        def put(table,key,s,**kw):
            task=dict(self.root,id=key,candidates=[s],**kw)
            db.execute(f'insert into {table} values (?,?)',(key,e.c.encode(task)))
        put('records','new',dict(self.s,song='当前',song_edited=True))
        put('records','lookup',dict(self.s,song='自动',recognition='高把握'))
        put('records','other',dict(self.s,song='另一场',song_edited=True),identity=['other',1,2])
        put('removed','manual',dict(self.s,song='用户确认曲目',song_edited=True))
        labels=e.confirmed_titles(host)
        self.assertEqual(labels,[(120000,320000,'用户确认曲目')])
        for s in (dict(self.s,start=130000),dict(self.s,song_edited=True),dict(self.s,song='现有歌名')):
            self.assertEqual(e.restore(self.root,[s],labels),[])
        self.assertFalse(e.restore(self.root,[self.s],labels,[(120000,320000)]))
        self.assertFalse(e.restore(self.root,[self.s],labels+[(120000,320000,'冲突')]))
        self.s['start']+=1100
        self.assertEqual(e.restore(self.root,[self.s],labels),[1])
        self.assertTrue(e.rec.title_verified(self.s))
        self.assertEqual(self.s['song'],'用户确认曲目')

    def test_vocal_sampling_avoids_speech_and_stays_in_scope(self):
        windows=self.e.excerpts(self.s)
        self.assertEqual(len(windows),2)
        for a,b in windows:
            self.assertEqual(b-a,24000)
            self.assertTrue(any(x<=a<b<=y for x,y in self.s['ced']['vocals']))
        self.assertGreaterEqual(abs(windows[1][0]-windows[0][0]),24000)
        starts=self.e.rec.performance_starts(self.s)
        self.assertEqual(len(starts),5)
        self.assertTrue(all(120000<=x<=308000 for x in starts))
        self.assertTrue(all(abs(x-y)>=12000 for i,x in enumerate(starts) for y in starts[:i]))
        self.assertEqual(self.e.excerpts(dict(start=0,end=9000)),[])

    def test_lyrics_confirm_transcript_without_omni_or_storing_text(self):
        e=self.e
        rows=[[181000,185000,'示例文本第一行'],[193000,197000,'第二项模拟文本']]
        reference=dict(plainLyrics='\n'.join(r[2] for r in rows))
        with patch.object(e,'local_model',return_value=('exe','weights')), \
             patch.object(e,'transcribe',return_value={e.excerpts(self.s)[0]:rows}), \
             patch.object(e,'deep_ready',return_value=True), \
             patch.object(e,'transcript_guess',return_value='示例歌曲'), \
             patch.object(e.rec,'lyrics_for',return_value=[reference]), \
             patch.object(e.audio_review,'available',return_value=True), \
             patch.object(e,'audio_guess',side_effect=AssertionError('unnecessary audio upload')):
            e.recover(self.root,[self.s],{},lambda _:None)
        self.assertEqual(self.s['song'],'示例歌曲')
        self.assertIn('歌词吻合',self.s['recognition'])
        self.assertNotIn(rows[0][2],e.c.encode(self.root))

    def test_one_guess_conflict_and_agreement(self):
        e=self.e
        for name,expected in ((None,''),('别的歌',''),('示例歌曲','示例歌曲')):
            part=dict(self.s,matches=[dict(song=name)] if name else [])
            with patch.object(e.audio_review,'available',return_value=True), \
                 patch.object(e,'audio_guess',return_value='示例歌曲') as omni:
                e.recover(self.root,[part],{},lambda _:None)
                omni.assert_called_once()
            self.assertEqual(part['song'],expected)
            if name=='别的歌':self.assertIn('冲突',part['title_detail'])
            if not name:self.assertIn('仅千问',part['title_detail'])

    def test_service_errors_and_empty_hits_are_distinct(self):
        e=self.e
        with patch.object(e.rec,'fingerprint',side_effect=[None,TimeoutError()]):
            results,issues=e.rec.retry_titles(self.root,[0],[],{},lambda _:None,False,True,focused=True)
        part=results[0]
        self.assertIn('请求超时',issues[0])
        self.assertEqual([x['status'] for x in part['probe_log']],['无匹配','请求超时'])
        self.assertIn('无匹配 1 次',e.rec.diagnostics(part))
        with patch.object(e.audio_review,'available',return_value=True), \
             patch.object(e,'audio_guess',side_effect=ValueError('千问识曲返回 HTTP 429')):
            e.recover(self.root,[part],{},lambda _:None)
        self.assertIn('HTTP 429',e.rec.diagnostics(part))
        self.assertFalse(part['song'])

    def test_conflicting_fingerprints_and_known_titles_skip_all_services(self):
        e=self.e
        items=[dict(self.s,song='确认曲目',recognition='已有资料'),
               dict(self.s,matches=[dict(song='甲'),dict(song='乙')])]
        with patch.object(e,'local_model',return_value=('a','b')), \
             patch.object(e,'transcribe',side_effect=AssertionError('local')), \
             patch.object(e.audio_review,'available',return_value=True), \
             patch.object(e,'audio_guess',side_effect=AssertionError('network')):
            e.recover(self.root,items,{},lambda _:None)
        self.assertIn('冲突',e.rec.diagnostics(items[1]))
