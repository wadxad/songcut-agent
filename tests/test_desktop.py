"""Windows studio regressions. No account, API traffic, user media or uploads."""
from functools import partial
from importlib.util import find_spec
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(sys.platform=="win32" and find_spec("PySide6"), "optional Windows desktop")
class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root=Path(tmp.name)
        env=patch.dict(os.environ,LOCALAPPDATA=tmp.name,DEEPSEEK_API_KEY="",DASHSCOPE_API_KEY="")
        env.start()
        cls.addClassCleanup(env.stop)
        from songcut_agent import storage
        source_mode = patch.object(storage, "ROOT", None)
        source_mode.start()
        cls.addClassCleanup(source_mode.stop)
        from songcut_desktop.__main__ import configure_media
        configure_media()
        from PySide6.QtWidgets import QApplication
        cls.app=QApplication.instance() or QApplication([])
        from songcut_desktop import core, agent_studio, providers
        # Other suites can import the desktop modules before setUpClass.
        # Isolate both runtime constants and functions with bound path defaults.
        home = cls.root/"SongcutAgent"
        cls.enterClassContext(patch.multiple(core, ROOT=None, HOME=home, CONFIG=home, CACHE=home,
                                             UPDATES=home/"updates", MODELS=cls.root/"models"))
        cls.enterClassContext(patch.multiple(providers, HOME=home,
            key=partial(providers.key,directory=home), save_key=partial(providers.save_key,directory=home)))
        cls.core=core
        cls.module=agent_studio
        assert cls.core.HOME==cls.root/"SongcutAgent"

    def setUp(self):
        tmp=tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)

    def video(self):
        path=self.folder/"fixture.mkv"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=s=320x240:r=5:d=4",
                        "-f","lavfi","-i","anullsrc=r=48000:cl=stereo","-t","4","-c:v","libx264",
                        "-c:a","flac",str(path)],check=True,timeout=30)
        return path

    def window(self):
        from PySide6.QtCore import Qt
        store=self.core.Store(self.folder)
        self.addCleanup(store.conn.close)
        w=self.module.AgentStudio(store)
        self.addCleanup(w.close)
        w.setAttribute(Qt.WA_DontShowOnScreen,True)
        w.show()
        self.app.processEvents()
        return w

    def project_group(self,w):
        root=self.core.task(kind="recording",project_name="周末歌回",source="demo.mkv",
                            duration=720000,end=720000)
        w.new(root)
        clips=[]
        for i,name in enumerate(("晴空","沿海","月亮")):
            t=self.core.task(kind="clip",song=name,parent_id=root["id"],source="demo.mkv",
                             duration=720000,start=i*180000,end=(i+1)*180000)
            w.new(t)
            clips.append(t)
        w.select_project(root["id"])
        w.chat.expand_project=root["id"]
        w.conversation()
        return root,clips

    def test_independent_agent_and_tool_windows(self):
        from PySide6.QtWidgets import QPushButton
        from songcut_desktop import agent,design
        w=self.window()
        self.assertIs(w.centralWidget(),w.chat)
        self.assertFalse(hasattr(w,"classic") or hasattr(w,"sidebar"))
        self.assertEqual(w.findChildren(design.ProjectTree),[w.chat.tree])
        self.assertNotIn("打开工作台",[b.text() for b in w.findChildren(QPushButton)])
        self.assertIsNone(agent.parse("打开工作台"))
        root,clips=self.project_group(w)
        w.chat.tree.setCurrentItem(w.chat.items[clips[0]["id"]])
        w.chat.input.setPlainText("草稿")
        for command,page in [("切点与正片",0),("标题与封面",1),("投稿核验",2),("设置",3)]:
            w.chat.submit(command)
            self.assertTrue(w.tools_window.isVisible(),command)
            self.assertIs(w.centralWidget(),w.chat)
            self.assertEqual(w.stack.currentIndex(),page)
            w.tools_window.reject()
            self.assertTrue(w.chatting())
            self.assertEqual(w.chat.input.toPlainText(),"草稿")
            self.assertIs(w.t,clips[0])

    def test_project_delete_cancel_group_undo_and_persistence(self):
        from songcut_desktop import projects
        w=self.window()
        root,clips=self.project_group(w)
        original=self.folder/"sample.dat"
        original.write_bytes(b"fixture")
        clips[0]["video"]=str(original)
        w.chat.history.add(root["id"],"assistant","已保存的对话")
        with patch.object(projects,"ask",return_value=False) as prompt:
            w.chat.delete_selected()
            self.assertIn("3 个关联单曲",prompt.call_args.args[2])
        self.assertEqual(len(w.tasks),4)
        with patch.object(projects,"ask",return_value=True):
            w.chat.delete_selected()
        self.assertIsNone(w.t)
        self.assertFalse(w.tasks)
        self.assertFalse(w.store.load()[1])
        self.assertEqual(w.store.removed_count(),4)
        self.assertEqual(original.read_bytes(),b"fixture")
        w.chat.undo.click()
        self.assertEqual(len(w.tasks),4)
        self.assertEqual(w.chat.items[root["id"]].childCount(),3)
        self.assertEqual(w.store.removed_count(),0)
        self.assertEqual(w.chat.history.recent(root["id"])[-1][1],"已保存的对话")
        with patch.object(projects,"ask",return_value=True):
            w.chat.delete_projects({root["id"]})
        reopened=self.core.Store(self.folder)
        self.addCleanup(reopened.conn.close)
        self.assertEqual(reopened.removed_count(),4)
        reopened.restore_projects([clips[0]["id"]])
        self.assertEqual({t["id"] for t in reopened.load()[1]},{root["id"],clips[0]["id"]})
        self.assertEqual(reopened.removed_count(),2)

    def test_click_recording_row_then_keep_one_and_restore_from_bin(self):
        from PySide6.QtCore import Qt,QTimer
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton,QTreeWidget
        from songcut_desktop import projects
        w=self.window()
        root,clips=self.project_group(w)
        chat=w.chat
        chat.manage.click()
        self.app.processEvents()
        def click(t):
            pos=chat.tree.visualItemRect(chat.items[t["id"]]).center()
            QTest.mouseClick(chat.tree.viewport(),Qt.LeftButton,pos=pos)
        rect=chat.tree.visualItemRect(chat.items[root["id"]])
        pos=rect.center()
        pos.setX(rect.left()+10)
        QTest.mouseClick(chat.tree.viewport(),Qt.LeftButton,pos=pos)
        self.assertEqual(len(chat.checked()),4)
        click(root)
        self.assertFalse(chat.checked())
        click(root)
        self.assertEqual(len(chat.checked()),4)
        click(clips[0])
        self.assertEqual(set(chat.checked()),{t["id"] for t in clips[1:]})
        with patch.object(projects,"ask",return_value=True):
            chat.delete_btn.click()
        self.assertEqual(len(w.tasks),2)
        def restore():
            dialog=self.app.activeModalWidget()
            if dialog:
                tree=dialog.findChild(QTreeWidget)
                tree.topLevelItem(0).setCheckState(0,Qt.Checked)
                next(b for b in dialog.findChildren(QPushButton) if b.text()=="恢复选中 (1)").click()
        QTimer.singleShot(0,restore)
        chat.trash.click()
        self.assertEqual(len(w.tasks),3)
        self.assertEqual(w.store.removed_count(),1)

    def test_filtered_select_all_and_restore(self):
        from songcut_desktop import projects
        w=self.window()
        root,clips=self.project_group(w)
        chat=w.chat
        chat.manage.click()
        chat.all_btn.click()
        self.assertEqual(len(chat.checked()),4)
        chat.search.setText("月亮")
        self.assertEqual(chat.checked(),[clips[2]["id"]])
        chat.all_btn.click()
        chat.all_btn.click()
        self.assertEqual(chat.checked(),[clips[2]["id"]])
        with patch.object(projects,"ask",return_value=True):
            chat.delete_btn.click()
        self.assertIs(w.t,root)
        self.assertEqual(len(w.tasks),3)
        self.assertEqual(chat.items[root["id"]].childCount(),2)
        with patch.object(projects,"recycle_dialog",return_value=[clips[2]["id"]]):
            chat.trash.click()
        self.assertEqual(w.t["song"],"月亮")
        self.assertEqual(len(w.tasks),4)

    def test_delete_shortcut_and_project_menu(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QMenu
        from songcut_desktop import projects
        w=self.window()
        root,clips=self.project_group(w)
        chat=w.chat
        key=clips[1]["id"]
        from PySide6.QtCore import QTimer
        def pick():
            menu=self.app.activePopupWidget()
            if isinstance(menu,QMenu):
                QTest.keyClick(menu,Qt.Key_Down)
                QTest.keyClick(menu,Qt.Key_Return)
                menu.close()
        QTimer.singleShot(0,pick)
        chat.tree.itemWidget(chat.items[key],1).click()
        self.assertIs(w.t,clips[1])
        self.assertTrue(w.t["pinned"])
        self.assertIs(chat.items[root["id"]].child(0),chat.items[key])
        chat.tree.setFocus()
        self.app.processEvents()
        with patch.object(self.module.QInputDialog,"getText",return_value=("新名字",True)):
            QTest.keyClick(chat.tree,Qt.Key_F2)
        self.assertEqual(w.t["project_name"],"新名字")
        chat.tree.setFocus()
        with patch.object(projects,"ask",return_value=True):
            QTest.keyClick(chat.tree,Qt.Key_Delete)
        self.assertIs(w.t,root)
        self.assertNotIn(key,w.nodes)

    def test_delete_blocked_and_rollback(self):
        from songcut_desktop import projects
        w=self.window()
        root,clips=self.project_group(w)
        with patch.object(w,"warn") as warn, patch.object(projects,"ask") as ask:
            for status in ("上传中","核验中","待人工发布"):
                clips[1].update(locked=True,state=status)
                w.chat.delete_projects({root["id"],clips[1]["id"]})
            self.assertEqual(warn.call_count,3)
            ask.assert_not_called()
        self.assertEqual(len(w.tasks),4)
        with self.assertRaises(ValueError):
            w.store.archive_projects([root,clips[0]])
        self.assertEqual(w.store.removed_count(),0)
        self.assertEqual(len(w.store.load()[1]),4)

    def test_blank_start_and_own_key(self):
        from songcut_desktop import providers, performers, examples, agent_direction
        w=self.window()
        self.assertTrue(w.chatting())
        self.assertEqual((w.cfg["uid"],w.cfg["scripts"],w.cfg["segmenter"]),("","",""))
        self.assertFalse(w.performers or w.tasks)
        dialog=performers.Manager(w)
        self.assertFalse(dialog.values()["agent_art"])
        dialog.close()
        for _,_,frames in examples.GUIDES.values():
            for name,_ in frames:self.assertFalse(examples.picture(name).isNull())
        with patch("requests.sessions.Session.request",side_effect=AssertionError("network")):
            with patch("songcut_desktop.agent_ui.ask",return_value=False):
                w.chat.mode.setCurrentIndex(2)
                w.chat.opt_in(2)
                self.assertEqual(w.chat.mode.currentIndex(),0)
            self.assertTrue(w.save_settings())
            w.keys["deep"].setText("test-only-placeholder")
            self.assertTrue(w.save_settings())
            try:
                self.assertEqual(providers.key("deep"),"test-only-placeholder")
                self.assertNotIn(b"test-only-placeholder",(self.core.HOME/"deep.bin").read_bytes())
                self.assertNotIn(b"test-only-placeholder",(self.folder/"studio.db").read_bytes())
                self.assertFalse(agent_direction.permitted(self.core.task(artist="示例"),w.cfg))
            finally:
                providers.save_key("deep","")

    def test_key_buttons_open_only_official_pages_without_saving(self):
        from PySide6.QtWidgets import QPushButton
        from songcut_desktop import providers, studio
        w=self.window()
        w.editor(3)
        self.app.processEvents()
        links={b.accessibleName():b for b in w.findChildren(QPushButton) if b.text()=="官网获取 API Key"}
        self.assertEqual(len(links),2)
        for field in w.keys.values():
            field.setText("unsaved-placeholder")
        w.ws.setText("private-workspace")
        with patch.object(studio.QDesktopServices,"openUrl",return_value=True) as launch, \
                patch.object(w,"save_settings") as save, patch.object(w,"warn") as warn:
            links["打开DeepSeek官方 API Key 页面"].click()
            self.assertEqual(launch.call_args.args[0].toString(),"https://platform.deepseek.com/api_keys")
            for region in providers.REGIONS:
                w.region.setCurrentText(region)
                links["打开阿里云百炼官方 API Key 页面"].click()
                self.assertEqual(launch.call_args.args[0].toString(),
                                 f"https://bailian.console.aliyun.com/{region}/model/settings/api-key")
            warn.assert_not_called()
            launch.return_value=False
            links["打开DeepSeek官方 API Key 页面"].click()
            self.assertIn("https://platform.deepseek.com/api_keys",warn.call_args.args[0])
            save.assert_not_called()
            self.assertTrue(all(field.text()=="unsaved-placeholder" for field in w.keys.values()))

    def test_chat_selection_and_reload(self):
        from songcut_desktop import selection
        w=self.window()
        source=self.video()
        w.new(self.core.task(kind="recording",source=str(source),identity=self.core.stamp(source),
                             duration=4000,end=4000))
        w.conversation()
        def send(text):
            w.chat.submit(text)
            limit=time.monotonic()+30
            while w.busy and time.monotonic()<limit:
                time.sleep(.02)
                self.app.processEvents()
            self.assertFalse(w.busy)
        with patch.object(self.module,"ask",return_value=True):
            send("主播：示例歌手")
        self.assertEqual(w.t["artist"],"示例歌手")
        with patch.object(selection,"local_segments",return_value=[
                dict(start=0,end=3900,song="示例曲目",reason="测试")]):
            send("本地分段")
        self.assertEqual(len(w.tasks),1)
        send("第1首")
        self.assertEqual(w.t["video_mode"],self.core.LIVE)
        self.assertEqual(w.t["song"],"示例曲目")
        self.assertTrue(w.t["parent_id"])
        w.close()
        self.assertEqual(len(self.window().tasks),2)

    def test_automatic_recording_waits_for_pick_and_renders_local_preview(self):
        from songcut_desktop import selection, autocut, recognition, ced_runtime, providers, core
        w=self.window()
        w.cfg["output"]=str(self.folder)
        source=self.video()
        t=core.task(kind="recording",artist="测试主播",source=str(source),identity=core.stamp(source),
                    duration=4000,end=4000)
        w.new(t)
        w.conversation()
        def send(text):
            w.chat.submit(text)
            limit=time.monotonic()+30
            while w.busy and time.monotonic()<limit:
                time.sleep(.02)
                self.app.processEvents()
            self.assertFalse(w.busy)
            self.assertFalse(w.action)
        candidate=dict(start=0,end=3900,song="示例曲目",recognition="高把握",reason="测试")
        with patch.object(selection,"local_segments",return_value=[candidate]), \
                patch.object(ced_runtime,"analyze",return_value=([],"")), \
                patch.object(recognition,"fingerprint",side_effect=AssertionError("verified title")), \
                patch.object(providers,"chat",side_effect=AssertionError("no cloud")), \
                patch.object(autocut,"ask",return_value=True),patch.object(w,"open_file"), \
                patch.object(w,"export") as export, patch.object(w,"send") as upload:
            send("自动歌切")
            self.assertEqual(len(w.tasks),1)
            self.assertIsNotNone(w.chat.picker,w.chat.history.recent(t["id"]))
            self.assertTrue(autocut.awaiting_pick(t))
            send("选1建项目")
            self.assertEqual(len(w.tasks),2)
            self.assertEqual(w.t["parent_id"],t["id"])
            history=w.chat.history.recent(w.t["id"])
            self.assertTrue(w.t.get("agent_direction"), history)
            self.assertTrue(w.t.get("intro_key"), history)
            self.assertTrue(Path(w.t.get("sample","")).is_file(), history)
            self.assertTrue(Path(w.t["cover"]).is_file(),history)
            with core.Image.open(w.t["cover"]) as image:
                self.assertEqual(image.size,(1600,1200))
            self.assertFalse(w.t["video"])
            export.assert_not_called()
            upload.assert_not_called()

    def test_automatic_batch_keeps_unknown_and_ignores_existing_children(self):
        from songcut_desktop import autocut, core, stage
        w=self.window()
        w.cfg["output"]=str(self.folder)
        source=self.video()
        candidates=[dict(start=i*1000,end=(i+1)*1000,song=song,reason="测试",recognition="高把握" if song else "待核")
                    for i,song in enumerate(("之前已建","剪辑一","","剪辑二"))]
        t=core.task(kind="recording",artist="测试主播",source=str(source),identity=core.stamp(source),
                    duration=4000,end=4000,candidates=candidates)
        t["auto_pick"]=autocut.pick_token(t)
        w.new(t)
        w.conversation()
        w.batch(indices=[0],mode=core.LIVE)
        w.chat.submit("候选歌曲")
        with patch.object(autocut,"ask",return_value=True) as confirm, \
                patch.object(stage,"render",return_value=str(source)) as render, \
                patch.object(w,"open_file") as playback, patch.object(w,"send") as send:
            w.chat.submit("选1、2、3、4建项目")
            limit=time.monotonic()+30
            while w.busy and time.monotonic()<limit:
                time.sleep(.02)
                self.app.processEvents()
            self.assertFalse(w.busy)
            self.assertFalse(w.action)
            confirm.assert_called_once()
            self.assertEqual(len(w.tasks),5)
            self.assertEqual(render.call_count,2,w.chat.history.recent(w.t["id"]))
            self.assertEqual({item["song"] for item in w.tasks if item["cover"]},{"剪辑一","剪辑二"})
            playback.assert_not_called()
            send.assert_not_called()

    def test_preflight_needs_uid_and_no_network(self):
        c=self.core
        from songcut_desktop import posting
        video=self.video()
        cover=self.folder/"cover.jpg"
        c.Image.new("RGB",(800,600),"navy").save(cover)
        t=c.task(kind="product",title="示例标题",artist="示例",song="示例曲目",original="示例原唱",
                 folder=str(self.folder),video=str(video),cover=str(cover),statement=c.STATEMENTS[-1])
        cfg=dict(c.DEFAULTS,profiles={"示例":{"mention":"示例昵称"}})
        with patch.object(posting,"browser",side_effect=AssertionError("browser")):
            with self.assertRaisesRegex(ValueError,"UID"):c.preflight(t,cfg)
            cfg["uid"]="123"
            t.update(c.preflight(t,cfg))
            self.assertEqual(t["check"]["description"],"翻唱：@示例昵称")
            self.assertEqual(t["check"]["audio"]["codec_name"],"flac")
            cfg["uid"]="456"
            with self.assertRaisesRegex(ValueError,"变化"):c.publish(t,cfg,"fill")
            cfg["uid"]="123"
            t["source"]=str(video)
            with self.assertRaisesRegex(ValueError,"原始录播"):c.preflight(t,cfg)

    def test_all_seven_preview_modes_on_cpu(self):
        from songcut_desktop import stage,sound,video_encoder
        c=self.core
        source=self.video()
        cfg=dict(c.DEFAULTS,output=str(self.folder),video_encoder=video_encoder.CPU)
        captions=self.folder/"captions.srt"
        captions.write_text("1\n00:00:00,010 --> 00:00:01,400\n字幕测试\n",encoding="utf8")
        shots=[]
        for number,color in enumerate(("navy","maroon","teal")):
            path=self.folder/f"shot{number}.png"
            c.Image.new("RGB",(640,360),color).save(path)
            shots.append(dict(path=str(path),at=500*number))
        for mode in c.VIDEO_GUIDES:
            with self.subTest(mode=mode):
                t=c.task(kind="clip",artist="测试主播",song="预览",start=0,end=1500,duration=4000,
                         source=str(source),identity=c.stamp(source),subtitle=str(captions),
                         video_mode=mode,sound=sound.RAW,stage_scene=shots[0]["path"],boards={mode:shots})
                output=stage.render(t,cfg,lambda _:None,preview=0)
                self.assertAlmostEqual(c.probe(output)["duration"],1500,delta=200)
