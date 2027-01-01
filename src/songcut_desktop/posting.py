"""Bilibili draft assistant. Local checks are separate from browser operations.

No credentials, session export, publishing endpoint or final submit action.
Each explicit fill opens a fresh tab. Resume and verify only use the saved tab.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit

from . import core as c

UPLOAD = "https://member.bilibili.com/platform/upload/video/frame"
VIDEO = 'input[name="buploader"][type="file"][accept*="mkv"]'
QUEUE = ".upload-queue .task"
TITLE = ".video-title .video-title-content input"
DESC = ".desc-container .ql-editor:visible"
COVER = ".cover-module-main .cover-slot"
TAGS = ".tag-pre-wrp .label-item-v2-container:visible"
TAG_FIELD = 'input[placeholder*="创建标签"]:visible'
CATEGORY = ".video-human-type .select-controller"


def validate_uid(value):
    if not re.fullmatch(r"[1-9][0-9]*", value):
        raise ValueError("请在设置中填写并保存本人的 B 站 UID。")
    return value


def check(t,cfg):
    validate_uid(cfg["uid"])
    data=c.posting_preview(t,cfg)
    video,cover=Path(t["video"]).resolve(strict=True),Path(t["cover"]).resolve(strict=True)
    if video.suffix.lower() not in (".mkv",".mp4") or cover.suffix.lower() not in (".jpg",".jpeg",".png"):
        raise ValueError("请选择成片 MKV / MP4 和独立的 JPG / PNG 封面。")
    if t.get("source") and Path(t["source"]).exists() and video.samefile(t["source"]):
        raise ValueError("不能把原始录播作为剪辑成片上传。")
    if not 1<=len(t["title"].strip())<=80 or any(x in t["title"] for x in "\n\r"):
        raise ValueError("请核对投稿标题，使用 1 至 80 个字符。")
    if t["statement"] not in c.STATEMENTS[1:]:
        raise ValueError("请按实际素材选择创作声明。")
    handle=c.posting(t,cfg)["mention"]
    if not handle or data["description"].count("@")!=1 or not data["description"].endswith("@"+handle):
        raise ValueError("请核对主播资料中的 B 站昵称和简介末尾的署名。")
    if len(data["tags"])+bool(data["activity"])>10:
        raise ValueError("标签和活动合计超过 10 个，请删减。")
    for tag in data["tags"]:
        if len(tag.encode("utf-16-le"))>40 or "\n" in tag or "\r" in tag or tag==data["activity"]:
            raise ValueError(f"请修改普通标签「{tag}」，每项最多 20 个字符，不能换行或与活动同名。")
    tracks=json.loads(c.run(["ffprobe","-v","error","-select_streams","a:0","-show_entries",
        "stream=codec_name,sample_rate,bits_per_raw_sample","-of","json",video]))["streams"]
    if not tracks:
        raise ValueError("成片没有音轨。")
    audio=tracks[0]
    hires=(audio.get("codec_name")=="flac" and int(audio.get("sample_rate",0))>=48000
           and int(audio.get("bits_per_raw_sample") or 0)>=24)
    return dict(data,video=str(video),cover=str(cover),performer=t["artist"],song=t["song"],
                title=t["title"],original_singer=t["original"],creation_statement=t["statement"],
                audio=audio,hires_flac=hires)


def connect(pw,open_window):
    profile=c.CONFIG/"upload-browser"
    def attach():
        try:
            port,route,*_=(profile/"DevToolsActivePort").read_text().splitlines()
            if port.isdecimal() and re.fullmatch(r"/devtools/browser/[\da-fA-F-]+",route):
                # The dedicated Chrome and this process share the local filesystem.
                # Otherwise Playwright tries to transfer the file and rejects large MKVs.
                return pw.chromium.connect_over_cdp(f"ws://127.0.0.1:{int(port)}{route}",
                                                    timeout=2500,is_local=True,no_defaults=True)
        except (OSError,ValueError):
            pass
        except Exception as exc:
            if not type(exc).__module__.startswith("playwright."):
                raise
    browser=attach()
    if browser:return browser
    if not open_window:
        raise ValueError("未连接专用 Chrome，请先打开登录页。")
    roots=[os.environ[k] for k in ("PROGRAMFILES","PROGRAMFILES(X86)","LOCALAPPDATA") if k in os.environ]
    chrome=next((p for p in (Path(root)/"Google/Chrome/Application/chrome.exe" for root in roots)
                 if p.is_file()),None)
    if not chrome:raise ValueError("请安装 Google Chrome 后再打开投稿页。")
    profile.mkdir(parents=True,exist_ok=True)
    # Login and account verification belong to the user's dedicated, visible window.
    subprocess.Popen([str(chrome),f"--user-data-dir={profile}","--remote-debugging-port=0",
                      "--no-first-run","--no-default-browser-check","about:blank"],
                     stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                     env={k:v for k,v in os.environ.items() if k.upper() not in
                          ("DEEPSEEK_API_KEY","DASHSCOPE_API_KEY")})
    for _ in range(40):
        time.sleep(.3)
        browser=attach()
        if browser:return browser
    raise ValueError("未能启动投稿专用 Chrome。")


def account(context,uid):
    page=context.new_page()
    page.goto("https://space.bilibili.com/",wait_until="domcontentloaded",timeout=20000)
    try:
        page.wait_for_url(re.compile(r"^https://(?:space\.bilibili\.com/\d+|passport\.bilibili\.com/)"),
                          timeout=8000,wait_until="commit")
    except Exception:
        return dict(state="login",message="请在专用 Chrome 里登录并重新检查账号。")
    url=urlsplit(page.url)
    if url.hostname!="space.bilibili.com" or url.path.strip("/").split("/")[0]!=uid:
        return dict(state="mismatch",message="账号未登录或 UID 不符。请在专用 Chrome 里核对后重试。")
    page.close()
    return dict(state="ready",message="账号已核对，UID "+uid)


def browser(uid,open_window=False,action=None):
    from playwright.sync_api import sync_playwright, Error
    validate_uid(uid)
    try:
        with sync_playwright() as pw:
            context=connect(pw,open_window).contexts[0]
            result=account(context,uid)
            if action is None:return result
            if result["state"]!="ready":raise ValueError(result["message"])
            return action(context)
    except Error:
        raise ValueError("网页未按预期响应，请检查专用 Chrome 的登录、上传进度或未填项。可「查投稿状态」，再次上传会新开一页。") from None


def draft_record(t):
    # An attempt identifies a tab for resume/verify, never permission to upload.
    # Old projects stored tab references by snapshot alone.
    identity=[t["id"],t["draft_attempt"]] if t.get("draft_attempt") else t["snap"]
    key=hashlib.sha256(c.encode(identity).encode()).hexdigest()
    return c.HOME/"draft-tabs"/(key+".json")


def select_video(frame,video,record,target):
    from playwright.sync_api import Error
    page=frame.page
    if frame.locator(f"{QUEUE}, .file-item-content-status, {TITLE}").count():
        raise ValueError("投稿页已有其他稿件。")
    try:
        with page.expect_file_chooser(timeout=8000) as picker:
            frame.locator(".upload-area").filter(has_text="上传视频").click(timeout=7000)
        chooser=picker.value
        if (page.url.split("?")[0].split("#")[0]!=UPLOAD or
                not chooser.element.evaluate("el => el.type === 'file' && el.accept.includes('.mkv')")):
            raise ValueError("未找到视频文件选择框。")
    except Error:
        raise ValueError("未能打开 B 站的视频文件选择框。") from None
    # Keep the tab available for inspection even if the file chooser times out.
    record.parent.mkdir(parents=True,exist_ok=True)
    with record.open("w") as out:
        json.dump(dict(tab=target),out)
    try:
        chooser.set_files(video,timeout=15000)
    except Error as exc:
        if "Cannot transfer files larger than 50Mb to a browser not co-located" in str(exc):
            record.unlink()
            raise ValueError("浏览器连接不支持本机大文件，请重启专用 Chrome。") from None
        raise ValueError("未能确认 Chrome 是否接收了成片，请检查原页上传队列。再次上传会新开一页。") from None


def draft_frame(ctx,t,mode):
    record=draft_record(t)
    def tab_id(page):
        session=ctx.new_cdp_session(page)
        try:return session.send("Target.getTargetInfo")["targetInfo"]["targetId"]
        finally:session.detach()
    if mode=="fill":
        page=ctx.new_page()
        page.goto(UPLOAD,wait_until="domcontentloaded",timeout=30000)
    else:
        if not record.is_file():raise ValueError("未找到原稿件记录，请手动核对。")
        target=json.loads(record.read_text())["tab"]
        page=next((p for p in ctx.pages if tab_id(p)==target),None)
        if page is None:raise ValueError("原投稿页已关闭，未再次上传。")
    for _ in range(60):
        if urlsplit(page.url).hostname!="member.bilibili.com":break
        frames=[f for f in page.frames if f.url.startswith("https://member.bilibili.com/")
                and f.locator(VIDEO if mode=="fill" else TITLE).count()==1]
        if len(frames)==1:
            frame=frames[0]
            if mode=="fill":
                select_video(frame,t["check"]["video"],record,tab_id(page))
            return frame,record
        page.wait_for_timeout(250)
    if mode=="fill":
        raise ValueError("未找到 B 站视频上传控件。")
    raise ValueError("原页未出现投稿表单，请检查上传进度，未再次选择视频。")


def description_text(editor):
    # Quill renders paragraphs with extra visual spacing and wraps @ mentions in BOMs.
    return editor.evaluate(r"""el => (el.children.length
        ? Array.from(el.children, line => line.textContent).join('\n')
        : el.textContent).replace(/[\u200b\ufeff]/g, '').trimEnd()""")


def mention_matches(editor,handle):
    mention=editor.locator(".editor-mention[data-uid]")
    return (mention.count()==1 and bool(mention.get_attribute("data-uid"))
            and mention.get_attribute("data-name")==handle)


def tag_chip(frame,name,topic=False):
    label=frame.locator(".label-item-v2-content").filter(has_text=re.compile(r"^\s*"+re.escape(name)+r"\s*$"))
    chips=frame.locator(TAGS).filter(has=label)
    icon=frame.locator(".topic-icon")
    return chips.filter(has=icon) if topic else chips.filter(has_not=icon)


def selected_tags(frame):
    return [(name,topic) for name,topic in frame.locator(TAGS).evaluate_all("""chips => chips.map(chip => [
        chip.querySelector('.label-item-v2-content').textContent.trim(), !!chip.querySelector('.topic-icon')
    ])""")]


def expected_tags(d):
    tags=[(name,False) for name in d["tags"]]
    if d["activity"]:tags.append((d["activity"],True))
    return tags


def append_tags(frame,names,timeout=4000):
    from playwright.sync_api import TimeoutError
    field=frame.locator(TAG_FIELD)
    for name in names:
        chip=tag_chip(frame,name)
        if chip.count():continue
        if frame.locator(TAGS).count()>=10:break
        if field.input_value().strip():
            raise ValueError("标签框里还有未确认的文字，请在原页核对后续填。")
        field.fill(name)
        if field.input_value()!=name:
            field.fill("")
            continue
        field.press("Enter")
        # Enter starts asynchronous validation. Do not overwrite a pending tag.
        try:
            chip.first.wait_for(state="visible",timeout=timeout)
        except TimeoutError:
            if field.input_value()==name:field.fill("")


def fill_tags(frame,d,resume=False):
    expected=expected_tags(d)
    if not resume:
        for item in selected_tags(frame):
            if item not in expected:
                chip=tag_chip(frame,*item)
                chip.first.locator(".close").click()
                chip.first.wait_for(state="hidden")
    if d["activity"] and not tag_chip(frame,d["activity"],True).count():
        frame.locator(".tag-more:visible").click()
        dialog=frame.locator(".topic-dialog")
        dialog.locator(".topic-dialog-search input:visible").fill(d["activity"])
        dialog.get_by_text(d["activity"],exact=True).click()
        dialog.locator(".submit-add").filter(has_text="确定").click()
        tag_chip(frame,d["activity"],True).first.wait_for()
    append_tags(frame,d["tags"])


def fill(frame,d,*,resume=False,cover=None):
    page=frame.page
    page.set_default_timeout(12000)
    loc=frame.locator
    title=loc(TITLE)
    if title.input_value()!=d["title"]:
        title.fill(d["title"])
    if loc(CATEGORY).inner_text().strip()!=d["category"]:
        loc(CATEGORY).click()
        loc(".video-human-type .selector-container").get_by_text(d["category"],exact=True).click()
    section=loc(".creation-statement-container")
    if loc('input[placeholder*="创作声明"]').input_value()!=d["creation_statement"]:
        section.locator(".bcc-select-input-inner:visible").click()
        section.get_by_text(d["creation_statement"],exact=True).click()
    editor=loc(DESC)
    prefix,handle=d["description"].rsplit("@",1)
    if description_text(editor)!=d["description"] or not mention_matches(editor,handle):
        editor.fill(prefix)
        editor.press("Control+End")
        editor.press_sequentially("@"+handle,delay=70)
        loc(".desc-container .bili-at-popup__user-name:visible").filter(
            has_text=re.compile(r"^\s*"+re.escape(handle)+r"\s*$")).click()
    fill_tags(frame,d,resume)
    if d["collection"] and d["collection"] not in [s.strip() for s in loc(".season-enter-text-name:visible").all_inner_texts()]:
        loc(".video-season .season-enter:visible").click()
        loc(".video-season .season-item:not(.disabled)").get_by_text(d["collection"],exact=True).click()
    slot=loc(COVER)
    if resume and cover and "/bfs/archive/" in cover and slot.locator(".cover-img").count() and (
            slot.locator(".cover-img").get_attribute("style")==cover):
        return cover
    slot.locator(".cover-img, .cover-empty").click()
    panel=loc(".cover-editor")
    panel.locator('.cover-editor-panel-select .cover-upload input[type=file]').set_input_files(d["cover"])
    panel.locator(".upload-area.has-image").wait_for(timeout=25000)
    panel.locator(".cover-editor-button").get_by_text("完成",exact=True).click()
    page.wait_for_timeout(700)
    sync=loc(".videoup-confirm-modal .bcc-dialog:visible").get_by_text("确认同步",exact=True)
    if sync.is_visible():
        sync.click()
        panel.locator(".cover-editor-button").get_by_text("完成",exact=True).click()
    panel.wait_for(state="hidden",timeout=30000)
    image=slot.locator(".cover-img")
    image.wait_for()
    return image.get_attribute("style")


def verify(frame,d,record,mode):
    loc=frame.locator
    loc(".file-item-content-status .success:visible").filter(has_text="上传完成").wait_for(timeout=840000)
    if loc(QUEUE).count()!=1 or Path(d["video"]).stem not in loc("body").inner_text().splitlines():
        raise ValueError("上传队列已变化，请检查原页，避免批量误投。")
    label=loc("label.bcc-checkbox").filter(has_text="Hi-Res")
    if not label.is_visible() and frame.get_by_text(re.compile("^更多设置")).is_visible():
        frame.get_by_text(re.compile("^更多设置")).click()
    toggle=label.locator("input")
    if mode!="verify" and toggle.is_checked()!=d["hires_enabled"]:
        label.click()
    editor=loc(DESC)
    if mode!="verify":
        # Upload/cover processing can reset the page's tags. Repair missing chips once.
        append_tags(frame,d["tags"])
    tags=selected_tags(frame)
    expected=expected_tags(d)
    cover=json.loads(record.read_text()).get("cover")
    items={
        "成片":loc(QUEUE).count()==1 and Path(d["video"]).stem in loc("body").inner_text().splitlines(),
        "封面":bool(cover and "/bfs/archive/" in cover and loc(COVER+" .cover-img").get_attribute("style")==cover),
        "标题":loc(TITLE).input_value()==d["title"],
        "分区":loc(CATEGORY).inner_text().strip()==d["category"],
        "创作声明":loc('input[placeholder*="创作声明"]').input_value()==d["creation_statement"],
        "简介":description_text(editor)==d["description"].rstrip(),
        "署名":mention_matches(editor,d["description"].rsplit("@",1)[1]),
        "标签":sorted(tags)==sorted(expected),
        "活动":loc(TAGS+" .topic-icon").count()==int(bool(d["activity"])),
        "合集":[s.strip() for s in loc(".season-enter-text-name:visible").all_inner_texts() if s.strip()]==
               ([d["collection"]] if d["collection"] else []),
        "Hi-Res":toggle.is_checked()==d["hires_enabled"]}
    missing=[k for k,v in items.items() if not v]
    if missing:
        absent=[name for name,topic in expected if (name,topic) not in tags]
        extra=[name for name,topic in tags if (name,topic) not in expected]
        details=(" 缺少标签「"+"、".join(absent)+"」。" if absent else "")
        if extra:details+=" 额外标签「"+"、".join(extra)+"」。"
        raise ValueError("请在原页核对"+"、".join(missing)+"，未确认发布。"+details)
    return dict(job="",state="待人工发布",message="填稿核验通过，请在专用 Chrome 核对并亲自发布。提交后点「查投稿状态」。")


def upload(t,cfg,mode):
    from playwright.sync_api import Error
    if mode not in ("fill","resume","verify"):raise ValueError("未知投稿操作。")
    def run(ctx):
        if not c.snapshot_matches(t,cfg):raise ValueError("核对期间素材已变化。")
        frame,record=draft_frame(ctx,t,mode)
        try:
            frame.locator(TITLE).wait_for(timeout=40000)
        except Error:
            raise ValueError("已选择成片，未等到投稿表单。请检查原页上传进度。再次上传会新开一页。") from None
        if (frame.locator(QUEUE).count()!=1 or
                Path(t["check"]["video"]).stem not in frame.locator("body").inner_text().splitlines()):
            raise ValueError("上传队列与本次成片不符，已停止填稿，请核对原页。")
        if mode!="verify":
            saved=json.loads(record.read_text())
            saved["cover"]=fill(frame,t["check"],resume=mode=="resume",cover=saved.get("cover"))
            record.write_text(json.dumps(saved))
        return verify(frame,t["check"],record,mode)
    try:
        return browser(cfg["uid"],action=run)
    except (ValueError,OSError) as exc:
        if mode!="fill" or draft_record(t).exists():
            raise
        return dict(job="",state="已预检",
                    message=f"本次未选择视频，尚未上传。{exc}核对后可重试「上传并填稿」。")
