"""Exercise song-scoped image edits without network, account access or real projects."""
import base64
from importlib.util import find_spec
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

desktop=all(find_spec(name) for name in ('PySide6','cv2','PIL','numpy','requests'))


@unittest.skipUnless(desktop,'optional desktop')
class PictureTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        from songcut_desktop import core as c, pictures, providers
        self.c,self.p,self.ai=c,pictures,providers
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path=str(self.folder/'input.png')
        Image.new('RGB',(80,60),(100,100,100)).save(self.path)
        self.old=Path(self.path).read_bytes()
        self.t=c.task(artist='Test',song='Song',kind='clip',video_mode=c.PV,
            boards={c.PV:[{},dict(path=self.path,generated=True,at=4000,motion='推进',prompt='海边')]},
            cover=self.path,covers=[self.path],ai_covers=[self.path],sample='sample.mp4')
        self.host=SimpleNamespace(t=self.t,cfg=dict(output=str(self.folder),image='fixture',auto_services=True),
            mcp=SimpleNamespace(job=None),chat=Mock(),invalidate=Mock(),reset_render=Mock(),
            update_task=Mock(),run=lambda msg,work,done:done(work(None)))

    def test_routes(self):
        for text,action,target in [
                ('查看图片','view',''),('预览素材','view',''),('查看封面','view','cover'),
                ('把封面放大给我看','zoom','cover'),('打开正片背景','view','scene'),
                ('第 2 镜的天空换成晚霞','edit','shot2'),('把第二张分镜改成雪夜','edit','shot2'),
                ('封面字小一点','edit','cover'),('这张把人往左移','edit','shot2'),
                ('再暖一点','edit','shot2'),('这张不要出现文字','edit','shot2'),
                ('撤销改图','undo','shot2'),('恢复封面上一版','undo','cover'),
                ('第2张图亮一点','edit','index2'),('对比上一版','compare','shot2')]:
            self.assertEqual(self.p.command(text,'shot2')[:2],(action,target),text)
        for text in ['06重新识曲','生成封面','自动歌切','消除说话声','勾选第2首','导出正片','查看分镜']:
            self.assertIsNone(self.p.command(text,'cover'),text)

    def test_ambiguous_or_negative(self):
        for text in ['不要改封面','这张不修改','第2、3镜调亮','第1镜和第2镜调暗','封面改了吗？',
                     '怎么修改封面','先别把这张图换掉','如果调亮封面会怎样','这张能不能调亮']:
            self.assertEqual(self.p.command(text,'cover')[0],'help',text)
        self.assertIsNone(self.p.tone('把这张脸调亮一点'))
        self.assertIsNone(self.p.tone('封面调亮一点，天空换成蓝色'))

    def test_local_edit_only_changes_one_shot(self):
        from PIL import Image
        shot=self.t['boards'][self.c.PV][1]
        self.assertEqual([p.key for p in self.p.items(self.t)],['cover','shot2'])
        with patch.object(self.ai,'edit_image',side_effect=AssertionError('cloud')):
            self.p.execute(self.host,self.p.command('第2镜调亮一点'))
        self.assertEqual(Path(self.path).read_bytes(),self.old)
        self.assertEqual(self.t['cover'],self.path)
        with Image.open(shot['path']) as image:
            self.assertGreater(image.getpixel((0,0))[0],100)
        self.assertEqual((shot['at'],shot['motion'],shot['prompt']),(4000,'推进','海边'))
        self.host.reset_render.assert_called_once()
        self.p.execute(self.host,self.p.command('撤销改图','shot2'))
        self.assertEqual(shot['path'],self.path)
        self.assertTrue(self.p.items(self.t)[1].previous)

    def test_background_and_cover_are_independent(self):
        self.t.update(video_mode=self.c.STAGE,background=self.path)
        self.p.execute(self.host,self.p.command('正片背景调冷一点'))
        self.assertNotEqual(self.t['stage_scene'],self.path)
        self.assertEqual(self.t['background'],self.path)
        self.assertEqual(self.t['cover'],self.path)
        self.p.execute(self.host,self.p.command('恢复上一版','scene'))
        self.assertEqual(self.t['stage_scene'],self.path)

    def test_image_edit_passes_current_pixels_and_preserves_dimensions(self):
        self.t.update(ref='never-send-this.png',portrait=True)
        result=dict(output=dict(choices=[dict(message=dict(content=[
            dict(image='data:image/png;base64,'+base64.b64encode(self.old).decode())]))]))
        with patch.object(self.ai,'api',return_value=result) as call:
            for role,size in [('shot','936*1664'),('scene','936*1664'),('cover','1600*1200')]:
                dest=self.ai.edit_image(self.t,self.host.cfg,self.path,'蓝色天空',role)
                self.assertNotEqual(dest,self.path)
                body=call.call_args.args[-1]
                self.assertEqual(body['parameters']['size'],size)
                content=body['input']['messages'][0]['content']
                self.assertEqual(len(content),2)
                self.assertEqual(base64.b64decode(content[0]['image'].split(',')[1]),self.old)
                self.assertIn('蓝色天空',content[1]['text'])
            self.assertEqual(call.call_count,3)

    def test_no_implicit_upload_or_overwrite(self):
        self.host.run=Mock()
        for t in [dict(self.t,locked=True),dict(self.t,ai_covers=[]),self.t]:
            self.host.t=t
            with patch.object(self.p.agent_direction,'permitted',return_value=False):
                self.p.execute(self.host,self.p.command('封面换成蓝色'))
        self.p.execute(self.host,self.p.command('第1镜调亮一点'))
        self.p.execute(self.host,self.p.command('第9镜调亮一点'))
        self.host.run.assert_not_called()
        self.assertEqual(self.t['cover'],self.path)

    def test_ignore_stale_result(self):
        def switch(msg,work,done):
            path=work(None)
            self.host.t=self.c.task()
            done(path)
        self.host.run=switch
        with self.assertRaisesRegex(ValueError,'未替换'):
            self.p.execute(self.host,self.p.command('第2镜调亮一点'))
        self.assertEqual(self.t['boards'][self.c.PV][1]['path'],self.path)
        self.host.reset_render.assert_not_called()
