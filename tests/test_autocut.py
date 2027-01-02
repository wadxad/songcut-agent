"""The automatic command must terminate, respect handoffs, and bound network use."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import time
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
        for tool in ["plan_video","review_lyrics","draw_board","sample","cover"]:
            self.assertEqual(step.action,tool)
            tools.remove(tool)
            if tool=="draw_board":ctx["缺图数"]=0
            if tool=="review_lyrics":ctx["已有单曲字幕"]=True
            if tool=="sample":ctx["已有小样"]=True
            step = loop.resume(step,{},ctx,tools=tools)
        self.assertEqual(step.action,"finish")
        self.assertTrue(step.done)

    def test_agent2_model_can_schedule_independent_jobs_only(self):
        for choice,expected in [('cover','cover'),('publish','sample'),('export','sample')]:
            choose=Mock(return_value=choice)
            loop=clip_loop(choose)
            step=loop.start('自动歌切',{'需要歌词':True},tools=['sample','review_lyrics','cover'])
            self.assertEqual(step.action,'review_lyrics')
            choose.assert_not_called()
            step=loop.resume(step,{},dict(已有单曲字幕=True),tools=['sample','cover'])
            self.assertEqual(step.action,expected)
            self.assertEqual(choose.call_args.args[0]['tools'],['sample','cover'])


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
        self.parts = [dict(start=n*200000,end=n*200000+180000,song="",reason="test") for n in range(3)]
        self.parts[2].update(song="手工歌名",song_edited=True,recognition="手动确认")
        for module, name, result in (
                (autocut.selection,"local_segments",self.parts),
                (polish.cut_review,"review",(self.parts,"")),
                (polish.ced_runtime,"analyze",([],"")),
                (autocut.song_evidence.audio_review,"available",False),
                (autocut.recognition,"fingerprint_tools",("node",None))):
            self.enterContext(patch.object(module,name,return_value=result))
        self.enterContext(patch.object(core,"WHISPER_MODEL",source.parent/"unavailable"))
        self.enterContext(patch.object(autocut.providers,"chat",side_effect=AssertionError("cloud")))
        self.ask = self.enterContext(patch.object(autocut,"ask",return_value=True))

    def test_auto_merge_without_manual_picker_and_undo(self):
        from songcut_desktop import polish
        for part in self.parts[:2]:
            part.update(song="同一次演唱",recognition="高把握 · 指纹命中 2 次",integrity="可能缺段")
        with patch.object(polish.ced_runtime,"analyze",return_value=([[.8,.9,.0]]*150,"")), \
                patch.object(polish,"choose_changes",side_effect=AssertionError("manual merge")), \
                patch.object(polish,"ask",return_value=True):
            self.auto.AutoRun(self.host).start()
            self.assertEqual(len(self.root["candidates"]),2)
            self.assertEqual(self.root["candidates"][0]["pieces"],[[0,180000],[200000,380000]])
            self.assertIn("自动合并",self.host.reply)
            polish.undo(self.host)
            self.assertEqual([s["start"] for s in self.root["candidates"]],[0,200000,400000])

    def test_service_body_405_pauses_only_fingerprint_and_keeps_recovery(self):
        r=self.auto.recognition
        response=Mock()
        response.read.return_value=b'{"code":405,"msg":"busy"}'
        with patch.object(r.ncm.urllib.request,'urlopen') as send:
            send.return_value.__enter__.return_value=response
            with self.assertRaises(r.ncm.RateLimited):r.ncm.match('fixture')
        def recover(root,targets,*args,**kwargs):
            self.assertEqual(len(targets),2)
            targets[1].update(song='核实曲目',recognition='高把握 · 已核实')
        with patch.object(r,'fingerprint',side_effect=r.ncm.RateLimited()) as fp, \
             patch.object(self.auto.song_evidence,'available',return_value=True), \
             patch.object(self.auto.song_evidence,'recover',side_effect=recover) as fallback, \
             patch.object(r.time,'sleep',side_effect=AssertionError('no retries')):
            self.auto.AutoRun(self.host).start()
        self.assertEqual(fp.call_count,1)
        fallback.assert_called_once()
        self.assertEqual(r.missed_numbers(self.root['candidates']),[1])
        self.assertIn('限流',self.host.reply)
        self.assertEqual(self.root['candidates'][2]['song'],'手工歌名')

    def test_fingerprint_cache_and_persistent_cooldown(self):
        r=self.auto.recognition
        src=self.root['source']
        hit=dict(song='作品',artist='甲')
        with patch.object(r.c,'CACHE',Path(src).parent),patch.object(r,'_cooldown_until',0), \
             patch.object(r,'_next_request',0),patch.object(r.time,'sleep') as wait, \
             patch.object(r,'_lookup',side_effect=[hit,r.ncm.RateLimited(),None,hit]) as send:
            self.assertEqual(r.fingerprint(src,0,None),hit)
            with self.assertRaises(r.ncm.RateLimited):r.fingerprint(src,12000,None)
            wait.assert_called_once()
            r._cooldown_until=0
            with self.assertRaises(r.ncm.RateLimited):r.fingerprint(src,24000,None)
            self.assertEqual(r.fingerprint(src,0,None),hit)
            self.assertEqual(send.call_count,2)
            resume=r._cooldown_until
            self.assertAlmostEqual(resume-time.time(),60,delta=1)
            with patch.object(r.time,'time',return_value=resume-1):
                with self.assertRaises(r.ncm.RateLimited):r.fingerprint(src,12000,None)
            self.assertEqual(send.call_count,2)
            with patch.object(r.time,'time',return_value=resume):
                self.assertIsNone(r.fingerprint(src,12000,None))
                self.assertEqual(r.fingerprint(src,12000,None),hit)
            self.assertEqual(send.call_count,4)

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

    def test_originals_after_fingerprints_without_transcript(self):
        self.host.cfg['auto_services']=True
        def response(cfg,prompt,rows,*,thinking):
            self.assertTrue(thinking)
            self.assertEqual([v['song'] for v in rows],['甲','乙','手工歌名'])
            self.assertEqual(rows[0]['versions'],['翻唱者'])
            self.assertTrue(all(set(r)=={'id','song','versions'} for r in rows))
            return dict(songs=[dict(r,original='歌手'+r['song'],version_type='翻唱' if r['versions'] else '无版本线索',
                               version_composer='作曲甲',original_composer='作曲甲') for r in rows])
        with patch.object(self.auto,'deep_enabled',return_value=True), \
             patch.object(self.auto.song_evidence,'deep_ready',return_value=True), \
             patch.object(self.auto.providers,'chat',side_effect=response) as chat, \
             patch.object(self.auto.recognition,'fingerprint',side_effect=lambda _,point,tools:
                          dict(song='甲' if point<200000 else '乙',artist='翻唱者')):
            self.auto.AutoRun(self.host).start()
            chat.assert_called_once()
        self.assertEqual([p.get('original') for p in self.root['candidates']],['歌手甲','歌手乙','歌手手工歌名'])
        self.assertTrue(self.auto.awaiting_pick(self.root))
        self.ask.assert_not_called()

    def test_outage_recovery_retries_in_place_and_keeps_order(self):
        r=self.auto.recognition
        self.root.update(duration=8200000,end=8200000)
        self.parts[:]=[dict(start=i*200000,end=i*200000+192200,song='',reason='test') for i in range(40)]
        self.parts[31].update(song='手填',song_edited=True,recognition='手动确认')
        self.host.checked_spans.add((6400000,6592200))
        seen=set()
        def match(source,at,tools):
            n=at//200000+1
            self.assertNotIn(n,(32,33))
            if n in (24,25) and n not in seen:
                seen.add(n)
                raise TimeoutError()
            return dict(song=f'作品{n}',artist='')
        with patch.object(r,'fingerprint',side_effect=match) as fp, \
             patch.object(self.auto.song_evidence,'available',return_value=True), \
             patch.object(r.time,'sleep') as wait, \
             patch.object(self.auto.song_evidence,'recover',side_effect=AssertionError('no fallback')):
            self.auto.AutoRun(self.host).start()
        parts=self.root['candidates']
        self.assertEqual(len(parts),40)
        self.assertEqual(wait.call_count,6)
        for n in (24,25):
            calls=[call.args[1] for call in fp.call_args_list if call.args[1]//200000+1==n]
            self.assertEqual(calls[0],calls[1])
            self.assertEqual(parts[n-1]['probe_log'][0]['retries'],1)
            self.assertEqual(parts[n-1]['probe_count'],2)
        self.assertEqual(parts[35]['song'],'作品36')
        self.assertEqual([v['at'] for v in parts[35]['probe_log']],r.performance_starts(self.parts[35])[:2])
        self.assertEqual(parts[39]['song'],'作品40')
        self.assertEqual(parts[31]['song'],'手填')
        self.assertIn('指纹识曲已恢复',self.host.reply)
        self.assertNotIn('指纹未查完',self.host.reply)
        probes=sorted({call.args[1] for call in fp.call_args_list})
        self.assertTrue(all(b-a>=12000 for a,b in zip(probes,probes[1:])))
        self.assertTrue(all(s.get('probe_count',0)<=5 for s in parts))

    def test_outage_retries_each_song_independently_and_reports_unfinished(self):
        from songcut_desktop import chat_report
        r=self.auto.recognition
        self.parts[2].update(song='',song_edited=False,recognition='待核')
        with patch.object(r,'fingerprint',side_effect=TimeoutError()) as fp,patch.object(r.time,'sleep') as wait:
            self.auto.AutoRun(self.host).start()
        self.assertEqual(fp.call_count,12)
        self.assertEqual(wait.call_count,78)
        self.assertEqual(len({c.args[1] for c in fp.call_args_list}),3)
        first=self.root['candidates'][0]
        self.assertEqual(first['probe_count'],1)
        self.assertEqual(first['probe_log'][0]['retries'],3)
        self.assertIn('已重试 3 次',self.host.reply)
        self.assertEqual(r.missed_numbers(self.root['candidates']),[1,2,3])
        self.assertIn('补查漏识',chat_report.report(self.host.reply).markdown)
        self.assertFalse(any(s['song'] for s in self.root['candidates']))

    def test_middle_song_exhaustion_does_not_stop_later_songs_or_trigger_fallback(self):
        r=self.auto.recognition
        self.parts[2].update(song='',song_edited=False,recognition='待核')
        seen=[]
        def match(_,at,tools):
            n=at//200000+1
            seen.append(n)
            if n==2 or (n==3 and seen.count(n)<=3):raise TimeoutError()
            return dict(song=f'作品{n}',artist='')
        with patch.object(r,'fingerprint',side_effect=match),patch.object(r.time,'sleep'), \
             patch.object(self.auto.song_evidence,'available',return_value=True), \
             patch.object(self.auto.song_evidence,'recover',side_effect=AssertionError('no fallback')):
            self.auto.AutoRun(self.host).start()
        parts=self.root['candidates']
        self.assertEqual(seen,[1,1]+[2]*4+[3]*5)
        self.assertEqual([s['song'] for s in parts],['作品1','','作品3'])
        self.assertEqual(r.missed_numbers(parts),[2])
        self.assertIn('跳过此曲',self.host.reply)
        self.assertEqual(parts[1]['probe_note'],r.SKIPPED)
        self.assertEqual(parts[2]['probe_log'][0]['retries'],3)
        with patch.object(r,'fingerprint',return_value=dict(song='补回',artist='')) as fp:
            self.auto.AutoRun(self.host).start()
        self.assertTrue(all(200000<=v.args[1]<380000 for v in fp.call_args_list))
        self.assertEqual(self.root['candidates'][1]['song'],'补回')
        self.assertFalse(r.missed_numbers(self.root['candidates']))

    def test_retry_pass_skips_only_exhausted_song(self):
        r=self.auto.recognition
        times=[[],[]]
        def match(_,at,tools):
            index=at//200000
            times[index].append(at)
            if len(times[index])<=3:return None
            if not index:raise ValueError('服务异常')
            return dict(song='后续曲目',artist='')
        with patch.object(r,'fingerprint',side_effect=match),patch.object(r.time,'sleep'):
            self.auto.AutoRun(self.host).start()
        self.assertEqual([len(points) for points in times],[7,5])
        self.assertEqual(len(set(times[0][3:])),1)
        self.assertEqual(self.root['candidates'][1]['song'],'后续曲目')
        self.assertEqual(r.missed_numbers(self.root['candidates']),[1])

    def test_third_retry_success_counts_once_and_next_probe_has_fresh_budget(self):
        r=self.auto.recognition
        self.parts[:]=self.parts[:1]
        events=[]
        def match(_,at,tools):
            events.append(at)
            if events.count(at)<=3:raise ValueError('指纹服务异常')
            return dict(song='作品',artist='')
        with patch.object(r,'fingerprint',side_effect=match),patch.object(r.time,'sleep') as wait:
            self.auto.AutoRun(self.host).start()
        part,=self.root['candidates']
        self.assertEqual(events,[part['probe_log'][0]['at']]*4+[part['probe_log'][1]['at']]*4)
        self.assertEqual(wait.call_count,52)
        self.assertEqual(part['probe_count'],2)
        self.assertEqual(len(part['matches']),2)
        self.assertEqual(part['song'],'作品')
        self.assertTrue(all(p['retries']==3 for p in part['probe_log']))

    def test_supplementary_pass_retries_before_moving_on(self):
        r=self.auto.recognition
        self.parts[:]=self.parts[:1]
        with patch.object(r,'fingerprint',side_effect=[None,None,None,TimeoutError(),
                  dict(song='作品',artist=''),dict(song='作品',artist='')]) as fp, \
             patch.object(r.time,'sleep') as wait:
            self.auto.AutoRun(self.host).start()
        self.assertEqual(fp.call_args_list[3],fp.call_args_list[4])
        self.assertEqual(wait.call_count,3)
        self.assertEqual(self.root['candidates'][0]['probe_count'],5)
        self.assertEqual(self.root['candidates'][0]['song'],'作品')

    def test_no_evidence_remains_pending_and_capped(self):
        with patch.object(self.auto.recognition,"fingerprint",return_value=None) as network:
            self.auto.AutoRun(self.host).start()
        self.assertLessEqual(network.call_count,10)
        self.assertGreater(network.call_count,6)
        self.assertEqual(self.root["candidates"][0]["song"],"")
        self.assertIn("待核歌名",self.host.reply)
        from songcut_desktop.chat_report import report
        summary=report(self.host.reply)
        self.assertIn("01、02",summary.markdown)
        self.assertIn("自动歌切完成",summary.markdown)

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
        with patch.object(self.auto.song_evidence.audio_review,"available",return_value=True), \
                patch.object(self.auto.song_evidence.audio_review,"identify_title") as listen, \
                patch.object(self.auto.recognition,"fingerprint") as network:
            self.auto.AutoRun(self.host).start()
        listen.assert_not_called()
        network.assert_not_called()
        self.assertEqual(len(self.root["candidates"]),3)
        self.assertTrue(self.host.show_candidates)

    def test_auto_history_before_remote_and_fallback_once(self):
        evidence=self.auto.song_evidence
        with patch.object(evidence,'confirmed_titles',return_value=[(0,180000,'旧项目手填')]), \
             patch.object(evidence,'available',return_value=True), \
             patch.object(evidence,'recover') as recover, \
             patch.object(self.auto.recognition,'fingerprint',return_value=None) as probe:
            self.auto.AutoRun(self.host).start()
        self.assertEqual(self.root['candidates'][0]['song'],'旧项目手填')
        self.assertEqual(self.root['candidates'][0]['title_source'],'history')
        self.assertTrue(all(200000<=v.args[1]<380000 for v in probe.call_args_list))
        recover.assert_called_once()
        self.assertEqual([s['start'] for s in recover.call_args.args[1]],[200000])

    def test_cancel_skips_all_extra_services(self):
        self.ask.return_value=False
        evidence=self.auto.song_evidence
        with patch.object(evidence,'available',return_value=True), \
             patch.object(evidence,'recover',side_effect=AssertionError("cloud")), \
             patch.object(self.auto.recognition,'fingerprint',side_effect=AssertionError('network')):
            self.auto.AutoRun(self.host).start()
        self.assertIn('24 秒',self.ask.call_args.args[2])

    def test_preapproved_services_identify_without_review_save_and_stop_for_selection(self):
        self.host.cfg['auto_services']=True
        self.root['candidates']=[dict(s) for s in self.parts]
        self.ask.side_effect=AssertionError('unexpected service or save prompt')
        with patch.object(self.auto.song_evidence.audio_review,"available",return_value=True), \
             patch.object(self.auto.song_evidence.audio_review,"identify_title") as listen, \
             patch.object(self.auto.polish,"ask",side_effect=AssertionError("batch prompt")), \
             patch.object(self.auto.recognition,"fingerprint",return_value=dict(song="识曲",artist="")) as fp:
            self.auto.AutoRun(self.host).start()
        self.assertTrue(fp.called)
        listen.assert_not_called()
        self.assertFalse(self.root.get("audio_notes"))
        self.assertEqual(self.root['candidates'][0]['song'],'识曲')
        self.assertTrue(self.auto.awaiting_pick(self.root))
        self.assertEqual(self.root['quality_undo']['candidates'][0]['song'],'')
        self.host.picker_step.assert_called_once()
        self.ask.assert_not_called()

    def test_command_matching_is_exact(self):
        from songcut_desktop import agent
        for command in ("自动歌切","请帮我自动切歌！","一键歌切"):
            self.assertEqual(agent.parse(command),("autocut",None))
        for command in ("不要自动歌切","可以自动歌切吗？"):
            self.assertIsNone(agent.parse(command))
        self.assertEqual(agent.parse("自动选曲"),("scan",None))
        for text in ("做已建项目歌切","请帮我批量做已建项目歌切！","批量歌切","把已建的项目都做成歌切"):
            self.assertEqual(agent.parse(text),("cut_projects",None))
        for text in ("不要做已建项目歌切","能不能做已建项目歌切？","只做03已建项目歌切"):
            self.assertNotEqual(agent.parse(text),("cut_projects",None))

    def test_single_ina_interval_two_titles_and_undo(self):
        self.parts[:]=[dict(start=10000,end=450000,song="",origin="INA 音乐分段",reason="",
                            speech=[[219000,221000]])]
        def hit(source,at,tools):
            return dict(song="第一首" if at<220000 else "第二首",artist="")
        with patch.object(self.auto.recognition,"fingerprint",side_effect=hit) as fp:
            run=self.auto.AutoRun(self.host)
            run.pauses=[(218000,222000)]
            run.start()
        self.assertLessEqual(fp.call_count,5)
        parts=self.root["candidates"]
        self.assertEqual([p["song"] for p in parts],["第一首","第二首"])
        self.assertEqual([p["speech"] for p in parts],[[[219000,220000]],[[220000,221000]]])
        self.assertEqual(parts[0]["end"],parts[1]["start"])
        self.assertTrue(all(self.auto.recognition.title_verified(s) for s in parts))
        for s in parts:
            self.assertEqual((s['integrity'],s['talk']),('待核','待核'))
            self.assertIn('结构 待核',self.auto.selection.describe(s))
        self.assertIn("自动拆分",self.host.reply)
        with patch.object(self.auto.polish,"ask",return_value=True):
            self.auto.polish.undo(self.host)
        self.assertEqual(len(self.root["candidates"]),1)

    def test_same_song_versions_and_intermixed_titles_do_not_split(self):
        for names in (["晴天","晴天","晴天 (Live)","晴天（Cover X）"],
                      ["甲","乙","甲","乙"],["甲","乙"]):
            part=dict(start=0,end=360000,matches=[dict(song=s,at=i*80000) for i,s in enumerate(names)])
            self.assertIsNone(self.auto.recognition.different_songs(part))

    def test_single_dissent_and_pause_cannot_split_a_song(self):
        part=dict(start=0,end=400000,matches=[dict(song=s,at=t) for t,s in
                  [(40000,'甲'),(120000,'甲'),(260000,'乙')]])
        self.assertIsNone(self.auto.split_performance(part,'',[(180000,190000)],[]))
        part['matches'].append(dict(song='乙',at=335000))
        self.assertIsNone(self.auto.split_performance(part,'',[(124000,128000)],[]))

    def test_auto_disagreement_reuses_first_pass_and_checks_outlier(self):
        self.parts[:]=[dict(start=0,end=360000,song='',reason='')]
        # Early, late, then a lone disagreement in the middle.
        with patch.object(self.auto.recognition,'fingerprint',side_effect=[
                dict(song=s,artist='') if s else None for s in ['甲',None,'乙','甲','甲','甲','甲']]) as fp:
            self.auto.AutoRun(self.host).start()
        self.assertEqual(fp.call_count,7)
        part,=self.root['candidates']
        self.assertEqual(part['song'],'甲')
        self.assertEqual(part['probe_count'],7)
        self.assertIn('疑似误识',part['title_detail'])

    def test_two_titles_continuous_transition_and_no_false_midpoint(self):
        part=dict(start=0,end=400000,matches=[dict(song=s,at=t) for t,s in
                  [(40000,"甲"),(120000,"甲"),(260000,"乙"),(330000,"乙")]])
        with patch.object(self.auto.cut_review,"sound_change",return_value=None):
            self.assertIsNone(self.auto.split_performance(part,"",[],[]))
        with patch.object(self.auto.cut_review,"sound_change",return_value=211500):
            left,right=self.auto.split_performance(part,"",[],[])
            self.assertEqual(left['end'],211500)
            self.assertEqual(right['start'],211500)

    def test_checked_candidate_keeps_its_original_boundaries(self):
        self.parts[:]=[dict(start=0,end=400000,song="",reason="",speech=[[180000,185000]],
                            matches=[dict(song=s,at=t) for t,s in
                                     [(40000,"甲"),(120000,"甲"),(260000,"乙"),(330000,"乙")]])]
        self.host.checked_spans.add((0,400000))
        with patch.object(self.auto.recognition,"fingerprint",side_effect=AssertionError("network")):
            self.auto.AutoRun(self.host).start()
        self.assertEqual(len(self.root['candidates']),1)
        self.assertEqual(self.host.retry_picks,[1])
