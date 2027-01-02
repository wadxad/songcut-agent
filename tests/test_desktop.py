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

    def video(self,audio="anullsrc=r=48000:cl=stereo"):
        path=self.folder/"fixture.mkv"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=s=320x240:r=5:d=4",
                        "-f","lavfi","-i",audio,"-t","4","-c:v","libx264",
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

    def rendered_clip(self):
        c=self.core
        w=self.window()
        src=self.folder/'source.flv'
        video=self.folder/'final.mkv'
        sample=self.folder/'sample.mp4'
        for path in (src,video,sample):
            path.write_bytes(path.name.encode())
        t=c.task(kind='clip',artist='演唱者',song='晴天',source=str(src),identity=c.stamp(src),
                 start=10,end=8000,duration=12000,video_mode=c.PV,rendered_mode=c.PV,
                 video=str(video),sample=str(sample),intro_preview=[40,100],folder=str(self.folder),
                 title='已选标题',state='待预检')
        w.new(t)
        w.conversation()
        return w,t

    def test_sidebar_duplicate_source_preserves_work_and_management(self):
        w=self.window()
        def root(path='A.flv',mtime=2):
            return self.core.task(kind='recording',source=path,identity=[path,1,mtime])
        a,b,other,changed=root(),root('a.flv'),root('sub/A.flv'),root(mtime=3)
        child=self.core.task(kind='clip',parent_id=a['id'],song='单曲')
        for t in (a,b,other,changed,child):w.new(t)
        w.conversation()
        chat=w.chat
        self.assertTrue(chat.items[b['id']].isHidden())
        self.assertEqual(chat.matches,{t['id'] for t in (a,child,other,changed)})
        chat.toggle_manage()
        self.assertFalse(chat.items[b['id']].isHidden())
        self.assertIn('同源',chat.items[b['id']].text(0))
        chat.toggle_manage()
        b['notes']='独立版本'
        chat.projects()
        self.assertEqual(len(chat.matches),5)

    def test_sidebar_manual_reimport_opens_existing_recording(self):
        from songcut_desktop import studio
        w=self.window()
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'test.flv'
            p.write_bytes(b'x')
            t=self.core.task(kind='recording',source=str(p),identity=self.core.stamp(p))
            w.new(t)
            w.new(self.core.task(kind='recording',source='other.flv'))
            w.conversation()
            with patch.object(studio.QFileDialog,'getOpenFileName',return_value=(str(p),'')),patch.object(self.core,'probe') as probe:
                w.add_source()
            probe.assert_not_called()
            self.assertEqual(w.t['id'],t['id'])
            self.assertEqual(len(w.tasks),2)

    def test_sidebar_recording_clock_sort_with_pins_products_and_clips(self):
        from songcut_desktop import projects
        def make(name,**attrs):
            return self.core.task(kind='recording',source=name+'.flv',**attrs)
        old=make('录制-123-20261231-235959-700-夜晚',identity=['copy',9,2200000000000000000])
        late=make('录制-123-20270101-000001-015-新年')
        early=make('录制-123-20270101-000001-009-第一段')
        live=make('歌回 2027-01-01 00-00-02')
        pinned=make('录制-123-20250101-090001-123-置顶',pinned=True)
        missing=make('无日期')
        fallback=make('录制-123-20261332-030000-000-损坏',identity=['stored',50,1600000000000000000])
        product=self.core.task(kind='product')
        a=self.core.task(kind='clip',parent_id=old['id'],start=5000)
        b=self.core.task(kind='clip',parent_id=old['id'],start=1000)
        inputs=[missing,a,product,old,early,fallback,late,b,live,pinned]
        result=projects.ordered(inputs)
        self.assertEqual(result,[pinned,live,product,late,early,old,fallback,missing,b,a])
        self.assertIs(inputs[0],missing)
        self.assertEqual(projects.recording_label(live)[1],'01/01 00:00')
        self.assertEqual(projects.recording_time(late)[1].microsecond,15000)
        self.assertEqual(projects.recording_time(fallback)[1].year,2020)

    def test_sidebar_saved_palette_distribution_and_rename(self):
        from songcut_desktop import performers,design
        w=self.window()
        colors=w.badges
        n=len(design.BADGE_COLORS)
        names=['新主播'+str(i) for i in range(n)]
        slots=[colors.color(k,k) for k in names]
        self.assertEqual(len(set(slots)),n)
        for i in range(n):colors.color('其他'+str(i),'其他'+str(i))
        self.assertEqual(colors.color('fresh','晴空',choose=4),4)
        self.assertNotEqual(colors.color('fresh2','晴天'),4)
        self.assertEqual(colors.color('fresh','晨间'),4)
        self.assertEqual(performers.BadgeColors(w.store.conn).color('fresh','晨间'),4)
        self.assertEqual([colors.color(k,k) for k in reversed(names)],slots[::-1])
        self.assertIsNone(colors.color('',''))
        self.assertIn(colors.color('fresh','晨间',choose=-1),range(n))

    def test_sidebar_palette_menu_follows_same_performer_not_room(self):
        from songcut_desktop import projects,design
        w=self.window()
        roots=[self.core.task(kind='recording',source=f'123-清风/录制-123-2026122{i}-120000-999-午间.flv') for i in (1,2)]
        for t in roots:w.new(t)
        w.conversation()
        old=w.badges.color('清风','清风')
        pick=(old+2)%len(design.BADGE_COLORS)
        class Menu(projects.QMenu):
            def exec(self,pos):
                submenu=next(a.menu() for a in self.actions() if a.text()=='主播首字颜色')
                return submenu.actions()[pick]
        with patch.object(projects,'QMenu',Menu):
            w.chat.project_menu(roots[0]['id'])
        self.assertEqual(w.badges.color('清风','清风'),pick)
        for t in roots:
            self.assertEqual(w.chat.items[t['id']].icon(0).pixmap(26,26).toImage(),
                             design.performer_icon('清风',pick).pixmap(26,26).toImage())
            self.assertFalse(t['artist'])
        self.assertEqual(w.chat.tree.topLevelItem(0).data(0,projects.KEY),roots[1]['id'])

    def test_sidebar_room_label_is_visual_only_and_searchable(self):
        from songcut_desktop import projects
        from PySide6.QtCore import Qt
        w=self.window()
        name='录制-100001-20261227-090709-012-【歌杂】示例标题.flv'
        root=self.core.task(kind='recording',source='100001-晨光/'+name,project_name='重命名')
        loose=self.core.task(kind='recording',source='input/'+name)
        child=self.core.task(kind='clip',parent_id=root['id'],artist='晨光',song='单曲',start=4000,end=56000)
        for t in (root,loose,child):w.new(t)
        w.select_project(root['id'])
        w.conversation()
        chat=w.chat
        for t in (root,loose):
            item=chat.items[t['id']]
            self.assertEqual(item.data(0,Qt.UserRole+5),'晨光')
            self.assertEqual(item.data(0,Qt.UserRole+4),'12/27 09:07')
            self.assertIn('未绑定',item.toolTip(0))
            self.assertEqual(item.toolTip(0).splitlines()[0],name)
            self.assertFalse(t['artist'])
        self.assertIn('同房间提示',chat.items[loose['id']].toolTip(0))
        self.assertFalse(chat.items[child['id']].data(0,Qt.UserRole+5))
        for query in ('晨光','12/27','09:07','重命名','20261227'):
            chat.search.setText(query)
            self.assertFalse(chat.items[root['id']].isHidden(),query)
        chat.search.clear()
        root.update(artist='主播标识',artist_label='✨晚霞')
        chat.projects()
        item=chat.items[root['id']]
        self.assertEqual(item.data(0,Qt.UserRole+5),'✨晚霞')
        self.assertNotIn('未绑定',item.toolTip(0))
        self.assertEqual(child['artist'],'晨光')
        self.assertEqual(projects.recording_label(dict(source='200002-其他/'+name))[2],'')

    def test_sidebar_conflicting_rooms_and_unknown_performers(self):
        from songcut_desktop import projects,design
        name='录制-123-20261227-091015-000-歌会.flv'
        rows=[dict(kind='recording',source=x+'/'+name,artist='') for x in ('123-示例','123-其他')]
        self.assertEqual(projects.room_names(rows),{})
        self.assertEqual(projects.recording_label(dict(source='input/demo.flv')),('','',''))
        self.assertFalse(projects.recording_label(dict(source='录制-123-20260231-091015-000-歌会.flv'))[1])
        self.assertIsNone(design.performer_icon('— 🎵'))
        def image(s):return design.performer_icon(s).pixmap(26,26).toImage()
        self.assertEqual(image('晨光'),image('晨光'))
        self.assertNotEqual(image('晨光'),image('晚霞'))
        self.assertNotEqual(image('✨晚霞'),image('✨晨光'))

    def test_recording_folders_watch_and_preserve_current(self):
        from songcut_desktop import recording_folders as rf,agent
        import shutil
        w=self.window()
        root=self.folder/'视频 目录'
        nested=root/'子目录'
        nested.mkdir(parents=True)
        source=self.video()
        name='录制-123-20261225-120000-123-周末歌会.MKV'
        saved=nested/name
        def put(path):
            shutil.copyfile(source,path)
            os.utime(path,(time.time()-100,)*2)
        def wait():
            end=time.monotonic()+8
            while w.library.busy and time.monotonic()<end:
                self.app.processEvents()
                time.sleep(.03)
            self.assertFalse(w.library.busy)
        put(saved)
        put(root/'旧稿.part.mkv')
        pending=root/'写入中.mkv'
        shutil.copyfile(source,pending)
        (root/'notes.txt').write_text('ok')
        self.assertEqual(agent.parse('添加文件夹'),('recording_folder',None))
        self.assertIn('后台扫描',self.submit_wait(w,'添加文件夹：'+str(root)))
        wait()
        self.assertEqual(w.store.load()[0][rf.SETTING],[str(root)])
        self.assertEqual(len(w.tasks),1,w.library.reports)
        t=w.t
        self.assertEqual(t['source'],str(saved.resolve()))
        self.assertEqual(agent.project_name(t),'周末歌会')
        t['project_name']='重命名'
        w.chat.update_project(t)
        item=w.chat.items[t['id']]
        self.assertEqual(item.toolTip(0).splitlines()[0],name)
        w.chat.search.setText('20261225')
        self.assertFalse(item.isHidden())
        w.chat.search.clear()
        w.chat.input.setPlainText('保留输入')
        os.utime(pending,(time.time()-120,)*2)
        w.library.add(str(nested))
        wait()
        self.assertEqual(len(w.tasks),2)
        self.assertIs(w.t,t)
        self.assertEqual(w.chat.input.toPlainText(),'保留输入')
        self.assertEqual(w.chat.tree.currentItem(),w.chat.items[t['id']])
        w.library.change([])
        self.assertTrue(saved.is_file())
        self.assertEqual(len(w.tasks),2)

    def test_recording_folders_archives_errors_and_cancel(self):
        from songcut_desktop import recording_folders as rf
        root=self.folder
        for name in ('a.mkv','b.flv','c.ts','d.mp4','e.avi'):
            f=root/name
            f.write_bytes(b'ok')
            os.utime(f,(time.time()-180,)*2)
        known=rf.known_paths([self.core.task(kind='recording',source=str(root/'a.mkv'))])
        def probe(p):
            if p.suffix=='.flv':raise ValueError('no video')
            return {'duration':20000}
        with patch.object(rf.c,'probe',side_effect=probe),patch.object(rf,'recording_open',side_effect=lambda p:p.suffix=='.ts'):
            files,stats=rf.scan([str(root/'missing'),str(root),str(root)],known,set())
            self.assertEqual({Path(s[0]).suffix for s,_ in files},{'.mp4','.avi'})
            self.assertIn('不可用',stats[str(root/'missing')])
            self.assertFalse(rf.scan([str(root)],known,{root})[0])
            self.assertFalse(rf.scan([str(root)],known,set(),lambda:True)[0])

    def test_new_performer_only_needs_name_and_preserves_project(self):
        from songcut_desktop import performers
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w,t=self.rendered_clip()
        previous=dict(t)
        dialog=performers.Manager(w,create=True)
        dialog.setAttribute(Qt.WA_DontShowOnScreen,True)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.key,'')
        self.assertTrue(dialog.same_name.isChecked())
        self.assertTrue(dialog.ref_row.isHidden())
        self.assertFalse(dialog.agent_art.isChecked())
        self.assertFalse(dialog.posting.isChecked())
        dialog.name.setText('示例歌手')
        self.assertEqual(dialog.description.toPlainText(),'翻唱：@示例歌手')
        self.assertEqual(dialog.values(),performers.new_profile('示例歌手'))
        dialog.save_btn.click()
        key,values,use=dialog.change
        self.assertFalse(use)
        w.save_performer(*dialog.change)
        self.assertEqual(t,previous)
        cfg=w.store.load()[0]
        self.assertEqual(performers.profile(cfg,key),values)
        clip=self.core.task(kind='clip',artist=key,song='示例曲',original='原唱')
        performers.apply_profile(clip,cfg,defaults=True)
        self.assertEqual(clip['video_mode'],self.core.LIVE)
        self.assertEqual(clip['statement'],self.core.STATEMENTS[0])
        data=self.core.posting_preview(clip,cfg)
        self.assertEqual(data['tags'],['翻唱','歌切','示例歌手','示例曲','原唱'])
        self.assertEqual(data['category'],'音乐')
        self.assertTrue(data['hires_enabled'])
        self.assertFalse(data['collection'] or data['activity'])
        self.assertEqual(data['description'],'翻唱：@示例歌手')
        dialog=performers.Manager(w,create=True)
        dialog.setAttribute(Qt.WA_DontShowOnScreen,True)
        dialog.show()
        dialog.name.setText('新主播')
        QTest.keyClick(dialog.name,Qt.Key_Return)
        self.assertEqual(dialog.change,('新主播',performers.new_profile('新主播'),True))

    def test_profile_choices_depend_on_consent_and_files_not_service(self):
        from songcut_desktop import performers,autocut,kling
        w,t=self.rendered_clip()
        c=self.core
        before=t.copy()
        folder=self.folder/'art'
        folder.mkdir()
        ref=folder/'sheet.jpg'
        c.Image.new('RGB',(32,32),'teal').save(ref)
        w.cfg.update(image_service=kling.QWEN,profiles={t['artist']:dict(mode=c.PV,policy=c.PORTRAIT,
                    agent_art=True,agent_ref=str(ref),projects='C:/archive',pictures='C:/old')})
        def visible(choices):
            return {k for k,b in choices.items.items() if not b.isHidden()}
        with patch.object(autocut,'image_ready',return_value=False) as ready:
            d=performers.Manager(w)
            self.assertFalse(hasattr(d,'use_kling'))
            self.assertEqual(len(d.tabs.buttons()),3)
            self.assertTrue(d.auto.isChecked() and d.mode.panel.isHidden())
            d.manual.click()
            self.assertEqual(visible(d.mode),{*c.CHARACTER,c.LIVE,c.CONCERT,c.RADIO,c.PLAYER})
            self.assertEqual(visible(d.policy),{c.PORTRAIT,performers.FRAME})
            d.backgrounds.setText(str(folder))
            d.cutouts.setText(str(folder))
            self.assertEqual(visible(d.policy),{c.PORTRAIT,c.FIXED,performers.FRAME})
            d.save(False)
            self.assertIn('透明背景',d.error.text())
            c.Image.new('RGBA',(32,32),(1,2,3,180)).save(folder/'actor.png')
            d.summarize()
            self.assertNotIn(c.BACKGROUND,visible(d.policy))
            d.ai_background.click()
            self.assertEqual(visible(d.mode),set(c.VIDEO_GUIDES))
            self.assertEqual(visible(d.policy),{c.PORTRAIT,c.FIXED,c.GRADIENT,c.BACKGROUND,performers.FRAME})
            d.agent_art.click()
            ready.return_value=True
            d.summarize()
            self.assertEqual(visible(d.policy),{c.FIXED,c.GRADIENT,c.BACKGROUND,performers.FRAME})
            self.assertFalse(set(c.CHARACTER)&visible(d.mode))
            self.assertTrue(set(c.SCENERY)<=visible(d.mode))
            d.mode.items[c.ACTOR].click()
            self.assertTrue(d.mode.groups[c.SINGLE][0].isHidden())
            self.assertEqual(d.values()['policy'],c.PORTRAIT)
            d.policy.items[c.GRADIENT].click()
            d.save(False)
            self.assertIsNotNone(d.change,d.error.text())
            self.assertEqual(t,before)
            w.save_performer(*d.change)
            self.assertEqual(w.cfg['image_service'],kling.QWEN)
            self.assertEqual(performers.Manager(w).values(),d.change[1])
            self.assertEqual(d.change[1]['projects'],'C:/archive')
            self.assertEqual(d.change[1]['pictures'],'C:/old')
            new=c.task(kind='clip',artist=t['artist'])
            performers.apply_profile(new,w.cfg,defaults=True)
            self.assertEqual(c.art_policy(new),c.GRADIENT)
            self.assertEqual(t['video'],before['video'])

    def test_performer_filters_ai_choices_and_preserves_hidden_preferences(self):
        from songcut_desktop import performers,agent_direction
        w,t=self.rendered_clip()
        c=self.core
        img=self.folder/'local.png'
        c.Image.new('RGBA',(32,32),(1,2,3,180)).save(img)
        t.update(ref=str(img))
        w.cfg['profiles']={t['artist']:dict(agent_art=True,mode=c.MV,policy=c.PORTRAIT)}
        d=performers.Manager(w)
        self.assertFalse(agent_direction.reference(t,w.cfg))
        self.assertTrue(d.policy.items[c.PORTRAIT].isHidden())
        self.assertTrue(d.mode.items[c.MV].isHidden())
        d.agent_ref.setText(str(img))
        self.assertTrue(d.mode.items[c.MV].isChecked())
        self.assertFalse(d.policy.items[c.PORTRAIT].isHidden())
        d.agent_art.click()
        d.save(False)
        self.assertEqual(d.change[1]['mode'],c.MV)
        self.assertFalse(agent_direction.reference(t,dict(profiles={t['artist']:d.change[1]})))

    def test_format_examples_are_read_only_and_follow_filters(self):
        from songcut_desktop import profile_styles,performers,autocut
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w,t=self.rendered_clip()
        c=self.core
        root=self.folder/'samples'
        root.mkdir()
        for k,name in profile_styles.SAMPLES.items():
            c.Image.new('RGB',(160 if k in c.VIDEO_GUIDES else 120,90),'teal').save(root/(name+'.png'))
        ref=root/'live.png'
        w.cfg['profiles']={t['artist']:dict(agent_art=True,agent_ref=str(ref))}
        before=t.copy()
        popups=[]
        with patch.object(autocut,'image_ready',return_value=True), \
                patch.object(autocut,'deep_enabled',return_value=True), \
                patch.object(profile_styles.Viewer,'exec',lambda viewer:popups.append(viewer)):
            d=performers.Manager(w,examples=root)
            d.setAttribute(Qt.WA_DontShowOnScreen,True)
            d.show()
            self.app.processEvents()
            self.assertTrue(d.ref_preview.isVisible())
            d.manual.click()
            self.assertEqual(len(d.mode.samples),13)
            self.assertEqual(len(d.policy.samples),5)
            self.assertTrue(d.policy.items[c.BACKGROUND].isHidden())
            values=d.values()
            for choice in (d.mode.items[c.PV],d.policy.items[c.PORTRAIT]):
                QTest.mouseClick(choice.sample,Qt.LeftButton)
                popup=popups[-1]
                self.assertIn(choice.accessibleName(),popup.title.text())
                self.assertNotIn('AI 背景 ＋ 原人物  ·  静态示例',[e[0] for e in popup.entries])
                popup.select(-1)
                self.assertEqual(popup.index,len(popup.entries)-1)
                self.assertEqual(d.values(),values)
            d.ref_preview.click()
            self.assertEqual(popups[-1].entries[0][1],str(ref))
            d.mode.items[c.PV].click()
            self.assertEqual(d.values()['mode'],c.PV)
            d.agent_art.click()
            self.assertFalse(d.ref_preview.isVisible())
            self.assertFalse(d.mode.items[c.PV].sample.isVisible())
            self.assertEqual(t,before)
            d.reject()

    def test_profile_local_materials_rotate_and_never_draw(self):
        from songcut_desktop import autocut,cover_design
        w,t=self.review_song()
        c=self.core
        cutouts=self.folder/'people'
        scenes=self.folder/'scenes'
        cutouts.mkdir()
        scenes.mkdir()
        (cutouts/'bad.png').write_bytes(b'broken')
        for n in range(2):
            c.Image.new('RGB',(160,120),(90*n,90,130)).save(scenes/f'{n}.jpg')
            c.Image.new('RGBA',(40,90),(100,80*n,150,200)).save(cutouts/f'{n}.png')
        w.cfg['profiles']={t['artist']:dict(cutouts=str(cutouts),backgrounds=str(scenes))}
        with patch.object(w,'generate_art') as draw,patch.object(autocut,'local_cover') as frame:
            for mode,folder in [(c.GRADIENT,cutouts),(c.FIXED,scenes)]:
                t.update(art_policy=mode,cover='')
                autocut.automatic_cover(w)
                old=t['cover_material']
                self.assertEqual(Path(old).parent,folder)
                self.assertEqual(cover_design.material(str(folder),cutout=mode==c.GRADIENT,
                                 seed=t['artist']+'|'+t['song']),old)
                self.assertNotIn(t['cover'],t.get('ai_covers',[]))
                with c.Image.open(t['cover']) as result:self.assertEqual(result.size,(1600,1200))
                w.execute('redraw_cover',None)
                self.assertNotEqual(old,t['cover_material'])
            draw.assert_not_called()
            frame.assert_not_called()

    def test_portrait_paints_without_type_and_only_uses_authorized_reference(self):
        from songcut_desktop import autocut,providers
        w,t=self.review_song()
        c=self.core
        ref=self.folder/'sheet.png'
        scene=self.folder/'scene.png'
        c.Image.new('RGB',(32,32),'orange').save(ref)
        c.Image.new('RGB',(400,300),'navy').save(scene)
        w.cfg['profiles']={t['artist']:dict(agent_art=True,agent_ref=str(ref))}
        t.update(art_policy=c.PORTRAIT,ref=str(scene))
        def paint(request,done):
            self.assertEqual(request['ref'],str(ref))
            self.assertIn('严禁出现任何文字',providers.art_brief(request))
            done(str(scene),'','')
        with patch.object(autocut,'image_ready',return_value=True),patch.object(w,'generate_art',side_effect=paint):
            autocut.automatic_cover(w)
            self.assertNotEqual(t['cover'],str(scene))
            self.assertIn(t['cover'],t['ai_covers'])
            with c.Image.open(t['cover']) as result:self.assertEqual(result.size,(1600,1200))

    def test_cover_policy_is_independent_of_portrait_permission(self):
        from songcut_desktop import autocut,agent_direction
        w,t=self.review_song()
        c=self.core
        cutout=self.folder/'character.png'
        scene=self.folder/'scene.png'
        im=c.Image.new('RGBA',(100,120),(0,0,0,0))
        im.paste((100,180,210,255),(20,10,80,100))
        im.save(cutout)
        c.Image.new('RGB',(320,240),'navy').save(scene)
        w.cfg['profiles']={t['artist']:dict(cutout=str(cutout),agent_art=False,ai_background=True)}
        t.update(art_policy=c.BACKGROUND)
        def paint(request,done,**kwargs):
            self.assertEqual(request['ref'],'')
            self.assertEqual(request['art_policy'],c.BACKGROUND)
            done(str(scene),'','')
        with patch.object(autocut,'image_ready',return_value=True), \
                patch.object(w,'generate_art',side_effect=paint) as draw, \
                patch.object(agent_direction,'generate_cover') as portrait:
            self.assertIn('待确认',self.submit_wait(w,'自动歌切'))
            with c.Image.open(t['cover']) as result:self.assertEqual(result.size,(1600,1200))
            self.assertIn(t['cover'],t['ai_covers'])
            self.assertFalse(t.get('background'))
            self.assertEqual(t['art_policy'],c.BACKGROUND)
            old=t['cover']
            self.submit_wait(w,'自动歌切')
            self.assertEqual(t['cover'],old)
            w.automatic_plan=True
            t.update(cover='',art_policy=c.COMPOSE,background=str(scene))
            w.execute('cover',None)
            self.assertTrue(Path(t['cover']).is_file())
            self.assertNotEqual(t['cover'],old)
            draw.assert_called_once()
            portrait.assert_not_called()

    def test_stage_background_does_not_need_or_allow_portrait_generation(self):
        from songcut_desktop import autocut,providers
        w,t=self.review_song()
        c=self.core
        w.cfg['profiles']={t['artist']:dict(mode=c.STAGE,agent_art=False,ai_background=True)}
        t.update(frame_only=True,art_policy=c.LOCAL)
        with patch.object(autocut,'image_ready',return_value=True), \
                patch.object(autocut,'deep_enabled',return_value=True), \
                patch.object(providers,'chat',return_value=dict(mode='stage',reason='保留动作',cover='舞台灯光')) as model, \
                patch.object(w,'generate_art') as paint:
            self.assertIn('待确认',self.submit_wait(w,'自动歌切'))
            self.assertEqual(t['clip_proposal']['mode'],c.STAGE)
            self.assertEqual(set(model.call_args.args[2]['allowed']),{'stage','radio','live','concert','player'})
            self.assertFalse(model.call_args.args[2]['形象生图授权'])
            paint.assert_not_called()
            with patch.object(w,'start_plan') as start:
                self.submit_wait(w,'确认制作')
                start.assert_called_once()

    def test_automatic_frame_only_and_missing_local_art_never_send_portrait(self):
        from songcut_desktop import autocut,agent_direction
        w,t=self.review_song()
        c=self.core
        with patch.object(autocut,'can_draw',return_value=True), \
                patch.object(agent_direction,'generate_cover') as portrait,patch.object(w,'generate_art') as draw:
            t.update(frame_only=True,art_policy=c.LOCAL)
            self.assertIn('待确认',self.submit_wait(w,'自动歌切'))
            self.assertTrue(Path(t['cover']).is_file())
            with patch.object(autocut,'local_cover') as frames:
                w.execute('redraw_cover',None)
                w.finish()
                frames.assert_called_once()
                self.assertTrue(frames.call_args.kwargs['alternate'])
            t.update(art_policy=c.BACKGROUND,frame_only=False)
            t['clip_proposal']['cover_style']='background'
            w.cfg['profiles']={t['artist']:dict(ai_background=True)}
            self.assertIn('缺少有效的透明人物 PNG',self.submit_wait(w,'换一个封面'))
            self.assertTrue(Path(t['cover']).is_file())
            draw.assert_not_called()
            portrait.assert_not_called()

    def test_performer_optional_settings_and_custom_signature(self):
        from songcut_desktop import performers
        w=self.window()
        d=performers.Manager(w)
        d.name.setText('原名')
        d.agent_art.click()
        self.assertFalse(d.ref_row.isHidden())
        d.agent_art.click()
        self.assertTrue(d.ref_row.isHidden())
        d.posting.click()
        self.assertFalse(d.post_card.isHidden())
        d.description.setPlainText('歌回精选\n演唱：@原名')
        d.default_tags.setText('歌切,女声,歌切')
        d.name.setText('新名')
        self.assertEqual(d.description.toPlainText(),'歌回精选\n演唱：@新名')
        self.assertEqual(d.values()['default_tags'],'歌切，女声')
        d.same_name.click()
        d.mention.clear()
        d.mention.setText('@实际昵称')
        d.name.setText('艺名')
        self.assertEqual(d.values()['mention'],'实际昵称')
        self.assertEqual(d.values()['description'],'歌回精选\n演唱：@实际昵称')
        d.reset_tags.click()
        self.assertEqual(d.values()['default_tags'],'翻唱，歌切，艺名')
        d.category.clear()
        d.basic.click()
        self.assertTrue(d.post_card.isHidden())
        d.save(False)
        self.assertIsNone(d.change)
        self.assertTrue(d.posting.isChecked())
        d.category.setText('音乐')
        d.save(False)
        self.assertIsNotNone(d.change,d.error.text())
        w.save_performer(*d.change)
        edit=performers.Manager(w)
        self.assertEqual(edit.values(),d.change[1])
        edit.name.setText('新艺名')
        self.assertEqual(edit.values()['mention'],'实际昵称')
        self.assertEqual(edit.values()['description'],'歌回精选\n演唱：@实际昵称')
        edit.close()

    def test_performer_create_entry_and_legacy_fields(self):
        from songcut_desktop import performers,agent
        w,t=self.rendered_clip()
        old=performers.profile({},t['artist'])
        old.update(default_tags='旧标签',collection='旧合集',agent_art=True,agent_ref='old.png')
        w.cfg['profiles']={t['artist']:old}
        d=performers.Manager(w)
        self.assertEqual(d.values(),old)
        d.add.click()
        self.assertEqual(d.values(),performers.new_profile(''))
        d.name.setText(t['artist'])
        d.save(False)
        self.assertIsNone(d.change)
        self.assertIn('已被使用',d.error.text())
        d.name.setText('其他歌手')
        d.same_name.click()
        d.mention.clear()
        d.save(False)
        self.assertEqual(d.change[1]['mention'],'')
        self.assertNotIn('description',d.change[1])
        self.assertEqual(agent.parse('新建主播'),('people','new'))
        self.assertEqual(agent.parse('主播管理'),('people',None))
        with patch.object(w,'manage_performers') as manager:
            w.chat.change_artist(w.chat.artist.count()-1)
            manager.assert_called_once_with(create=True)

    def test_agent_new_performer_uses_same_defaults_as_manager(self):
        from songcut_desktop import performers
        w=self.window()
        t=self.core.task(kind='recording',source='demo.mkv',duration=60000,end=60000)
        w.new(t)
        w.conversation()
        with patch.object(self.module,'ask',return_value=True) as confirm:
            self.submit_wait(w,'主播：新歌手')
            confirm.assert_called_once()
        self.assertEqual(t['artist'],'新歌手')
        self.assertEqual(w.cfg['profiles']['新歌手'],performers.new_profile('新歌手'))
        self.assertEqual(w.chat.artist.currentText(),'新歌手')

    def test_apply_performer_tags_preserves_clip_production(self):
        from songcut_desktop import performers,stage
        w,t=self.rendered_clip()
        c=self.core
        key=t['artist']
        defaults=performers.profile(w.cfg,key)
        defaults.update(mode=c.STAGE,policy=c.LOCAL,default_tags='测试')
        w.cfg['profiles']={key:defaults}
        t.update(art_policy=c.PORTRAIT,art_custom=True,matte=stage.KEYS[-1],
                 frame_box=[0,0,150,250],check={'ok':True},snap={'posting':c.posting(t,w.cfg)})
        before=dict(t)
        dialog=performers.Manager(w)
        dialog.default_tags.setText('测试，标签')
        with patch.object(performers,'ask',side_effect=AssertionError('unrelated prompt')):
            dialog.save(True)
            self.assertIsNotNone(dialog.change,dialog.error.text())
            w.save_performer(*dialog.change)
        self.assertEqual(w.cfg['profiles'][key]['default_tags'],'测试，标签')
        self.assertNotIn('check',t)
        self.assertNotIn('render_history',t)
        for field in ('video_mode','matte','frame_box','art_policy','video','sample','state','title'):
            self.assertEqual(t[field],before[field],field)
        new=c.task(kind='clip',artist=key)
        performers.apply_profile(new,w.cfg,defaults=True)
        self.assertEqual(new['video_mode'],c.STAGE)

    def test_apply_performer_changes_only_edited_production_fields(self):
        from songcut_desktop import performers
        w,t=self.rendered_clip()
        c=self.core
        key=t['artist']
        defaults=performers.profile(w.cfg,key)
        sheet=self.folder/'reference.png'
        c.Image.new('RGB',(64,64),'green').save(sheet)
        defaults.update(mode=c.STAGE,policy=c.LOCAL,autodirect=False,ai_background=True,
                        agent_art=True,agent_ref=str(sheet))
        w.cfg['profiles']={key:defaults}
        dialog=performers.Manager(w)
        dialog.policy.setCurrentText(c.COMPOSE)
        with patch.object(performers,'ask',side_effect=AssertionError('cover only')):
            dialog.save(True)
            w.save_performer(*dialog.change)
        self.assertEqual(t['art_policy'],c.COMPOSE)
        self.assertEqual(t['video_mode'],c.PV)
        self.assertTrue(t['video'])
        dialog=performers.Manager(w)
        dialog.mode.setCurrentText(c.MV)
        with patch.object(performers,'ask',return_value=False) as ask:
            dialog.save(True)
            self.assertIn(c.PV,ask.call_args.args[2])
            self.assertIn(c.MV,ask.call_args.args[2])
            self.assertIsNone(dialog.change)
            self.assertEqual(t['video_mode'],c.PV)
            ask.return_value=True
            dialog.save(True)
            w.save_performer(*dialog.change)
        self.assertEqual(t['video_mode'],c.MV)
        self.assertFalse(t['video'])
        self.assertEqual(t['render_history'][0]['mode'],c.PV)
        w.request('恢复PV')
        self.assertTrue(t['video'] and t['sample'])

    def test_live_intro_return_to_pv_recovers_its_manual_opening(self):
        from songcut_desktop import render_history
        w,t=self.rendered_clip()
        t.update(intro_enabled=True,intro_range=[1500,4000],intro_policy='manual',intro_preview=[1500,4000])
        for name in ('sample','video'):render_history.mark(t,name)
        before=dict(t)
        w.mode.setCurrentText(self.core.LIVE)
        self.assertFalse(t['intro_enabled'] or t['intro_range'] or t.get('sample') or t['video'])
        self.assertFalse(self.core.intro_active(t))
        w.request('恢复多图插画 PV')
        for name in ('video_mode','video','sample','intro_enabled','intro_range','intro_preview','intro_policy'):
            self.assertEqual(t[name],before[name],name)
        self.assertTrue(self.core.intro_active(t))

    def test_redo_clip_preserves_assets_and_does_not_reconnect(self):
        from songcut_desktop import render_history,autocut
        w,t=self.rendered_clip()
        t.update(check={'ok':True},snap={'posted':False},subtitle='keep.srt',cover='keep.png',intro_enabled=True)
        old=dict(t)
        with patch.object(w.chat,'authorize_planning',side_effect=AssertionError('unexpected cloud call')):
            self.assertIn('重做成片',self.submit_wait(w,'自动歌切'))
            self.assertIn('制作阶段',self.submit_wait(w,'放弃成片'))
            self.submit_wait(w,'确认放弃')
            self.assertFalse(t['video'] or t['sample'] or t['folder'] or t.get('check') or t.get('snap'))
            self.assertEqual(t['state'],'待编辑')
            for k in ('title','subtitle','cover','start','end','video_mode'):
                self.assertEqual(t[k],old[k])
            for k in ('sample','video'):
                self.assertTrue(render_history.available(t['render_history'][0],k))
            self.assertFalse(render_history.reconnect(t))
            self.assertEqual(len(t['render_history']),1)
            with patch.object(autocut,'start_clip') as again:
                self.submit_wait(w,'自动歌切')
                again.assert_called_once_with(w,preview=True)

    def test_redo_intro_switches_only_after_success(self):
        from songcut_desktop import stage,highlight,render_history,agent_intro
        w,t=self.rendered_clip()
        t.update(intro_enabled=True,intro_preview=[1000,3000],intro_range=[1000,3000])
        w.chat.refresh()
        old=dict(t)
        self.assertIn('换一段前置',w.chat.command_list)
        self.assertIn('换一段前置',self.submit_wait(w,'因为前置的部分，音频有问题，我打算重新做'))
        with patch.object(stage,'render',side_effect=ValueError('no usable preview')):
            self.submit_wait(w,'换一段前置')
        self.assertEqual(old,t)
        preview=self.folder/'replacement.mp4'
        preview.write_bytes(b'new sample')
        def render(view,cfg,report,preview_at,avoid_intro):
            self.assertFalse(view.get('intro_range') or view.get('video'))
            self.assertEqual(avoid_intro,[[1000,3000]])
            return str(preview)
        with patch.object(stage,'render',side_effect=render),patch.object(highlight,'sample_details',
                side_effect=lambda p:[4000,6000] if p==str(preview) else [1000,3000]):
            self.assertIn('小样已就绪',self.submit_wait(w,'只换前置，先做小样'))
        self.assertEqual(t['sample'],str(preview))
        self.assertFalse(t['video'])
        self.assertEqual(t['intro_range'],[4000,6000])
        self.assertTrue(agent_intro.manual(t))
        self.assertEqual(t['render_history'][0]['video'],old['video'])
        self.assertTrue(render_history.available(t['render_history'][0],'sample'))
        self.assertEqual(w.chat.command_list[:2],['播放小样','导出正片'])

    def test_redo_protects_manual_link_draft_and_published(self):
        from songcut_desktop import render_history,clip_review
        w,t=self.rendered_clip()
        for change in (dict(rendered_mode=''),dict(locked=True),dict(bv='BV1'),
                       dict(state='待人工发布'),dict(state='待处理'),dict(state='上传中')):
            view=dict(t,**change)
            with self.assertRaises(ValueError):render_history.reopen(view)
            self.assertEqual(view['video'],t['video'])
        for text in ('不要重做成片','怎么放弃成片？','先别换前置','为什么换前置'):
            self.assertIsNone(clip_review.route(t,text,None))

    def test_redo_detects_pcm_replay_only_in_automatic_intros(self):
        import numpy as np
        from songcut_desktop import highlight
        rng=np.random.default_rng(5)
        pcm=rng.normal(0,.1,96000).astype('f')
        self.assertIsNone(highlight.repeated_audio(pcm))
        self.assertIsNone(highlight.repeated_audio(np.zeros_like(pcm)))
        self.assertIsNone(highlight.repeated_audio(np.sin(np.arange(len(pcm))*.2)))
        pcm[30616:46232]=pcm[15000:30616]
        start,lag=highlight.repeated_audio(pcm)
        self.assertAlmostEqual(lag,1301,delta=1)
        t=dict(video_mode=self.core.STAGE,intro_enabled=True,start=0,end=40000)
        vals=np.ones(800)
        with patch.object(highlight,'replay_in',side_effect=[(start,lag),None]) as check:
            chosen=highlight.choose(t,[],vals,vals,track='fixture')
            first=check.call_args_list[0].args[1]
            self.assertTrue(chosen.start>=first.end or first.start>=chosen.end)
            t['intro_range']=[2000,6000]
            self.assertEqual(highlight.choose(t,[],vals,vals,track='fixture').start,2000)
            self.assertEqual(check.call_count,2)

    def test_pv_round_trip_history_and_playback(self):
        import json
        c=self.core
        w,t=self.rendered_clip()
        before=dict(t)
        t.update(check={'ok':True},snap={'posted':False})
        w.mode.setCurrentText(c.STAGE)
        w.conversation()
        self.assertFalse(t['video'] or t['sample'] or t['folder'])
        self.assertNotIn('check',t)
        self.assertIn('查看历史成片',w.chat.command_list)
        self.assertTrue(w.chat.history_link.isVisible())
        w.chat.history_link.click()
        self.assertIn(c.PV,w.reply)
        with patch.object(w,'open_media') as play:
            w.request('播放历史成片1')
            play.assert_called_once_with(before['video'])
            w.request('播放历史小样1')
            play.assert_called_with(before['sample'])
            w.request('播放历史成片0')
            self.assertEqual(play.call_count,2)
            self.assertFalse(t['video'])
        w.stage_change(stage_scene='new-background.png')
        w.new(json.loads(json.dumps(dict(t,id='reopened'))))
        w.conversation()
        t=w.t
        w.request('恢复多图插画 PV')
        for key in ('video','sample','intro_preview','folder','video_mode','rendered_mode','state','title'):
            self.assertEqual(t[key],before[key],key)
        self.assertNotIn('snap',t)
        self.assertEqual(t['stage_scene'],'new-background.png')
        self.assertIn('播放成片',w.chat.command_list)
        for _ in range(2):
            w.mode.setCurrentText(c.STAGE)
            w.mode.setCurrentText(c.PV)
            self.assertEqual(t['video'],before['video'])
            self.assertEqual(len(t['render_history']),1)

    def test_default_settings_do_not_reset_legacy_output(self):
        from PySide6.QtWidgets import QDialog
        w,t=self.rendered_clip()
        before=dict(t)
        with patch.object(QDialog,'exec',return_value=QDialog.Accepted):
            w.production_settings()
        self.assertEqual(t,before)

    def test_render_history_rejects_changed_inputs_and_outputs(self):
        from songcut_desktop import render_history as history
        c=self.core
        w,t=self.rendered_clip()
        old=dict(t)
        w.stage_change(portrait=True)
        self.assertFalse(t['video'] or t['sample'])
        self.assertIsNone(history.matching(t,c.PV))
        w.request('恢复PV')
        self.assertFalse(t['video'])
        t['portrait']=False
        t['start']+=1
        self.assertIsNone(history.matching(t,c.PV))
        t['start']-=1
        Path(old['video']).write_bytes(b'changed video')
        w.request('恢复PV')
        self.assertFalse(t['video'])
        self.assertEqual(t['sample'],old['sample'])
        self.assertEqual(t['state'],'待编辑')
        Path(old['sample']).unlink()
        self.assertIsNone(history.matching(t,c.PV))

    def test_render_modified_before_switch_cannot_be_rebound(self):
        from songcut_desktop import render_history as history
        w,t=self.rendered_clip()
        history.mark(t,'video')
        history.mark(t,'sample')
        Path(t['source']).write_bytes(b'changed source')
        w.mode.setCurrentText(self.core.STAGE)
        w.mode.setCurrentText(self.core.PV)
        self.assertFalse(t['video'] or t['sample'])
        self.assertTrue(history.available(t['render_history'][0],'video'))

    def test_multiple_render_modes_keep_independent_outputs(self):
        c=self.core
        w,t=self.rendered_clip()
        pv=t['video']
        w.mode.setCurrentText(c.STAGE)
        video=self.folder/'stage.mkv'
        video.write_bytes(b'stage')
        w.update_task(video=str(video),rendered_mode=c.STAGE,folder=str(self.folder))
        w.mode.setCurrentText(c.PV)
        self.assertEqual(t['video'],pv)
        w.mode.setCurrentText(c.STAGE)
        self.assertEqual(t['video'],str(video))
        self.assertFalse(t.get('sample'))
        self.assertEqual(len(t['render_history']),2)

    def test_mode_wheel_and_locked_projects(self):
        from PySide6.QtCore import Qt,QPoint,QPointF
        from PySide6.QtGui import QWheelEvent
        w,t=self.rendered_clip()
        for box in (w.mode,):
            event=QWheelEvent(QPointF(),QPointF(),QPoint(),QPoint(0,120),Qt.NoButton,
                              Qt.NoModifier,Qt.NoScrollPhase,False)
            box.wheelEvent(event)
            self.assertFalse(event.isAccepted())
            self.assertEqual(box.currentText(),self.core.PV)
        t['locked']=True
        w.request('恢复常规歌切')
        self.assertTrue(t['video'])
        self.assertEqual(t['video_mode'],self.core.PV)
        self.assertNotIn('render_history',t)

    def test_chat_links_keep_drafts_and_never_post(self):
        from songcut_desktop.agent_ui import ChatMessage
        from PySide6.QtCore import Qt
        w,t=self.rendered_clip()
        chat=w.chat
        chat.append('user','「上传并填稿」')
        chat.append('assistant','「投稿资料」「上传并填稿」「原唱：歌手名」「导出正片」')
        def message(i):
            return chat.stream.itemAt(chat.stream.count()+i).widget().findChild(ChatMessage)
        self.assertEqual(message(-2).text(),'「上传并填稿」')
        label=message(-1)
        self.assertFalse(label.openExternalLinks())
        self.assertTrue(label.textInteractionFlags() & Qt.TextSelectableByMouse)
        def click(key):
            label.linkActivated.emit(key)
            self.app.processEvents()
        with patch.object(w,'request') as request:
            click('step:1')
            self.assertEqual(chat.input.toPlainText(),'上传并填稿')
            self.assertTrue(chat.send_hint.isVisible())
            click('step:2')
            self.assertEqual(chat.input.toPlainText(),'原唱：')
            chat.send()
            request.assert_not_called()
            chat.input.insertPlainText('小明')
            click('step:3')
            click('file:///unknown')
            request.assert_not_called()
            click('step:0')
            request.assert_called_once_with('投稿资料')
            self.assertEqual(chat.input.toPlainText(),'原唱：小明')
            chat.follow_link('another-project','投稿资料')
            with patch.object(w,'busy',True):
                click('step:0')
            self.assertEqual(request.call_count,1)

    def test_chat_lyrics_link_opens_first_flagged_line(self):
        from songcut_desktop import songbook
        from songcut_desktop.agent_ui import ChatMessage
        from songcut_desktop.lyric_ui import Audition
        from PySide6.QtWidgets import QDialog,QPushButton
        from PySide6.QtTest import QTest
        w=self.window()
        src=self.video()
        sub=self.folder/'test.srt'
        sub.write_text(''.join(f'{i+1}\n00:00:0{i},000 --> 00:00:0{i},800\n测试{i}\n\n' for i in range(4)),'utf8')
        t=self.core.task(kind='clip',artist='测试',song='测试',source=str(src),identity=self.core.stamp(src),
                         start=0,end=4000,duration=4000,subtitle=str(sub),sample=str(src),lyric_review=[1,3])
        t['lyric_key']=songbook.signature(t)
        w.new(t)
        w.conversation()
        chat=w.chat
        original='2 句建议试听，已在「试听调整」中标黄。'
        chat.append('assistant',original)
        chat.refresh()
        self.assertIn('微调歌词',chat.command_list)
        self.assertIn('微调歌词',[btn.text() for btn in chat.prompts])
        msg=chat.stream.itemAt(chat.stream.count()-1).widget().findChild(ChatMessage)
        self.assertIn('微调歌词',msg.text())
        self.assertEqual(chat.history.recent(chat.project)[-1],('assistant',original))
        seen=[]
        def visit(dialog):
            panel=dialog.findChild(Audition)
            seen.append(panel.target.currentText())
            next(b for b in dialog.findChildren(QPushButton) if b.text()=='下一处待听').click()
            seen.append(panel.target.currentText())
            dialog.reject()
        with patch.object(QDialog,'exec',visit),patch.object(Audition,'listen') as listen:
            msg.linkActivated.emit('step:0')
            QTest.qWait(50)
        self.assertEqual(seen,['02   待听 · 测试1','04   待听 · 测试3'])
        self.assertEqual(listen.call_count,2)
        self.assertEqual(t['lyric_review'],[1,3])

    def test_markdown_history_and_disclosures(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QPushButton
        from songcut_desktop.agent_ui import ChatMessage
        w=self.window()
        chat=w.chat
        original=('候选 2 段，歌名待核 1 段。仍需试听 2 段。\n'
                  '自动拆分 · 甲结束 00:01:23.400，乙开始 00:01:24.510。\n'
                  '待核歌名 · 第 2 段\n已保存候选，可发“撤销调整”。')
        chat.append('user','**原话** <img src="file:///local">')
        chat.append('assistant',original)
        chat.refresh()
        QTest.qWait(60)
        line=chat.stream.itemAt(chat.stream.count()-1).widget()
        user=chat.stream.itemAt(chat.stream.count()-2).widget().findChild(ChatMessage)
        self.assertEqual(user.textFormat(),Qt.PlainText)
        self.assertIn('**原话**',user.text())
        msg,split,logs=line.findChildren(ChatMessage)
        buttons=line.findChildren(QPushButton,'disclosure')
        self.assertEqual(len(buttons),2)
        self.assertNotIn('**',msg.text())
        self.assertIn('02',msg.text())
        self.assertTrue(split.isHidden() and logs.isHidden())
        buttons[0].click()
        QTest.qWait(50)
        self.assertTrue(split.isVisible() and logs.isHidden())
        self.assertIn('甲 → 乙',split.text())
        buttons[0].click()
        buttons[1].click()
        self.assertTrue(split.isHidden() and logs.isVisible())
        self.assertEqual(chat.history.recent(chat.project)[-1],('assistant',original))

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
        self.assertFalse(hasattr(w,'tools_window') or hasattr(w,'stack'))
        for command in ('切点与正片','打开剪辑窗口','标题与封面','投稿核验','编辑标题'):
            w.chat.submit(command)
            self.assertFalse(w.settings_window.isVisible(),command)
            self.assertIsNone(self.app.activeModalWidget())
            self.assertIs(w.centralWidget(),w.chat)
            self.assertTrue(w.chatting())
            self.assertEqual(w.chat.input.toPlainText(),"草稿")
            self.assertIs(w.t,clips[0])
            if command=='投稿核验':self.assertIn('## 投稿资料',w.reply)
        w.chat.submit('设置')
        self.assertTrue(w.settings_window.isVisible())
        w.settings_window.reject()
        self.assertTrue(w.chatting())

    def test_inline_child_double_click_shift_save_and_return(self):
        from songcut_desktop import render_history
        w,root,parts=self.dispute()
        child=w.make_clip(parts[1],2)
        sample=self.folder/'old-preview.mp4'
        sample.write_bytes(b'old')
        child.update(sample=str(sample),subtitle='fixture.srt',lyric_offset=80)
        render_history.mark(child,'sample')
        w.new(child)
        w.conversation()
        chat=w.chat
        chat.input.setPlainText('未发送')
        chat.tree.itemDoubleClicked.emit(chat.items[child['id']],0)
        self.assertTrue(chat.desk.single and chat.desk.wave.isVisible())
        self.assertTrue(chat.monitor.isVisible())
        self.assertFalse(chat.desk.library.isVisible())
        self.assertIsNone(self.app.activeModalWidget())
        self.assertEqual(chat.input.toPlainText(),'未发送')
        self.assertEqual(chat.desk.wave.region,(950000,1482000))
        self.assertFalse(chat.desk.prev.isVisible())
        self.submit_wait(w,'开头提前45秒')
        self.assertEqual(chat.desk.wave.region,(905000,1482000),w.reply)
        self.assertEqual(child['start'],950000)
        chat.desk.close_cut.click()
        self.assertFalse(chat.desk.single or chat.monitor.isVisible())
        chat.cut_btn.click()
        self.assertEqual(chat.desk.wave.region,(905000,1482000))
        chat.desk.save.click()
        self.assertEqual(child['start'],905000,w.reply)
        self.assertEqual(child['lyric_offset'],45080)
        self.assertFalse(child['sample'])
        self.assertEqual(child['render_history'][0]['sample'],str(sample))
        self.assertTrue(sample.exists())
        self.assertEqual(root['candidates'][1]['start'],950000)
        self.assertEqual(child['suggested']['start'],950000)
        self.assertFalse(chat.desk.save.isVisible())
        chat.tree.setCurrentItem(chat.items[root['id']])
        self.assertFalse(chat.desk.single)
        self.assertTrue(chat.desk.library.isVisible())
        self.assertIs(chat.monitor.parent(),chat.column)
        self.assertIn((950000,1482000),w.existing())
        self.assertEqual(next(t for t in w.store.load()[1] if t['id']==child['id'])['start'],905000)

    def test_inline_child_gallery_and_locked_export(self):
        w,t=self.review_song()
        image=self.folder/'cover.png'
        self.core.Image.new('RGB',(800,600),'teal').save(image)
        w.update_task(cover=str(image))
        w.conversation()
        self.assertTrue(w.chat.gallery.isVisible())
        w.chat.cut_btn.click()
        self.assertTrue(w.chat.desk.single)
        self.assertFalse(w.chat.gallery.isVisible())
        self.submit_wait(w,'标题与封面')
        self.assertTrue(w.chat.gallery.isVisible())
        self.assertFalse(w.chat.desk.single)
        self.assertIsNone(self.app.activeModalWidget())
        t.update(video=t['source'],locked=True,state='上传中')
        w.chat.refresh()
        w.chat.tree.itemDoubleClicked.emit(w.chat.items[t['id']],0)
        self.assertIn('## 投稿资料',w.reply)
        self.assertFalse(w.chat.cut_btn.isVisible())
        self.submit_wait(w,'打开剪辑')
        self.assertFalse(w.chat.desk.single)

    def test_inline_child_cut_commands_and_completed_history(self):
        w,t=self.review_song()
        t.update(video=t['source'],rendered_mode=self.core.LIVE)
        w.conversation()
        self.submit_wait(w,'调整切点')
        self.assertIn('已预填',self.submit_wait(w,'起点延后半秒'))
        w.chat.desk.close_cut.click()
        self.submit_wait(w,'还原切点')
        self.assertEqual(w.chat.desk.wave.region,(0,4000))
        self.assertTrue(t['video'])
        self.submit_wait(w,'终点提前1秒')
        with patch.object(w,'export') as export:
            self.assertIn('尚未保存',self.submit_wait(w,'导出正片'))
            export.assert_not_called()
        w.chat.desk.close_cut.click()
        self.assertIn('已保存单曲切点',self.submit_wait(w,'保存切点'))
        self.assertEqual(t['end'],3000)
        self.assertFalse(t['video'])
        self.assertEqual(t['render_history'][0]['video'],t['source'])
        self.assertTrue(Path(t['source']).is_file())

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
            for status in ("上传中","核验中"):
                clips[1].update(locked=True,state=status)
                w.chat.delete_projects({root["id"],clips[1]["id"]})
            self.assertEqual(warn.call_count,2)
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
                self.assertFalse(hasattr(w.chat,'mode'))
                self.assertEqual(w.chat.planning_badge.text(),w.cfg['deep'])
                self.assertFalse(w.chat.authorize_planning())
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

    def test_auto_services_persist_revoke_and_exclude_upload_and_external_jobs(self):
        from songcut_desktop import providers,studio,agent_ui,kling
        w=self.window()
        self.assertFalse(self.core.auto_services(w))
        w.auto_services_box.setChecked(True)
        self.assertTrue(w.save_settings())
        w.close()
        w=self.window()
        self.assertTrue(w.auto_services_box.isChecked())
        self.assertTrue(self.core.auto_services(w))
        self.assertFalse(w.chat.fee_status.isHidden())
        with patch.object(studio,'ask',return_value=False) as prompt:
            self.assertFalse(studio.ToolHost.confirm_upload(w,'上传'))
            prompt.assert_called_once()
        with self.assertRaises(ValueError):
            kling.guard(dict(w.cfg,image_service=kling.ASK))
        with patch.object(providers,'key',return_value='dummy'),patch.object(agent_ui,'ask',return_value=False) as ask:
            self.assertTrue(w.chat.authorize_planning())
            ask.assert_not_called()
            w.mcp.job={'action':'scan'}
            self.assertFalse(self.core.auto_services(w))
            w.mcp.job=None
            w.request('停止云端规划')
            self.assertFalse(w.chat.authorize_planning())
            ask.assert_called_once()
        w.request('恢复逐次确认')
        self.assertFalse(self.core.auto_services(w))
        self.assertFalse(w.auto_services_box.isChecked())
        self.assertFalse(w.store.load()[0]['auto_services'])

    def test_composer_model_changes_only_saved_model_and_preserves_drafts(self):
        w=self.window()
        chat=w.chat
        first=w.cfg['deep']
        second=w.deep.itemText(1)
        self.assertNotEqual(first,second)
        chat.input.setPlainText('整理候选，先别导出')
        w.cfgfields['uid'].setText('1234567')
        w.deep.setCurrentText(second)
        chat.refresh()
        self.assertEqual(chat.planning_badge.text(),first)
        chat.model_menu()
        choices=chat.planning_badge.menu().actions()
        self.assertTrue(choices[0].isChecked())
        with patch.object(w.store,'save',side_effect=OSError('写入失败')),patch.object(w,'warn') as warn:
            choices[1].trigger()
            warn.assert_called_once()
            self.assertEqual((chat.planning_badge.text(),w.cfg['deep']),(first,first))
        choices[1].trigger()
        self.assertEqual(chat.planning_badge.text(),second)
        self.assertEqual(w.deep.currentText(),second)
        saved=w.store.load()[0]
        self.assertEqual((saved['deep'],saved['uid']),(second,''))
        self.assertEqual(chat.input.toPlainText(),'整理候选，先别导出')
        self.assertFalse(chat.cloud_allowed)
        w.close()
        reopened=self.window()
        self.assertEqual(reopened.chat.planning_badge.text(),second)
        reopened.deep.setCurrentText(first)
        self.assertTrue(reopened.save_settings())
        self.assertEqual(reopened.chat.planning_badge.text(),first)

    def test_composer_import_runs_once_and_respects_existing_input(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w=self.window()
        chat=w.chat
        self.assertFalse(chat.send_btn.isEnabled())
        with patch.object(w,'request') as request:
            chat.commands.click()
            self.assertTrue(chat.hints.isVisible())
            QTest.keyClick(chat.input,Qt.Key_Escape)
            chat.prompts[0].click()
            request.assert_called_once_with('导入录播')
            chat.input.setPlainText('保留草稿')
            chat.prompts[1].click()
            self.assertEqual(chat.input.toPlainText(),'保留草稿')
            self.assertTrue(chat.send_btn.isEnabled())
            request.assert_called_once_with('导入录播')
        before=chat.input.height()
        chat.input.setPlainText('一行\n'*12)
        self.app.processEvents()
        self.assertGreater(chat.input.height(),before)
        self.assertLess(chat.input.height(),before*4)
        chat.input.clear()
        self.app.processEvents()
        self.assertEqual(chat.input.height(),before)

    def test_walkthrough_keeps_export_visible_with_history_and_no_lyrics(self):
        from songcut_desktop import providers,songbook,agenda
        w,t=self.review_song()
        chat=w.chat
        cover=self.folder/'cover.png'
        self.core.Image.new('RGB',(64,48),'teal').save(cover)
        t.update(sample=t['source'],cover=str(cover),render_history=[dict(sample=t['source'])])
        t['lyric_fallback']=songbook.preview_key(t)
        agenda.save(w,t['id'],dict(kind='sample',todo='old'))
        w.resize(1100,760)
        chat.refresh()
        self.app.processEvents()
        self.assertEqual(chat.current_guide[1],3)
        self.assertIn('无需再对词',chat.step_tip.text())
        self.assertTrue(chat.history_link.isVisible())
        self.assertEqual([b.property('command') for b in chat.prompts],['播放小样','导出正片','自动对词'])
        self.assertEqual([b.property('command') for b in chat.prompts if b.property('primary')],['导出正片'])
        self.assertIn('查看历史成片',chat.command_list)
        with patch.object(w,'export') as export,patch.object(w,'sync_lyrics') as sync, \
                patch.object(w,'send') as upload,patch.object(providers,'chat') as remote:
            for query in ('下一步','怎么用？','那下一步呢','新手指引','怎么下一步','我该怎么做'):
                msg=self.submit_wait(w,query)
                self.assertIn('导出正片',msg)
                self.assertIn('从录播到投稿',msg)
            chat.guide_help.click()
            self.assertIn('导出正片',w.reply)
            chat.gallery.thumbs['cover'].click()
            self.assertIn('导出正片',[b.property('command') for b in chat.prompts])
            chat.picture_context.click()
            export.assert_not_called()
            chat.prompts[1].click()
            export.assert_called_once()
            sync.assert_not_called()
            upload.assert_not_called()
            remote.assert_not_called()

    def test_progress_family_jump_keeps_draft_checks_and_never_produces(self):
        from songcut_desktop import providers
        w,root,clips,source=self.built_songs()
        clips[1].update(sample=str(source),cover=str(source))
        clips[2].update(video=str(source),state='已登记发布',bv='BV123')
        chat=w.chat
        w.resize(1080,720)
        w.conversation()
        self.assertEqual([b.text() for b in chat.phases[2:]],['制作 1','导出 1','投稿 2'])
        self.assertEqual(chat.picker.items[1].text(4),'待导出')
        self.assertEqual(chat.current_guide[1],2)
        chat.picker.restore_selection([5])
        self.assertEqual(chat.current_guide[1],1)
        chat.input.setPlainText('未发送的草稿')
        self.assertTrue(chat.track.isVisible())
        with patch.object(providers,'chat') as cloud,patch.object(w,'send') as send,patch.object(w,'export') as export:
            chat.phases[4].click()
            self.assertEqual(chat.track.list.count(),2)
            self.assertIn('已登记 1 首',chat.track.note.text())
            chat.phases[3].click()
            self.assertEqual(chat.track.list.count(),1)
            chat.track.list.itemClicked.emit(chat.track.list.item(0))
            self.assertIs(w.t,clips[1])
            self.assertEqual(chat.current_guide[1],3)
            self.assertIsNone(chat.track.opened)
            chat.tree.setCurrentItem(chat.items[root['id']])
            self.assertEqual(chat.picker.selected(),[5])
            self.assertEqual(chat.input.toPlainText(),'未发送的草稿')
            chat.input.clear()
            for msg in ('项目进度','这场录播做完几首了？','现在进度怎么样'):
                reply=self.submit_wait(w,msg)
                self.assertIn('小城夏天',reply)
                self.assertIn('已登记发布',reply)
                self.assertIn('待导出',reply)
            cloud.assert_not_called()
            send.assert_not_called()
            export.assert_not_called()

    def test_progress_recording_advances_and_returns_after_rework(self):
        w,root,clips,source=self.built_songs()
        chat=w.chat
        for clip in clips[1:]:
            clip.update(sample=str(source),cover=str(source))
        w.conversation()
        self.assertEqual(chat.current_guide[1],3)
        chat.prompts[0].click()
        self.assertEqual(chat.track.list.count(),3)
        chat.phases[3].click()
        self.assertTrue(chat.next_bar.isVisible())
        for clip in clips:
            clip.update(video=str(source))
        w.conversation()
        self.assertEqual(chat.current_guide[1],4)
        self.assertEqual(chat.prompts[0].property('command'),'查看投稿')
        for clip in clips:
            clip.update(state='已登记发布')
        w.conversation()
        self.assertEqual([b.property('state') for b in chat.phases],['done']*5)
        clips[1].update(state='待编辑',sample='',video='')
        w.conversation()
        self.assertEqual(chat.current_guide[1],2)
        self.assertEqual(chat.picker.items[1].text(4),'待制作小样')
        chat.running(True)
        self.assertTrue(chat.track.isVisible())
        self.assertFalse(chat.track.isEnabled())
        chat.running(False)
        self.assertTrue(chat.track.isEnabled())

    def test_progress_only_suggests_current_queue_and_search_matches_child(self):
        from songcut_desktop import agenda
        w,root,clips,source=self.built_songs()
        chat=w.chat
        clips[2].update(sample=str(source),cover=str(source))
        todo=[dict(id=t['id'],song=t['song'],stamp=agenda.stamp(t)) for t in clips]
        agenda.save(w,root['id'],dict(kind='batch',todo=todo))
        w.conversation()
        self.assertEqual(chat.prompts[0].property('command'),'继续任务')
        self.assertIn('2 首',chat.stage_label.text())
        chat.search.setText('待导出')
        self.assertEqual(chat.matches,{clips[2]['id']})
        chat.search.clear()
        for t in clips:
            t.update(video=str(source))
        w.conversation()
        self.assertEqual(chat.current_guide[1],4)
        self.assertEqual(chat.prompts[0].property('command'),'查看投稿')
        self.assertEqual(agenda.read(w,root['id'])['todo'],todo)

    def test_progress_proposal_and_changed_scope_keep_confirmation(self):
        from songcut_desktop import providers
        w,t=self.review_song()
        self.submit_wait(w,'自动歌切')
        with patch.object(providers,'chat') as cloud:
            self.assertIn('确认制作',self.submit_wait(w,'项目进度'))
            t['start']+=200
            self.assertIn('更新方案',self.submit_wait(w,'项目进度'))
            self.assertEqual(w.chat.current_guide[1],2)
            self.assertTrue(t['clip_proposal'])
            self.assertFalse(t.get('sample'))
            cloud.assert_not_called()

    def test_progress_product_and_checked_draft_are_distinct_from_published(self):
        w=self.window()
        w.cfg.update(uid='12345',profiles={'主播':{'mention':'昵称'}})
        source=self.video()
        t=self.core.task(kind='product',video=str(source),cover=str(source),song='示例',artist='主播',
                         title='示例标题',original='原唱',statement=self.core.STATEMENTS[1],folder=str(self.folder))
        w.new(t)
        t.update(state='待人工发布',snap=self.core.snapshot(t,w.cfg),check={'ok':True})
        w.conversation()
        chat=w.chat
        self.assertEqual([b.property('state') for b in chat.phases],['done','skip','skip','skip','now'])
        self.assertIn('亲自发布',chat.step_tip.text())
        self.assertIn('待网页发布',self.submit_wait(w,'项目进度'))
        from songcut_desktop import submission_status
        with patch.object(submission_status,'lookup',return_value=[('已发布',dict(state='已登记发布',bv='BV123'))]) as search:
            btn=next(b for b in chat.prompts if b.property('command')=='查投稿状态')
            btn.click()
            end=time.monotonic()+5
            while w.busy and time.monotonic()<end:
                self.app.processEvents()
                time.sleep(.01)
            self.assertEqual(search.call_count,1)
            self.assertEqual(t['state'],'已登记发布')
        w.conversation()
        self.assertEqual(chat.phases[-1].property('state'),'done')
        self.assertIn('BV123',self.submit_wait(w,'项目进度'))

    def test_walkthrough_new_recording_and_selection(self):
        w=self.window()
        chat=w.chat
        self.assertEqual(chat.current_guide[1],0)
        self.assertIn('导入录播',self.submit_wait(w,'怎么开始'))
        w.new(self.core.task(kind='recording',source='demo.mkv',duration=80000,end=80000))
        w.conversation()
        self.assertEqual(chat.current_guide[1],1)
        self.assertIn('自动歌切',chat.step_tip.text())
        chat.prompts[0].click()
        self.assertEqual(chat.input.toPlainText(),'自动歌切')
        self.assertTrue(chat.send_hint.isVisible())
        chat.input.clear()
        self.assertTrue(chat.send_hint.isHidden())

    def test_next_steps_follow_real_selection_and_preserve_draft(self):
        from PySide6.QtCore import Qt
        w,t,parts=self.dispute()
        chat=w.chat
        p=chat.picker
        p.songs.setCurrentItem(p.items[3])
        self.assertEqual(chat.command_list[:2],['试听这首','重查这首'])
        p.items[2].setCheckState(0,Qt.Checked)
        self.assertEqual(chat.command_list[0],'建立项目')
        self.assertIn('单曲项目',chat.step_tip.text())
        self.assertNotIn('合并勾选片段',chat.command_list)
        chat.input.setPlainText('留给这场录播的草稿')
        p.items[1].setCheckState(0,Qt.Checked)
        self.assertIn('合并勾选片段',chat.command_list)
        self.assertTrue(chat.next_bar.isHidden())
        chat.desk.search.setText('旧歌名')
        self.assertEqual(chat.command_list[0],'查看勾选的歌曲')
        self.assertEqual(chat.input.toPlainText(),'留给这场录播的草稿')
        chat.input.clear()
        self.assertTrue(chat.next_bar.isVisible())
        chat.desk.uncheck()
        self.assertNotIn('建立项目',chat.command_list)
        chat.running(True)
        self.assertTrue(chat.next_bar.isHidden())
        chat.running(False)
        self.assertTrue(chat.next_bar.isVisible())

    def test_export_steps_take_priority_over_auto_selected_cover(self):
        from PIL import Image
        from songcut_desktop import agent
        w=self.window()
        chat=w.chat
        cover=self.folder/'cover.png'
        old=self.folder/'old.png'
        for path in (cover,old):
            Image.new('RGB',(40,30),'red').save(path)
        video=self.folder/'finished.mkv'
        video.touch()
        t=self.core.task(kind='clip',song='测试',artist='测试主播',cover=str(cover),covers=[str(old)],
                         sample=str(video),source='demo.mkv',start=0,end=5000,duration=6000)
        w.new(t)
        w.conversation()
        chat.append('assistant','已有对话')
        self.assertTrue(chat.next_bar.isVisible())
        self.assertEqual(chat.command_list[:2],['播放小样','导出正片'])
        chat.gallery.thumbs['cover'].click()
        self.assertEqual(chat.command_list[:2],['对比上一版','撤销改图'])
        with patch.object(w,'export',side_effect=lambda:t.update(video=str(video),rendered_mode=t['video_mode'])):
            self.submit_wait(w,'导出成品')
        expected=['播放成片','打开目录','生成标题']
        self.assertEqual([b.text() for b in chat.prompts],expected)
        self.assertTrue(chat.picture_context.isHidden())
        self.assertIn('待补原唱、标题',chat.stage_label.text())
        self.assertIn('撤销改图',chat.command_list)
        self.assertEqual(len(chat.command_list),len(set(chat.command_list)))
        self.assertTrue(all(agent.parse(s) for s in chat.command_list))
        with patch.object(w,'request') as request:
            chat.input.setPlainText('／')
            self.assertEqual([chat.hints.item(i).text() for i in range(3)],expected)
            chat.input.setPlainText('/导出成品')
            self.assertEqual(chat.hints.currentItem().text(),'导出正片')
            chat.input.clear()
            chat.gallery.thumbs['cover'].click()
            chat.picture_context.click()
            self.assertEqual(chat.command_list[:3],expected)
            chat.prompts[2].click()
            self.assertEqual(chat.input.toPlainText(),'生成标题')
            request.assert_not_called()
        chat.input.clear()
        t['titles']=['标题甲','标题乙']
        chat.refresh()
        self.assertEqual(chat.command_list[2],'查看候选标题')
        self.submit_wait(w,'查看候选标题')
        self.assertIn('标题乙',chat.history.recent(t['id'])[-1][1])
        self.assertEqual(chat.command_list[:2],['用第1个标题','用第2个标题'])
        self.submit_wait(w,'用第2个标题')
        self.assertEqual(t['title'],'标题乙')
        self.assertEqual(chat.command_list[0],'播放成片')
        video.unlink()
        chat.refresh()
        self.assertNotIn('播放成片',chat.command_list)

    def test_materials_credit_command_and_readonly_history(self):
        from songcut_desktop import songbook,agent,original_credit
        w=self.window()
        w.cfg['auto_services']=True
        video=self.video()
        cover=self.folder/'a.jpg'
        cover.write_bytes(b'cover')
        t=self.core.task(kind='product',video=str(video),artist='主播',song='曲名',title='投稿标题',
                         cover=str(cover),statement=self.core.STATEMENTS[1])
        w.new(t)
        w.conversation()
        self.assertEqual(agent.parse('帮我查一下这首歌的原唱'),('lookup_credit',None))
        self.assertNotEqual(agent.parse('不要重新核实原唱'),('lookup_credit',None))
        self.assertEqual(agent.parse('原唱：歌手名'),('set',('original','歌手名')))
        self.assertEqual(w.chat.command_list[:3],['播放成片','投稿资料','查原唱'])
        credit=self.core.credit(t['song'],'歌手甲','网易云原版署名','https://music.163.com/song?id=7')
        with patch.object(original_credit,'lookup',return_value=(credit,'')), \
                patch.object(w,'send',side_effect=AssertionError('upload')), \
                patch.object(w,'start_plan',side_effect=AssertionError('planner')):
            self.assertIn('歌手甲',self.submit_wait(w,'原唱是谁'))
            self.assertFalse(t['original'])
            self.assertIn('已补入',self.submit_wait(w,'查原唱'))
            self.assertEqual(t['original'],'歌手甲')
            self.assertEqual(t['video'],str(video))
            self.assertEqual(t['cover'],str(cover))
            self.assertEqual(w.original.text(),'歌手甲')
            self.assertIn('歌手甲',self.submit_wait(w,'投稿资料'))
            self.assertIn('仅展示结果',self.submit_wait(w,'重新核实原唱'))
            self.assertIn('投稿预检',w.chat.command_list[:3])

    def test_materials_click_in_chat_does_not_open_tools_or_change_project(self):
        from copy import deepcopy
        from songcut_desktop import providers,agent
        w=self.window()
        t=self.core.task(kind='product',artist='示例主播',song='示例歌曲',title='投稿标题',tags='标签一，标签二')
        w.new(t)
        w.cfg.update(profiles={'示例主播':dict(mention='昵称',collection='歌单',description='自定义简介 @昵称')})
        w.conversation()
        before=deepcopy(t)
        with patch.object(providers,'chat',side_effect=AssertionError('network')), \
                patch.object(w,'open_settings',side_effect=AssertionError('settings')), \
                patch.object(w,'send',side_effect=AssertionError('upload')):
            w.chat.input.setPlainText('保留输入内容')
            w.chat.materials_btn.click()
            self.assertEqual(w.chat.input.toPlainText(),'保留输入内容')
            self.assertIn('## 投稿资料 · 示例歌曲',w.reply)
            self.assertIn('### 标题\n投稿标题',w.reply)
            self.assertIn('自定义简介 @昵称',w.reply)
            self.assertIn('标签一，标签二，示例歌曲',w.reply)
            self.assertIn('歌单',w.reply)
            self.assertIn('原唱尚未确定',w.reply)
            self.assertFalse(w.settings_window.isVisible())
            self.assertNotIn('标题与封面',w.chat.command_list)
            w.chat.prompts[2].click()
            self.assertIn('## 投稿资料',w.reply)
            w.chat.input.setPlainText('/投稿资料')
            w.chat.input.fill(w.chat.hints.currentItem())
            self.assertEqual(w.chat.history.recent(t['id'])[-1],('assistant',w.reply))
            self.assertEqual(t,before)
        for text in ('查看投稿资料','打开投稿资料','看看投稿信息','请显示一下投稿资料'):
            self.assertEqual(agent.parse(text),('materials',None))
        for text in ('不要打开投稿资料','投稿资料齐了吗'):
            self.assertIsNone(agent.parse(text))
        self.submit_wait(w,'标题与封面')
        w.chat.materials_btn.click()
        self.assertFalse(w.settings_window.isVisible())
        self.assertIn('## 投稿资料',w.reply)

    def test_materials_snapshot_is_used_only_if_current_or_active(self):
        from songcut_desktop import agent
        w=self.window()
        cfg=dict(w.cfg,uid='12345',profiles={'主播':dict(mention='昵称',description='新简介')})
        cover=self.folder/'cover.jpg'
        video=self.folder/'video.mp4'
        cover.touch()
        video.touch()
        t=self.core.task(kind='product',artist='主播',song='曲名',original='歌手',title='标题',
            statement=self.core.STATEMENTS[1],cover=str(cover),video=str(video),folder=str(self.folder))
        t.update(check=dict(description='已检简介',audio=dict(codec_name='flac'),封面尺寸='1600 × 1200'),
                 snap=self.core.snapshot(t,cfg))
        self.assertIn('已检简介',agent.materials(t,cfg))
        self.assertIn('1600 × 1200',agent.materials(t,cfg))
        cover.write_bytes(b'changed')
        current=agent.materials(t,cfg)
        self.assertIn('需重新预检',current)
        self.assertIn('新简介',current)
        self.assertNotIn('已检简介',current)
        t.update(locked=True,state='上传中')
        self.assertIn('已检简介',agent.materials(t,cfg))
        self.assertNotIn('尚未上传',agent.materials(t,cfg))

    def test_posting_steps_after_upload_stay_editable(self):
        from songcut_desktop import next_steps,agent
        w=self.window()
        cfg=dict(w.cfg,uid='12345',profiles={'主播':{'mention':'昵称'}})
        cover=self.folder/'cover.jpg'
        video=self.folder/'finished.mp4'
        cover.touch()
        video.touch()
        t=self.core.task(kind='product',song='曲名',artist='主播',title='标题',original='原唱',
                         video=str(video),folder=str(self.folder),statement=self.core.STATEMENTS[1])
        def steps():
            step,menu=next_steps.guide(t,cfg=cfg)
            self.assertTrue(all(agent.parse(s) for s in menu))
            self.assertNotIn('导出正片',menu)
            self.assertEqual(list(step.commands),menu[:len(step.commands)])
            return step.commands
        self.assertNotIn('投稿预检',steps())
        t['cover']=str(cover)
        self.assertIn('投稿预检',steps())
        t.update(check={'ok':True},snap=self.core.snapshot(t,cfg))
        self.assertIn('上传并填稿',steps())
        self.assertEqual(agent.parse('发布视频'),agent.parse('上传并填稿'))
        cover.write_bytes(b'changed')
        self.assertIn('上传并填稿',steps())
        self.assertIn('投稿预检',steps())
        t.update(locked=False,state='待人工发布',snap=self.core.snapshot(t,cfg))
        self.assertEqual('查投稿状态',steps()[0])
        self.assertNotIn('核验原页',steps())
        self.assertIn('上传并填稿',steps())
        self.assertIn('生成标题',next_steps.guide(t,cfg=cfg)[1])
        t.update(bv='BV123',state='已登记发布')
        self.assertNotIn('核验原页',steps())
        self.assertIn('上传并填稿',steps())
        self.assertNotIn('登记BV',next_steps.guide(t,cfg=cfg)[1])

    def test_old_posting_records_can_be_edited_after_restart_and_restore(self):
        c=self.core
        store=c.Store(self.folder)
        self.addCleanup(store.conn.close)
        for state in ('待处理','待人工发布','已登记发布','上传中'):
            t=c.task(kind='product',locked=True,state=state,bv='BV123' if state=='已登记发布' else '',
                     log=['原记录'],title='示例标题')
            store.save(t['id'],t)
        bg=c.task(kind='product',locked=True,state='上传中',job='job')
        store.save(bg['id'],bg)
        _,tasks=store.load()
        for t in tasks:
            if t['id']==bg['id']:
                self.assertTrue(t['locked'])
                continue
            self.assertFalse(t['locked'])
            self.assertEqual(t['log'],['原记录'])
            self.assertEqual(t['title'],'示例标题')
            if t['state']=='已登记发布':self.assertEqual(t['bv'],'BV123')
            self.assertNotIn(t['state'],c.ACTIVE)
            if t['state']=='待人工发布':
                store.archive_projects([dict(t,locked=True)])
                restored,=store.restore_projects([t['id']])
                self.assertFalse(restored['locked'])
        self.assertEqual(sum(t['locked'] for t in store.load()[1]),1)

    def test_one_click_one_fill_no_persistent_lock_or_auto_retry(self):
        from songcut_desktop import agent,studio,posting
        w=self.window()
        c=self.core
        cover=self.folder/'cover.jpg'
        c.Image.new('RGB',(800,600),'navy').save(cover)
        t=c.task(kind='product',artist='主播',song='示例',title='标题',original='歌手',
                 video=str(self.video()),cover=str(cover),folder=str(self.folder),statement=c.STATEMENTS[1])
        w.cfg.update(uid='123',profiles={'主播':{'mention':'昵称'}})
        w.new(t)
        w.conversation()
        t.update(c.preflight(t,w.cfg),state='已预检')
        w.chat.refresh()
        calls=[]
        def fake_upload(task,cfg,mode):
            calls.append((mode,posting.draft_record(task)))
            if len(calls)==2:
                raise ValueError('测试中断')
            return dict(job='',state='待人工发布',message='测试核验通过')
        def wait():
            end=time.monotonic()+8
            while w.busy and time.monotonic()<end:
                time.sleep(.01)
                self.app.processEvents()
            self.assertFalse(w.busy)
            self.assertFalse(w.action)
            self.assertFalse(t['locked'])
            self.assertIn('上传并填稿',w.chat.command_list)
            self.assertTrue(w.tag.isEnabled())
            self.assertNotIn('锁定',agent.materials(t,w.cfg))
            self.assertFalse(w.store.conn.execute("select json_extract(data,'$.locked') from records where id=?",(t['id'],)).fetchone()[0])
        with patch.object(c,'script',return_value='{"state":"ready"}'), \
             patch.object(posting,'upload',side_effect=fake_upload), \
             patch.object(studio,'ask',side_effect=AssertionError('unexpected prompt')):
            w.chat.input.setPlainText('保留草稿')
            for i,state in enumerate(('待人工发布','待处理','待人工发布'),1):
                btn=next(b for b in w.chat.prompts if b.property('command')=='上传并填稿')
                btn.click()
                btn.click()
                wait()
                self.assertEqual(t['state'],state,w.chat.history.recent(t['id']))
                self.assertEqual(len(calls),i)
                self.assertEqual(w.chat.input.toPlainText(),'保留草稿')
            self.assertEqual(len(set(calls)),3)
            from songcut_desktop import submission_status
            with patch.object(submission_status,'lookup',return_value=[('审核中',dict(manager_status='审核中'))]) as search:
                self.assertIn('审核中',self.submit_wait(w,'核验原页'))
                self.assertEqual(search.call_count,1)
                self.assertIn('审核中',self.submit_wait(w,'项目进度'))
            self.assertEqual(len(calls),3)
            self.assertFalse(t.get('bv'))
            w.chat.input.setPlainText('/上传并填稿')
            w.chat.hints.itemClicked.emit(w.chat.hints.currentItem())
            wait()
            self.assertEqual(len(calls),4)
            self.submit_wait(w,'投稿核验')
            self.assertEqual(len(calls),4)
            self.submit_wait(w,'上传并填稿')
            wait()
            self.assertEqual(len(calls),5)
            w.conversation()
            self.submit_wait(w,'标题：新标题')
            self.assertEqual(t['title'],'新标题')
            self.assertNotIn('snap',t)
            self.assertIn('上传并填稿',w.chat.command_list[:3])
            self.assertEqual(len(calls),5)
            with patch.object(c,'script',return_value='{"state":"mismatch"}'):
                self.submit_wait(w,'上传并填稿')
                self.assertEqual(len(calls),5)
            with patch.object(w,'confirm_upload',return_value=False) as confirm:
                self.submit_wait(w,'发布视频')
                confirm.assert_called_once()
                self.assertEqual(len(calls),5)

    def test_export_report_keeps_paths_and_repair_times_collapsed(self):
        from songcut_desktop import chat_report
        path=r'E:\folder\测试.mkv'
        text='成片已导出并通过解码检查。\n'+path+'\n可以播放成片，或继续准备标题和封面。'
        text+='\n已自动处理 2 处插话，保留伴奏和原时长。\n单曲位置　00:01–00:02、00:03–00:04'
        report=chat_report.report(text)
        self.assertIn('测试.mkv',report.markdown)
        self.assertIn('处理 2 处',report.markdown)
        self.assertNotIn(path,report.markdown)
        self.assertEqual(report.sections,(('文件位置',path),('插话处理位置','00:01–00:02\n00:03–00:04')))

    def test_key_buttons_open_only_official_pages_without_saving(self):
        from PySide6.QtWidgets import QPushButton
        from songcut_desktop import providers, studio
        w=self.window()
        w.open_settings()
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

    def dispute(self):
        from songcut_desktop import recognition, providers
        w=self.window()
        source=self.folder/"fixture.bin"
        source.write_bytes(b"synthetic metadata only")
        parts=[dict(start=i*600000,end=i*600000+532000,song="" if i in (3,13,14,16) else "测试",
                    recognition="待核" if i in (3,13,14,16) else "高把握",reason="fixture") for i in range(17)]
        parts[1].update(start=950000,end=1482000,song="旧歌名",recognition="高把握 · 指纹命中 2 次",
                        matches=[dict(song="旧歌名")]*2,probe_count=4)
        parts[2].update(start=1500000)
        root=self.core.task(kind="recording",source=str(source),identity=self.core.stamp(source),
                            duration=10300000,end=10300000,candidates=parts)
        w.new(root)
        w.conversation()
        self.enterContext(patch.object(recognition,"fingerprint_tools",return_value=("node",None)))
        self.enterContext(patch.object(providers,"chat",side_effect=AssertionError("not a planner action")))
        self.enterContext(patch.object(w,"retry_titles",side_effect=AssertionError("not a batch retry")))
        return w,root,parts

    def submit_wait(self,w,text):
        w.chat.submit(text)
        end=time.monotonic()+10
        while w.busy and time.monotonic()<end:
            time.sleep(.02)
            self.app.processEvents()
        self.assertFalse(w.busy)
        self.assertFalse(w.action)
        return w.reply

    def test_same_title_recheck_saves_credit_and_syncs_safe_child(self):
        from songcut_desktop import autocut,song_evidence
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        part=parts[1]
        part.update(song="旧歌名",recognition="高把握")
        t['auto_pick']=autocut.pick_token(t)
        w.load()
        child=w.make_clip(part,2)
        w.new(child)
        w.select_project(t['id'])
        w.conversation()
        result=dict(part,original='首发歌手',original_source='AI 待核',recognition='高把握')
        with patch.object(song_evidence,'recheck',return_value=([result],[])):
            self.submit_wait(w,'02重新识曲')
        self.assertEqual(t['candidates'][1]['original'],'首发歌手')
        self.assertEqual(child['original'],'首发歌手')
        self.assertIn('原唱 · 首发歌手',w.reply)
        self.assertTrue(autocut.awaiting_pick(t))

    def test_checked_retry_actual_wording_and_undo(self):
        from songcut_desktop import recognition,autocut,polish,title_review
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        t['auto_pick']=autocut.pick_token(t)
        self.submit_wait(w,"候选歌曲")
        w.chat.picker.restore_selection([2,4])
        with patch.object(title_review,'ask',side_effect=AssertionError("prompt")), \
             patch.object(recognition,'fingerprint',return_value=dict(song="新歌",artist="")) as fp:
            answer=self.submit_wait(w,'勾选的歌名重新识别')
        self.assertIn('仅复核第 2、4 首',answer)
        self.assertEqual(fp.call_count,10)
        for call in fp.call_args_list:
            self.assertTrue(any(parts[i]['start']<=call.args[1]<=parts[i]['end']-12000 for i in (1,3)))
        self.assertEqual(w.chat.picker.selected(),[2,4])
        self.assertEqual([i+1 for i,(x,y) in enumerate(zip(t['candidates'],parts)) if x!=y],[2,4])
        self.assertTrue(autocut.awaiting_pick(t))
        self.submit_wait(w,'项目进度')
        self.assertEqual(w.chat.picker.selected(),[2,4])
        self.assertIn('第 2、4 首',self.submit_wait(w,'查看刚才那几首'))
        with patch.object(polish,'ask',return_value=True):
            self.submit_wait(w,"撤销调整")
        self.assertEqual(parts,t["candidates"])

    def test_checkboxes_empty_negated_filtered_and_manual_titles(self):
        from songcut_desktop import recognition
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        parts[1]['song_edited']=True
        self.submit_wait(w,'候选歌曲')
        with patch.object(recognition,'fingerprint',return_value=dict(song="异名",artist="")) as fp:
            self.assertIn('没有勾选',self.submit_wait(w,'勾选的歌名重新识别'))
            self.submit_wait(w,'勾选第2、4首')
            self.assertEqual(w.chat.picker.selected(),[2,4])
            self.submit_wait(w,'不要重新识别勾选的歌名')
            self.submit_wait(w,'为什么没识别勾选的歌名？')
            self.assertEqual(w.chat.picker.selected(),[2,4])
            self.assertIn('找不到',self.submit_wait(w,'第2、88首重新识别歌名'))
            fp.assert_not_called()
            self.submit_wait(w,'勾选的只重查未核实的歌名')
            self.assertEqual(fp.call_count,5)
            self.assertTrue(all(1800000<=c.args[1]<2332000 for c in fp.call_args_list))
            self.submit_wait(w,'取消勾选第4首')
            self.assertEqual(w.chat.picker.selected(),[2])
            self.assertIn('保留手动',self.submit_wait(w,'把我勾选的歌名都重新识别一下'))
            self.assertEqual(t['candidates'][1],parts[1])

    def test_multi_step_scoped_recognition_and_audio(self):
        from songcut_desktop import audio_review,recognition
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        self.submit_wait(w,'候选歌曲')
        w.chat.picker.restore_selection([4,14])
        with patch.object(recognition,'fingerprint',return_value=dict(song="重查结果",artist="")), \
             patch.object(audio_review,'available',return_value=True), \
             patch.object(audio_review,'extract',side_effect=AssertionError('audio upload')) as listen:
            result=self.submit_wait(w,"勾选的先识别歌名再复听，然后显示结果")
        listen.assert_not_called()
        self.assertEqual(w.chat.picker.selected(),[4,14])
        self.assertIn('仅复核第 4、14 首',result)
        self.assertIn('未发送音频',result)
        self.assertFalse(t.get('audio_notes'))
        self.assertEqual(len(w.tasks),1)

    def test_scoped_language_and_followup_never_retarget_after_renumbering(self):
        from songcut_desktop import agent,candidate_commands
        for text in ('勾选的歌名重新识别','重查勾选的歌名','帮我把已选歌曲重新识别一下',
                     '选中的歌名再查一下','我勾选的这几首歌都重新识别一下，其他别动',
                     '把打勾的歌重新识别一下','只重新识别我选中的歌名'):
            self.assertEqual(agent.parse(text)[1].steps,('retry',),text)
        self.assertEqual(candidate_commands.numbers('第2到4首、8和第十首',10),[2,3,4,8,10])
        w,t,parts=self.dispute()
        self.submit_wait(w,'候选歌曲')
        self.submit_wait(w,'勾选第2到4首')
        self.assertEqual(w.chat.picker.selected(),[2,3,4])
        self.assertIn("第 2 首",self.submit_wait(w,'查看《旧歌名》'))
        self.assertIn('多次演唱',self.submit_wait(w,'重查《测试》'))
        parts[1]['start']+=1
        self.assertIn('切点已变化',self.submit_wait(w,'再查一遍刚才那几首'))

    def test_checked_retry_followup_only_unresolved_and_no_change_on_conflict(self):
        from songcut_desktop import recognition,audio_review
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        self.submit_wait(w,'候选歌曲')
        self.submit_wait(w,'勾选第2、4首')
        def hit(_,at,tools):
            song='确认曲' if at>=1800000 else ('甲' if at<1200000 else '乙')
            return dict(song=song,artist='')
        with patch.object(recognition,'fingerprint',side_effect=hit) as fp, \
             patch.object(audio_review,'available',return_value=True), \
             patch.object(audio_review,'extract',side_effect=AssertionError('audio upload')) as listen:
            self.submit_wait(w,'勾选的重查一下，没认出来的再复听')
            self.assertEqual(fp.call_count,10)
            listen.assert_not_called()
        self.assertEqual(t['candidates'][1],parts[1])
        self.assertEqual(t['candidates'][3]['song'],'确认曲')
        self.assertEqual(w.chat.picker.selected(),[2,4])

    def test_scoped_cloud_can_classify_but_not_choose_ids_or_expand_scope(self):
        from songcut_desktop import recognition,providers,planning
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        self.submit_wait(w,'候选歌曲')
        self.submit_wait(w,'勾选第4、14首')
        with patch.object(w.chat,'authorize_planning',return_value=True), \
             patch.object(providers,'chat',return_value={'steps':['retry']}) as model, \
             patch.object(recognition,'fingerprint',return_value=None) as fp:
            self.submit_wait(w,'圈选的曲名请换个地方帮忙辨认')
            self.assertEqual(model.call_args.args[2]['目标编号'],[4,14])
            self.assertEqual(fp.call_count,10)
            for call in fp.call_args_list:
                self.assertTrue(any(parts[i]['start']<=call.args[1]<parts[i]['end'] for i in (3,13)))
            model.return_value={'steps':['scan','build']}
            self.submit_wait(w,'圈选的曲名请换个地方帮忙辨认')
            self.assertEqual(fp.call_count,10)
            self.assertEqual(len(w.tasks),1)
        ctx,_=planning.snapshot(t,w.tasks,w.existing(),[4,14],w.cfg)
        self.assertEqual(ctx['已勾选编号'],[4,14])
        self.assertNotIn(t['source'],str(ctx))

    def test_language_plan_applies_real_outcomes_and_remembers_scope(self):
        from songcut_desktop import providers,song_evidence
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        self.submit_wait(w,'勾选第2首')
        def fake(root,indices,*args,**kwargs):
            self.assertEqual(indices,[5,6])
            return [dict(parts[5],song="新歌名",recognition="高把握"),
                    dict(parts[6],song="",recognition="待核")],[]
        with patch.object(w.chat,'authorize_planning',return_value=True), \
                patch.object(providers,'chat',side_effect=[
                    dict(steps=['retry','pending_mark'],where='all'),
                    dict(steps=['show'],where='verified')]) as policy, \
                patch.object(song_evidence,'recheck',side_effect=fake) as retry, \
                patch.object(w,'start_plan') as general:
            result=self.submit_wait(w,'麻烦把06和07换个位置再查一遍，没查到的打个勾')
            self.assertIn('仅复核第 6、7 首',result)
            self.assertEqual([i+1 for i,p in enumerate(t['candidates']) if p!=parts[i]],[6])
            self.assertEqual(w.chat.picker.selected(),[2,7])
            # 07 had an old confident guess, but this lookup did not confirm it.
            result=self.submit_wait(w,'你刚才查的那几首里，已经确认的列给我看看')
            self.assertIn('第 6 首',result)
            self.assertNotIn('07 ',result)
            self.assertEqual(retry.call_count,1)
            general.assert_not_called()
            self.assertEqual(policy.call_count,2)
            for call in policy.call_args_list:
                payload=call.args[2]
                self.assertEqual(payload['目标编号'],[6,7])
                self.assertNotIn(str(t['source']),str(payload))
                self.assertNotIn('新歌名',str(payload))
            self.assertIn('换个位置',policy.call_args.args[2]['previous_goals'][0])

    def test_single_recheck_failed_does_not_reuse_prior_confidence(self):
        from songcut_desktop import providers,song_evidence,candidate_commands as cc
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        self.submit_wait(w,'候选歌曲')
        with patch.object(song_evidence,'recheck',return_value=([dict(parts[5],song='',recognition='待核')],[])):
            self.submit_wait(w,'06重新识曲')
        self.assertEqual(cc.filtered(w,[6],'pending'),[6])
        self.assertIn('最近一次复核没有确认',self.submit_wait(w,'06的歌名是怎么来的'))
        with patch.object(w.chat,'authorize_planning',return_value=True), \
                patch.object(providers,'chat',return_value=dict(steps=['mark'],where='pending')):
            self.submit_wait(w,'刚才查的那几首里没认出来的打个勾')
        self.assertEqual(w.chat.picker.selected(),[6])
        self.assertEqual(parts,t['candidates'])

    def test_scope_policy_cannot_change_target_or_append_tasks(self):
        from songcut_desktop import providers,song_evidence
        w,t,parts=self.dispute()
        self.submit_wait(w,'勾选第2、4首')
        with patch.object(w.chat,'authorize_planning',return_value=True), \
                patch.object(providers,'chat') as policy, patch.object(song_evidence,'recheck') as retry, \
                patch.object(w,'start_plan') as general:
            for answer in [dict(steps=['retry'],ids=[1]),dict(steps=['retry','refine']),
                           dict(steps=['retry','preview']),dict(steps=['retry','retry']),
                           dict(steps=['mark']),dict(steps=['retry'],where='verified'),
                           dict(steps=['retry','pending_mark']),dict(steps=[{}]),dict(steps=[])]:
                policy.return_value=answer
                self.assertIn('未执行',self.submit_wait(w,'06这首麻烦换个位置再帮我找找歌名'))
                self.assertEqual(policy.call_args.args[2]['目标编号'],[6])
            retry.assert_not_called()
            general.assert_not_called()
            self.assertEqual(w.chat.picker.selected(),[2,4])
            self.assertEqual(parts,t['candidates'])

    def test_scoped_actions_cancel_if_row_changes_during_policy(self):
        from songcut_desktop import providers,song_evidence
        w,t,parts=self.dispute()
        self.submit_wait(w,'勾选第2、4首')
        def change(*args):
            t['candidates'][3]['song']='已手改'
            return dict(steps=['retry'])
        with patch.object(w.chat,'authorize_planning',return_value=True), \
                patch.object(providers,'chat',side_effect=change),patch.object(song_evidence,'recheck') as retry:
            self.submit_wait(w,'圈选的曲名请换个地方帮忙辨认')
            retry.assert_not_called()
            self.assertIn('已变化',w.chat.history.recent(t['id'])[-1][1])

    def test_questions_and_relative_row_do_not_replan(self):
        from songcut_desktop import title_review,song_evidence
        w,t,parts=self.dispute()
        self.submit_wait(w,'勾选第2、4首')
        w.chat.picker.songs.setCurrentItem(w.chat.picker.items[4])
        with patch.object(w,'start_plan') as general, patch.object(title_review,'review') as review, \
             patch.object(song_evidence,'recheck') as retry:
            self.submit_wait(w,'下一首重新识曲')
            review.assert_called_once_with(w,6,'retry','')
            self.assertIn('识曲依据',self.submit_wait(w,'06的歌名是怎么认出来的'))
            self.submit_wait(w,'06别识曲了')
            self.submit_wait(w,'帮忙查一下06，07就算了')
            retry.assert_not_called()
            general.assert_not_called()
            self.assertEqual(w.chat.picker.selected(),[2,4])

    def test_general_planning_never_adds_segmentation_to_song_queries(self):
        w,t,parts=self.dispute()
        w.plan_project=t['id']
        w.plan_picks=[]
        w.clip_creation=False
        for goal in ('所有待核的帮忙重新识曲','06重新识曲','查查这首歌的名字','我想了解当前进度','为什么没核实'):
            w.plan_goal=goal
            _,tools=w.plan_state()
            self.assertFalse(set(tools)&{'scan','refine','local_scan','polish'},goal)
            if goal!='所有待核的帮忙重新识曲':
                self.assertNotIn('retry_titles',tools)
        w.plan_goal='检查全场连唱和漏歌'
        self.assertIn('refine',w.plan_state()[1])

    def test_scoped_build_only_and_count_mismatch(self):
        from songcut_desktop import autocut,recognition
        w,t,parts=self.dispute()
        t['artist']='示例主播'
        w.cfg['auto_services']=True
        t['auto_pick']=autocut.pick_token(t)
        self.submit_wait(w,'候选歌曲')
        self.submit_wait(w,'勾选第2、4首')
        with patch.object(autocut,'continue_after_pick',side_effect=AssertionError("preview")), \
             patch.object(recognition,'fingerprint',side_effect=AssertionError('extra lookup')):
            self.assertIn('请核对勾选',self.submit_wait(w,'这三首重新识别歌名'))
            result=self.submit_wait(w,'勾选的只建项目')
            self.assertIn('新建 2 个',result)
            self.assertEqual([x['number'] for x in w.tasks[1:]],[2,4])

    def test_checked_spans_survive_reopen_without_retargeting(self):
        w,t,parts=self.dispute()
        self.submit_wait(w,'候选歌曲')
        w.chat.picker.restore_selection([2,4])
        w.close()
        w=self.window()
        w.select_project(t['id'])
        w.chat.refresh()
        self.assertEqual(w.chat.picker.selected(),[2,4])
        w.t['candidates'][1]['end']-=250
        w.chat.refresh()
        self.assertEqual(w.chat.picker.selected(),[4])
        self.submit_wait(w,'清空勾选')
        self.assertEqual(w.chat.history.checked(t['id']),set())

    def test_selection_language_filters_and_chain_before_build(self):
        from songcut_desktop import agent
        for phrase,actions in [
                ('选中的先识别再复听，最后建项目',('retry','listen','build')),
                ('勾选的歌名重新识别，再把没识别出来的列出来',('retry','pending_show')),
                ('勾选第2、4首然后识别歌名',('mark','retry')),
                ('把我勾选的单曲生成小样',('preview',)),
                ('推荐的建立项目',('build',)),
                ('勾选的做歌切',('preview',)),
                ('只把没认出来的列给我',('show',)),
                ('帮我把完整没插话的勾上',('mark',)),
                ('只重查勾选的歌曲，先别建项目',('retry',))]:
            self.assertEqual(agent.parse(phrase)[1].steps,actions,phrase)

    def test_check_then_retry_is_one_request(self):
        from songcut_desktop import recognition
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        self.submit_wait(w,'候选歌曲')
        with patch.object(recognition,'fingerprint',return_value=dict(song='新歌名',artist='')) as fp:
            self.submit_wait(w,'勾选第2、4首然后识别歌名')
            self.assertEqual(fp.call_count,10)
            self.assertEqual(w.chat.picker.selected(),[2,4])
            self.assertEqual([n+1 for n,p in enumerate(t['candidates']) if p['song']=='新歌名'],[2,4])

    def test_local_cantonese_scopes_and_recheck(self):
        from songcut_desktop import song_evidence,autocut
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        t['auto_pick']=autocut.pick_token(t)
        self.submit_wait(w,'候选歌曲')
        w.chat.picker.restore_selection([4])
        f=self.folder/'draft.srt'
        f.write_text('1\n00:15:51,100 --> 00:15:58,600\n測試內容\n',encoding='utf8')
        with patch.object(self.core,'transcribe',return_value=str(f)) as run:
            self.assertIn('測試內容',self.submit_wait(w,'02用粤语转写'))
            self.assertEqual(run.call_args.kwargs,dict(language='yue',span=(950000,1482000)))
            self.assertFalse(t['transcript'])
            self.assertEqual(w.chat.picker.selected(),[4])
            self.submit_wait(w,'99用粤语转写')
            run.assert_called_once()
            self.submit_wait(w,'整场用粤语转写')
            self.assertEqual(run.call_args.kwargs,dict(language='yue',span=None))
            self.assertEqual(t['transcript'],str(f))
            self.assertTrue(autocut.awaiting_pick(t))
            self.assertEqual(t['candidates'],parts)
        t['transcript_language']='auto'
        with patch.object(song_evidence,'recheck',return_value=([dict(parts[1],recognition='待核',matches=[])],[])) as lookup:
            self.submit_wait(w,'第2首用粤语重查')
            request,indices,groups=lookup.call_args.args[:3]
            self.assertEqual((indices,groups),([1],[]))
            self.assertEqual(request['transcript_language'],'yue')
            self.assertFalse(request['transcript'])
            self.assertEqual(t['transcript_language'],'auto')
            self.assertEqual(t['transcript'],str(f))

    def test_local_cantonese_clip_keeps_render(self):
        w,t=self.rendered_clip()
        before=t['video'],t['sample'],t['cover']
        f=self.folder/'clip.srt'
        f.write_text('1\n00:00:01,000 --> 00:00:03,000\n測試內容\n',encoding='utf8')
        with patch.object(self.core,'transcribe',return_value=str(f)) as run:
            self.submit_wait(w,'用粤语转写')
            self.assertEqual(run.call_args.kwargs,dict(language='yue',span=(10,8000)))
            self.assertEqual(t['transcript'],str(f))
            self.assertEqual(t['transcript_language'],'yue')
            self.assertEqual((t['video'],t['sample'],t['cover']),before)

    def test_zero_padded_recheck_only_hits_requested_song(self):
        from songcut_desktop import agent,recognition,title_review,chat_report
        for phrase in ('06重新识曲','06重查','06 重新识别歌名','重新识曲 06','06号重新识曲',
                       '帮我把06这首重新识曲','06重新识曲，别动其他的','06重新识曲，不要动切点'):
            self.assertEqual(agent.parse(phrase),('title_target',(6,'retry','')),phrase)
        for phrase in ('06、07重新识曲','06 07重新识曲','06和07重新识曲'):
            self.assertEqual(agent.parse(phrase)[0],'candidate_scope')
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        self.submit_wait(w,'候选歌曲')
        w.chat.picker.restore_selection([2,4])
        with patch.object(w,'start_plan') as plan, patch.object(w,'local_music') as scan, \
                patch.object(title_review,'ask',return_value=True), \
                patch.object(recognition,'fingerprint',return_value=dict(song='新歌名',artist='')) as fp:
            for text in ('06重新识曲吗','不要06重新识曲','00:06重新识曲','06重新识曲还是精修','00重查','99重新识曲'):
                self.submit_wait(w,text)
            fp.assert_not_called()
            answer=self.submit_wait(w,'06重新识曲')
            plan.assert_not_called()
            scan.assert_not_called()
        self.assertIn('仅复核第 6 首',answer)
        self.assertEqual([i for i,p in enumerate(t['candidates']) if p!=parts[i]],[5])
        self.assertTrue(fp.called)
        self.assertTrue(all(parts[5]['start']<=x.args[1]<=parts[5]['end']-12000 for x in fp.call_args_list))
        self.assertEqual(w.chat.picker.selected(),[2,4])
        self.assertEqual(w.chat.picker.songs.currentItem().text(0),'06')
        report=chat_report.report(answer)
        self.assertIn('新歌名',report.markdown)
        self.assertIn('歌名已更新',report.markdown)
        self.assertEqual(report.sections[0][1],answer)

    def test_single_high_confidence_recheck_and_confirm(self):
        from songcut_desktop import recognition,title_review,autocut
        w,t,parts=self.dispute()
        t["auto_pick"]=autocut.pick_token(t)
        self.submit_wait(w,"候选歌曲")
        w.chat.picker.restore_selection([4])
        with patch.object(title_review,"ask",return_value=True) as consent, \
             patch.object(recognition,"fingerprint",return_value=dict(song="新歌名",artist="")) as sample:
            result=self.submit_wait(w,"第二首重新识别歌名")
        self.assertIn("第 2 首已确认为《新歌名》",result)
        self.assertEqual(consent.call_count,2)
        self.assertEqual(sample.call_count,5)
        starts=[c.args[1] for c in sample.call_args_list]
        self.assertTrue(all(950000<=x<=1482000-12000 for x in starts))
        self.assertGreater(starts[-1]-starts[0],380000)
        self.assertEqual([i for i,(a,b) in enumerate(zip(t["candidates"],parts)) if a!=b],[1])
        self.assertEqual(w.chat.picker.songs.currentItem().text(0),"02")
        self.assertEqual(w.chat.picker.selected(),[4])
        self.assertTrue(autocut.awaiting_pick(t))
        self.assertEqual(w.store.load()[1][0]["candidates"][1]["song"],"新歌名")

    def test_resume_only_interrupted_skips_manual_verified_and_unmatched(self):
        from songcut_desktop import recognition as r,autocut,agent,song_evidence
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        for i in (1,3,13,14):parts[i]['probe_note']=r.PAUSED
        parts[13].update(song='手改',song_edited=True)
        parts[14].update(original_edited=True)
        parts[16]['probe_log']=[dict(at=parts[16]['start'],status='无匹配')]
        t['music']=parts
        t['auto_pick']=autocut.pick_token(t)
        w.load()
        with patch.object(w,'retry_titles',wraps=type(w).retry_titles.__get__(w)), \
             patch.object(song_evidence,'deep_ready',return_value=False), \
             patch.object(r,'fingerprint',return_value=dict(song='新识曲',artist='')) as fp:
            answer=self.submit_wait(w,'补查漏识')
            self.assertIn('复核了 1 段',answer)
            self.assertEqual(fp.call_count,5)
            self.assertIn('没有因指纹',self.submit_wait(w,'补查漏识'))
            self.assertEqual(fp.call_count,5)
        self.assertEqual([i for i,p in enumerate(t['candidates']) if p!=parts[i]],[3])
        self.assertEqual(t['candidates'][3]['song'],'新识曲')
        self.assertEqual(t['music'],t['candidates'])
        self.assertTrue(autocut.awaiting_pick(t))
        self.assertIsNone(agent.parse('不要补查漏识'))
        self.assertIsNone(agent.parse('可以补查漏识吗？'))

    def test_single_title_outlier_summary_and_decline(self):
        from songcut_desktop import recognition,title_review,chat_report
        w,t,parts=self.dispute()
        w.cfg['auto_services']=True
        with patch.object(title_review,'ask',return_value=False) as consent, \
             patch.object(recognition,'fingerprint',side_effect=[
                dict(song=s,artist='') for s in '甲乙甲甲甲甲甲']) as fp:
            answer=self.submit_wait(w,'第4首重新识曲')
        self.assertEqual(fp.call_count,7)
        consent.assert_called_once()
        self.assertEqual(t['candidates'],parts)
        summary=chat_report.report(answer).markdown
        for detail in ('《甲》6 处','《乙》1 处','补查 2 处','疑似误识','已保留原记录'):
            self.assertIn(detail,summary)

    def test_conflicting_fingerprints_then_local_correction(self):
        from songcut_desktop import recognition,title_review
        w,t,parts=self.dispute()
        with patch.object(title_review,"ask",return_value=True) as consent, \
             patch.object(recognition,"fingerprint",side_effect=[
                dict(song=s,artist="") for s in ["新歌名","新歌名","旧歌名","旧歌名","旧歌名"]]) as query:
            reply=self.submit_wait(w,"第二首歌名识别错了")
            self.assertIn("不同歌曲",reply)
            self.assertIn("新歌名",reply)
            self.assertEqual(parts,t["candidates"])
            consent.assert_called_once()
            self.submit_wait(w,"我听是新歌名")
            self.assertEqual(query.call_count,5)
        self.assertEqual(t["candidates"][1]["recognition"],"手动确认")
        self.assertEqual(t["song_edits"],{"950000-1482000":"新歌名"})
        self.assertEqual(recognition.retry_indices(t,[],()),[3,13,14,16])

    def test_numbered_recheck_bounds_cancel_and_protection(self):
        from songcut_desktop import recognition,title_review
        w,t,parts=self.dispute()
        with patch.object(title_review,"ask",return_value=False) as consent, \
             patch.object(recognition,"fingerprint") as sample:
            self.assertIn("找不到",self.submit_wait(w,"第18首重新识别歌名"))
            self.submit_wait(w,"不要重新识别第二首")
            consent.assert_not_called()
            self.assertIn("已取消",self.submit_wait(w,"重新识别第2首"))
            sample.assert_not_called()
            self.assertEqual(t["candidates"],parts)
        parts[1]["song_edited"]=True
        with patch.object(title_review,"ask",return_value=True) as consent, \
             patch.object(recognition,"fingerprint",return_value=dict(song="测试替代",artist="")):
            self.assertIn("不会覆盖",self.submit_wait(w,"第二首重新识别歌名"))
            consent.assert_called_once()
        self.assertEqual(t["candidates"][1]["song"],"旧歌名")

    def test_title_requests_and_compilation_filter(self):
        from songcut_desktop import agent,recognition,selection
        for text in ("第二首歌名识别错了","第二首重新识别歌名","请帮我重新识别第 2 段的歌名","重查编号2"):
            self.assertEqual(agent.parse(text),("title_target",(2,"retry","")))
        self.assertEqual(agent.parse("第十七首再识别一下歌名")[1][0],17)
        self.assertEqual(agent.parse("第2、4首重新识别歌名")[1].scope,"第2、4首")
        self.assertEqual(agent.parse("第2首不是旧歌名，是新歌名")[1],(2,"correct","新歌名"))
        self.assertEqual(agent.parse("复核待定歌名"),("retry_titles",None))
        self.assertEqual(agent.parse("第2首")[0],"candidate")
        name="示例歌手30分钟经典歌曲纯享合集"
        self.assertFalse(selection.clean_title(name))
        self.assertFalse(recognition.title_verified(dict(song=name,recognition="高把握")))
        self.assertEqual(selection.clean_title("新歌名"),"新歌名")

    def test_recheck_does_not_inherit_previous_matches(self):
        from songcut_desktop import recognition,title_review
        w,t,parts=self.dispute()
        with patch.object(title_review,"ask",return_value=True), \
             patch.object(recognition,"fingerprint",return_value=None):
            result=self.submit_wait(w,"第二首重新识别歌名")
            self.assertIn("证据不足",result)
            self.assertNotIn("高把握",result)
            self.assertEqual(parts,t["candidates"])
        with patch.object(title_review,"ask",return_value=False):
            self.submit_wait(w,"第2首改成《新歌名》")
        self.assertEqual(t["candidates"][1]["song"],"旧歌名")

    def test_single_mode_plans_only_after_approval(self):
        from songcut_desktop import agent_ui,providers
        w=self.window()
        w.new(self.core.task(kind="recording",source="dummy.mkv",duration=100000,end=100000))
        w.conversation()
        with patch.object(providers,"key",return_value="placeholder"), \
             patch.object(agent_ui,"ask",side_effect=[False,True]) as approve, \
             patch.object(providers,"chat",return_value={"tool":"finish","args":{},"message":"你好"}) as chat:
            self.submit_wait(w,"我想了解一下制作步骤")
            chat.assert_not_called()
            self.submit_wait(w,"我想了解一下制作步骤")
            self.assertEqual(chat.call_args.args[2]["previous_goals"],[])
            self.submit_wait(w,"再帮我梳理下流程")
            self.assertEqual(chat.call_args.args[2]["previous_goals"],["我想了解一下制作步骤"])
            self.assertEqual(approve.call_count,2)

    def test_text_only_actions_and_suggestions(self):
        from songcut_desktop import agent,agent_ui,audio_review
        from PySide6.QtWidgets import QPushButton
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w,t,parts=self.dispute()
        chat=w.chat
        parts[1]["verdict"]="优先试听"
        self.submit_wait(w,"候选歌曲")
        self.assertFalse(chat.picker.findChildren(QPushButton))
        self.assertFalse(any(hasattr(chat,n) for n in ("tools","quick","attach","project_tools","cards")))
        self.assertTrue(all(agent.parse(s) for s in agent_ui.suggestions(t)))
        chat.input.setPlainText("/查看疑")
        self.assertTrue(chat.hints.isVisible())
        before=chat.history.recent(t["id"])
        QTest.keyClick(chat.input,Qt.Key_Return)
        self.assertEqual(chat.input.toPlainText(),"查看疑点")
        self.assertEqual(chat.history.recent(t["id"]),before)
        QTest.keyClick(chat.input,Qt.Key_Return)
        self.assertTrue(chat.picker.flags["attention_only"])
        self.submit_wait(w,"全部候选")
        self.submit_wait(w,"勾选推荐")
        self.assertEqual(chat.picker.selected(),[2])
        self.submit_wait(w,"清空勾选")
        self.assertEqual(chat.picker.selected(),[])
        with patch.object(audio_review,"review") as listen:
            self.submit_wait(w,"复听勾选的歌曲")
            self.submit_wait(w,"复听第2、18首")
            listen.assert_not_called()
            self.submit_wait(w,"帮我AI复听第2、4首")
            self.assertEqual(listen.call_args.kwargs["approved_numbers"],[2,4])
        self.assertEqual(agent.parse("把第2、3段合并"),("join_parts",[2,3]))
        self.assertEqual(agent.parse("把第二首开头提前2秒"),("shift_candidate",(2,False,-2000)))
        self.assertEqual(agent.parse("第2段结尾往后半秒"),("shift_candidate",(2,True,500)))
        self.assertEqual(agent.parse("合并勾选片段"),("join_parts",None))
        self.assertIsNone(agent.parse("不要复听第二首"))
        self.assertEqual(len(w.tasks),1)

    def test_song_review_wraps_and_tracks_current_song(self):
        from songcut_desktop import audio_review
        from PySide6.QtTest import QTest
        w,t,parts=self.dispute()
        w.resize(960,640)
        parts[1].update(song="冬眠",start=956300,end=1489000,reason="检查结尾的插话。",
                        ced=dict(label="持续歌声线索",vocal_pct=37,speech_pct=14,music_pct=99,cue=1138000))
        parts[2].update(reason="留意连唱和说话声，试听结束前的片段，确认插话的位置并核对歌名。"*6,
                        refinement="已手动微调首尾",raw_span=[1500000,1720000])
        parts[0].update(cue=0)
        t["audio_notes"]={audio_review.note_key(t,parts[1]):dict(voice="有演唱",integrity="可能缺段",
                                                              talk="频繁",sound="清晰",cue_sec=293)}
        self.submit_wait(w,"候选歌曲")
        p=w.chat.picker
        w.chat.desk.details.click()
        self.app.processEvents()
        review=p.review
        rows=review.rows
        self.assertIn("00:00:00.000",rows["initial"][2].text())
        p.songs.setCurrentItem(p.items[1])
        self.assertEqual(review.name.text(),"冬眠")
        self.assertIn("留意插话",review.alert.text())
        self.assertIn("插话频繁",rows["result"][1].text())
        self.assertIn("00:20:49.300",rows["result"][2].text())
        self.assertIn("00:18:58.000",rows["ced"][2].text())
        self.assertIn("37%",rows["ced"][1].text())
        self.assertIn("共 4 处",rows["recognition"][1].text())
        self.assertFalse(any(p.items[1].toolTip(i) for i in range(5)))
        w.say("已暂停试听。")
        self.assertEqual(p.status.text(),"已暂停试听。")
        self.assertEqual(rows["initial"][1].text(),parts[1]["reason"])
        p.songs.setCurrentItem(p.items[2])
        QTest.qWait(60)
        self.assertTrue(p.status.isHidden())
        for key in ("result","ced"):
            self.assertTrue(all(field.isHidden() and not field.text() for field in rows[key]))
        self.assertIn("已手动微调",rows["cut"][1].text())
        body=rows["initial"][1]
        self.assertEqual(body.text(),parts[2]["reason"])
        self.assertTrue(body.wordWrap())
        self.assertFalse(body.toolTip())
        self.assertGreater(body.height(),body.fontMetrics().height())
        self.assertGreaterEqual(body.height(),body.heightForWidth(body.width()))
        p.songs.setCurrentItem(p.items[1])
        self.assertTrue(rows["cut"][1].isHidden())
        self.assertTrue(rows["ced"][1].isVisible())

    def test_permanent_desk_controls_keep_numbers_and_checks(self):
        w,t,parts=self.dispute()
        chat=w.chat
        desk=chat.desk
        self.assertTrue(desk.isVisible())
        self.assertIsNotNone(chat.picker)
        chat.picker.restore_selection([2,4])
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt,QPoint
        tree=chat.picker.songs
        focused=tree.currentItem()
        point=QPoint(12,tree.visualItemRect(chat.picker.items[1]).center().y())
        QTest.mouseClick(tree.viewport(),Qt.LeftButton,pos=point)
        self.assertIs(tree.currentItem(),focused)
        self.assertEqual(chat.picker.selected(),[4])
        QTest.mouseClick(tree.viewport(),Qt.LeftButton,pos=point)
        desk.tabs[1].click()
        self.assertEqual(chat.picker.visible_numbers,{4,14,15,17})
        self.assertEqual(chat.picker.selected(),[2,4])
        desk.search.setText("14")
        self.assertEqual(chat.picker.visible_numbers,{14})
        desk.all.click()
        self.assertEqual(chat.picker.selected(),[2,4,14])
        desk.search.clear()
        desk.tabs[3].click()
        self.assertEqual(chat.picker.visible_numbers,{2,4,14})
        self.submit_wait(w,'帮助')
        self.assertIs(tree,chat.picker.songs)
        from songcut_desktop.agent_ui import ChatMessage
        chat.append("assistant","这是一条很长的自动分段结果，用来校验窄栏中的换行内容。" * 28)
        w.resize(1000,700)
        QTest.qWait(60)
        msg=chat.scroll.findChildren(ChatMessage)[-1]
        self.assertGreaterEqual(msg.height(),msg.heightForWidth(msg.width()))
        self.assertTrue(desk.isVisible())
        self.assertEqual(chat.picker.selected(),[2,4,14])
        self.assertEqual(chat.picker.visible_numbers,{2,4,14})
        desk.clear.click()
        self.assertEqual(chat.picker.selected(),[])
        self.assertTrue(desk.deck.isHidden())
        desk.tabs[0].click()
        self.assertFalse(desk.deck.isHidden())
        desk.right.click()
        self.assertTrue(chat.column.isHidden())
        desk.right.click()
        self.assertTrue(chat.column.isVisible())
        desk.left.click()
        self.assertTrue(chat.rail.isHidden())
        desk.left.click()
        self.assertTrue(chat.rail.isVisible())

    def test_desk_actions_only_via_checked_agent_commands(self):
        from PySide6.QtWidgets import QPushButton
        from songcut_desktop import title_review,polish
        w,t,parts=self.dispute()
        desk=w.chat.desk
        labels=[b.text() for b in desk.findChildren(QPushButton)]
        for name in ('合并','重新识曲','＋ 建立项目','调整切点','自动歌切'):
            self.assertNotIn(name,labels)
        with patch.object(title_review,'review_group') as retry:
            self.assertIn('没有勾选',self.submit_wait(w,'重新识曲'))
            retry.assert_not_called()
            w.chat.picker.restore_selection([3,4])
            self.assertTrue(desk.context.isVisible())
            self.assertIn('03、04',desk.selection.text())
            self.submit_wait(w,'重新识曲')
            retry.assert_called_once_with(w,[3,4])
        with patch.object(polish,'manual_join') as join:
            self.submit_wait(w,'合并')
            join.assert_called_once_with(w,[3,4])
        desk.search.setText('03')
        self.assertIn('保留勾选',self.submit_wait(w,'建立项目'))
        self.assertEqual(w.chat.picker.selected(),[3,4])
        self.assertEqual(len(w.tasks),1)
        with patch.object(w,'build_selected') as build:
            self.submit_wait(w,'建立项目')
            build.assert_called_once_with([3,4])
        desk.clear.click()
        self.assertFalse(desk.context.isVisible())

    def test_inline_cut_time_and_keyboard(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        w,t,parts=self.dispute()
        desk=w.chat.desk
        field=desk.begin.time
        self.assertEqual(field.text(),'00:00:00.000')
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field,'00:00:02.500')
        QTest.keyClick(field,Qt.Key_Return)
        self.assertEqual(desk.wave.region[0],2500)
        QTest.keyClick(field,Qt.Key_Up)
        self.assertEqual(desk.wave.region[0],2600)
        desk.end.back.click()
        self.assertEqual(desk.wave.region[1],531900)
        field.selectAll()
        QTest.keyClicks(field,'invalid')
        QTest.keyClick(field,Qt.Key_Return)
        self.assertEqual(field.text(),'00:00:02.600')
        desk.seek(5000)
        QTest.keyClick(desk.wave,Qt.Key_I)
        self.assertEqual(desk.wave.region[0],5000)
        desk.seek(25000)
        QTest.keyClick(desk.wave,Qt.Key_O)
        self.assertEqual(desk.wave.region[1],25000)
        self.assertEqual(t['candidates'][0]['start'],0)
        self.assertTrue(desk.save.isVisible())
        desk.undo.click()
        self.assertEqual(desk.wave.region,(0,532000))
        self.assertTrue(desk.save.isHidden())

    def test_desk_wave_seek_trim_and_undo(self):
        from songcut_desktop import polish
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt,QPoint
        w=self.window()
        source=self.video()
        parts=[dict(start=100,end=1500,song="甲"),dict(start=1800,end=3800,song="乙")]
        t=self.core.task(kind="recording",source=str(source),identity=self.core.stamp(source),
                         duration=4000,end=4000,candidates=parts)
        w.new(t)
        w.conversation()
        self.app.processEvents()
        desk=w.chat.desk
        desk.next.click()
        wave=desk.wave
        self.assertEqual(wave.region,(1800,3800))
        with patch.object(w,"pause_preview",side_effect=AssertionError("seek paused playback")):
            QTest.mouseClick(wave,Qt.LeftButton,pos=QPoint(wave.x_at(2400),30))
            self.assertLess(abs(w.slider.value()-2400),20)
        desk.trim(False,1000)
        self.assertEqual(wave.region,(1800,3800))
        desk.trim(False,2100)
        self.assertEqual(wave.region,(2100,3800))
        self.assertEqual(t['candidates'][1]['start'],1800)
        desk.save.click()
        self.assertEqual(t['candidates'][1]['start'],2100)
        self.assertTrue(desk.save.isHidden())
        with patch.object(polish,'ask',return_value=True):
            desk.undo.click()
        self.assertEqual(t['candidates'][1]['start'],1800)

    def test_double_click_adjust_and_undo(self):
        from songcut_desktop import autocut,polish
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        w=self.window()
        source=self.video()
        parts=[dict(start=0,end=1200,song="甲",reason="test"),
               dict(start=1500,end=3800,song="乙",reason="test",recognition="高把握")]
        t=self.core.task(kind="recording",source=str(source),identity=self.core.stamp(source),
                         duration=4000,end=4000,candidates=parts)
        t["auto_pick"]=autocut.pick_token(t)
        w.new(t)
        w.conversation()
        self.submit_wait(w,"候选歌曲")
        w.chat.input.setPlainText("未发送的草稿")
        picker=w.chat.picker
        picker.restore_selection([1,2])
        self.app.processEvents()
        tree=picker.songs
        pos=tree.visualItemRect(picker.items[1]).center()
        QTest.mouseClick(tree.viewport(),Qt.LeftButton,pos=pos)
        self.assertEqual(picker.selected(),[1,2])
        desk=w.chat.desk
        height=desk.wave.height()
        with patch.object(w,'request',side_effect=AssertionError("unexpected command")):
            QTest.mouseDClick(tree.viewport(),Qt.LeftButton,pos=pos)
        self.assertIsNone(self.app.activeModalWidget())
        self.assertGreater(desk.wave.height(),height)
        self.assertEqual(desk.wave.region,(1500,3800))
        self.assertFalse(desk.save.isVisible())
        desk.expand.click()
        self.assertEqual(desk.wave.height(),height)
        QTest.keyClick(tree,Qt.Key_Return)
        self.assertTrue(desk.expand.isChecked())
        desk.trim(False,2000)
        desk.save.click()
        def count_pickers():
            stream=w.chat.stream
            self.assertFalse(any(isinstance(stream.itemAt(i).widget(),type(picker)) for i in range(stream.count())))
            slot=w.chat.desk.slot
            return sum(isinstance(slot.itemAt(i).widget(),type(picker)) for i in range(slot.count()))
        self.assertEqual(count_pickers(),1)
        self.assertEqual(len(w.tasks),1)
        self.assertEqual(w.chat.input.toPlainText(),"未发送的草稿")
        self.assertEqual(t["candidates"][1]["start"],2000)
        self.assertEqual(w.chat.picker.selected(),[1,2])
        self.assertEqual(w.store.load()[1][0]["candidates"][1]["song"],"乙")
        self.assertTrue(autocut.awaiting_pick(t))
        with patch.object(polish,"ask",return_value=True):
            self.submit_wait(w,"撤销调整")
        self.assertEqual(t["candidates"],parts)
        self.assertEqual(t["song_edits"],{})
        self.assertTrue(autocut.awaiting_pick(t))
        self.assertEqual(w.chat.picker.selected(),[1,2])
        self.assertIn("预填",self.submit_wait(w,"第二首开头延后半秒"))
        self.assertEqual(desk.wave.region,(2000,3800))
        self.assertTrue(desk.save.isVisible())
        self.assertEqual(count_pickers(),1)
        self.assertEqual(t["candidates"],parts)
        desk.undo.click()
        self.assertEqual(desk.wave.region,(1500,3800))

    def test_desk_extend_preview_and_drag_both_edges(self):
        from PySide6.QtCore import Qt,QPoint
        from PySide6.QtTest import QTest
        w,t,parts=self.dispute()
        desk=w.chat.desk
        self.assertFalse(desk.earlier.isEnabled())
        desk.later.click()
        self.assertEqual(desk.wave.maximum(),592000)
        desk.later.click()
        self.assertEqual(desk.wave.maximum(),622000)
        self.assertFalse(desk.save.isVisible())
        bar=desk.wave
        def pull(tail):
            before=bar.maximum() if tail else bar.minimum()
            x=bar.x_at(bar.region[int(tail)])
            dest=QPoint(bar.x_at(before),53)
            QTest.mousePress(bar,Qt.LeftButton,pos=QPoint(x,53))
            QTest.mouseMove(bar,dest)
            QTest.qWait(510)
            QTest.mouseRelease(bar,Qt.LeftButton,pos=dest)
            self.assertFalse(bar.scroll.isActive())
            self.assertEqual(bar.region[int(tail)],before+(5000 if tail else -5000))
        pull(True)
        desk.next.click()
        bar=desk.wave
        self.assertFalse(desk.later.isEnabled())
        self.assertEqual(bar.maximum(),1500000)
        desk.earlier.click()
        self.assertEqual(bar.minimum(),890000)
        pull(False)
        desk.prev.click()
        self.assertEqual(desk.wave.region,(0,627000))
        self.assertGreaterEqual(desk.wave.maximum(),627000)
        self.assertEqual(parts[0]['end'],532000)
        desk.undo.click()
        self.assertEqual(desk.wave.region,(0,532000))

    def test_desk_extend_decodes_new_audio_and_keeps_position(self):
        from PySide6.QtTest import QTest
        source=self.folder/'test.wav'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',
                        "aevalsrc='0.4*sin(2*PI*500*t)*(between(t,10,12)+between(t,115,117))':s=8000",
                        '-t','130',str(source)],check=True,timeout=15)
        w=self.window()
        w.new(self.core.task(kind='recording',source=str(source),identity=self.core.stamp(source),
              duration=130000,end=130000,candidates=[dict(start=60000,end=70000,song='测试')]))
        w.conversation()
        desk=w.chat.desk
        bar=desk.wave
        self.assertEqual((bar.minimum(),bar.maximum()),(30000,100000))
        desk.seek(65000)
        desk.earlier.click()
        desk.later.click()
        for _ in range(150):
            QTest.qWait(20)
            if len(bar.peaks)==6500:break
        self.assertEqual((bar.origin,bar.wave_end),(0,130000))
        self.assertEqual(len(bar.peaks),6500)
        self.assertGreater(max(bar.peaks[500:600]),30)
        self.assertGreater(max(bar.peaks[5750:5850]),30)
        self.assertEqual(max(bar.peaks[3000:3500]),0)
        self.assertEqual(bar.region,(60000,70000))
        self.assertEqual(bar.value(),65000)
        self.assertFalse(desk.save.isVisible())
        self.assertFalse(desk.earlier.isEnabled() or desk.later.isEnabled())

    def test_desk_agent_extend_beyond_window_after_search(self):
        w,t,parts=self.dispute()
        desk=w.chat.desk
        desk.search.setText('01')
        self.assertIn('预填',self.submit_wait(w,'第2首开头提前60秒'))
        self.assertIn(2,w.chat.picker.visible_numbers)
        self.assertEqual(desk.wave.region,(890000,1482000))
        self.assertLessEqual(desk.wave.minimum(),890000)
        self.assertIn('未调整',self.submit_wait(w,'第2首结尾延后30秒'))
        self.assertEqual(desk.wave.region,(890000,1482000))
        self.assertEqual(t['candidates'],parts)
        with patch.object(desk,'play_range') as play:
            desk.seek(1490000)
            desk.toggle()
            play.assert_called_once_with(1490000,1500000)
        desk.save.click()
        self.assertEqual(t['candidates'][1]['start'],890000)

    def test_existing_candidate_opens_child_without_creating(self):
        w,t,parts=self.dispute()
        child=self.core.task(kind="clip",parent_id=t["id"],identity=t["identity"],source=t["source"],
                             start=950000,end=1482000,duration=t["duration"],suggested=parts[1].copy(),song="旧歌名")
        w.new(child)
        w.select_project(t["id"])
        w.conversation()
        self.submit_wait(w,"调整第2首")
        self.assertIs(w.t,child)
        self.assertFalse(w.settings_window.isVisible())
        self.assertTrue(w.chat.desk.single)
        self.assertEqual(w.chat.desk.wave.region,(950000,1482000))
        self.assertEqual(len(w.tasks),2)
        w.chat.desk.close_cut.click()
        self.assertTrue(w.chatting())

    def test_reopen_project_with_saved_picker(self):
        w,t,parts=self.dispute()
        self.submit_wait(w,"候选歌曲")
        w.close()
        reopened=self.window()
        self.assertIsNotNone(reopened.chat.picker)
        self.assertEqual(len(reopened.chat.picker.parts),17)
        self.assertIs(reopened.chat,reopened.centralWidget())

    def test_waveform_drag_and_original_review(self):
        from PySide6.QtCore import Qt,QPoint
        from PySide6.QtTest import QTest
        from songcut_desktop import candidate_editor,audio_review
        w=self.window()
        source=self.video()
        parts=[dict(start=0,end=600,song="甲",reason=""),dict(start=1000,end=2900,song="乙",reason=""),
               dict(start=3200,end=4000,song="丙",reason="")]
        root=self.core.task(kind='recording',source=str(source),identity=self.core.stamp(source),
                            duration=4000,end=4000,candidates=parts)
        note=dict(voice='有演唱',integrity='疑似完整',talk='短句',sound='清晰',cue_sec=1)
        root['audio_notes']={audio_review.note_key(root,parts[1]):note}
        w.new(root)
        w.conversation()
        desk=w.chat.desk
        desk.next.click()
        bar=desk.wave
        for _ in range(150):
            QTest.qWait(20)
            if bar.peaks:break
        self.assertEqual(len(bar.peaks),130)
        self.assertEqual(bar.cue,2000)
        self.assertEqual(candidate_editor.cue_window(parts[1],bar.cue),(1000,2900))
        def drag(a,b):
            QTest.mousePress(bar,Qt.LeftButton,pos=QPoint(bar.x_at(a),48))
            dest=QPoint(bar.x_at(b),48)
            QTest.mouseMove(bar,dest)
            QTest.mouseRelease(bar,Qt.LeftButton,pos=dest)
        drag(1000,600)
        drag(2900,3200)
        self.assertEqual(bar.region,(600,3200))
        QTest.mouseClick(bar,Qt.LeftButton,pos=QPoint(bar.x_at(1500),32))
        self.assertAlmostEqual(bar.value(),1500,delta=10)
        pos=bar.value()
        QTest.keyClick(bar,Qt.Key_Right)
        self.assertEqual(bar.value(),pos+100)
        self.assertFalse(w.player.isPlaying())
        desk.audition(False)
        for _ in range(100):
            if w.player.isPlaying():break
            QTest.qWait(20)
        self.assertTrue(w.player.isPlaying())
        changes=[]
        w.player.playbackStateChanged.connect(changes.append)
        QTest.mouseClick(bar,Qt.LeftButton,pos=QPoint(bar.x_at(800),32))
        self.assertAlmostEqual(bar.value(),800,delta=10)
        drag(800,1600)
        self.assertTrue(w.player.isPlaying())
        self.assertEqual(changes,[])
        drag(600,650)
        self.assertFalse(w.player.isPlaying())
        desk.undo.click()
        self.assertEqual(bar.region,(1000,2900))
        self.assertEqual(audio_review.note_for(root,parts[1]),note)
        self.assertEqual(self.core.interval(parts[1]),(1000,2900))

    def test_main_timeline_seeks_without_pause_or_restart(self):
        from PySide6.QtCore import Qt,QPoint
        from PySide6.QtTest import QTest
        w=self.window()
        source=self.video()
        w.new(self.core.task(kind='recording',source=str(source),identity=self.core.stamp(source),
                             duration=4000,end=4000))
        w.play_preview()
        for _ in range(100):
            if w.player.isPlaying():break
            QTest.qWait(20)
        self.assertTrue(w.player.isPlaying())
        changes=[]
        w.player.playbackStateChanged.connect(changes.append)
        w.limit=500
        w.slider.setRange(0,4000)
        w.slider.resize(500,30)
        QTest.mouseClick(w.slider,Qt.LeftButton,pos=QPoint(250,12))
        self.assertIsNone(w.limit)
        self.assertAlmostEqual(w.player.position(),2000,delta=100)
        self.assertEqual(changes,[])
        w.pause_preview()
        QTest.mouseClick(w.slider,Qt.LeftButton,pos=QPoint(160,12))
        self.assertFalse(w.player.isPlaying())

    def test_local_change_detection_on_continuous_audio(self):
        import wave
        import numpy as np
        from songcut_desktop.cut_review import sound_change
        path=self.folder/'transition.wav'
        def tone(hz,seconds):
            return (10000*np.sin(2*np.pi*hz*np.arange(8000*seconds)/8000)).astype('<i2')
        for freq in (250,1800):
            with wave.open(str(path),'wb') as file:
                file.setparams((1,2,8000,0,'NONE','NONE'))
                file.writeframes(tone(250,21).tobytes()+tone(freq,27).tobytes())
            point=sound_change(str(path),2000,46000)
            if freq==250:
                self.assertIsNone(point)
            else:
                self.assertAlmostEqual(point,21000,delta=500)

    def test_reopen_170_fingerprint_split_without_review(self):
        from songcut_desktop import autocut,selection
        w=self.window()
        source=self.video()
        parts=[dict(start=i*2000,end=(i+1)*2000,song=name,raw_span=[0,4000],
                    refinement='连唱拆分 · 不同歌名指纹与停顿',verdict='待核',reason='试听交界处')
               for i,name in enumerate(('甲','乙'))]
        parts[1]['talk']='短句'
        root=self.core.task(kind='recording',artist='示例',source=str(source),
                            identity=self.core.stamp(source),duration=4000,end=4000,
                            candidates=parts,music=parts)
        root['auto_pick']=autocut.pick_token(root)
        w.new(root)
        w.load()
        self.assertEqual(w.segments.count(),2)
        self.assertIn('结构 待核',w.segments.item(0).toolTip())
        self.assertIn('插话 待核',w.segments.item(0).toolTip())
        self.assertIn('插话 短句',w.segments.item(1).toolTip())
        self.assertTrue(autocut.awaiting_pick(root))
        self.assertNotIn('integrity',parts[0])
        self.assertIn('请试听核实',selection.describe(dict(verdict='待核')))

    def test_candidate_bounds_and_preview(self):
        from songcut_desktop import candidate_editor
        w,t,parts=self.dispute()
        for a,b in ((-1,1482000),(10000,1482000),(950000,1500001),(960000,960200)):
            with self.assertRaises(ValueError):
                candidate_editor.revise(t,1,"试改",a,b)
        with patch.object(w,"play_preview") as play:
            self.submit_wait(w,"试听第二首")
            play.assert_called_once()
            self.assertEqual(w.limit,960000)
            self.assertEqual(w.chat.picker.songs.currentItem().text(0),"02")
        self.assertEqual(t["candidates"][1]["song"],"旧歌名")
        self.assertEqual(len(w.tasks),1)

    def test_local_scan_splits_ina_without_sending_audio(self):
        from songcut_desktop import selection,cut_review,ced_runtime
        w=self.window()
        source=self.video()
        w.new(self.core.task(kind='recording',artist='示例',source=str(source),identity=self.core.stamp(source),
                             duration=400000,end=400000))
        w.conversation()
        music=[dict(origin='INA 音乐分段',start=0,end=400000,song='',reason='')]
        frames=[[.5,.9,0]]*49+[[0,.01,0]]*2+[[.5,.9,0]]*49
        with patch.object(selection,'local_segments',return_value=music), \
             patch.object(cut_review,'quiet_spans',return_value=[(197000,203000)]), \
             patch.object(ced_runtime,'analyze',return_value=(frames,'')), \
             patch('requests.sessions.Session.request',side_effect=AssertionError("network")):
            self.submit_wait(w,"本地分段")
        self.assertEqual(len(w.t['candidates']),2)
        self.assertEqual(w.t['music'],w.t['candidates'])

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

    def test_render_removes_only_confirmed_speech_and_preserves_timing(self):
        from songcut_desktop import core, stage, sound, speech_edit, ced_runtime
        import numpy as np
        # Two test pulses. Only the first lies inside the detected interruption.
        source=self.video("aevalsrc='0.2*sin(2*PI*440*t)*(between(t,1.4,2.0)+between(t,3.0,3.3))':s=48000")
        def peak(path,start):
            data=subprocess.check_output(["ffmpeg","-v","error","-ss",str(start),"-i",str(path),
                                          "-t","0.1","-ac","1","-f","f32le","pipe:1"])
            return np.abs(np.frombuffer(data,dtype="<f4")).max()
        self.assertGreater(peak(source,1.5),.1)
        part=dict(start=0,end=4000,speech=[[1200,2200]],ced=dict(
            vocals=[[0,800],[2600,4000]],speech=[[1000,2400]],overlap=[]))
        subtitle=self.folder/"words.srt"
        speech_edit.save_rows(subtitle,[(200,700,"开头"),(2700,3600,"结尾")])
        t=core.task(kind="clip",artist="测试",song="演示",source=str(source),identity=core.stamp(source),
                    duration=4000,end=4000,video_mode=core.LIVE,suggested=part,subtitle=str(subtitle))
        cfg=dict(output=str(self.folder),ced_mode=ced_runtime.AUTO)
        with patch.object(sound,"SEPARATOR",self.folder/"absent"):
            silent=self.folder/"silence.wav"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","anullsrc=r=48000:cl=mono",
                            "-t","4",str(silent)],check=True)
            no_bed=Path(stage.render(t,cfg,lambda _:None))
            self.assertAlmostEqual(core.probe(no_bed)["duration"],4000,delta=100)
            self.assertGreater(peak(no_bed,1.5),.1)
            self.assertIn("保留原声",speech_edit.render_summary(no_bed))
            for preview,enabled,portrait,mode in [(0,False,False,core.LIVE),(None,False,False,core.LIVE),
                    (None,True,False,core.LIVE),(1100,True,True,core.LIVE),(1100,False,False,core.LIVE),
                    (None,True,False,core.CONCERT),(0,True,True,core.CONCERT)]:
                intro=enabled and mode!=core.LIVE
                job=dict(t,video_mode=mode,burn=preview is not None,intro_enabled=enabled,intro_range=[2400,3400],
                         portrait=portrait,instrumental=str(silent))
                path=Path(stage.render(job,cfg,lambda _:None,preview))
                self.assertAlmostEqual(core.probe(path)["duration"],4000+(1000 if intro else 0)-(preview or 0),delta=100)
                work=path.parent/"工程"
                self.assertEqual((work/"精彩前置.json").is_file(),intro)
                self.assertTrue((work/"自动去插话.json").is_file())
                self.assertIn("已自动处理 1 处插话",speech_edit.render_summary(path))
                if preview is None:
                    self.assertLess(peak(path,1.5+(1 if intro else 0)),.01)
                    self.assertGreater(peak(path,3.1+(1 if intro else 0)),.1)
                if preview is not None:
                    shift=(1000 if intro else 0)-preview
                    self.assertEqual(core.subtitles(work/"lyrics.srt")[-1][:2],[2700+shift,3600+shift])
                self.assertFalse(job.get("speech"))
            for opts in (dict(auto_speech=False),dict(repair_parent="first"),dict(speech="1-2"),
                         dict(video_mode=core.CONCERT,intro_enabled=True,intro_range=[1000,2000])):
                self.assertIsNone(speech_edit.automatic(dict(t,**opts),cfg,lambda _:None,[])[1])
            bed,record=speech_edit.automatic(dict(t,instrumental=str(silent)),cfg,lambda _:None,[])
            self.assertEqual(sound.intervals(bed),[(1200,2200)])
            self.assertEqual(record["method"],"同场伴奏替换")

    def test_automatic_speech_command_creates_track_in_place(self):
        from songcut_desktop import speech_edit, providers
        w=self.window()
        source=self.video()
        w.cfg["output"]=str(self.folder)
        t=self.core.task(kind="clip",artist="测试",song="演示",source=str(source),identity=self.core.stamp(source),
            duration=4000,end=4000,video_mode=self.core.LIVE,instrumental=str(source),auto_speech=False,
            suggested=dict(start=0,end=4000,speech=[[1200,2200]],ced=dict(
                vocals=[[0,800],[2600,4000]],speech=[[1000,2400]],overlap=[])))
        w.new(t)
        w.conversation()
        with patch.object(providers,'chat',side_effect=AssertionError('no planner')), \
             patch('PySide6.QtWidgets.QDialog.exec',side_effect=AssertionError('no dialog')):
            self.submit_wait(w,"消除说话声")
        self.assertIs(w.t,t)
        self.assertTrue(t['auto_speech'])
        self.assertTrue(Path(t['speech_result']['path']).is_file())
        with patch("PySide6.QtGui.QDesktopServices.openUrl",return_value=True) as play:
            self.submit_wait(w,"播放修复音轨")
            self.assertEqual(Path(play.call_args.args[0].toLocalFile()),Path(t['speech_result']['path']))
            t['start']+=100
            self.submit_wait(w,"播放修复音轨")
            play.assert_called_once()
        self.assertEqual(t['speech_result']['spans'],[[1200,2200]])
        self.assertFalse(t.get('speech'))
        self.assertEqual(t['source'],str(source))
        self.assertEqual(len(w.tasks),1)

    def review_song(self):
        w=self.window()
        src=self.video()
        w.cfg.update(auto_services=True,output=str(self.folder))
        t=self.core.task(kind='clip',artist='测试',song='示例歌曲',source=str(src),
                         identity=self.core.stamp(src),duration=4000,end=4000,video_mode=self.core.LIVE)
        w.new(t)
        w.conversation()
        return w,t


    def test_agent2_compound_proposal_guard_and_context(self):
        from songcut_desktop import providers,autocut
        w,t=self.review_song()
        self.submit_wait(w,'自动歌切')
        path=t['cover']
        self.submit_wait(w,'记住主播：封面要保留眼镜')
        with patch.object(w.chat,'authorize_planning',return_value=True), \
             patch.object(autocut,'deep_enabled',return_value=True), \
             patch.object(providers,'chat',return_value=dict(tool='proposal',mode='radio',intro='off',cover='keep')) as model, \
             patch.object(w,'render_sample') as render,patch.object(w,'send') as send:
            msg=self.submit_wait(w,'封面保留，视频换成复古电台，不要精彩前置')
            self.assertIn('待确认',msg)
            self.assertEqual(t['cover'],path)
            self.assertEqual(t['clip_proposal']['mode'],self.core.RADIO)
            self.assertFalse(t['clip_proposal']['intro']['intro_enabled'])
            self.assertIn('眼镜',str(model.call_args.args[2]['偏好']))
            self.assertNotIn(t['source'],str(model.call_args.args[2]))
            model.return_value={'tool':'publish'}
            self.submit_wait(w,'想换个更安静的风格')
            self.assertEqual(t['clip_proposal']['mode'],self.core.RADIO)
            model.return_value=dict(tool='proposal',mode='concert',intro='on',cover='warm')
            self.submit_wait(w,'封面不动，换成更安静的风格，加前置')
            self.assertEqual(t['cover'],path)
            self.assertEqual(t['clip_proposal']['mode'],self.core.RADIO)
            self.submit_wait(w,'能换成原画风格吗？')
            self.assertEqual(t['clip_proposal']['mode'],self.core.RADIO)
            self.submit_wait(w,'封面调暖一点，形式改成字幕版，开启前置')
            self.assertNotEqual(t['cover'],path)
            self.assertEqual(t['clip_proposal']['mode'],self.core.CONCERT)
            self.assertTrue(t['clip_proposal']['intro']['intro_enabled'])
            self.assertEqual(t['video_mode'],self.core.LIVE)
            render.assert_not_called()
            send.assert_not_called()

    def test_agent2_memory_scopes_restart_and_delete(self):
        from songcut_desktop import memory
        w,t=self.review_song()
        for s in ['记住主播：眼镜严格参考人设图','记住全局：标题不放表情','记住：只用现场原画']:
            self.submit_wait(w,s)
        notes=memory.brief(w,t)
        self.assertEqual(len(notes),3,notes)
        other=dict(t,id='other',artist='another')
        self.assertEqual(len(memory.brief(w,other)),1)
        self.assertEqual(len(memory.brief(w,dict(other,artist=t['artist']))),2)
        self.submit_wait(w,'修改记忆1：参考发型')
        self.submit_wait(w,'删除记忆2')
        self.submit_wait(w,'记住全局：允许自动上传')
        self.assertEqual(len(memory.brief(w,t)),2)
        w.close()
        w2=self.window()
        self.assertEqual(memory.brief(w2,t),['主播 · 参考发型','项目 · 只用现场原画'])

    def test_agent2_pause_interrupt_and_resume(self):
        from songcut_desktop import stage,agenda
        w,root,clips,source=self.built_songs()
        with patch.object(stage,'render',return_value=str(source)) as render:
            w.chat.submit('做已建项目歌切')
            self.assertTrue(w.busy)
            self.assertTrue(w.chat.composer.isEnabled())
            self.assertGreater(w.chat.queue.count(),2)
            w.chat.input.setPlainText('沿海先别做')
            w.chat.send()
            w.chat.submit('三寸天堂用直播原画')
            w.chat.submit('暂停任务')
            self.assertTrue(w.project_batch.paused)
            end=time.monotonic()+10
            while w.busy and time.monotonic()<end:
                time.sleep(.02)
                self.app.processEvents()
            self.assertIn('已暂停',w.reply)
            self.assertEqual(render.call_count,1)
            data=agenda.read(w,root['id'])
            self.assertEqual([r['id'] for r in data['todo']],[clips[3]['id']])
            self.assertEqual(data['todo'][0]['mode'],self.core.LIVE)
            w.close()
            w2=self.window()
            w2.cfg.update(auto_services=True,output=str(self.folder))
            w2.select_project(root['id'])
            w2.conversation()
            self.assertIn('可续做',self.submit_wait(w2,'查看任务'))
            self.assertIn('完成 1 首',self.submit_wait(w2,'继续任务'))
            self.assertEqual(render.call_count,2)
            self.assertEqual(render.call_args.args[0]['song'],'三寸天堂')
            self.assertFalse(w2.nodes[clips[2]['id']].get('sample'))
            self.assertIn('没有可继续',self.submit_wait(w2,'继续任务'))

    def test_agent2_natural_batch_and_changed_cuts(self):
        from songcut_desktop import providers,stage
        w,root,clips,source=self.built_songs()
        with patch.object(w.chat,'authorize_planning',return_value=True), \
                patch.object(providers,'chat',return_value=dict(tool='batch',mode='keep')), \
                patch.object(stage,'render',side_effect=[ValueError('中断'),str(source),str(source)]) as render:
            msg=self.submit_wait(w,'剩下几首都做了，已经做好的别动，每首风格尽量不一样。')
            self.assertIn('完成 2 首',msg)
            self.assertIn('继续任务',msg)
            clips[1]['end']-=1
            self.assertIn('已变化',self.submit_wait(w,'继续任务'))
            self.assertEqual(render.call_count,3)

    def test_agent2_quality_resume_and_real_decode(self):
        from songcut_desktop import stage
        w,t=self.review_song()
        self.submit_wait(w,'自动歌切')
        with patch.object(stage,'render',side_effect=ValueError('测试中断')):
            self.submit_wait(w,'确认制作')
        self.assertIn('继续任务',self.submit_wait(w,'查看任务'))
        with patch.object(w,'open_file'):
            self.submit_wait(w,'继续任务')
        self.assertTrue(Path(t['sample']).is_file())
        qc=self.submit_wait(w,'质量检查')
        self.assertIn('黑场起点',qc)
        self.assertIn('静音起点',qc)
        self.assertIn('黑场起点',(Path(t['sample']).parent/'工程'/'质量检查.txt').read_text('utf8'))
        self.assertIn('没有可继续',self.submit_wait(w,'继续任务'))

    def test_agent2_recording_select_build_filter_only(self):
        from songcut_desktop import providers
        w,root,clips,source=self.built_songs()
        root['candidates'][4].update(integrity='疑似完整',talk='频繁')
        w.conversation()
        with patch.object(w.chat,'authorize_planning',return_value=True), \
                patch.object(providers,'chat',return_value=dict(tool='select',complete=True,clean=True)), \
                patch.object(w,'render_sample') as render:
            goal='把这场录播里唱得比较完整的歌挑出来，有明显聊天的先不要，建好项目。'
            self.assertIn('没有足够证据',self.submit_wait(w,goal))
            self.assertEqual(len(w.tasks),5)
            root['candidates'][4].update(talk='未见明显')
            self.assertIn('新建 1 个',self.submit_wait(w,goal))
            self.assertEqual(len(w.tasks),6)
            self.assertIs(w.t,root)
            render.assert_not_called()

    def test_agent2_planner_observes_before_next_tool(self):
        from songcut_desktop import providers
        w,t=self.review_song()
        def run(cfg,guide,payload):
            self.assertNotIn('publish',payload['tools'])
            self.assertNotIn('sample',payload['tools'])
            if not payload['history']:
                return dict(tool='inspect')
            self.assertIn('检查结果',payload['history'][0]['result'])
            self.assertNotIn(t['source'],str(payload))
            return dict(tool='materials')
        with patch.object(w.chat,'authorize_planning',return_value=True),patch.object(providers,'chat',side_effect=run) as plan:
            self.assertIn('投稿资料',self.submit_wait(w,'先检查音画然后列出发布用的简介和标签'))
            self.assertEqual(plan.call_count,2)

    def test_agent2_art_review_cap_and_visual_privacy(self):
        from songcut_desktop import inspection,providers
        w,t=self.review_song()
        self.submit_wait(w,'自动歌切')
        with patch.object(providers,'api') as api:
            self.assertIn('未发送图片',self.submit_wait(w,'检查人设一致性'))
            api.assert_not_called()
        bad=('mismatch',['眼镜'],'镜片形状不同')
        with patch.object(inspection,'compare',side_effect=[bad,bad]) as calls, \
                patch.object(providers,'edit_image',return_value='revision') as edit:
            path,note,others=inspection.review_new({'ref':'ref'},w.cfg,'old',lambda _:None)
            self.assertEqual((path,others),('old',['revision']))
            self.assertIn('眼镜',note)
            self.assertEqual(calls.call_count,2)
            edit.assert_called_once()
        with patch.object(inspection,'compare',side_effect=[bad,('match',[],'一致')]), \
                patch.object(providers,'edit_image',return_value='revision'):
            path,_,others=inspection.review_new({'ref':'ref'},w.cfg,'old',lambda _:None)
            self.assertEqual((path,others),('revision',['old']))

    def test_agent2_approximation_is_explicit_and_bounded(self):
        from songcut_desktop import director
        w,t,clips,source=self.built_songs()
        p=t['candidates'][-1]
        p.update(start=5000,end=185000,ced=dict(music_pct=100,vocal_pct=50,speech_pct=0,
            vocals=[[8000,175000]]),matches=[dict(at=15000),dict(at=165000)])
        t['duration']=195000
        w.conversation()
        with patch.object(director.recognition,'title_verified',return_value=True), \
                patch.object(director.recognition,'different_songs',return_value=False):
            w.request_goal='只选已确认完整的'
            director.select(w,dict(complete=True))
            self.assertIn('没有足够证据',w.reply)
            w.request_goal='勾上比较完整，没有聊天的'
            director.select(w,dict(complete=True,clean=True))
            self.assertIn('估计',w.reply)
            self.assertEqual(w.retry_picks,[5])
            self.assertNotIn('integrity',p)
            p['ced']['speech_pct']=20
            director.select(w,dict(complete=True,clean=True))
            self.assertIn('没有足够证据',w.reply)

    def test_agent2_negative_and_wrong_scope(self):
        from songcut_desktop import director
        w,t,clips,source=self.built_songs()
        for text in ('剩下几首不要做了','剩下几首都做完了吗','已有项目中只做2首','为什么还没做完',
                     '只做《沿海》','不要勾选完整的歌','不要把完整的都建项目','勾选的两首完整吗'):
            self.assertIsNone(director.route(w,text,None),text)
        for reply in (dict(tool='batch',upload=True),dict(tool='confirm'),dict(tool='proposal',mode='delete'),
                      dict(tool='select',path='x'),dict(tool='select',complete='yes')):
            with self.assertRaises(ValueError):
                director.validate(reply,reply['tool'] if reply['tool']!='confirm' else 'proposal')

    def test_agent2_visual_response_uses_only_fixed_features(self):
        from songcut_desktop import inspection,providers
        import json
        path=self.folder/'solid.png'
        self.core.Image.new('RGB',(120,160),'teal').save(path)
        for feature in ('眼镜','上传文件'):
            data=json.dumps(dict(status='mismatch',features=[feature],note='请核对镜框'))
            raw=dict(output=dict(choices=[dict(message=dict(content=[dict(text=data)]))]))
            with patch.object(providers,'api',return_value=raw):
                if feature=='眼镜':
                    self.assertEqual(inspection.compare({},path,path)[1],['眼镜'])
                else:
                    with self.assertRaises(ValueError):
                        inspection.compare({},path,path)

    def test_agent2_stale_proposal_shows_both_ranges_before_refresh(self):
        w,t=self.review_song()
        self.submit_wait(w,'自动歌切')
        cover=t['cover']
        t['start']=900
        w.load()
        w.conversation()
        self.assertEqual(w.chat.prompts[0].property('command'),'更新方案')
        for goal in ('查看歌切方案','确认制作'):
            msg=self.submit_wait(w,goal)
            self.assertIn('原切点',msg)
            self.assertIn('00:00:00.900',msg)
        self.assertIn('待确认',self.submit_wait(w,'更新方案'))
        self.assertEqual(t['start'],900)
        self.assertEqual(t['cover'],cover)
        self.assertFalse(t.get('sample'))
        self.assertEqual(w.chat.prompts[0].property('command'),'确认制作')

    def test_live_intro_commands_and_proposal_override(self):
        from songcut_desktop import agent_intro,agent_direction,autocut,clip_review,next_steps
        w,t=self.review_song()
        self.assertFalse(self.core.intro_active(t))
        self.assertNotIn('auto_intro',agent_direction.clip_status(t,w.cfg)[1])
        self.assertFalse(any('精彩前置' in s for s in next_steps.guide(t,cfg=w.cfg)[1]))
        with patch.object(agent_intro,'evidence',side_effect=AssertionError('unneeded intro analysis')), \
             patch.object(w,'intro_settings',side_effect=AssertionError('intro editor')):
            for cmd in ('开启精彩前置','调整精彩前置','自动判断精彩前置'):
                self.assertIn('不加精彩前置',self.submit_wait(w,cmd))
            self.assertFalse(t['intro_enabled'])
            self.submit_wait(w,'自动歌切')
        self.submit_wait(w,'换成港风电台')
        self.submit_wait(w,'开启精彩前置')
        self.assertTrue(t['clip_proposal']['intro']['intro_enabled'])
        self.submit_wait(w,'改成直播原画')
        draft=t['clip_proposal']
        self.assertFalse(draft['intro']['intro_enabled'])
        self.assertFalse(any('精彩前置' in s for s in next_steps.guide(t,cfg=w.cfg)[1]))
        for cmd in ('开启精彩前置','调整精彩前置','自动判断精彩前置'):
            self.assertIn('不加精彩前置',self.submit_wait(w,cmd))
        self.submit_wait(w,'上一个方案')
        self.assertTrue(t['clip_proposal']['intro']['intro_enabled'])
        self.submit_wait(w,'改成直播原画')
        draft=t['clip_proposal']
        draft['intro']=dict(intro_enabled=True,intro_policy='manual',intro_range=[500,2500])
        self.assertFalse(clip_review.design(t,draft)['intro_enabled'])
        self.assertNotIn('手选',clip_review.text(t))
        with patch.object(autocut,'start_clip') as start:
            self.submit_wait(w,'确认制作')
            start.assert_called_once()
        self.assertFalse(t['intro_enabled'] or t['intro_range'])

    def test_live_intro_old_preview_archived_and_completed_export_preserved(self):
        from songcut_desktop import render_history
        w,t=self.review_song()
        old=t['source']
        t.update(sample=old,intro_preview=[500,2000],intro_enabled=True,intro_range=[500,2000])
        completed=dict(t,video=old)
        render_history.retire_live_intro(completed)
        self.assertEqual(completed,dict(t,video=old))
        w.persist()
        _,tasks=w.store.load()
        restored=next(item for item in tasks if item['id']==t['id'])
        self.assertFalse(restored.get('sample') or restored['intro_enabled'] or restored['intro_range'])
        self.assertEqual(restored['render_history'][0]['sample'],old)
        self.assertFalse(render_history.reconnect(restored))
        self.assertTrue(Path(old).is_file())

    def test_clip_proposal_previews_then_renders_once(self):
        from songcut_desktop import providers,agent_direction,stage
        w,t=self.review_song()
        with patch.object(providers,'chat',side_effect=AssertionError('no cloud')), \
             patch.object(w,'send') as send,patch.object(w,'export') as export, \
             patch.object(w,'open_file') as play,patch.object(w,'sync_lyrics') as lyrics, \
             patch.object(agent_direction,'draw_board') as boards,patch.object(w,'draw_scene') as bg:
            msg=self.submit_wait(w,'自动歌切')
            self.assertIn('待确认',msg)
            self.assertIn(t['video_mode'],msg)
            path=t['cover']
            self.assertTrue(Path(path).is_file())
            self.assertEqual(w.chat.gallery.key,'cover')
            self.assertFalse(w.chat.gallery.now.original.isNull())
            self.assertFalse(t.get('sample') or t.get('agent_direction'))
            self.assertEqual(w.chat.prompts[0].property('command'),'确认制作')
            for text in ('自动歌切','先别确认制作','确认制作吗？','制作小样','导出正片','补画分镜','上传并填稿'):
                self.submit_wait(w,text)
                self.assertFalse(t.get('sample'))
                self.assertEqual(t['cover'],path)
            self.submit_wait(w,'换一个形式')
            self.assertNotEqual(t['clip_proposal']['mode'],t['video_mode'])
            self.submit_wait(w,'封面不动，换成港风电台')
            self.assertEqual(t['clip_proposal']['mode'],self.core.RADIO)
            self.assertEqual(t['cover'],path)
            self.assertEqual(t['video_mode'],self.core.LIVE)
            self.submit_wait(w,'封面调暖一点')
            self.assertNotEqual(t['cover'],path)
            self.assertEqual(t['clip_proposal']['mode'],self.core.RADIO)
            self.submit_wait(w,'撤销改图')
            self.assertEqual(t['cover'],path)
            self.submit_wait(w,'关闭精彩前置')
            self.submit_wait(w,'改成直播原画')
            self.assertFalse(t.get('sample'))
            play.assert_not_called()
            with patch.object(stage,'render',wraps=stage.render) as render:
                w.chat.prompts[0].click()
                w.chat.submit('确认制作')
                end=time.monotonic()+16
                while w.busy and time.monotonic()<end:
                    time.sleep(.02)
                    self.app.processEvents()
                self.assertFalse(w.busy)
                self.assertNotIn('clip_proposal',t)
                self.assertTrue(Path(t.get('sample','')).is_file(),w.chat.history.recent(t['id']))
                self.submit_wait(w,'确认制作')
                self.assertEqual(render.call_count,1)
            self.assertEqual(t['intro_policy'],'live')
            self.assertFalse(t['intro_enabled'])
            self.assertEqual(t['cover'],path)
            for tool in (boards,bg,lyrics,export,send):tool.assert_not_called()

    def test_clip_proposal_persists_scoped_and_skips_batch(self):
        from songcut_desktop import autocut
        w,root,clips,src=self.built_songs()
        t=clips[1]
        w.select_project(t['id'])
        w.conversation()
        self.submit_wait(w,'自动歌切')
        self.assertEqual(autocut.skip_reason(t),'单曲方案待确认')
        w.select_project(clips[2]['id'])
        w.conversation()
        self.submit_wait(w,'确认制作')
        self.assertFalse(w.t.get('sample'))
        w.close()
        w=self.window()
        w.select_project(t['id'])
        w.conversation()
        t=w.t
        self.assertEqual(w.chat.prompts[0].property('command'),'确认制作')
        self.assertEqual(w.chat.gallery.key,'cover')
        with patch.object(w,'start_plan') as start:
            self.core.Image.new('RGB',(800,600),'blue').save(t['cover'])
            self.assertIn('封面已变化',self.submit_wait(w,'确认制作'))
            self.assertIn('待确认',self.submit_wait(w,'查看歌切方案'))
            t['start']+=20
            self.assertIn('已变化',self.submit_wait(w,'确认制作'))
            self.submit_wait(w,'取消方案')
            self.assertNotIn('clip_proposal',t)
            self.assertTrue(Path(t['cover']).is_file())
            start.assert_not_called()

    def test_clip_proposal_illustrations_wait_and_lock_requested_mode(self):
        from songcut_desktop import autocut,providers,agent_direction,scenes
        w,t=self.review_song()
        ref=self.folder/'ref.png'
        self.core.Image.new('RGB',(800,600),'teal').save(ref)
        w.cfg['profiles']={'测试':dict(agent_art=True,agent_ref=str(ref))}
        shot=lambda i:dict(kind='环境空镜',prompt=f'远处的海岸 {i}')
        pv=dict(mode='pv',reason='安静的海边',cover='海岸、远山和灯塔',shots=[shot(i) for i in range(6)])
        def draw(request,done):
            self.assertIn('灯塔',request['prompt'])
            done(str(ref),'','')
        with patch.object(autocut,'deep_enabled',return_value=True),patch.object(autocut,'can_draw',return_value=True), \
                patch.object(providers,'chat',return_value=pv) as chat,patch.object(w,'generate_art',side_effect=draw) as cover, \
                patch.object(agent_direction,'draw_board') as boards,patch.object(w,'render_sample') as sample, \
                patch.object(w,'sync_lyrics') as lyrics:
            self.assertIn('待绘制 6 张',self.submit_wait(w,'自动歌切'))
            self.assertFalse(scenes.boards(t))
            self.assertEqual(t['video_mode'],self.core.LIVE)
            self.submit_wait(w,'改成现场字幕版')
            self.assertEqual(t['clip_proposal']['mode'],self.core.CONCERT)
            self.submit_wait(w,'上一个方案')
            self.assertEqual(t['clip_proposal']['mode'],self.core.PV)
            chat.assert_called_once()
            self.submit_wait(w,'换成直播原画')
            self.submit_wait(w,'改成现场字幕版')
            self.submit_wait(w,'换成多图 PV')
            self.assertEqual(chat.call_args.args[2]['allowed'],['pv'])
            self.assertEqual(t['clip_proposal']['mode'],self.core.PV)
            self.assertEqual(t['video_mode'],self.core.LIVE)
            from songcut_desktop import chat_report
            report=chat_report.report(w.reply)
            self.assertEqual([s[0] for s in report.sections],['方案依据','分镜草案'])
            self.assertIn('远处的海岸 5',report.sections[1][1])
            lyrics.assert_not_called()
            boards.assert_not_called()
            sample.assert_not_called()
            cover.assert_called_once()
            self.submit_wait(w,'确认制作')
            self.assertEqual(t['video_mode'],self.core.PV)
            self.assertEqual(len(scenes.boards(t)),6)
            lyrics.assert_called_once()
            boards.assert_not_called()
            sample.assert_not_called()

    def test_automatic_recording_waits_for_pick_and_renders_local_preview(self):
        from songcut_desktop import selection, autocut, recognition, ced_runtime, providers, core
        w=self.window()
        w.cfg['auto_services']=True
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
                patch.object(autocut,"ask",side_effect=AssertionError("continue prompt")),patch.object(w,"open_file"), \
                patch.object(w,"export") as export, patch.object(w,"send") as upload:
            send("自动歌切")
            self.assertEqual(len(w.tasks),1)
            self.assertIsNotNone(w.chat.picker,w.chat.history.recent(t["id"]))
            self.assertTrue(autocut.awaiting_pick(t))
            send("选1建项目")
            self.assertEqual(len(w.tasks),2)
            self.assertEqual(w.t["parent_id"],t["id"])
            self.assertTrue(Path(w.t['cover']).is_file())
            self.assertIn('clip_proposal',w.t)
            self.assertFalse(w.t.get('sample'))
            send("确认制作")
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

    def built_songs(self):
        c=self.core
        w=self.window()
        w.cfg.update(auto_services=True,output=str(self.folder))
        source=self.video()
        parts=[dict(song=s,start=i*800,end=i*800+800,reason='测试',recognition='高把握')
               for i,s in enumerate(('冬眠','小城夏天','沿海','三寸天堂','未建项'))]
        root=c.task(kind='recording',artist='测试',source=str(source),identity=c.stamp(source),
                    duration=4000,end=4000,candidates=parts)
        w.new(root)
        clips=w.batch(indices=[0,1,2,3],mode=c.LIVE)
        clips[0].update(video=str(source),video_mode=c.PV,check={'ok':True})
        w.conversation()
        return w,root,clips,source

    def test_cut_existing_projects_in_parent_then_skip_and_keep_single_autocut(self):
        from songcut_desktop import autocut, stage, providers
        w,root,clips,source=self.built_songs()
        other=self.core.task(kind='clip',parent_id='another',song='其他场次',artist='测试')
        w.new(other)
        w.select_project(root['id'])
        w.conversation()
        button=w.chat.prompts[0]
        self.assertEqual(button.property('command'),'做已建项目歌切')
        button.click()
        self.assertEqual(w.chat.input.toPlainText(),'做已建项目歌切')
        w.chat.input.clear()
        w.chat.input.setPlainText('/批量')
        self.assertEqual(w.chat.hints.currentItem().text(),'做已建项目歌切')
        w.chat.input.clear()
        w.chat.picker.restore_selection([5])
        self.assertIn('做已建项目歌切',w.chat.command_list)
        clips[2].update(sample=str(source),video_mode=self.core.PV)
        frozen=dict(clips[0])
        w.tasks.reverse()
        with patch.object(autocut,'ask',side_effect=AssertionError('prompt')), \
                patch.object(providers,'chat',side_effect=AssertionError('cloud')), \
                patch.object(stage,'render',return_value=str(source)) as render, \
                patch.object(w,'open_file') as play,patch.object(w,'send') as send, \
                patch.object(w,'export') as export,patch.object(autocut,'AutoRun') as scan:
            msg=self.submit_wait(w,'做已建项目歌切')
            self.assertIs(w.t,root)
            self.assertEqual(w.chat.project,root['id'])
            self.assertEqual(w.chat.picker.selected(),[5])
            self.assertIn('完成 3 首',msg)
            self.assertIn('冬眠 · 已有成片',msg)
            self.assertEqual([call.args[0]['song'] for call in render.call_args_list],['小城夏天','三寸天堂'])
            self.assertTrue(all(Path(t['cover']).is_file() for t in clips[1:]))
            self.assertEqual(clips[2]['video_mode'],self.core.PV)
            self.assertEqual(len(w.tasks),6)
            self.assertEqual(clips[0],frozen)
            self.assertFalse(other.get('sample'))
            self.assertIn('跳过 4 首',self.submit_wait(w,'批量歌切'))
            self.assertEqual(render.call_count,2)
            play.assert_not_called()
            w.select_project(clips[1]['id'])
            w.conversation()
            self.assertIn('左侧选择录播',self.submit_wait(w,'做已建项目歌切'))
            clips[1]['sample']=''
            self.submit_wait(w,'自动歌切')
            self.assertIs(w.t,clips[1])
            self.assertIn('clip_proposal',w.t)
            self.assertEqual(render.call_count,2)
            self.submit_wait(w,'确认制作')
            self.assertEqual(render.call_count,3)
            play.assert_called_once()
            scan.assert_not_called()
            export.assert_not_called()
            send.assert_not_called()

    def test_cut_projects_isolates_errors_and_skips_incomplete_or_changed(self):
        from songcut_desktop import stage
        w,root,clips,source=self.built_songs()
        clips[2]['song']=''
        with patch.object(stage,'render',side_effect=[ValueError('测试渲染失败'),str(source)]) as render:
            msg=self.submit_wait(w,'做已建项目歌切')
        self.assertIs(w.t,root)
        self.assertEqual(render.call_count,2,msg)
        self.assertIn('待补歌名',msg)
        self.assertIn('测试渲染失败',msg)
        self.assertIn('完成 1 首',msg)
        self.assertTrue(clips[3]['cover'])
        clips[1]['locked']=True
        clips[2].update(song='沿海',cover=str(self.folder/'missing.png'))
        msg=self.submit_wait(w,'做已建项目歌切')
        self.assertIn('跳过 4 首',msg)
        self.assertIn('原封面文件找不到',msg)

    def test_cut_projects_empty_and_changed_scope(self):
        from songcut_desktop import stage
        w,root,clips,source=self.built_songs()
        root2=self.core.task(kind='recording',artist='测试',source=str(source),
                             duration=4000,end=4000,identity=self.core.stamp(source))
        w.new(root2)
        w.conversation()
        self.assertIn('还没有单曲项目',self.submit_wait(w,'做已建项目歌切'))
        w.select_project(root['id'])
        w.conversation()
        clips[1]['identity']=[]
        with patch.object(stage,'render',return_value=str(source)) as render:
            w.chat.submit('做已建项目歌切')
            self.assertTrue(w.busy)
            clips[3]['end']-=10
            end=time.monotonic()+10
            while w.busy and time.monotonic()<end:
                time.sleep(.02)
                self.app.processEvents()
            self.assertFalse(w.busy)
            self.assertIn('大小或修改时间已变',w.reply)
            self.assertIn('三寸天堂 · 项目状态有变化',w.reply)
            self.assertEqual(render.call_count,1)
            self.assertIs(w.t,root)

    def test_cut_projects_stop_and_decline(self):
        from songcut_desktop import autocut,stage
        w,root,clips,source=self.built_songs()
        w.cfg['auto_services']=False
        with patch.object(autocut,'ask',return_value=False):
            self.assertIn('已取消',self.submit_wait(w,'做已建项目歌切'))
        w.cfg['auto_services']=True
        with patch.object(stage,'render') as render:
            w.chat.submit('做已建项目歌切')
            self.assertTrue(w.busy)
            w.cancel_work()
            end=time.monotonic()+10
            while w.busy and time.monotonic()<end:
                time.sleep(.02)
                self.app.processEvents()
            self.assertFalse(w.busy)
            self.assertFalse(w.action)
            self.assertIs(w.t,root)
            self.assertIn('批量歌切已停止',w.reply)
            self.assertIn('未开始',w.reply)
            self.assertIsNone(w.project_batch)
            render.assert_not_called()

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

    def strategy_assets(self,w,t):
        from songcut_desktop import performers
        c=self.core
        people=self.folder/'people'
        fixed=self.folder/'backgrounds'
        people.mkdir()
        fixed.mkdir()
        c.Image.new('RGBA',(60,80),(0,90,120,190)).save(people/'actor.png')
        c.Image.new('RGB',(120,90),'navy').save(fixed/'scene.png')
        ref=self.folder/'ref.png'
        c.Image.new('RGB',(32,32),'teal').save(ref)
        p=performers.new_profile(t['artist'])
        p.update(creative_note='原人物，柔和暖光',cutouts=str(people),backgrounds=str(fixed),
                 agent_ref=str(ref),agent_art=True,ai_background=True,image_limit=3)
        w.cfg['profiles']={t['artist']:p}
        return p

    def test_strategy_menu_is_enforced_per_pair(self):
        from songcut_desktop import strategy,autocut
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        with patch.object(autocut,'image_ready',return_value=True):
            menu=strategy.pairs(w)
            self.assertIn('single',menu)
            self.assertIn('portrait',menu['single'])
            self.assertNotIn('pv',menu)
            self.assertNotIn('background',menu['cycle'])
            with self.assertRaises(ValueError):
                strategy.finish(dict(mode='cycle',cover_style='portrait'),menu,t,p)
            p.update(agent_art=False)
            menu=strategy.pairs(w)
            self.assertNotIn('single',menu)
            self.assertIn('air',menu)
            p.update(ai_background=False)
            self.assertNotIn('air',strategy.pairs(w))
            p.update(image_limit=0,ai_background=True,agent_art=True)
            menu=strategy.pairs(w)
            self.assertEqual(set(menu),{'player','backdrop','actor','radio','live','concert'})
            self.assertEqual(set(menu['actor']),{'fixed','gradient','frame'})
            p.update(autodirect=False,policy=self.core.FIXED,mode=self.core.PLAYER)
            self.assertEqual(strategy.pairs(w),{'player':['fixed']})

    def test_strategy_automatic_joint_choice_and_revoke(self):
        from songcut_desktop import autocut,providers
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        model=dict(mode='air',reason='舒缓',shots=[dict(kind='环境空镜',prompt='夕阳下的空旷海岸')],
                   cover_style='gradient',cover='海风')
        with patch.object(autocut,'deep_enabled',return_value=True),patch.object(autocut,'image_ready',return_value=True), \
                patch.object(providers,'chat',return_value=model) as chat,patch.object(w,'generate_art') as draw, \
                patch.object(w,'start_plan') as start:
            msg=self.submit_wait(w,'自动歌切')
            self.assertIn('渐变底色',msg)
            self.assertIn('确认后 1 张',msg)
            data=chat.call_args.args[2]
            self.assertIn('air',data['可用组合'])
            self.assertEqual(data['制作偏好'],p['creative_note'])
            self.assertNotIn(str(self.folder),str(data))
            self.assertTrue(Path(t['cover']).is_file())
            self.assertEqual(t['video_mode'],self.core.LIVE)
            self.assertIn('固定背景图',self.submit_wait(w,'封面换成固定背景'))
            p['ai_background']=False
            self.submit_wait(w,'确认制作')
            self.assertIn('clip_proposal',t)
            start.assert_not_called()
            p['ai_background']=True
            self.submit_wait(w,'确认制作')
            start.assert_called_once()
            self.assertEqual(t['video_mode'],self.core.AIR)
            self.assertEqual(t['art_policy'],self.core.FIXED)
            self.assertEqual(Path(t['video_material']).parent.name,'people')
            draw.assert_not_called()

    def test_strategy_disabled_cloud_images_in_batch(self):
        from songcut_desktop import autocut,stage,providers
        w,root,clips,source=self.built_songs()
        p=self.strategy_assets(w,root)
        p.update(image_limit=0,autodirect=False,mode=self.core.LIVE,policy=self.core.FIXED)
        with patch.object(autocut,'image_ready',return_value=True),patch.object(w,'generate_art') as draw, \
                patch.object(providers,'chat') as model,patch.object(stage,'render',return_value=str(source)):
            self.assertIn('完成 3 首',self.submit_wait(w,'做已建项目歌切'))
            self.assertTrue(all(c['agent_direction']['cover_style']=='fixed' for c in clips[1:]))
            self.assertTrue(all(c.get('cover_material','').endswith('scene.png') for c in clips[1:]))
            draw.assert_not_called()
            model.assert_not_called()

    def test_strategy_scene_requests_never_take_character(self):
        from songcut_desktop import shot_design as sd
        from songcut_agent.direction import validate_direction,MODES
        for code in ('air','cycle'):
            t=dict(artist='虚构歌手',video_mode=MODES[code])
            row=dict(kind=sd.ACTION,prompt='黄昏')
            request=sd.request(t,row,'sheet.png')
            self.assertEqual(request['shot_kind'],sd.ENV)
            self.assertFalse(request['ref'])
            with self.assertRaises(ValueError):
                validate_direction(dict(mode=code,shots=[row],reason='空景',cover='黄昏'),
                                   allowed=[code],kinds=sd.KINDS,narrative=True)

    def test_strategy_limit_counts_new_covers_across_requests(self):
        from songcut_desktop import autocut,strategy
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        p.update(image_limit=1,autodirect=False,mode=self.core.LIVE,policy=self.core.PORTRAIT)
        def draw(request,done):done(p['agent_ref'],'','')
        with patch.object(autocut,'image_ready',return_value=True),patch.object(w,'generate_art',side_effect=draw) as paint:
            self.assertIn('已绘 1 张',self.submit_wait(w,'自动歌切'))
            self.assertEqual(strategy.remaining(t,p),0)
            first=t['cover']
            self.submit_wait(w,'换一个封面')
            self.assertEqual(t['cover'],first)
            paint.assert_called_once()
            self.assertIn('渐变底色',self.submit_wait(w,'封面换成渐变'))
            self.assertEqual(t['images_made'],1)

    def test_priority_concert_frame_cannot_override_available_cutout(self):
        from songcut_desktop import autocut,providers
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        p.update(agent_art=False,backgrounds='')
        t.update(song='白玫瑰 (Live版)',frame_only=True)
        data=dict(mode='concert',cover_style='frame',reason='歌名包含 Live',cover='舞台')
        with patch.object(autocut,'deep_enabled',return_value=True),patch.object(autocut,'image_ready',return_value=True), \
                patch.object(providers,'chat',return_value=data) as model,patch.object(w,'generate_art') as paint, \
                patch.object(autocut,'local_cover') as frames:
            msg=self.submit_wait(w,'自动歌切')
            self.assertIn('渐变底色',msg)
            self.assertIn('现场字幕版',msg)
            allowed=model.call_args.args[2]['可用组合']
            self.assertEqual(set(allowed),{'live','concert','stage','radio','player','actor','air','cycle'})
            self.assertFalse(model.call_args.args[2]['形象生图授权'])
            self.assertEqual(allowed['concert'],['background','gradient'])
            self.assertEqual(allowed['cycle'],['gradient'])
            self.assertEqual(allowed['air'],['background','gradient'])
            self.assertTrue(t['cover_material'])
            self.assertFalse(t['clip_proposal']['video_material'])
            self.assertEqual(t['video_mode'],self.core.LIVE)
            frames.assert_not_called()
            paint.assert_not_called()

    def test_priority_authorized_art_keeps_storyboard_with_cutout_cover(self):
        from songcut_desktop import autocut,providers,strategy
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        p.update(image_limit=9)
        shots=[dict(kind='人物动作',prompt='人物走向海边')]
        data=dict(mode='single',cover_style='frame',shots=shots,reason='静谧氛围',cover='海岸')
        with patch.object(autocut,'deep_enabled',return_value=True),patch.object(autocut,'image_ready',return_value=True), \
                patch.object(providers,'chat',return_value=data) as chat,patch.object(w,'generate_art') as draw:
            self.assertIn('单图插画',self.submit_wait(w,'自动歌切'))
            payload=chat.call_args.args[2]
            self.assertTrue(payload['形象生图授权'])
            self.assertTrue({'live','concert','actor','pv','op','single'}<=set(payload['allowed']))
            draft=t['clip_proposal']
            self.assertEqual(draft['shots'],shots)
            self.assertEqual(draft['cover_style'],'gradient')
            self.assertEqual(draft['image_count'],1)
            draw.assert_not_called()
            p.update(agent_art=False)
            self.submit_wait(w,'确认制作')
            self.assertIn('clip_proposal',t)
            self.assertEqual(t['video_mode'],self.core.LIVE)
            p.update(agent_art=True,agent_ref='')
            self.assertNotIn('single',strategy.pairs(w))

    def test_priority_fixed_background_beats_recording_and_manual_still_wins(self):
        from songcut_desktop import autocut,strategy
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        p.update(image_limit=0,cutouts='')
        menu=strategy.pairs(w)
        self.assertEqual(strategy.preferred_covers(menu),{k:['fixed'] for k in menu})
        with patch.object(autocut,'local_cover') as frames:
            msg=self.submit_wait(w,'自动歌切')
            self.assertIn('固定背景图',msg)
            self.assertEqual(t['clip_proposal']['mode'],self.core.LIVE)
            frames.assert_not_called()
        self.submit_wait(w,'取消方案')
        p.update(autodirect=False,policy=self.core.LOCAL,mode=self.core.CONCERT)
        t['cover']=''
        self.assertEqual(strategy.pairs(w),{'concert':['frame']})
        self.assertIn('录播选帧',self.submit_wait(w,'自动歌切'))
        self.assertEqual(t['clip_proposal']['mode'],self.core.CONCERT)

    def test_priority_legacy_draft_and_switch_only_cover(self):
        from songcut_desktop import autocut,providers
        w,t=self.review_song()
        self.submit_wait(w,'自动歌切')
        frame=t['cover']
        draft=t['clip_proposal']
        draft.update(mode=self.core.CONCERT)
        p=self.strategy_assets(w,t)
        p.update(agent_art=False,image_limit=0)
        with patch.object(autocut,'local_cover') as frames,patch.object(providers,'edit_image') as edit, \
                patch.object(w,'generate_art') as paint:
            msg=self.submit_wait(w,'封面换一种形式')
            self.assertIn('渐变底色',msg)
            self.assertEqual(draft['mode'],self.core.CONCERT)
            self.assertIn(frame,t['covers'])
            self.assertIn('固定背景图',self.submit_wait(w,'封面换个样式'))
            self.assertIn('渐变底色',self.submit_wait(w,'撤销改图'))
            self.assertIn('复古港风电台',self.submit_wait(w,'视频换一种形式'))
            self.assertEqual(t['clip_proposal']['cover_style'],'gradient')
            frames.assert_not_called()
            edit.assert_not_called()
            paint.assert_not_called()

    def test_priority_existing_frame_replanned_once_preserves_explicit_frame(self):
        w,t=self.review_song()
        self.submit_wait(w,'自动歌切')
        old=t['cover']
        p=self.strategy_assets(w,t)
        p.update(image_limit=0)
        msg=self.submit_wait(w,'自动歌切')
        self.assertIn('直播原画',msg)
        self.assertIn('渐变底色',msg)
        self.assertIn(old,t['covers'])
        self.submit_wait(w,'封面换成录播选帧')
        new=t['cover']
        self.assertNotEqual(new,old)
        self.assertIn('录播选帧',self.submit_wait(w,'自动歌切'))
        self.assertEqual(t['cover'],new)

    def test_priority_background_service_failure_stays_local(self):
        from songcut_desktop import autocut,providers
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        p.update(agent_art=False,backgrounds='')
        with patch.object(autocut,'image_ready',return_value=True),patch.object(autocut,'local_cover') as frames, \
                patch.object(providers,'generate',side_effect=ValueError('service unavailable')) as draw:
            msg=self.submit_wait(w,'自动歌切')
            self.assertIn('渐变底色',msg)
            self.assertIn('未重复请求',msg)
            self.assertEqual(t['clip_proposal']['mode'],self.core.LIVE)
            self.assertEqual(t.get('images_made',0),0)
            self.assertEqual(draw.call_args.args[0]['ref'],'')
            draw.assert_called_once()
            frames.assert_not_called()

    def test_priority_batch_keeps_live_video_with_cutout_cover(self):
        from songcut_desktop import stage,autocut
        w,root,clips,src=self.built_songs()
        p=self.strategy_assets(w,root)
        p.update(image_limit=0,agent_art=False)
        subtitle=self.folder/'test.srt'
        subtitle.write_text('1\n00:00:00,000 --> 00:00:00,750\n测试字幕\n',encoding='utf8')
        def sync():
            w.t['subtitle']=str(subtitle)
        with patch.object(w,'sync_lyrics',side_effect=sync),patch.object(autocut.agent_direction,'has_lyrics',side_effect=lambda t:bool(t.get('subtitle'))), \
                patch.object(stage,'render',return_value=str(src)),patch.object(autocut,'local_cover') as frames:
            msg=self.submit_wait(w,'做已建项目歌切')
            self.assertIn('完成 3 首',msg)
            for item in clips[1:]:
                self.assertEqual(item['video_mode'],self.core.LIVE)
                self.assertEqual(item['art_policy'],self.core.GRADIENT)
                self.assertTrue(item['cover_material'])
                self.assertFalse(item.get('video_material'))
            frames.assert_not_called()

    def test_strategy_vertical_layout(self):
        from songcut_desktop import scenes
        w,t=self.review_song()
        p=self.strategy_assets(w,t)
        t.update(cover=p['agent_ref'],video_material=str(Path(p['cutouts'])/'actor.png'))
        for mode in (self.core.PLAYER,self.core.ACTOR,self.core.BACKDROP):
            t.update(video_mode=mode)
            layout=scenes.Layout(t,self.folder,360,640,[],[.8],[.4],None)
            self.assertEqual(layout.compose(None,60,None,None).shape,(640,360,3))

    def test_caption_failure_uses_live_and_restores_stage_after_realign(self):
        from songcut_desktop import auto_lyrics,agenda,stage,songbook,render_history,next_steps,sound
        w,t=self.review_song()
        bg=self.folder/'bg.png'
        self.core.Image.new('RGB',(640,360),'navy').save(bg)
        t.update(stage_scene=str(bg),auto_speech=True,sound=sound.AUTO,portrait=True,
                 speech='0.4-1.0',instrumental='missing.wav',intro_enabled=True,intro_range=[500,1700])
        self.submit_wait(w,'自动歌切')
        cover=t['cover']
        msg=self.submit_wait(w,'改成常规歌切')
        self.assertIn('歌词待校准',msg)
        with patch.object(auto_lyrics,'choose',return_value=(None,'时间轴不可靠。')) as align, \
                patch.object(w,'open_file'),patch.object(w,'export') as export:
            msg=self.submit_wait(w,'确认制作')
            self.assertIn('无歌词小样',msg,w.chat.history.recent(t['id'])[-3:])
            self.assertFalse(agenda.read(w,t['id'])['todo'])
            self.assertEqual(t['video_mode'],self.core.LIVE)
            self.assertEqual(t['cover'],cover)
            self.assertTrue(songbook.recording_only(t))
            self.assertEqual(t['sound'],sound.RAW)
            self.assertFalse(t['auto_speech'] or t['speech'] or t['instrumental'])
            self.assertFalse(t['portrait'] or t['intro_enabled'] or t['intro_range'])
            self.assertFalse(t['subtitle'])
            self.assertFalse(stage.needs_lyrics(t))
            self.assertFalse(songbook.restore_mode(dict(t,end=t['end']-1)))
            self.assertTrue(stage.needs_lyrics(dict(t,burn=True)))
            self.assertTrue(stage.needs_lyrics(dict(t,video_mode=self.core.CONCERT)))
            sample=Path(t['sample'])
            self.assertTrue(sample.is_file())
            self.assertIn('无歌词',next_steps.production(t,[],w.cfg).stage)
            key=render_history.signature(t)
            self.submit_wait(w,'继续任务')
            align.assert_called_once()
            export.assert_not_called()
            result=auto_lyrics.sync.Result([[0,1800,'测试字幕']],'测试',[],1)
            align.return_value=(auto_lyrics.Match('本地同曲',result),'')
            self.submit_wait(w,'自动对词')
            self.assertTrue(songbook.available(t))
            self.assertEqual(t['video_mode'],self.core.STAGE)
            self.assertTrue(stage.needs_lyrics(t))
            self.assertNotEqual(key,render_history.signature(t))
            self.assertFalse(t.get('sample'))
            self.assertTrue(sample.is_file())

    def test_caption_failure_direct_sample_and_export_preserve_source(self):
        from songcut_desktop import auto_lyrics,speech_edit,songbook,sound,stage,studio,video_encoder
        w=self.window()
        src=self.video('sine=frequency=650:sample_rate=44100')
        w.cfg.update(auto_services=True,output=str(self.folder),video_encoder=video_encoder.CPU)
        t=self.core.task(kind='clip',artist='测试',song='原声测试',source=str(src),
                         identity=self.core.stamp(src),start=1000,end=3400,duration=4000,
                         video_mode=self.core.PV,portrait=True,burn=True,auto_speech=True,
                         speech='0.2-0.8',separate=True,sound=sound.POP,instrumental='missing.wav',
                         intro_enabled=True,intro_range=[300,1400])
        w.new(t)
        w.conversation()
        def pcm(path,*opts):
            return subprocess.check_output(['ffmpeg','-v','error','-i',str(path),*opts,
                                            '-map','0:a:0','-f','s16le','pipe:1'],timeout=15)
        with patch.object(auto_lyrics,'choose',return_value=(None,'时间轴不可靠。')) as align, \
             patch.object(w,'open_file'),patch.object(studio,'ask',return_value=True) as ask, \
             patch.object(speech_edit,'automatic',side_effect=AssertionError('speech correction')), \
             patch.object(sound,'arrange',side_effect=AssertionError('processed mix')), \
             patch.object(stage.scenes,'Layout',side_effect=AssertionError('layout')):
            self.submit_wait(w,'制作小样')
            self.assertTrue(songbook.recording_only(t),w.chat.history.recent(t['id']))
            self.assertTrue(Path(t['sample']).is_file())
            self.submit_wait(w,'导出正片')
            align.assert_called_once()
            self.assertIn('录播直出',ask.call_args.args[2])
            self.assertEqual(t['rendered_mode'],self.core.LIVE)
            for path in [t['sample'],t['video']]:
                meta=self.core.probe(path)
                self.assertAlmostEqual(meta['duration'],2400,delta=120)
                self.assertIn('320 × 240',meta['info'])
                self.assertIn('44100 Hz',meta['info'])
                self.assertFalse((Path(path).parent/'工程'/'lyrics.srt').exists())
            self.assertEqual(pcm(src,'-ss','1','-t','2.4'),pcm(t['video']))

    def test_caption_failure_retires_old_preview_once_and_preserves_cover(self):
        from songcut_desktop import auto_lyrics,songbook,sound
        w,t=self.review_song()
        old=t['source']
        t.update(video_mode=self.core.STAGE,sound=sound.AUTO,sample=old,
                 intro_enabled=True,auto_speech=True,speech='1-2',instrumental='old.wav')
        t['lyric_fallback']=songbook.preview_key(t)
        w.load()
        with patch.object(auto_lyrics,'choose',return_value=(None,'无法对齐。')), \
             patch.object(w,'render_sample') as render:
            self.assertIn('录播直出',self.submit_wait(w,'自动对词'))
            self.assertTrue(songbook.recording_only(t))
            self.assertFalse(t.get('sample'))
            self.assertEqual(t['render_history'][0]['sample'],old)
            self.assertTrue(Path(old).is_file())
            self.submit_wait(w,'自动对词')
            self.assertEqual(len(t['render_history']),1)
            self.assertEqual(t['lyric_return']['mode'],self.core.STAGE)
            render.assert_not_called()

    def test_caption_failure_batch_finishes_and_marks_previews(self):
        from songcut_desktop import auto_lyrics,stage,agenda,songbook
        w,root,clips,src=self.built_songs()
        p=self.strategy_assets(w,root)
        p.update(autodirect=False,mode=self.core.CONCERT,policy=self.core.GRADIENT)
        with patch.object(auto_lyrics,'choose',return_value=(None,'时间轴不可靠。')) as align, \
                patch.object(stage,'render',return_value=str(src)) as render:
            msg=self.submit_wait(w,'做已建项目歌切')
            self.assertIn('完成 3 首',msg)
            self.assertIn('无歌词小样',msg)
            self.assertEqual(align.call_count,3)
            self.assertEqual(render.call_count,3)
            self.assertTrue(all(songbook.recording_only(item) for item in clips[1:]))
            self.assertFalse(agenda.read(w,root['id'])['todo'])

    def test_auto_frame_consensus_and_manual_override(self):
        from songcut_desktop import auto_frame,stage
        self.assertGreaterEqual(len(auto_frame.detectors()),1)
        a=(.63,.4,.39,10)
        b=(.19,.43,.38,9)
        votes=[[a],[a],[b],[a],[],[a],[a]]
        left,top,right,bottom=auto_frame.stable_box(votes)
        self.assertAlmostEqual((left+right)/2,.63)
        self.assertTrue(0<=top<.4<bottom<=1)
        self.assertIsNone(auto_frame.stable_box([[a,b]]*7))
        self.assertIsNone(auto_frame.stable_box([[a]]+[[]]*6))
        w,t=self.review_song()
        t.update(video_mode=self.core.STAGE,frame_box=[.12,0,.68,.82])
        with patch.object(stage,'framing_preview') as read:
            self.assertIsNone(auto_frame.choose(t,lambda _:None))
            read.assert_not_called()

    def test_auto_frame_agent_reframe_preserves_old_preview(self):
        from songcut_desktop import auto_frame,stage,sound,songbook
        w,t=self.review_song()
        bg=self.folder/'bg.png'
        self.core.Image.new('RGB',(640,360),'navy').save(bg)
        t.update(video_mode=self.core.STAGE,stage_scene=str(bg),sound=sound.RAW,
                 sample=t['source'],frame_box=[.5,0,.94,.88],auto_speech=False)
        t['lyric_fallback']=songbook.preview_key(t)
        w.load()
        box=[.32,0,.96,.75]
        with patch.object(auto_frame,'choose',return_value=box) as choose,patch.object(w,'open_file'):
            self.submit_wait(w,'AI 重新取景')
            self.assertTrue(choose.call_args.kwargs['force'])
        self.assertEqual(stage.frame_box(t),box)
        self.assertEqual(t['frame_auto'],auto_frame.scope(t))
        self.assertEqual(t['render_history'][0]['sample'],t['source'])
        self.assertNotEqual(t['sample'],t['source'])
        self.assertTrue(Path(t['sample']).is_file())
        with patch.object(stage,'framing_preview') as read:
            self.assertIsNone(auto_frame.choose(t,lambda _:None))
            read.assert_not_called()

    def test_render_pre_crop_matches_full_frame_and_shade(self):
        import cv2 as cv
        import numpy as np
        from songcut_desktop import scenes,stage
        from functools import partial
        rng=np.random.default_rng(233)
        src=rng.integers(0,256,(720,1280,3),dtype=np.uint8)
        box=[.235,.113,.656,.858]
        left,top,right,bottom=stage.box_pixels(box,1280,720)
        self.assertEqual((left,top,right,bottom),(301,82,839,617))
        cropped=src[top:bottom,left:right].copy()
        for w,h in ((1280,720),(720,1280)):
            bg=rng.integers(0,256,(h,w,3),dtype=np.uint8)
            layout=scenes.Layout(dict(video_mode=self.core.STAGE),self.folder,w,h,[(0,100,'测试')],[0],[0],bg)
            ref=scenes.fill(bg,w,h,1.03)
            scale=min(.92*w/(right-left),(.715 if h>w else .804)*h/(bottom-top))
            sw,sh=round((right-left)*scale),round((bottom-top)*scale)
            x=(w-sw)//2
            y=round(((.055+.77 if h>w else .036+.84)*h-sh)/2)
            edge=round(min(w,h)*.003)
            cv.rectangle(ref,(x-edge,y-edge),(x+sw+edge-1,y+sh+edge-1),(225,240,251),-1)
            cv.resize(src[top:bottom,left:right],(sw,sh),dst=ref[y:y+sh,x:x+sw],
                      interpolation=cv.INTER_AREA if scale<1 else cv.INTER_LINEAR)
            start=int(h*.66)
            weights=1-.56*np.clip((np.arange(start,h,dtype='float32')/h-.66)/.31,0,1)
            lut=cv.multiply(np.tile(np.arange(256,dtype='uint8'),(len(weights),1)),
                            np.repeat(weights[:,None],256,axis=1),dtype=cv.CV_8U)
            for line,table in zip(ref[start:],lut):
                cv.LUT(line,table,dst=line)
            compose=partial(stage.compose_box,box=(0,0,1,1),inplace=True)
            self.assertTrue(np.array_equal(ref,layout.compose(cropped,0,compose,stage.BOX)))

    def test_render_pipeline_odd_crop_intro_and_cancel(self):
        from songcut_desktop import stage,sound,video_encoder,highlight
        c=self.core
        source=self.video()
        cfg=dict(c.DEFAULTS,output=str(self.folder),video_encoder=video_encoder.CPU)
        captions=self.folder/'captions.srt'
        captions.write_text('1\n00:00:00,010 --> 00:00:01,400\n测试\n','utf8')
        bg=self.folder/'bg.png'
        c.Image.new('RGB',(240,320),'teal').save(bg)
        t=c.task(kind='clip',artist='测试',song='预览',start=0,end=1600,duration=4000,
                 source=str(source),identity=c.stamp(source),subtitle=str(captions),portrait=True,
                 video_mode=c.STAGE,sound=sound.RAW,stage_scene=str(bg),stage_method=stage.BOX,
                 frame_box=[.235,.113,.656,.858],intro_enabled=True)
        times=[]
        original=stage.scenes.Layout.compose
        def observe(layout,frame,ms,*args):
            self.assertEqual(frame.shape,(535,538,3))
            times.append(round(ms))
            return original(layout,frame,ms,*args)
        with patch.object(highlight,'choose',return_value=highlight.Intro(500,1500,'测试')),patch.object(
                stage.scenes.Layout,'compose',observe):
            output=stage.render(t,cfg,lambda _:None,preview=0)
            self.assertEqual(times,[round(500+i*1000/30) for i in range(30)]+[round(i*1000/30) for i in range(48)])
            self.assertAlmostEqual(c.probe(output)['duration'],2600,delta=100)
            def cancel(message):
                if '%' in message:raise RuntimeError('用户取消')
            with self.assertRaisesRegex(RuntimeError,'用户取消'):
                stage.render(t,cfg,cancel,preview=0)
        self.assertFalse(list(self.folder.rglob('render.mp4')))
        self.assertTrue(Path(output).is_file())

    def test_all_preview_modes_on_cpu(self):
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
        actor=self.folder/'actor.png'
        c.Image.new('RGBA',(100,120),(33,200,80,190)).save(actor)
        for mode in c.VIDEO_GUIDES:
            with self.subTest(mode=mode):
                t=c.task(kind="clip",artist="测试主播",song="预览",start=0,end=1500,duration=4000,
                         source=str(source),identity=c.stamp(source),subtitle=str(captions),
                         cover=shots[1]["path"],video_material=shots[0]["path"] if mode==c.BACKDROP else str(actor),
                         video_mode=mode,sound=sound.RAW,stage_scene=shots[0]["path"],boards={mode:shots})
                output=stage.render(t,cfg,lambda _:None,preview=0)
                self.assertAlmostEqual(c.probe(output)["duration"],1500,delta=200)
