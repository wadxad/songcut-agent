# Songcut Agent · 声帧

把一场直播录播剪成单曲视频。导入录播后发送「自动歌切」，先试听选歌，再调整切点、歌词、封面和画面。分段、试听和剪辑都能在本机完成。

**Windows x64 · 内置 Python · Apache-2.0**　[下载安装包](https://github.com/wadxad/songcut-agent/releases/latest) · [安装与升级](docs/windows.md) · [桌面图文指南](docs/desktop.md) · [更新记录](CHANGELOG.md)

## v1.17.2 · 点击一次，上传并填稿一次

点击或发送「上传并填稿」会先检查成片、封面和账号，通过后直接上传。内置工具每次新开一个投稿页，完成或中断后可继续修改项目。只想补填最近一次的页面可选「原页续填」。最后由你在 B 站核对并发布。

### 识曲时核对原唱，对话里查看投稿资料

自动歌切会在歌名确定、连唱拆分后一起核对原唱。点击单曲顶部的「投稿资料」，直接在对话中查看 Markdown 格式的标题、简介、标签、文件和预检状态。查看资料不会发起联网识曲或上传。

### 修改主播资料保留单曲设置

在主播管理中修改标签、简介或合集并应用到本曲，会保留单曲已选的视频形式、封面方式、取景、正片和小样。只有本次改过的制作选项才会应用到当前单曲。

### 切换形式后找回成片

切回原视频形式时，Agent 会核对素材、切点和设置，自动恢复匹配的成片和小样。也可以说「查看历史成片」「播放历史成片1」或「恢复多图插画 PV」。[查看版本说明](docs/desktop.md#历史成片与小样)

### 根据单曲唱词拟标题

发送「生成标题」，助手会参考本曲已对齐的唱词、听感备注和本机测得的整体强弱变化。可说「换一批标题」或「用第2个标题」。标题与分镜、封面提示分开生成。[查看标题操作说明](docs/desktop.md#生成投稿标题)

### 下一步指令推荐

输入框上方会根据当前进度推荐指令。勾选歌曲后可以建项目，小样完成后可以试听或导出，正片导出后可以播放、打开目录或补齐投稿资料。点推荐填入，按 Enter 发送。输入 `/` 可以搜索更多指令。[查看推荐规则](docs/desktop.md#下一步指令推荐)

### 对照人设图改图

打开单曲即可查看封面、正片背景和分镜。点缩略图后说「这张调暖一点」，或直接说「第 3 镜把雪改成雨」。发送「封面：少了眼镜，重新参考人设图」，会同时使用当前生成图和已授权的主播人设图。可对比上一版、撤销改图。整图基础调色在本机完成，内容修改会调用已配置的生图服务。[查看图片操作说明](docs/desktop.md#查看和调整图片)

### 自动消除说话声

在单曲里发送「消除说话声」，自动定位并生成修复音轨。制作小样和正片也默认处理停唱时的说话声，保留伴奏、画面和时长。与演唱重叠或无法可靠判断的位置保留原声。[查看处理流程和本地模型说明](docs/quality.md#单曲里有说话声)

### 自动对词

需要歌词时，发送「自动歌切」即可自动找词、比对演唱和保存时间轴。也可以单独发送「自动对词」。程序不再要求选择字幕文件或歌词版本。批量制作遇到匹配不可靠的歌曲会保留进度，继续下一首。[查看自动对词流程](docs/desktop.md#自动对词)

### 按识曲结果继续选歌

试试「麻烦把 06 和 07 换个位置再查一遍，没查到的打个勾」，然后问「你刚才查的那几首里，已经确认的列给我看看」。复杂请求由模型安排操作，程序核对范围和实际结果。发送「06 的歌名是怎么来的」可直接查看本地识曲依据。

### 按原编号单独识曲

直接发送「06重新识曲」或「重新识曲 06」，只核对第 06 首。即使勾选了其他歌曲，也不会扩大到全部待核片段或追加精修。发送「06、07重新识曲」可以指定多首。

### 自动歌切结果先看重点

右侧助手用 Markdown 展示结果，先列出待核歌名的原编号、试听建议和识曲异常。展开「自动拆分」对照两首歌的交界时间，展开「处理记录」查看初筛和补查过程。旧报告直接按新样式显示。

### 用对话处理选曲，直接在波形上调整切点

勾选后，助手输入框上方显示原编号。发送「重新识曲」「合并」或「建立项目」即可处理勾选项。底部保留试听和剪辑，起点、终点可拖动或输入毫秒时间，调整后点「保存」才会生效。

### 常驻歌曲工作台

导入录播后，中间的歌曲表格和底部波形固定显示，右侧是视频预览和助手。单击歌曲切换预览，点方框勾选不影响播放。可搜索、筛选，再按原编号批量识曲、合并或建项目。[工作台操作说明](docs/desktop.md#常驻歌曲工作台)

### 本地检查切点和插话

已移除千问复听。自动歌切和智能精修使用本地线索核对切点和插话，旧项目中的复听记录仍可查看。千问短段识曲保留，按设置使用，可能计费。

### Windows 安装版自带 Whisper

两版都装好 Whisper Medium，可在本机转写短段、生成 SRT 字幕、校准歌词时间。无需单独配置 Python 或显卡。已有外部 Whisper 的电脑可以沿用原配置。

### 识曲结果交叉核对

重新导入同一录播时，程序按片段时间找回以前手动确认过的歌名。指纹未能确认时，可结合短段转写、歌词库和千问听歌继续核实。补查可能向 DeepSeek 发送短段转写，向千问发送每首最多 24 秒原声，按服务商实际用量计费。[查看识曲流程与本机设置](docs/desktop.md#识曲证据和补查)

### 用一句话处理勾选的歌

勾好几首歌，直接说「勾选的歌名重新识别」。也可以说「查看勾选的歌曲」「第 2、4 首重新识别歌名」或「查看刚才那几首」。处理前显示原编号，没勾选时会停下提示。[查看候选对话示例](docs/desktop.md#按范围连续处理歌曲)

### 付费服务可免逐次确认

在「模型与路径设置」中勾选「允许自动调用付费服务，免逐次确认」并保存。自动歌切按需调用服务，选歌建项后继续制作小样与封面。费用由已配置的服务账号承担。发送「恢复逐次确认」可关闭。[查看发送的数据和操作范围](docs/desktop.md#付费服务免逐次确认)

**自动歌切**　INA 把多首歌放进同一段时，程序会检查换歌点。确认联网识曲后，还会用时间不同的指纹交叉判断。同一次演唱被切碎时，有充分依据才会合并。双击候选，播放时点击波形可连续跳听。建项前可以发送「撤销调整」。[查看完整流程](docs/desktop.md#自动歌切)

**核对疑点**　单击候选行，打开「详情」查看橙色的疑点提示和分行显示的初筛、复听、识别结果。金色标出历史复听定位，绿色标出本地 CED 建议试听的位置。两个时间都从录播开头算起，可直接选中复制。

![候选歌曲的复听意见和两处试听时间，使用模拟数据演示](docs/song-review.png)

**切换模型**　输入框左下角显示当前模型，点名称即可切换并保存。切换会保留草稿。点「常用指令」或输入 `/` 查找说法，按回车填入，确认后再发送。

![声帧 Agent 录播选歌示例，输入框左下角显示当前模型](docs/projects.png)

**试听和微调**　双击未建项目的候选，拖动绿色起点和紫色终点。点「听开头」「听结尾」检查首尾，有标记时还可以直接试听疑点附近。保存后可发「撤销调整」。[查看调整步骤](docs/desktop.md#双击改歌名和切点)

![用合成测试片演示波形、切点和复听标记](docs/adjust.png)

## 常用操作

**项目管理**　点击项目右侧「•••」或右键，可置顶、改名、打开目录和删除。点击「管理」可以多选。误删后点「撤销删除」，也可以在「回收站」里恢复。[查看图文说明](docs/desktop.md#项目管理)

**对话操作**　试试「试听第2首」「查看疑点」「合并第2、3段」「第二首开头提前2秒」。[对话与双击调整指南](docs/desktop.md#用对话处理候选)

**单首复核**　直接说「第二首重新识别歌名」，即使原歌名曾被标为高把握，也只重查第 2 段。也可直接说「第2首改成《正确歌名》」。[查看单首重查说明](docs/desktop.md#只重查某一首)

## Windows 快速开始

1. 在 [GitHub Releases](https://github.com/wadxad/songcut-agent/releases/latest) 任选一个 Windows 10 / 11 x64 安装包。**Offline.exe** 约 981 MB，内置运行组件、分段模型和 Whisper，适合新手和网络受限的电脑。**Online.exe** 约 34 MB，首次安装另下载约 947 MB 组件和模型。官方源不可用时自动切换国内镜像。两版都内置 Python、INA 和 CED-Small。
2. 双击 EXE，点「浏览」选择个人专用目录（例如 `D:\SongcutAgent`），目标盘预留至少 4 GB。点击「安装并启动」。以后用桌面快捷方式或目录内的 `SongcutAgent.exe` 打开。设置中的「存储与缓存」可以查看占用和清理缓存。详见[安装、校验和修复](docs/windows.md)。
3. 点「新建项目」导入录播，发送「主播：你的主播名」并确认。发送 **「自动歌切」**。确认联网识曲后，Agent 分段、查漏、补查待定歌名，列出候选让你试听。勾选后发送「建立项目」，或回复「第 1 首」。确认后依次制作小样和封面。查看[自动歌切流程与确认点](docs/desktop.md#自动歌切)。

**本地分段、手动剪辑和导出不需要 API Key、NVIDIA 显卡或额外的分段软件。** 自动歌切可在本机规划基础画面并从录播制作封面。想让 DeepSeek 根据歌曲内容和主播授权选择更多视频形式，在左下角「模型与路径设置」保存自己的 DeepSeek Key，直接对话并确认首次云端规划请求。计费由服务商直接向使用者收取。可选千问短段识曲、千问或可灵生图。投稿使用自己的 B 站账号。点击「上传并填稿」即开始本次操作，最终发布由本人操作。

- [桌面使用指南](docs/desktop.md)介绍可选账号、主播形象授权、七种制作形式、歌词时间轴和投稿。
- 希望修改源码，可安装 64 位 [Python 3.12](https://www.python.org/downloads/)，解压[项目 ZIP](https://github.com/wadxad/songcut-agent/archive/refs/heads/main.zip)，双击 `Songcut.cmd`。源码包另提供 `Scan.cmd` 和 `Whisper.cmd`，分别用于按编号剪片和安装可选转写。命令行和其他平台见[分段与导出](docs/usage.md#ced)。

| 我想做什么 | 从这里开始 |
| --- | --- |
| 第一次用独立 Agent | [桌面使用指南](docs/desktop.md) |
| 粗切后多轮检查、合并同曲、去除中途说话 | [智能精修与插话处理](docs/quality.md) |
| 了解分段模型、Agent 框架和安装包组件 | [技术栈与录播处理流程](docs/tech-stack.md) |
| 零基础学 Agent，弄懂程序怎么等我选歌、记住进度 | [入门教程 · 关掉程序后继续选歌](docs/beginner.md) |
| 让 Agent 根据实际结果决定下一步 | [自主规划练习](docs/beginner.md#planner) · [接入自己的模型](docs/usage.md#planner) |
| 通过音频检查演唱、插话和缺段 | [历史意见与本地疑点](docs/usage.md#listening) |
| 用停顿和转写精修切点、拆连唱和补查漏歌 | [离线分段示例](docs/usage.md#refinement) |
| 让 Agent 从七种形式中选方案并判断精彩前置 | [歌切形式与权限](docs/usage.md#direction) |
| 用其他 Agent 查候选、提请建项目 | [MCP 接入手册和只读演示](docs/mcp.md) |
| 安装、剪一段真实视频，或查命令报错 | [使用手册 · 从安装到导出 MKV](docs/usage.md) |
| 把选歌、制作和投稿前确认接进自己的应用 | [开发接入示例](#在应用中接入) |

本仓库提供基于 [inaSpeechSegmenter](https://github.com/ina-foss/inaSpeechSegmenter) 语音／音乐 CNN 权重的本地分段（INA）、CED 复核、可选指纹识曲、自主规划循环 `PlanningLoop`、可恢复工作流 `SongcutAgent`、中英文选歌指令解析、FFmpeg 剪辑工具和测试。模型权重单独缓存，安装完成后可离线分段和剪辑。

## 命令行和开发接入

```sh
git clone https://github.com/wadxad/songcut-agent.git
cd songcut-agent
python -m venv .venv
```

在 Windows PowerShell 中执行 `.\.venv\Scripts\Activate.ps1`，在 macOS 或 Linux 中执行 `source .venv/bin/activate`。然后安装并运行内置示例。

```sh
python -m pip install -e .
python -m songcut_agent
```

示例列出三段模拟候选并选中第 1、3 段。你也可以执行 `python -m songcut_agent --pick "选第 1、2 首"`。

### 观察 Agent 如何改变下一步

运行 `python examples/plan_songs.py`。同一个目标跑两次，第一次发现两段待核，先复核再请你选歌。第二次没有待核片段，直接请你选。示例用可读的 Python 规则模拟模型决策，便于离线调试。

```mermaid
flowchart LR
    A[目标和项目状态] --> B[规划下一步]
    B --> C{检查工具和参数}
    C -->|允许| D[应用执行工具]
    D --> E[返回结果和新状态]
    E --> B
    C -->|等待用户或已完成| F[结束本次规划]
    C -->|越权或超限| G[停止]
```

规划循环只在内存中保留这次目标。需要跨重启等待选歌、保存建曲进度或处理上传确认时，交给下方的 SQLite 工作流。

### 用自己的录播剪两段

把 FFmpeg 和 FFprobe 加入 PATH，确保 FFmpeg 带有 libx264 和 FLAC 编码器。下例需要至少 60 秒、同时包含音视频轨的本地录播，以及一个尚不存在的输出目录。

```sh
python -m songcut_agent recording.mp4 --range-ms 0 10000 --range-ms 20000 30000 --range-ms 40000 60000 --pick "1,3" --output cuts
```

时间单位是毫秒。命令从原视频中剪出 0–10 秒和 40–60 秒，生成 `cuts/clip-001.mkv` 和 `cuts/clip-003.mkv`。按第一条视频和音频轨转码，导出后校验时长。请使用你有权处理的本地素材。

## 在应用中接入

```python
from songcut_agent import SongcutAgent
from songcut_agent.selection import parse_selection

# 识曲工具返回原录播时间线上的毫秒区间。
with SongcutAgent("studio.sqlite") as agent:
    step = agent.start("session-01", "projects")
    assert step.action == "scan"
    step = agent.resume(step, [(0, 10000), (20000, 30000), (40000, 60000)])
    assert step.action == "select"

# 可以关闭应用，等待用户答复，再用同一个线程 ID 继续。
with SongcutAgent("studio.sqlite") as agent:
    step = agent.current("session-01")
    step = agent.resume(step, parse_selection("选第 1、3 首"))
    assert step.action == "build"
    projects = [step.intervals[i - 1] for i in step.selected]
    print(projects)  # [(0, 10000), (40000, 60000)]
    # 实际接入时，在项目保存成功后再回报 True。
    assert agent.resume(step, True).action == "created"
```

同一个线程 ID 对应一次工作流。再次运行示例时请换一个 ID，或明确使用 `replace=True` 丢弃该线程的旧进度。每个项目使用独立 ID。需要多进程写入时，由宿主保证同一线程只有一个写入方。

### 选曲与制作

```mermaid
flowchart LR
    scan[分析录播] --> choose{用户选歌}
    choose -->|projects 多选| build[建立项目] --> created[完成]
    choose -->|produce 单选| clip[打开单曲]
    clip -->|无成片| export[导出成片]
    clip -->|已有成片| materials[补齐资料]
    export --> materials
    materials --> check[预检] --> approve{确认上传}
    approve -->|否| declined[结束]
    approve -->|是| upload[上传并填稿] --> review[人工复核与发布]
```

使用 `agent.start("song-01", "produce", recording=False, has_video=True)` 可从已有成片开始。若已有候选区间，传入 `intervals=[(start_ms, end_ms), ...]` 跳过扫描。

| 当前 step.action | 宿主执行的操作 | resume 的第二个参数 |
| --- | --- | --- |
| scan | 分析录播或导入候选 | 按显示顺序排列的毫秒区间列表 |
| select | 展示歌名、时间与理由并等待用户选择 | 从 1 开始的编号列表 |
| build | 保存所选单曲或调用本地剪辑工具 | 成功后传 True |
| open_clip | 打开或新建一首单曲 | 已有成片传 True，否则传 False |
| export | 导出并检查成片 | 成功后传 True |
| materials | 核对标题、封面等资料 | 齐备后传 True |
| preflight | 核验文件、授权账号及投稿内容 | 通过后传 True |
| confirm_upload | 展示本次投稿信息并取得用户明确答复 | True 或 False |
| upload_draft | 调用宿主的授权填稿工具 | 已成功交给填稿工具后传 True |

`created`、`declined` 和 `review` 是终点。最终发布由用户在平台完成。核心不会登录平台、自动提交稿件或在启动时自动执行待处理工具。

### 失败恢复与数据边界

- LangGraph 使用 `interrupt` 和 `Command(resume=...)` 等待外部结果。文件写入、媒体处理和上传放在图节点之外，避免节点恢复时重复调用。
- 恢复前核对项目、候选顺序和素材版本。宿主应保存检查点 ID 和外部任务 ID，并在重试前确认操作是否已成功，尤其是上传。
- 无效编号、过期回复和未成功的工具结果不会推进工作流。可用 `agent.current(thread_id)` 查看当前步骤。
- 数据库保存线程 ID、时间区间、选择编号和步骤状态。请使用不含个人信息的 ID，将数据库放在本地受信任目录。

## 测试

```sh
python -m unittest discover -s tests -v
```

缺少 FFmpeg 或 FFprobe 时跳过实际剪辑测试。其余测试覆盖重启恢复、跨项目隔离、过期回复、编号校验和上传确认。

## License

[Apache License 2.0](LICENSE) · Copyright 2026 wadxad
