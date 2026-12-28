"""Submission copy regressions using synthetic projects and a stub text model."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


@unittest.skipUnless(all(find_spec(x) for x in ('numpy','PIL','cv2','requests','PySide6')), 'desktop dependencies')
class TitleCopyTests(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import providers, core, songbook, title_copy
        self.ai,self.c,self.book,self.copy=providers,core,songbook,title_copy
        self.tmp=Path(self.enterContext(TemporaryDirectory()))
        t=self.t=core.task(kind='clip',song='测试曲',artist='示例歌手',video_mode=core.PV,
            start=81000,end=141000,notes='待核 · INA 音乐分段\n区间内没有可用字幕。\n第二段有气声',
            suggested=dict(reason='区间内没有可用字幕。'),boards={core.PV:[dict(prompt='不可传给拟题模型')]})
        self.srt=self.tmp/'test.srt'
        self.srt.write_text('1\n00:00:01,000 --> 00:00:04,000\n门后的纸船，漂向远方\ntranslation\n\n'
                            '2\n00:00:05,000 --> 00:00:08,000\n待听的句子\n\n'
                            '3\n00:00:08,000 --> 00:00:10,000\n天色已经亮了\n\n'
                            '4\n00:00:11,000 --> 00:00:13,000\n天色已经亮了\n\n'
                            '5\n00:01:31,000 --> 00:01:33,000\n在区间以外\n','utf8')
        t.update(songbook.reviewed(t,str(self.srt),'本地 · 测试原唱 · 自动校准'))
        t['lyric_review']=[1]

    def test_aligned_take_without_recording_transcript(self):
        t=self.t
        with patch.object(self.ai,'chat',return_value=dict(titles=[
                dict(text='再晚也想等一等',line=1),dict(text='气声让这句更近了',line=0)],
                original='测试原唱',shots=['ignore'],prompt='ignore')) as chat:
            result=self.ai.write_copy(t,{})
        chat.assert_called_once()
        data=chat.call_args.args[2]
        self.assertEqual(data['可选唱词'],{'1':'门后的纸船，漂向远方','2':'天色已经亮了'})
        self.assertEqual(data['用户备注'],'第二段有气声')
        self.assertNotIn('本曲分镜',data)
        self.assertNotIn('画面要求',data)
        self.assertNotIn('shots',result)
        self.assertNotIn('prompt',result)
        self.assertEqual(result['titles'],['〖示例歌手〗《测试曲》歌切｜再晚也想等一等｜门后的纸船，漂向远方',
                                           '〖示例歌手〗《测试曲》歌切｜气声让这句更近了'])
        self.assertTrue(self.book.available(dict(t,**result)))
        self.assertNotIn('original',result)
        self.assertNotIn('"original"',chat.call_args.args[1])

    def test_no_fake_hooks_or_boilerplate(self):
        bad=['测试曲·听觉手记','冬日插画现场片段','示例歌手·测试曲片段','示例歌手唱出了遗憾',
             '这段高音太动人','一开口就封神了','自造歌词｜另一句','重复标题'*25,'天色已经亮了']
        items=[dict(text=x,line=0) for x in bad]+[{},None,dict(text='越走越远的列车',line=32),
              dict(text='凌晨还没关灯的人',line=2),dict(text='凌晨还没关灯的人啊',line=0)]
        with patch.object(self.ai,'chat',return_value=dict(titles=items,original='错误版本')):
            result=self.ai.write_copy(self.t,{})
        self.assertEqual(result,dict(titles=['〖示例歌手〗《测试曲》歌切｜凌晨还没关灯的人｜天色已经亮了']))

    def test_stale_changed_or_unreviewed_files_are_not_quoted(self):
        t=self.t
        for changes in (dict(song='其他歌'),dict(start=0),dict(lyric_key=None),dict(transcript=t['subtitle']),
                        dict(lyric_review=[0,1,2,3]),dict(lyric_offset=62000)):
            payload=self.copy.context(dict(t,**changes),'prefix')
            self.assertEqual(payload['可选唱词'],{})
        self.srt.write_text('broken','utf8')
        self.assertFalse(self.copy.lines_for(t))
        with patch.object(self.ai,'chat',return_value={'titles':[dict(text='自造的歌词句子',line=1)],'original':'测试原唱'}):
            self.assertEqual(self.ai.write_copy(t,{}),dict(titles=[self.ai.title_prefix(t)]))

    def test_mv_and_unverified_transcript_are_context_only(self):
        t=dict(self.t,video_mode=self.c.MV)
        with patch.object(self.ai,'chat',return_value={'titles':[dict(text='重新出发还来得及',line=0),
                          dict(text='不应追加这句词',line=1)]}):
            result=self.ai.write_copy(t,{})
        self.assertEqual(result['titles'],['〖示例歌手〗《测试曲》MV｜重新出发还来得及'])
        t.update(subtitle='',transcript=str(self.srt),video_mode=self.c.LIVE)
        data=self.copy.context(t,'prefix')
        self.assertFalse(data['可选唱词'])
        self.assertEqual(data['转写仅作语境'],'在区间以外')

    def test_no_evidence_no_charge_and_preserve_candidates(self):
        t=dict(self.t,notes='',subtitle='',transcript='')
        with patch.object(self.ai,'chat') as chat:
            self.assertEqual(self.ai.write_copy(t,{}),{'titles':[self.ai.title_prefix(t)]})
            with self.assertRaisesRegex(ValueError,'保留原候选'):
                self.ai.write_copy(dict(t,titles=['之前的标题']),{})
            chat.assert_not_called()

    def test_audio_only_from_same_take_and_no_duplicate_hook(self):
        import numpy as np
        t=dict(self.t,source=str(self.srt),identity=self.c.stamp(self.srt))
        t['lyric_key']=self.book.signature(t)
        with patch.object(self.copy.sound,'energy',return_value=(np.repeat([.2,.5,.8],400),None)) as energy:
            payload=self.copy.context(t,'prefix')
            self.assertIn('后段明显更强',payload['本场强弱变化'])
            self.assertNotIn(t['source'],repr(payload))
            self.assertEqual(self.copy.dynamics(dict(t,identity=[])),'')
            energy.assert_called_once_with(t['source'],span=(81000,141000))
        self.assertEqual(self.copy.select(t,payload,[dict(text='纸船还没靠岸',line=1)]),['prefix｜纸船还没靠岸'])

    def test_art_suggestions_do_not_replace_titles(self):
        with patch.object(self.ai,'chat',return_value={'titles':['ignored'],'shots':['只展示分镜建议']}):
            result=self.ai.write_art_plan(self.t,{})
        self.assertNotIn('titles',result)
        self.assertEqual(result['shots'],['只展示分镜建议'])
