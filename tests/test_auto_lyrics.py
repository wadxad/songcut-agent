"""Synthetic text and timestamps only. No network, audio or model required."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

desktop = all(find_spec(k) for k in ("PySide6","cv2","PIL","numpy","requests"))


@unittest.skipUnless(desktop,"desktop dependencies are optional")
class AutoLyricsTests(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import auto_lyrics as auto, core, production
        self.auto = auto
        self.book = auto.songbook
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.folder/'source'
        self.path.write_bytes(b'fixture')
        self.t = core.task(source=str(self.path),kind='clip',start=0,end=60000,
                           video_mode=core.CONCERT,artist='Tester',song='Fixture',identity=core.stamp(self.path))
        self.rows = [[5000*i+2000,5000*i+4900,chr(0x4e00+i)*6] for i in range(11)]
        self.wrong = [[a,b,'unrelated'] for a,b,_ in self.rows]
        self.heard = self.enterContext(patch.object(auto.sync,'analyze',return_value=(self.rows,[])))
        self.find = self.enterContext(patch.object(auto.songbook,'find',return_value=[
            ('wrong',self.wrong,None),('right',self.rows,None)]))
        self.enterContext(patch.object(production,'ask',side_effect=AssertionError('prompt')))
        self.host = production.Production()
        h = self.host
        h.t,h.tasks,h.cfg = self.t,[self.t],dict(output=str(self.folder),auto_services=True)
        h.busy=h.loading=False
        h.times=h.require_song=lambda:True
        h.worker=SimpleNamespace(isInterruptionRequested=lambda:False)
        h.run=lambda msg,work,done,**kw:done(work(lambda _:None))
        h.stage_change=self.t.update
        h.load=Mock()
        h.say=Mock()

    def choose(self,**kwargs):
        return self.auto.choose(self.t,lambda _:None,online=True,**kwargs)

    def test_choose_by_performance_analyze_once_and_keep_metadata(self):
        from songcut_desktop import agent_direction
        agent_direction.review_lyrics(self.host)
        self.assertEqual(self.heard.call_count,1)
        self.assertEqual(self.find.call_count,1)
        self.assertEqual(self.t['original'],'')
        self.assertIn('right',self.t['lyric_origin'])
        self.assertTrue(self.book.available(self.t))
        self.assertEqual(self.auto.c.subtitles(self.t['subtitle']),self.rows)
        resume=Mock()
        self.assertTrue(self.host.prepare_lyrics(resume))
        resume.assert_not_called()

    def test_existing_retimed_separately_and_reversible(self):
        self.host.sync_lyrics()
        original=self.t['subtitle']
        self.find.reset_mock()
        self.host.sync_lyrics()
        self.find.assert_not_called()
        self.assertNotEqual(original,self.t['subtitle'])
        self.assertEqual(original,self.book.restore(self.t)['subtitle'])
        self.assertTrue(Path(original).is_file())

    def test_whole_transcript_is_never_a_single_song_take(self):
        self.host.sync_lyrics()
        self.t['transcript']=self.t['subtitle']
        self.assertFalse(self.book.available(self.t))
        self.assertIsNone(self.book.confirmed(self.t,[self.t]))
        resume=Mock()
        self.assertFalse(self.host.prepare_lyrics(resume))
        resume.assert_called_once()
        self.assertNotEqual(self.t['subtitle'],self.t['transcript'])

    def test_mismatch_retries_second_provider_and_base_title(self):
        self.t['song']='Fixture (live)'
        def versions(t,netease_only):
            if netease_only and t['song']=='Fixture':return [('second',self.rows,None)]
            return [('other',self.wrong,None)]
        self.find.side_effect=versions
        match,_=self.choose()
        self.assertEqual(match.origin,'second')
        self.assertEqual(self.t['song'],'Fixture (live)')
        self.assertEqual(self.heard.call_count,1)

    def test_unmatched_resumes_with_recording_and_no_subtitle_file(self):
        self.find.return_value=[('wrong',self.wrong,None)]
        resume=Mock()
        self.host.prepare_lyrics(resume)
        resume.assert_called_once()
        self.assertTrue(self.book.recording_only(self.t))
        self.assertTrue(self.host.lyrics_pending)
        self.assertFalse(self.t['subtitle'])
        self.assertFalse(list(self.folder.rglob('*.srt')))

    def test_no_forced_cantonese_and_no_whisper_text_as_a_source(self):
        self.heard.return_value=(self.wrong,[])
        self.t['transcript_language']='yue'
        self.find.return_value=[('LRCLIB',self.rows,None)]
        match,why=self.choose()
        self.assertIsNone(match)
        self.heard.assert_called_once()
        self.assertEqual(self.heard.call_args.args[0]['transcript_language'],'auto')
        self.heard.reset_mock()
        self.find.return_value=[]
        self.assertIsNone(self.choose()[0])
        self.heard.assert_not_called()

    def test_failed_retiming_detaches_but_does_not_delete_old_captions(self):
        self.host.sync_lyrics()
        old=self.t['subtitle']
        self.heard.return_value=(self.wrong,[])
        self.host.sync_lyrics()
        self.assertTrue(self.book.recording_only(self.t))
        self.assertEqual(self.book.restore(self.t)['subtitle'],old)
        self.assertTrue(Path(old).is_file())
        self.assertFalse(self.t['auto_speech'])
        self.heard.return_value=(self.rows,[])
        self.host.sync_lyrics()
        self.assertEqual(self.t['video_mode'],self.auto.c.CONCERT)
        self.assertTrue(self.book.available(self.t))
        self.assertFalse(self.t['auto_speech'])
        self.assertEqual(self.book.restore(self.t)['subtitle'],old)

    def test_tentative_lines_not_misreported_as_zero_or_accepted(self):
        self.heard.return_value=(self.rows[:2],[])
        self.t['transcript_language']='yue'
        match,why=self.choose()
        self.assertIsNone(match)
        self.assertIn('找到 2 句线索',why)
        self.heard.assert_called_once()

    def test_new_lyrics_require_site_even_when_another_take_exists(self):
        self.host.sync_lyrics()
        saved=dict(self.t)
        self.host.tasks=[saved]
        self.t['subtitle']=''
        self.find.reset_mock()
        self.find.return_value=[]
        self.host.sync_lyrics()
        self.assertTrue(self.find.called)
        self.assertFalse(self.t['subtitle'])

    def test_reject_cancellation_and_stale_source(self):
        self.host.worker.isInterruptionRequested=lambda:True
        with self.assertRaisesRegex(ValueError,'停止'):self.host.sync_lyrics()
        self.host.worker.isInterruptionRequested=lambda:False
        def stale(msg,work,done,**kw):
            answer=work(lambda _:None)
            self.t['end']-=1
            done(answer)
        self.host.run=stale
        with self.assertRaisesRegex(ValueError,'变更'):self.host.sync_lyrics()
        self.assertFalse(list(self.folder.rglob('*.srt')))

    def test_ambiguous_versions_and_long_gaps(self):
        result=self.auto.sync.Result
        def fake(t,rows,*a,**kw):return result(rows,'',[],len(rows))
        with patch.object(self.auto.sync,'synchronize',side_effect=fake):
            match,why=self.choose()
            self.assertIsNone(match)
            self.assertIn('冲突',why)
        rows=self.rows*2
        rows=[(i*2600,i*2600+1000,s) for i,(_,_,s) in enumerate(rows)]
        self.assertFalse(self.auto.Match('x',result(rows,'',[2,3,4,5],18)).reliable(60000))
        self.assertTrue(self.auto.Match('x',result(rows,'',[2,3,7,9],18)).reliable(60000))
        self.assertFalse(self.auto.Match('x',result(rows,'',[],22,1)).reliable(60000))

    def test_batch_skip_only_for_unresolved_match(self):
        from songcut_desktop import planning,autocut
        h=SimpleNamespace(plan_step=SimpleNamespace(action='review_lyrics'),plan_cancelled=False,
            t=self.t,plan_state=lambda:({},[]),plan_unavailable='',reply='待核',plan_saved=False,
            lyrics_pending=True,automatic_plan=True,auto_batch=True,auto_queue=[1],
            lyric_skips=[],chat=Mock(),busy=True)
        with patch.object(autocut,'next_clip') as advance:
            self.assertTrue(planning.PlannerMixin.observe_plan(h,''))
            advance.assert_called_once_with(h)
            self.assertEqual(h.lyric_skips,['《Fixture》'])
            h.plan_cancelled=True
            self.assertFalse(planning.PlannerMixin.observe_plan(h,''))
            self.assertEqual(advance.call_count,1)
