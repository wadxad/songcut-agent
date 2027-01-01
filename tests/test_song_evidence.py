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
    def test_title_response_is_bounded(self):
        def stream(value):
            delta={"content":json.dumps(value)}
            yield 'data: '+json.dumps(dict(choices=[dict(delta=delta,finish_reason='stop')]))
        answer={'song':'演示曲'}
        self.assertEqual(listening.read_title(stream(answer),20000),answer)
        with self.assertRaises(ValueError):
            listening.read_title(stream(answer),24001)
        for bad in ({'song':'甲','action':'publish'}, {'song':'x'*81}, {'song':123}):
            with self.assertRaises(ValueError):
                listening.read_title(stream(bad),20000)
        request=listening.title_request(b'abc')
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

    def test_credits_ignore_ambiguous_mismatched_and_protected_results(self):
        e=self.e
        parts=[dict(self.s,song=str(i),recognition='高把握') for i in range(10)]
        parts[4].update(original_edited=True)
        parts[5].update(original='已有')
        parts[6].update(locked=True)
        parts[7].update(matches=[dict(song='不同作品')])
        parts[8].update(recognition='待核')
        parts[9].update(original_url='proof')
        response=dict(songs=[dict(id=i,song=str(i),original='歌手甲',version_type='原版') for i in range(4)])
        response['songs'][0]['song']='另一首'
        response['songs'].append(response['songs'][1])
        response['songs'][2].update(version_type='翻唱',version_composer='甲',original_composer='乙')
        with patch.object(e,'deep_ready',return_value=True),patch.object(e.providers,'chat',return_value=response) as chat:
            e.fill_credits(parts,{},lambda _:None,[])
            self.assertEqual(len(chat.call_args.args[2]),4)
        self.assertEqual([i for i,p in enumerate(parts) if p.get('original')],[3,5])
        self.assertEqual(parts[5]['original'],'已有')
        self.assertEqual(parts[3]['original_source'],'AI 待核')

    def test_catalog_cover_links_to_original_and_preserves_render_clock(self):
        from songcut_desktop import original_credit as oc, songbook as sb
        e=self.e
        song='测试歌曲'
        original=dict(id=17,name=song,artists=[dict(name='甲'),dict(name='乙')],originCoverType=1)
        cover=dict(id=18,name=song,artists=[dict(name='翻唱者')],originCoverType=2,
                   originSongSimpleData=dict(songId=17,name=song,artists=original['artists']))
        replies=[dict(result=dict(songs=[cover,original])),dict(songs=[cover,original])]
        part=dict(self.s,song=song,recognition='高把握',matches=[dict(song=song,artist='乙 / 甲')])
        sub=self.folder/'fixture.srt'
        sub.write_text('fixture')
        t=e.c.task(kind='clip',song=song,parent_id=self.root['id'],identity=self.root['identity'],
                   suggested=part,subtitle=str(sub),lyric_stamp=e.c.stamp(sub),video='saved.mkv',
                   lyric_origin='网易云音乐 · 翻唱者 · 自动校准')
        t.update(lyric_key=sb.signature(t))
        root=dict(self.root,candidates=[dict(part)])
        with patch.object(sb,'netease_json',side_effect=replies*3),patch.object(e,'deep_ready',return_value=True), \
                patch.object(e.providers,'chat',side_effect=AssertionError('paid')):
            fields,_=oc.lookup(t,{},lambda _:None)
            self.assertEqual(fields['original'],'甲、乙')
            self.assertTrue(fields['original_url'].endswith('id=17'))
            cfg=dict(auto_services=True)
            self.assertEqual(e.credit_from_take(dict(t,video=''),'网易云音乐 · 翻唱者',cfg,lambda _:None),fields)
            batch=dict(part)
            e.fill_credits([batch],cfg,lambda _:None,[])
            self.assertEqual(batch['original'],fields['original'])
        staged=oc.changes(t,[root,t],fields)
        self.assertEqual(len(staged),2)
        updated=staged[0][1]
        self.assertTrue(sb.available(updated))
        self.assertEqual(updated['video'],t['video'])
        self.assertEqual(updated['suggested']['original'],'甲、乙')
        self.assertEqual(staged[1][1]['candidates'][0]['original'],'甲、乙')
        self.assertNotIn('original',part)
        for key in ('original_edited','locked','check','bv','draft_attempt'):
            self.assertFalse(oc.changes(dict(t,**{key:True}),[],fields))
        root['candidates'][0].update(original_edited=True)
        self.assertEqual(len(oc.changes(t,[root],fields)),1)

    def test_catalog_rejects_unrelated_versions_and_honors_cancellation(self):
        from songcut_desktop import original_credit as oc, songbook as sb
        original=dict(id=1,name='测试',artists=[dict(name='甲')],originCoverType=1)
        for other in [dict(original,id=2,artists=[dict(name='乙')]),
                      dict(original,id=2,originCoverType=0),
                      dict(original,id=2,originCoverType=2,originSongSimpleData=dict(songId=1,name='异名',artists=original['artists']))]:
            rows=[original,other] if other['originCoverType']==1 else [other]
            with patch.object(sb,'netease_json',side_effect=[dict(result=dict(songs=rows)),dict(songs=rows)]):
                self.assertFalse(oc.search('测试',[],lambda _:None)[0])
        with patch.object(sb,'netease_json',side_effect=ValueError('已停止')):
            with self.assertRaisesRegex(ValueError,'已停止'):
                oc.search('测试',[],lambda _:None)

    def test_credit_failure_and_cancellation(self):
        e=self.e
        parts=[dict(self.s,song='待查',recognition='高把握')]
        issues=[]
        with patch.object(e,'deep_ready',return_value=True),patch.object(e.providers,'chat',side_effect=ValueError('异常')):
            e.fill_credits(parts,{},lambda _:None,issues)
            self.assertIn('原唱查询失败',issues[0])
            self.assertEqual(parts[0]['song'],'待查')
        with patch.object(e,'deep_ready',return_value=True),patch.object(e.providers,'chat',side_effect=ValueError('已停止')):
            with self.assertRaisesRegex(ValueError,'已停止'):
                e.fill_credits(parts,{},lambda _:None,[])

    def test_credit_failure_isolated_and_duet_order_tolerated(self):
        e=self.e
        parts=[dict(self.s,song=str(i),recognition='高把握') for i in range(8)]
        for i in (6,7):
            parts[i]['matches']=[dict(song=str(i),artist='甲 / 乙')]
        reply={'songs':[dict(id=0,song='6',version_type='原版',original='乙、甲'),
                        dict(id=1,song='7',version_type='原版',original='甲')]}
        issues=[]
        with patch.object(e,'deep_ready',return_value=True),patch.object(e.providers,'chat',
                side_effect=[ValueError('HTTP 503')]*4+[reply]) as request,patch.object(e.time,'sleep') as delay:
            e.fill_credits(parts,{},lambda _:None,issues)
        self.assertEqual(request.call_count,5)
        self.assertEqual(delay.call_count,26)
        self.assertEqual(len(issues),1)
        self.assertEqual(parts[6]['original'],'乙、甲')
        self.assertFalse(parts[7].get('original'))
        self.assertTrue(all(not x.get('original') for x in parts[:6]))

    def test_credit_malformed_batch_continues_but_cancellation_stops(self):
        e=self.e
        parts=[dict(self.s,song=str(i),recognition='高把握') for i in range(7)]
        with patch.object(e,'deep_ready',return_value=True),patch.object(e.providers,'chat',
                side_effect=[{},ValueError('HTTP 429')]) as request,patch.object(e.time,'sleep') as delay:
            def report(line):
                if '秒后重试' in line:raise ValueError('已停止')
            with self.assertRaisesRegex(ValueError,'已停止'):
                e.fill_credits(parts,{},report,[])
            self.assertEqual(request.call_count,2)
            delay.assert_not_called()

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

    def dispute(self,answers,*,lyrics=None):
        r=self.e.rec
        starts=[144000,164000,224000,268000,297000]
        groups=[[dict(id=0,lines=[[144000,145000,'模拟文本第一项'],[160000,162000,'模拟文本第二项']])]] if lyrics else []
        def reference(title):
            return [dict(plainLyrics='模拟文本第一项\n模拟文本第二项')] if title==lyrics else []
        hits=[dict(song=s,artist=s+'版本') if isinstance(s,str) else s for s in answers]
        with patch.object(r,'spread_starts',return_value=starts), \
             patch.object(r,'lyrics_for',side_effect=reference), \
             patch.object(r,'fingerprint',side_effect=hits) as fp:
            parts,issues=r.retry_titles(self.root,[0],groups,{},lambda _:None,False,True,focused=True)
        times=sorted(call.args[1] for call in fp.call_args_list)
        self.assertLessEqual(len(times),7)
        self.assertTrue(all(120000<=p<=308000 for p in times))
        self.assertTrue(all(y-x>=12000 for x,y in zip(times,times[1:])))
        return parts[0],issues

    def test_isolated_hit_needs_local_support_and_preserves_audit(self):
        r=self.e.rec
        part,issues=self.dispute(['甲','乙','甲 (Live)','甲','甲','甲','甲'])
        self.assertFalse(issues)
        self.assertEqual(part['song'],'甲')
        self.assertEqual(part['probe_count'],7)
        self.assertTrue(r.title_verified(part))
        self.assertEqual(part['probe_log'][1]['status'],'疑似误识')
        self.assertIn('《乙》1 处',r.vote_summary(part))
        self.assertTrue(self.e.needs_credit(part))
        self.assertNotIn('乙版本',[h['artist'] for h in part['matches']])
        self.assertEqual(self.s['song'],'')

    def test_conflict_misses_repeated_dissent_service_error_and_lyrics(self):
        base=['甲','乙','甲','甲','甲']
        for extra in ([None,None],['乙','甲'],['甲','丙'],[TimeoutError()]):
            with self.subTest(extra=extra):
                part,_=self.dispute(base+extra)
                self.assertFalse(self.e.rec.title_verified(part))
                self.assertFalse(part['song'])
                self.assertIsNone(self.e.rec.different_songs(part))
        part,_=self.dispute(base+['甲','甲'],lyrics='乙')
        self.assertFalse(self.e.rec.title_verified(part))
        part,_=self.dispute(base+[None,None],lyrics='甲')
        self.assertTrue(self.e.rec.title_verified(part))

    def test_edge_hit_never_discarded_as_internal_noise(self):
        part,_=self.dispute(['甲','甲','甲','甲','乙','甲','甲'])
        self.assertFalse(self.e.rec.title_verified(part))
        self.assertIsNone(self.e.rec.different_songs(part))
        self.assertFalse(self.e.rec.nearby_starts(part,part['matches'],part['probe_log']))

    def test_alternating_hits_require_two_halves_without_cloud_audio(self):
        e=self.e
        part,_=self.dispute(['甲','乙','甲','乙',None,'丙','乙'])
        self.assertEqual(part['probe_count'],7)
        self.assertFalse(e.rec.title_verified(part))
        points=e.dispute_windows(part)
        self.assertEqual(len(points),2)
        first,last=[x for x,y in points]
        rows={points[0]:[[first,first+2000,'模拟文本第一项'],[first+3000,first+4000,'测试样本第二句']],
              points[1]:[[last,last+3000,'第三段数据仅作验证']]}
        ref=[dict(plainLyrics='模拟文本第一项\n测试样本第二句\n第三段数据仅作验证')]
        with patch.object(e,'local_model',return_value=('exe','model')), \
             patch.object(e,'transcribe',return_value=rows), \
             patch.object(e,'audio_guess',side_effect=AssertionError('no audio upload')), \
             patch.object(e,'transcript_guess',side_effect=AssertionError('no transcript upload')):
            e.recover(self.root,[part],{},lambda _:None,cache={'甲':ref,'乙':ref,'丙':[]})
            self.assertFalse(e.rec.title_verified(part))
            e.recover(self.root,[part],{},lambda _:None,cache={'甲':ref,'乙':[],'丙':[]})
        self.assertEqual(part['song'],'甲')
        self.assertTrue(e.rec.title_verified(part))
        self.assertEqual(len(part['matches']),2)
        self.assertIn('前后两段',part['title_detail'])
        self.assertIn('《乙》3 处',e.rec.vote_summary(part))

    def test_ordered_pairs_do_not_trigger_local_dispute_or_more_probes(self):
        part,_=self.dispute(['甲','甲','乙','乙','乙'])
        self.assertEqual(part['probe_count'],5)
        self.assertFalse(self.e.dispute_windows(part))
        self.assertTrue(self.e.rec.different_songs(part))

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

    def test_pause_is_cancellable_and_long_rate_limits_are_respected(self):
        from urllib.error import HTTPError
        r=self.e.rec
        for code,headers in ((403,{}),(429,{'Retry-After':'90'})):
            health=r.ProbeHealth()
            health.failed(HTTPError('test',code,'failure',headers,None))
            self.assertFalse(health.ready(self.fail))
        health=r.ProbeHealth()
        health.failed(HTTPError('test',429,'busy',{'Retry-After':'12'},None))
        def cancel(message):
            self.assertIn('12 秒',message)
            raise ValueError('已停止')
        with self.assertRaisesRegex(ValueError,'已停止'):
            health.ready(cancel)

    def test_interrupted_retry_resumes_without_expanding_probe_budget(self):
        r=self.e.rec
        self.s['probe_note']=r.PAUSED
        with patch.object(r,'fingerprint',side_effect=[TimeoutError(),TimeoutError(),
                dict(song='样例',artist=''),dict(song='样例',artist=''),dict(song='样例',artist='')]) as fp, \
                patch.object(r.time,'sleep') as wait:
            result,issues=r.retry_titles(self.root,[0],[],{},lambda _:None,False,True)
        self.assertEqual(wait.call_count,3)
        self.assertEqual(fp.call_count,5)
        self.assertEqual(result[0]['song'],'样例')
        self.assertFalse(r.interrupted(result[0]))
        self.assertTrue(any('已恢复' in s for s in issues))

    def test_batch_skip_preserves_prior_name_and_keeps_next_retry_budget(self):
        from urllib.error import HTTPError
        e=self.e
        self.s.update(song='旧歌名',recognition='待核')
        self.root['candidates'].append(dict(start=325000,end=600000,song=''))
        self.root['duration']=605000
        answers=[TimeoutError()]*3+[HTTPError('test',429,'busy',{'Retry-After':'12'},None)]
        answers+=[TimeoutError()]*3+[dict(song='下一首',artist='')]*2
        with patch.object(e.rec,'fingerprint',side_effect=answers) as fp, \
             patch.object(e.rec.time,'sleep') as wait,patch.object(e,'local_model',return_value=True), \
             patch.object(e,'transcribe',side_effect=AssertionError('no fallback')):
            parts,issues=e.recheck(self.root,[0,1],[],{},lambda _:None,False,True)
        self.assertEqual(wait.call_count,26*2+12)
        self.assertEqual(fp.call_count,9)
        self.assertEqual([p['song'] for p in parts],['旧歌名','下一首'])
        self.assertEqual(e.rec.missed_numbers(parts),[1])
        self.assertIn('跳过此曲',issues[0])

    def test_automatic_retry_countdown_cancel_and_limits(self):
        from urllib.error import HTTPError
        r=self.e.rec
        for error in [HTTPError('test',403,'denied',{},None),
                      HTTPError('test',429,'busy',{'Retry-After':'90'},None),
                      ValueError('指纹提取失败'),ValueError('已停止')]:
            with patch.object(r,'fingerprint',side_effect=error) as fp, \
                 patch.object(r.time,'sleep',side_effect=AssertionError('unexpected sleep')):
                with self.assertRaises(type(error)):
                    r.LookupSession().health.lookup('source',0,True,self.fail,{})
                self.assertEqual(fp.call_count,1)
        messages=[]
        def cancel(s):
            messages.append(s)
            if '正在重试' in s:raise ValueError('已停止')
        with patch.object(r,'fingerprint',side_effect=HTTPError('test',429,'busy',{'Retry-After':'12'},None)) as fp, \
             patch.object(r.time,'sleep') as wait:
            with self.assertRaisesRegex(ValueError,'已停止'):
                r.LookupSession().health.lookup('source',0,True,cancel,{})
            self.assertEqual(fp.call_count,1)
            self.assertEqual(wait.call_count,12)
            self.assertIn('12 秒',messages[0])
            self.assertIn('1/3',messages[0])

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
