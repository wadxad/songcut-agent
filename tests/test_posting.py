"""Offline tests for the local Chrome upload boundary. No Bilibili requests."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


@unittest.skipUnless(find_spec("playwright") and find_spec("PIL"), "optional desktop dependencies")
class PostingTests(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import posting
        self.p=posting
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.enterContext(patch.multiple(posting.c,HOME=self.root,CONFIG=self.root))
        self.t=dict(snap=dict(uid='123'),check=dict(video=str(self.root/"测试.mkv")))
        self.cfg=dict(uid='123')
        self.record=posting.draft_record(self.t)

    def attempt(self,frame):
        p=self.p
        def act(uid,action):
            return action(None)
        def select(ctx,t,mode):
            p.select_video(frame,t["check"]["video"],self.record,"tab1")
            return frame,self.record
        with patch.object(p,'browser',act),patch.object(p,'draft_frame',select), \
                patch.object(p.c,'snapshot',return_value=self.t["snap"]):
            return p.upload(self.t,self.cfg,'fill')

    def frame(self):
        frame=MagicMock()
        frame.page.url=self.p.UPLOAD
        frame.locator.return_value.count.return_value=0
        return frame,frame.page.expect_file_chooser.return_value.__enter__.return_value.value

    def test_no_selection_allows_retry(self):
        from playwright.sync_api import Error
        frame,chooser=self.frame()
        frame.page.expect_file_chooser.side_effect=Error("timeout")
        result=self.attempt(frame)
        chooser.set_files.assert_not_called()
        self.assertFalse(self.record.exists())
        self.assertEqual(result["state"],"已预检")
        self.assertIn("尚未上传",result["message"])

    def test_old_tab_record_never_blocks_fresh_fill(self):
        from playwright.sync_api import Error
        frame,chooser=self.frame()
        chooser.set_files.side_effect=Error("FileChooser.set_files: Cannot transfer files larger than 50Mb to a browser not co-located with the server")
        self.assertEqual(self.attempt(frame)["state"],"已预检")
        self.assertFalse(self.record.exists())
        self.record.write_text('{"tab":"old"}')
        for index in range(2):
            self.t.update(id='one',draft_attempt=str(index))
            ctx=MagicMock()
            ctx.new_page.return_value=frame.page
            frame.page.frames=[frame]
            frame.url=self.p.UPLOAD
            frame.locator.side_effect=lambda s: MagicMock(count=lambda:int(s==self.p.VIDEO))
            with patch.object(self.p,"select_video") as select:
                current,record=self.p.draft_frame(ctx,self.t,'fill')
                ctx.new_page.assert_called_once()
                select.assert_called_once()
                self.assertIs(current,frame)
                self.assertNotEqual(record,self.record)
                record.write_text('{"tab":"new"}')
                self.record=record

    def test_uncertain_upload_and_queue_mismatch_preserve_tab(self):
        from playwright.sync_api import Error
        frame,chooser=self.frame()
        chooser.set_files.side_effect=Error("timeout")
        with self.assertRaisesRegex(ValueError,"新开一页"):
            self.attempt(frame)
        self.assertEqual(json.loads(self.record.read_text()),dict(tab="tab1"))
        self.t["snap"]["uid"]="456"
        self.record=self.p.draft_record(self.t)
        frame,chooser=self.frame()
        with patch.object(self.p,"fill") as fill, self.assertRaisesRegex(ValueError,"上传队列"):
            self.attempt(frame)
        fill.assert_not_called()
        self.assertTrue(self.record.exists())

    def test_resume_and_verify_never_choose_video(self):
        ctx=MagicMock()
        for mode in ('resume','verify'):
            with self.assertRaisesRegex(ValueError,"未找到原稿件"):
                self.p.draft_frame(ctx,self.t,mode)
            with patch.object(self.p,'browser',side_effect=ValueError("断开")):
                with self.assertRaisesRegex(ValueError,"断开"):
                    self.p.upload(self.t,self.cfg,mode)
        ctx.new_page.assert_not_called()

    def test_builtin_upgrade_keeps_draft_identity_only(self):
        p=self.p
        snap={'engine':['old',''],'uid':'123'}
        t={'snap':snap}
        with patch.object(p.c,'snapshot',return_value=dict(snap,engine=['new',''])):
            self.assertTrue(p.c.snapshot_matches(t,{'scripts':''}))
            self.assertFalse(p.c.snapshot_matches(t,{'scripts':'external'}))
            self.assertFalse(p.c.snapshot_matches({'snap':dict(snap,uid='456')},{'scripts':''}))
            self.assertFalse(p.c.snapshot_matches({'snap':dict(snap,engine=['old','external'])},{'scripts':''}))
        self.assertEqual(snap['engine'],['old',''])

    def test_slow_tag_editor_and_mention_offline(self):
        from playwright.sync_api import sync_playwright
        chrome=Path(os.environ.get("PROGRAMFILES",""))/"Google/Chrome/Application/chrome.exe"
        if not chrome.is_file():
            self.skipTest("Chrome unavailable")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=chrome,headless=True)
            page=browser.new_page(offline=True)
            page.set_content(r"""<div class="desc-container"><div class="ql-editor"><p>一行</p><p><br></p><p>翻唱：&#xfeff;<span>@昵称</span>&#x200b; </p></div></div>
                <div class="tag-pre-wrp"></div><input placeholder="按回车创建标签" maxlength="20">
                <script>
                const box=document.querySelector("input"), row=document.querySelector(".tag-pre-wrp");
                let busy=false, presses=[];
                function add(name,topic=false){
                    const chip=document.createElement('div');
                    chip.className='label-item-v2-container';
                    chip.innerHTML='<span class="label-item-v2-content"></span><button class="close">x</button>'
                        +(topic?'<b class="topic-icon"></b>':'');
                    chip.firstChild.textContent=name;
                    chip.querySelector('button').onclick=()=>chip.remove();
                    row.append(chip);
                }
                add('翻唱'); add('活动',true); add('推荐');
                box.onkeydown=e=>{
                    if(e.key!=='Enter'||busy)return;
                    let name=box.value;
                    presses.push(name);
                    box.value='';
                    busy=true;
                    setTimeout(()=>{if(name!=='拒绝')add(name);busy=false},160);
                };
                </script>""")
            p=self.p
            f=page.main_frame
            self.assertEqual(p.description_text(f.locator(p.DESC)),"一行\n\n翻唱：@昵称")
            d=dict(tags=['翻唱','歌切','主播','歌名 (别名)','甲、乙'],activity='活动')
            p.fill_tags(f,d)
            self.assertCountEqual(p.selected_tags(f),p.expected_tags(d))
            page.evaluate("add('手动')")
            p.fill_tags(f,d,resume=True)
            self.assertEqual(page.evaluate("presses"),d['tags'][1:])
            self.assertIn(('手动',False),p.selected_tags(f))
            p.append_tags(f,['拒绝','下一项'],timeout=650)
            self.assertIn(('下一项',False),p.selected_tags(f))
            self.assertNotIn(('拒绝',False),p.selected_tags(f))
            page.evaluate("""() => {
                row.replaceChildren();
                add('翻唱');
                document.querySelector('.ql-editor span').outerHTML=
                    '<span class="editor-mention" data-uid="1" data-name="昵称">@昵称</span>';
                document.body.insertAdjacentHTML('beforeend',
                    '<div class="upload-queue"><div class="task">测试</div></div>'+
                    '<div class="file-item-content-status"><b class="success">上传完成</b></div>'+
                    '<label class="bcc-checkbox"><input type="checkbox" checked>Hi-Res</label>'+
                    '<div class="video-title"><div class="video-title-content"><input value="标题"></div></div>'+
                    '<div class="cover-module-main"><div class="cover-slot"><div class="cover-img" style="background:url(/bfs/archive/test)">图</div></div></div>'+
                    '<div class="video-human-type"><div class="select-controller">音乐</div></div>'+
                    '<input placeholder="创作声明" value="声明">');
            }""")
            self.record.parent.mkdir()
            self.record.write_text(json.dumps(dict(cover="background:url(/bfs/archive/test)")))
            d.update(activity=None,video="测试.mkv",title="标题",category="音乐",creation_statement="声明",
                     description="一行\n\n翻唱：@昵称",hires_enabled=True,collection="")
            with self.assertRaisesRegex(ValueError,"缺少标签「歌切"):
                p.verify(f,d,self.record,"verify")
            self.assertEqual(p.selected_tags(f),[("翻唱",False)])
            self.assertEqual(p.verify(f,d,self.record,"resume")["state"],"待人工发布")
            page.evaluate("document.querySelector('.upload-queue').insertAdjacentHTML('beforeend','<div class=task>其他</div>')")
            with self.assertRaisesRegex(ValueError,"队列已变化"):
                p.verify(f,d,self.record,"resume")
            browser.close()

    def test_large_local_video_uses_real_chrome_file_chooser_offline(self):
        from playwright.sync_api import sync_playwright
        chrome=Path(os.environ.get("PROGRAMFILES",""))/"Google/Chrome/Application/chrome.exe"
        if not chrome.is_file():
            self.skipTest("Chrome unavailable")
        profile=self.root/'upload-browser'
        video=Path(self.t["check"]["video"])
        with video.open("wb") as out:
            out.truncate(119850534)
        with sync_playwright() as pw:
            owner=pw.chromium.launch_persistent_context(profile,executable_path=chrome,headless=True,
                args=["--remote-debugging-port=0"],offline=True)
            try:
                ctx=self.p.connect(pw,False).contexts[0]
                page=ctx.new_page()
                page.set_content("""<label class="upload-area">上传视频
                    <input hidden type="file" name="buploader" accept=".mp4,.mkv"></label>""")
                with patch.object(self.p,"UPLOAD",page.url):
                    self.p.select_video(page.main_frame,str(video),self.record,"tab1")
                self.assertEqual(page.locator(self.p.VIDEO).evaluate(
                    "e=>[e.files.length,e.files[0].name,e.files[0].size]"),[1,video.name,119850534])
            finally:
                owner.close()

    def test_manager_only_registers_one_confirmed_version(self):
        from songcut_desktop import submission_status as ss
        vid=Path(self.t['check']['video'])
        vid.touch()
        self.t.update(title='测试 标题',video=str(vid),state='待处理')
        self.t['snap']['video']=ss.c.stamp(vid)
        self.t['check']['title']=self.t['title']
        row=dict(title=' 测试  标题 ',duration='00:03:20',date='2099年01月01日 00:01:23',
                 status='',success=True,href='https://www.bilibili.com/video/BV0123456789/')
        counts=dict(全部稿件=1,已发布=1,进行中=0,未通过=0)
        with patch.object(ss.c,'probe',return_value={'duration':199100}):
            msg,change=ss.match(self.t,counts,[row])
            self.assertEqual(change['bv'],'BV0123456789')
            self.assertEqual(change['state'],'已登记发布')
            for rows in ([],[row,row],[dict(row,title='其他')],[dict(row,date='2020年01月01日 00:00:00')],
                         [dict(row,duration='00:03:23')],[dict(row,success=False)],
                         [dict(row,href='https://example.org/video/BV0123456789/')]):
                self.assertFalse(ss.match(self.t,counts,rows)[1])
            for state in ('审核中','定时发布','未通过','转码中'):
                result=ss.match(self.t,counts,[dict(row,status=state)])[1]
                self.assertEqual(result,dict(manager_status=state))
            self.assertFalse(ss.match(dict(self.t,bv='BV9876543210'),counts,[row])[1])
            vid.write_bytes(b'new')
            self.assertFalse(ss.match(self.t,counts,[row])[1])

    def test_manager_account_and_separate_tab(self):
        from songcut_desktop import submission_status as ss
        ctx=MagicMock()
        t=dict(self.t,title='你好',song='你好 (Live版)')
        with patch.object(self.p,'browser',side_effect=lambda uid,open_window,action:action(ctx)), \
             patch.object(ss,'read_list',return_value=({},[])) as query,patch.object(self.p,'upload') as upload:
            ctx.new_page.return_value.is_closed.return_value=False
            result=ss.lookup([t,dict(t,snap=dict(uid='456'))],'123',lambda _:None)
            self.assertIn('暂未查到',result[0][0])
            self.assertIn('账号',result[1][0])
            query.assert_called_once_with(ctx.new_page.return_value,'你好')
            ctx.new_page.return_value.close.assert_called_once()
            upload.assert_not_called()

    def test_manager_routes_and_batch_scope(self):
        from songcut_desktop import submission_status as ss,agent
        for sentence in ('查投稿状态','去稿件管理里搜是否上传成功','上传成功了吗？','核验原页','这首发布了吗'):
            self.assertEqual(agent.parse(sentence),('submission',None))
        self.assertNotEqual(agent.parse('不要查投稿状态'),('submission',None))
        host=MagicMock()
        host.cfg=self.cfg
        host.t=dict(kind='recording',id='parent')
        child=dict(self.t,kind='clip',song='标题',title='标题',parent_id='parent',state='待人工发布')
        host.tasks=[child,dict(child,state='已登记发布'),dict(child,parent_id='other'),dict(child,state='上传中')]
        host.run.side_effect=lambda msg,fn,done:done(fn(print))
        with patch.object(ss,'lookup',return_value=[('已发布',dict(state='已登记发布',bv='BV0123456789'))]) as search:
            ss.run(host)
            self.assertEqual(search.call_args.args[0],[child])
            host.record.assert_called_once()
            self.assertIn('已发布',host.reply)
