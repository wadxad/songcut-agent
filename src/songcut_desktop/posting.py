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
        raise ValueError("网页未按预期响应，请检查专用 Chrome 的登录、上传进度或未填项。可核验原页，再次上传会新开一页。") from None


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


def fill(frame,d):
    page=frame.page
    page.set_default_timeout(12000)
    loc=frame.locator
    title=loc(TITLE)
    title.fill(d["title"])
    if loc(CATEGORY).inner_text().strip()!=d["category"]:
        loc(CATEGORY).click()
        loc(".video-human-type .selector-container").get_by_text(d["category"],exact=True).click()
    section=loc(".creation-statement-container")
    section.locator(".bcc-select-input-inner:visible").click()
    section.get_by_text(d["creation_statement"],exact=True).click()
    editor=loc(DESC)
    prefix,handle=d["description"].rsplit("@",1)
    editor.fill(prefix)
    editor.press("Control+End")
    editor.press_sequentially("@"+handle,delay=70)
    loc(".desc-container .bili-at-popup__user-name:visible").filter(
        has_text=re.compile(r"^\s*"+re.escape(handle)+r"\s*$")).click()
    for _ in range(12):
        if not loc(TAGS).count():break
        loc(TAGS).first.locator(".close").click()
    if d["activity"]:
        loc(".tag-more:visible").click()
        dialog=loc(".topic-dialog")
        dialog.locator(".topic-dialog-search input:visible").fill(d["activity"])
        dialog.get_by_text(d["activity"],exact=True).click()
        dialog.locator(".submit-add").filter(has_text="确定").click()
    for tag in d["tags"]:
        field=loc('input[placeholder*="创建标签"]:visible')
        field.fill(tag)
        field.press("Enter")
    if d["collection"]:
        loc(".video-season .season-enter:visible").click()
        loc(".video-season .season-item:not(.disabled)").get_by_text(d["collection"],exact=True).click()
    slot=loc(COVER)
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
    label=loc("label.bcc-checkbox").filter(has_text="Hi-Res")
    if not label.is_visible() and frame.get_by_text(re.compile("^更多设置")).is_visible():
        frame.get_by_text(re.compile("^更多设置")).click()
    toggle=label.locator("input")
    if mode!="verify" and toggle.is_checked()!=d["hires_enabled"]:
        label.click()
    editor=loc(DESC)
    mention=editor.locator(".editor-mention[data-uid]")
    tags=loc(TAGS+" .label-item-v2-content").all_inner_texts()
    expected=d["tags"]+([d["activity"]] if d["activity"] else [])
    cover=json.loads(record.read_text()).get("cover")
    items={
        "成片":loc(QUEUE).count()==1 and Path(d["video"]).stem in loc("body").inner_text().splitlines(),
        "封面":bool(cover and "/bfs/archive/" in cover and loc(COVER+" .cover-img").get_attribute("style")==cover),
        "标题":loc(TITLE).input_value()==d["title"],
        "分区":loc(CATEGORY).inner_text().strip()==d["category"],
        "创作声明":loc('input[placeholder*="创作声明"]').input_value()==d["creation_statement"],
        "简介":editor.inner_text().strip()==d["description"],
        "署名":mention.count()==1 and bool(mention.get_attribute("data-uid")) and
               mention.get_attribute("data-name")==d["description"].rsplit("@",1)[1],
        "标签":sorted(tag.strip() for tag in tags)==sorted(expected),
        "活动":loc(TAGS+" .topic-icon").count()==int(bool(d["activity"])),
        "合集":[s.strip() for s in loc(".season-enter-text-name:visible").all_inner_texts() if s.strip()]==
               ([d["collection"]] if d["collection"] else []),
        "Hi-Res":toggle.is_checked()==d["hires_enabled"]}
    missing=[k for k,v in items.items() if not v]
    if missing:raise ValueError("请在原页核对"+"、".join(missing)+"，未确认发布。")
    return dict(job="",state="待人工发布",message="填稿核验通过，请在专用 Chrome 核对并亲自发布。")


def upload(t,cfg,mode):
    from playwright.sync_api import Error
    if mode not in ("fill","resume","verify"):raise ValueError("未知投稿操作。")
    def run(ctx):
        if c.snapshot(t,cfg)!=t["snap"]:raise ValueError("核对期间素材已变化。")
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
            saved["cover"]=fill(frame,t["check"])
            record.write_text(json.dumps(saved))
        return verify(frame,t["check"],record,mode)
    try:
        return browser(cfg["uid"],action=run)
    except (ValueError,OSError) as exc:
        if mode!="fill" or draft_record(t).exists():
            raise
        return dict(job="",state="已预检",
                    message=f"本次未选择视频，尚未上传。{exc}核对后可重试「上传并填稿」。")
