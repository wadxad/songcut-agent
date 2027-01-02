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
        self.real_analyze=auto.sync.analyze
        self.heard = self.enterContext(patch.object(auto.sync,'analyze',return_value=(self.rows,[])))
        self.real_find = self.book.find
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

    def test_verified_title_rechecks_missing_duet_credit_and_caption_signature(self):
        from songcut_desktop import song_evidence as e
        self.enterContext(patch('songcut_desktop.original_credit.search',return_value=({},'无原版署名')))
        self.t.update(suggested=dict(song='Fixture',recognition='高把握',matches=[
            dict(song='Fixture',artist='Singer A / Singer B')]))
        self.find.return_value=[('网易云音乐 · Singer A、Singer B',self.rows,None)]
        response=dict(songs=[dict(id=0,song='Fixture',original='Singer B、Singer A',version_type='原版')])
        with patch.object(e,'deep_ready',return_value=True),patch.object(e.providers,'chat',return_value=response) as chat:
            self.host.sync_lyrics()
            self.assertEqual(self.t['original'],'Singer B、Singer A')
            self.assertEqual(self.t['original_source'],'AI 待核')
            self.assertTrue(self.book.available(self.t))
            self.assertEqual(self.t['lyric_key'],self.book.signature(self.t))
            self.assertEqual(chat.call_args.args[2],[dict(id=0,song='Fixture',versions=['Singer A、Singer B'])])
            self.host.sync_lyrics()
            chat.assert_called_once()

    def test_credit_fallback_never_blindly_copies_a_version_artist(self):
        from songcut_desktop import song_evidence as e
        part=dict(song='Fixture',recognition='高把握',matches=[dict(song='Fixture',artist='Cover')])
        t=dict(self.t,suggested=part)
        with patch.object(e,'deep_ready',return_value=True),patch.object(e.providers,'chat',return_value={'songs':[]}) as chat:
            for changes in (dict(original='已确认'),dict(original_edited=True),dict(video='done'),
                            dict(check={'ok':True}),dict(song='新歌'),dict(locked=True),dict(original_url='proof')):
                self.assertFalse(e.credit_from_take(dict(t,**changes),'LRCLIB · Cover',{},lambda _:None))
            self.assertFalse(e.credit_from_take(t,'网易云音乐 · Other',{},lambda _:None))
            chat.assert_not_called()
            self.assertFalse(e.credit_from_take(t,'LRCLIB · Cover',{},lambda _:None))
            chat.assert_called_once()
            self.assertFalse(t['original'])
            self.assertNotIn('original',part)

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

    def test_homophones_recover_scattered_lines_without_rewriting_subtitles(self):
        # 21/34 exact anchors. The extra syllables only count near the local clock.
        from songcut_desktop import lyric_evidence as evidence
        rows=[]
        heard=[]
        missing={2,4,6,8,10,12,14,16,18,20,22,24,26}
        for i in range(34):
            a=4500*i+2000
            text='今天下班坐地铁' if i in missing else f'模拟播报编号{i}结束'
            rows.append([a,a+3400,text])
            heard.append([a+600,a+4000,'今田夏班做地帖' if i in missing else text])
        self.assertEqual(len(self.auto.sync.anchors(rows,heard)),21)
        self.t['end']=156000
        self.heard.return_value=heard,[(a,b) for a,b,_ in heard]
        self.find.return_value=[('site',rows,None)]
        match,why=self.choose()
        self.assertFalse(why)
        self.assertEqual(match.result.matched,34)
        self.assertIn('读音与原字',match.result.detail)
        self.assertEqual(match.result.rows[2][2],rows[2][2])
        self.assertEqual(match.result.rows[2][0],heard[2][0])
        a,b,text=rows[2]
        self.assertIsNone(evidence.match_line(text,heard,a+3500,b+3500,[]))
        self.assertIsNone(evidence.match_line(text,heard,a+600,b+600,[(10,600)]))
        self.assertIsNone(evidence.match_line(text,[[a,b,'金田夏斑做帝帖']],a,b,[]))

    def test_repeat_requires_local_text_and_voice_and_unique_peak(self):
        import numpy as np
        from songcut_desktop import lyric_evidence as evidence
        rng=np.random.default_rng(912)
        features=rng.normal(size=(6200,16))
        features/=np.linalg.norm(features,axis=1,keepdims=True)
        features[3710:4130]=features[700:1120]
        self.assertEqual(evidence.repeat_offset(features,7000,37000),30100)
        self.assertIsNone(evidence.repeat_offset(np.zeros_like(features),7000,37000))
        rows=[list(r) for r in self.rows]
        rows[1][2]=rows[7][2]='今天下班坐地铁'
        points={i:a for i,(a,b,_) in enumerate(rows) if i!=7}
        heard=[[37100,39800,'今天下班做测试']]
        def run(words,spans):
            return evidence.supplement(rows,points,words,spans,60000,None,lambda:features)[0]
        self.assertEqual(run(heard,[(37000,40500)]),{7:37100})
        self.assertFalse(run([],[(37000,40500)]))
        self.assertFalse(run(heard,[]))
        features[3620:4130]=0
        self.assertFalse(run(heard,[(37000,40500)]))
        features[:]=1.0
        self.assertIsNone(evidence.repeat_offset(features,7000,37000))

    def test_cross_edition_timing_needs_adjacent_unique_words_and_local_agreement(self):
        from songcut_desktop import lyric_evidence as ev
        rows=[[5000*i+1000,5000*i+6000,chr(0x4e00+i)*8] for i in range(10)]
        other=[list(r) for r in rows]
        other[3][0]+=1750
        prior={}
        self.assertIs(ev.edition_intervals(other,[],prior),other)
        heard=[[a+300,b+300,s] for a,b,s in other]
        timed=ev.edition_intervals(rows,heard,prior)
        self.assertEqual(timed[3][0],other[3][0])
        self.assertEqual(timed[2][1],timed[3][0])
        self.assertEqual(rows[3][0],16000)
        self.assertEqual([r[2] for r in timed],[r[2] for r in rows])
        self.assertIs(ev.edition_intervals(rows,heard[:3],prior),rows)
        rows[9][2]=rows[3][2]
        self.assertIs(ev.edition_intervals(rows,heard,prior),rows)

    @unittest.skipUnless(find_spec("ToJyutping"),"optional Cantonese dictionary")
    def test_cantonese_fragments_require_voice_and_literal_evidence(self):
        from songcut_desktop import lyric_evidence as ev
        rows=[[5000*i+1000,5000*i+5000,chr(0x4e00+i)*8] for i in range(12)]
        rows[2][2]='今天我要搭車去公司上班'
        keys=ev.readings(rows[2][2])
        self.assertEqual(keys[5],ev.readings('车')[0])
        points={j:rows[j][0] for j in (0,1,4,6,8,10,11)}
        def heard(text):
            return [(11000+i*290,11290+i*290,ch) for i,ch in enumerate(text)]
        speech=heard('今添我要搭車去公思上班')
        spans=[(11000,14200)]
        self.assertEqual(ev.check_readings(rows,points,spans,speech,speech,60000),{2:11000})
        self.assertFalse(ev.check_readings(rows,points,[(30000,50000)],speech,speech,60000))
        self.assertFalse(ev.check_readings(rows,{},spans,speech,speech,60000))
        self.assertFalse(ev.check_readings(rows,{**points,4:34000,6:35000},spans,speech,speech,60000))
        unrelated=heard('请阅读下方的操作指南')
        self.assertFalse(ev.check_readings(rows,points,spans,unrelated,unrelated,60000))
        with patch.object(ev,'readings',return_value=keys):
            self.assertIsNone(ev.fragment('12345678901',keys,speech,11000,15000))

    def test_short_dense_mistakes_are_rechecked_in_a_local_window(self):
        from songcut_desktop import lyric_evidence as evidence
        rows=[list(r) for r in self.rows]
        rows[3][2]='请核对设备编号'
        rows[4][2]='维修进度已经更新'
        words=[[a,b,'完全不相干的内容'] for a,b,_ in rows]
        points={i:a for i,(a,_,_) in enumerate(rows) if i not in (3,4)}
        read=Mock(return_value=rows[3:5])
        found,methods=evidence.supplement(rows,points,words,[],60000,read,None)
        self.assertEqual(found,{3:17000,4:22000})
        self.assertEqual(methods,{'局部复听':2})
        self.assertEqual(read.call_count,1)
        self.assertFalse(evidence.supplement(rows,{},words,[],60000,read,None)[0])
        self.assertIsNone(evidence.window(rows,{1:7000,2:12000,5:30500,6:35500},3,60000))

    def test_local_voice_cache_and_failure_without_demucs(self):
        from songcut_desktop import accompaniment as mdx
        sync=self.auto.sync
        with patch.object(sync.sound,'SEPARATOR',self.folder/'missing'), \
                patch.object(sync.c,'CACHE',self.folder),patch.object(sync.c,'local_model',return_value=('x','y')), \
                patch.object(sync.sound,'ff',side_effect=ValueError('无录音')), \
                patch.object(mdx,'prepare',return_value=self.path) as prepare, \
                patch.object(sync,'mdx_phrases',return_value=[[2500,5600]]) as separate:
            for _ in range(2):
                self.assertEqual(self.real_analyze(self.t,60000,lambda _:None,True),([],[[2500,5600]]))
            separate.assert_called_once()
            self.assertFalse(prepare.call_args.args[1])
            self.t['start']=100
            separate.side_effect=RuntimeError('分离失败')
            self.assertEqual(self.real_analyze(self.t,59900,lambda _:None,True),([],[]))
            separate.side_effect=ValueError('已停止')
            with self.assertRaisesRegex(ValueError,'已停止'):
                self.real_analyze(self.t,59900,lambda _:None,True)

    def test_tentative_lines_not_misreported_as_zero_or_accepted(self):
        self.heard.return_value=(self.rows[:2],[])
        self.t['transcript_language']='yue'
        match,why=self.choose()
        self.assertIsNone(match)
        self.assertIn('找到 2 句线索',why)
        self.heard.assert_called_once()

    def test_credit_metadata_does_not_count_as_singing(self):
        lrc='\n'.join(['[00:00.20]钢琴 : Someone','[00:01.13]Vocal Editing: Singer',
                      '[00:02.00]配唱制作人：测试','[00:02.00]第一行',
                      '[00:06.00]第二行','[00:09.00]第三行','[00:11.00]OP: Label',
                      '[00:13.00]版权运营方：公司','[00:15.00]总监制：测试'])
        with patch.object(self.book,'netease_candidates',return_value=[dict(syncedLyrics=lrc)]):
            versions=self.real_find(self.t,netease_only=True)
        self.assertEqual(versions[0][1],[[2000,6000,'第一行'],[6000,9000,'第二行'],[9000,11000,'第三行']])

    def test_missing_verse_rechecked_using_local_audio_only(self):
        self.t.update(start=120000,end=180000)
        self.heard.return_value=(self.rows[:2]+self.rows[7:],[])
        self.find.return_value=[('site',self.rows,None)]
        starts=[]
        def extract(args):
            starts.append(round(float(args[1])*1000))
        def decode(model,wave,path,progress,language):
            import json
            self.assertEqual(language,'auto')
            offset=starts[-1]-self.t['start']
            path.write_text(json.dumps([[a-offset,b-offset,text+'。'] for a,b,text in self.rows
                                         if offset<=a<b<=offset+16000]),encoding='utf8')
        with patch.object(self.auto.c,'local_model',return_value=('local','model')), \
                patch.object(self.auto.sync.sound,'ff',side_effect=extract), \
                patch.object(self.auto.c,'run_whisper',side_effect=decode):
            match,why=self.choose()
        self.assertEqual(starts,[131000,147000])
        self.assertFalse(why)
        self.assertEqual(match.result.rows,self.rows)
        self.assertIn('短段补查',match.result.detail)

    def test_acoustic_consensus_requires_independent_lines_and_retains_review(self):
        import numpy as np
        sync=self.auto.sync
        samples=np.zeros(60*8000,dtype='f')
        points={i:a-700 for i,(a,b,_) in enumerate(self.rows) if i!=5}
        for a,b,_ in self.rows:
            samples[a*8:(a+900)*8]=.25
        onsets=sync.attacks(samples)
        r=sync.adjust(self.rows,60000,points,onsets=onsets)
        self.assertEqual(r.matched,10)
        self.assertEqual(r.review,[5])
        self.assertTrue(all(abs(x[0]-y[0])<250 for x,y in zip(r.rows,self.rows)))
        self.assertFalse(sync.acoustic_fit(self.rows,points,onsets[:2]))
        self.assertFalse(sync.acoustic_fit(self.wrong,points,onsets))
        self.assertFalse(sync.attacks(np.zeros(8000)))
        self.assertFalse(sync.adjust(self.rows,60000,{},onsets=onsets).ready)

    def test_unresolved_gap_explains_rejection(self):
        self.heard.return_value=(self.rows[:3]+self.rows[7:],[])
        with patch.object(self.auto.sync,'gap_reader',return_value=lambda a,b:[]):
            match,why=self.choose()
        self.assertIsNone(match)
        self.assertIn('连续 4 句',why)

    def test_gap_rejects_unstable_clock_wrong_text_and_dense_speech(self):
        recover=self.auto.sync.recover_gaps
        words=self.rows[:2]+self.rows[7:]
        points=self.auto.sync.anchors(self.rows,words)
        read=Mock(return_value=self.wrong)
        self.assertFalse(recover(self.rows,{**points,7:65000},words,60000,read))
        self.assertFalse(recover(self.rows,points,self.wrong,60000,read))
        read.assert_not_called()
        self.assertFalse(recover(self.rows,points,words,60000,read))
        self.assertTrue(read.called)
        read.return_value=[[a+4000,b+4000,z] for a,b,z in self.rows]
        self.assertFalse(recover(self.rows,points,words,60000,read))

    def test_retry_is_bounded_shared_and_cancellable(self):
        with patch.object(self.auto.c,'local_model',return_value=('local','model')), \
                patch.object(self.auto.sync.sound,'ff',side_effect=ValueError('工具不可用')) as extract:
            read=self.auto.sync.gap_reader(self.t,lambda _:None)
            for i in [0,0,1,2,3,4,5]:
                self.assertEqual(read(i*5000,i*5000+16000),[])
            self.assertEqual(extract.call_count,4)
            extract.side_effect=ValueError('已停止')
            with self.assertRaisesRegex(ValueError,'已停止'):
                self.auto.sync.gap_reader(self.t,lambda _:None)(0,16000)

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
