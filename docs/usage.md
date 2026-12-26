# Songcut Agent 使用手册

[返回首页](../README.md) · [零基础学习教程](beginner.md) · [安装](#install) · [模拟选歌](#demo) · [剪出视频](#cut) · [参数速查](#options) · [排错](#errors)

本手册适用于 **GitHub 开源版 0.1.0**。它在终端里运行，能把你给出的时间段剪成独立视频。安装依赖时通常需要联网，完成后可离线使用，无需填写 API 密钥或登录 B 站。

| 你想做什么 | 从哪里开始 |
| --- | --- |
| 第一次运行，手头没有录播 | [安装](#install)后跑[模拟选歌](#demo) |
| 已经知道一首歌的起止时间 | [剪出第一段视频](#cut) |
| 一场演出只想保留几首 | [一次剪出多段](#batch) |
| 想让程序记住歌单，稍后继续选 | [分两次运行的练习](beginner.md) |
| 想接入识曲服务、自己的界面或投稿工具 | [开发接入示例](../README.md#在应用中接入) |

开源包不附带桌面窗口、自动识曲服务或投稿账号。看到 `scan` 表示工作流需要候选区间。命令行从内置示例或你填写的 `--range-ms` 读取这些区间。

<a id="install"></a>
## 1. 安装

### 取得项目

先准备 [Python](https://www.python.org/downloads/) 3.11 或更新版本。下面两种方式任选一种。

- **没有 Git**　下载 [main 分支 ZIP](https://github.com/wadxad/songcut-agent/archive/refs/heads/main.zip)，解压，打开含有 `pyproject.toml` 的那一层文件夹。在 Windows 文件资源管理器的地址栏输入 `powershell`，按回车。
- **已经有 Git**　在存放项目的目录打开终端，依次执行下面两行。

```sh
git clone https://github.com/wadxad/songcut-agent.git
cd songcut-agent
```

后续命令都在这个项目目录里执行。不要在 Python 的 `>>>` 提示符后输入终端命令。若已经看到 `>>>`，先输入 `exit()` 并回车。

### 建立独立环境

`.venv` 是这个项目专用的 Python 环境。下面直接使用里面的 Python，后续每次打开终端都无需先激活环境。每组命令逐行执行，哪一步报错就先处理那一步。

**Windows PowerShell**

```powershell
python --version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

若第一行提示找不到 `python`，但 `py --version` 能显示 3.11 或以上版本，把前两行中的 `python` 换成 `py`。安装命令最后的点代表当前目录，请保留。

**macOS / Linux**

```sh
python3 --version
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

安装结束后继续做下面的模拟练习。**只做模拟练习时可以跳过 FFmpeg。**

<a id="demo"></a>
## 2. 不用录播，先验证安装

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m songcut_agent --pick "选第 1、3 首"
```

**macOS / Linux**

```sh
.venv/bin/python -m songcut_agent --pick "选第 1、3 首"
```

正常输出如下。

```text
Step: scan
01    0.000 - 180.000 s
02    210.000 - 360.000 s
03    400.000 - 590.000 s
Selected: 1 3
Dry run. No media opened and no files written.
Result: created
```

看到 `Selected: 1 3` 和 `Result: created` 就说明安装成功。这里的 `Dry run` 表示模拟运行，磁盘上不会出现视频。也可以把选项改成 `--pick "2"` 再跑一次，观察编号变化。

<a id="cut"></a>
## 3. 剪出第一段视频

### 准备素材与工具

安装 [FFmpeg](https://ffmpeg.org/download.html) 和 FFprobe，并确保在终端能运行它们。重新打开终端后，在项目目录执行下面两行。

```sh
ffmpeg -version
ffprobe -version
```

两行都应显示版本信息。编码器需要支持 `libx264` 和 `flac`。在 Windows 上，如果工具已下载但找不到命令，请把实际包含 `ffmpeg.exe` 和 `ffprobe.exe` 的文件夹加到用户环境变量 `Path`，重新打开 PowerShell。

准备一段你有权处理的本地视频，同时包含画面和声音。为了照抄后面的两个例子，建议用至少 60 秒的文件。把它复制到项目根目录，示例使用文件名 `recording.mp4`。也可以把命令中的文件名换成你自己的路径，带空格时保留英文双引号。

<details>
<summary>没有录播？用 FFmpeg 在本机生成 60 秒的静音测试画面</summary>

仅在当前目录还没有 `recording.mp4` 时运行。该命令生成一条带静音音轨的测试视频，`-n` 会阻止覆盖同名文件。

```sh
ffmpeg -n -v error -f lavfi -i "testsrc2=size=320x240:rate=24:duration=60" -f lavfi -i "anullsrc=r=48000:cl=stereo:d=60" -c:v libx264 -pix_fmt yuv420p -c:a aac recording.mp4
```

运行成功时终端通常没有输出，查看当前目录是否出现了 `recording.mp4`。测试文件正常播放时没有声音。

</details>

### 截取第 5 秒到第 15 秒

先确认当前目录里没有名为 `first-cut` 的文件或文件夹。程序会自己创建输出目录。

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m songcut_agent "recording.mp4" --range-ms 5000 15000 --pick "1" --output first-cut
```

**macOS / Linux**

```sh
.venv/bin/python -m songcut_agent "recording.mp4" --range-ms 5000 15000 --pick "1" --output first-cut
```

**验收**　打开 `first-cut/clip-001.mkv`，应从原片第 5 秒左右开始，时长约 10 秒。输出使用 H.264 视频和 FLAC 音轨。原录播保持不变。若想重剪，将 `--output first-cut` 换成 `--output first-cut-v2`。

<a id="batch"></a>
## 4. 一次剪出多段

每写一次 `--range-ms` 就增加一段候选。编号取决于你写入的顺序，从 1 开始。`--pick` 决定最终保留哪些段。

| 编号 | 起点 | 终点 | 使用 `--pick "1,3"` 后 |
| --- | --- | --- | --- |
| 1 | 0 秒 | 10 秒 | `clip-001.mkv`，约 10 秒 |
| 2 | 20 秒 | 30 秒 | 跳过 |
| 3 | 40 秒 | 60 秒 | `clip-003.mkv`，约 20 秒 |

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe -m songcut_agent "recording.mp4" --range-ms 0 10000 --range-ms 20000 30000 --range-ms 40000 60000 --pick "1,3" --output cuts
```

**macOS / Linux**

```sh
.venv/bin/python -m songcut_agent "recording.mp4" --range-ms 0 10000 --range-ms 20000 30000 --range-ms 40000 60000 --pick "1,3" --output cuts
```

输出目录 `cuts` 应有两个文件。编号沿用原歌单，所以第二个文件名是 `clip-003.mkv`。想导出全部三段，改为 `--pick "1,2,3"`，并换一个新的输出目录。

<a id="options"></a>
## 5. 参数和时间换算

| 参数 | 怎么填 |
| --- | --- |
| 第一个文件路径 | 真实剪辑时填写。省略文件路径会进入模拟模式 |
| `--range-ms START END` | 原片时间线上的起点和终点，单位为整数毫秒。每段至少 500 毫秒，终点不能超过原片时长 |
| `--pick` | 填 `"1,3"`、`"选第1、3首"` 或 `"pick 1,3"`。重复编号只保留一次 |
| `--output` | 尚不存在的新目录。已有空文件夹也会被拒绝 |
| `--help` | 查看本机安装版本支持的命令行参数 |

**时间换算**　毫秒数 =（小时 × 3600 + 分钟 × 60 + 秒）× 1000。起点和终点分别计算。

| 播放器时间 | 毫秒 |
| --- | ---: |
| `00:00:05.500` | 5500 |
| `00:01:20` | 80000 |
| `00:04:30` | 270000 |
| `01:02:03` | 3723000 |

例如，想保留第 1 分 20 秒到第 4 分 30 秒，填 `--range-ms 80000 270000`。第二个数是原片的结束位置。两数相减，成片约 190 秒。

<a id="errors"></a>
## 6. 出错时先看最后一行

| 提示或现象 | 处理方法 |
| --- | --- |
| `No module named songcut_agent` | 回到含 `pyproject.toml` 的目录，用同一个 `.venv` 下的 Python 重跑安装和模拟命令。模块名中间是下划线 |
| `No such file or directory` 或 `[WinError 2]` | 核对素材路径和扩展名，再分别执行 `ffmpeg -version` 与 `ffprobe -version` |
| `Invalid selection` | 先用英文引号包住编号，例如 `--pick "1,3"` |
| `Invalid candidate number` | 编号应在 1 和候选总数之间。只写了一段 `--range-ms` 时只能选 1 |
| `Invalid millisecond interval` | 检查起点是否非负、终点是否大于起点，并把冒号时间换成整数毫秒 |
| `Cuts must be inside the recording and at least 500 ms long` | 检查每个选中片段的长度和原片总时长，尤其注意秒和毫秒的区别 |
| `The recording must have video and audio streams` | 选择同时有音视频轨的文件。多轨素材默认取第一条视频轨和第一条音频轨 |
| 只显示 `cuts` 或其他输出目录名就退出 | 同名路径可能已经存在。保留原文件，换一个新目录名 |
| `Unknown encoder` | 检查本机 FFmpeg 是否带有 `libx264`、`flac`，以及生成测试素材所用的 `aac` 编码器 |
| `Result: created` 但没有成片 | 如果上面出现 `Dry run`，说明本次是模拟运行。真实剪辑需同时提供视频路径、候选区间、选中编号和输出目录 |

仍遇到问题时，可在 [Issues](https://github.com/wadxad/songcut-agent/issues) 提供操作系统、Python 版本、去掉私人路径的命令和报错末尾几行。请勿上传账号凭据、练习数据库或私人录播。

## 7. 进度与文件保存在哪里

- `python -m songcut_agent` 每次独立运行。命令行示例不会保存可跨次恢复的选歌记录。
- `examples/first_workflow.py` 在当前目录使用 `lesson.sqlite` 保存练习进度。详见[零基础学习教程](beginner.md)。
- 真实导出的 MKV 文件位于 `--output` 指定的目录。该工具不会把文件上传到视频平台。
