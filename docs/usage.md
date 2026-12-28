# Songcut Agent 使用手册

[返回首页](../README.md) · [零基础学习教程](beginner.md) · [安装](#install) · [模拟选歌](#demo) · [剪出视频](#cut) · [参数速查](#options) · [排错](#errors)

本手册适用于 **开源版 1.10.0**。Windows 用户可以直接使用[内置 Python 的安装器](windows.md)。两版均安装基础分段模型和 Whisper Medium，在线版支持国内镜像自动切换，离线版可断网安装。安装完成后可离线剪辑，无需填写 API 密钥或登录 B 站。桌面版从录播到小样的步骤见[自动歌切](desktop.md#自动歌切)。连接外部 Agent 请看 [MCP 使用手册](mcp.md)。

在对话框左下角点击模型名即可切换并保存。双击未建项目的候选，可以在本机生成的波形上拖动起点和终点，试听后再保存。详见[双击改歌名和切点](desktop.md#双击改歌名和切点)。

| 你想做什么 | 从哪里开始 |
| --- | --- |
| 使用桌面 Agent、设置密钥 | [桌面使用指南](desktop.md) |
| 自动找歌、按编号剪录播 | [INA 音乐分段与 CED 复核](#ced) |
| 第一次运行，手头没有录播 | [安装](#install)后跑[模拟选歌](#demo) |
| 想看 Agent 改变下一步，或接入自己的模型 | [自主规划](#planner) |
| 已经知道一首歌的起止时间 | [剪出第一段视频](#cut) |
| 一场演出只想保留几首 | [一次剪出多段](#batch) |
| 想让程序记住歌单，稍后继续选 | [分两次运行的练习](beginner.md) |
| 想接入识曲服务、自己的界面或投稿工具 | [开发接入示例](../README.md#在应用中接入) |

桌面版请双击 `Songcut.cmd`，详见[独立 Agent 与个人账号配置](desktop.md)。以下介绍独立的命令行入口。`songcut-scan` 可以从音频找出候选区间。`python -m songcut_agent` 则使用示例或你填写的 `--range-ms` 区间。

<a id="ced"></a>
## INA 音乐分段与 CED 复核

**Windows 快速入口**　安装 Python 3.11+（含 Tk），[下载 ZIP](https://github.com/wadxad/songcut-agent/archive/refs/heads/main.zip) 并解压。双击 `Scan.cmd`。首次会自动创建环境、安装依赖，第一次分析会下载并校验权重。选中本地视频后，等待候选列表，输入 `1,3` 就会导出第 1 和第 3 段。输出为录播同级新目录下的 MKV 文件。可先输入 `S` 授权联网识曲，再选编号。直接回车退出。

**本地分段**　CPU 版使用 ONNX Runtime，无需另装 TensorFlow 或配置 API。默认先用 [inaSpeechSegmenter 的语音／音乐模型](https://github.com/ina-foss/inaSpeechSegmenter)（约 6 MB）粗分，再用 CED 调整首尾、提示插话和补查歌声。内置实现每 100 毫秒在 CPU 上抽样，短静音可以合并，音乐超过 40 秒才进入粗选，前留 1 秒、后留 4 秒，合并邻近片段后保留超过 60 秒的区间。精修会改变切点。与独立 GPU 版的结果可能有差异。

| 分段参数 | 适用场景 |
| --- | --- |
| `--backend auto` | 默认组合，INA 不可用或无候选时使用 CED，CED 不可用时保留已有 INA 分段 |
| `--backend ina` | 只运行内置 INA，纯 CPU，不需要下载 CED |
| `--backend ced` | 只用 CED，可检查短歌。`--device gpu` 也只运行 CED |

**命令行入口**　在项目目录里建立并激活虚拟环境后，运行下面的命令。把录播文件名换成自己的路径，每次输出使用新的文件名或文件夹。

```sh
python -m pip install -e ".[scan]"
songcut-scan --setup --device cpu
songcut-scan "录播.mp4" --json "候选.json"
songcut-scan "录播.mp4" --interactive
```

`--interactive` 会在这次分析后等待选段。也可以用 `--pick 1,3 --output "成片"` 执行已选编号。每次调用都会重新分析，换设备或模型后请再次确认编号。没有系统 FFmpeg 时尝试使用 `imageio-ffmpeg` 提供的程序。

| 运行方式 | 需要准备什么 |
| --- | --- |
| 默认 `auto` | 可用 CUDA、PyTorch 和 safetensors 时优先用 GPU，无法使用时回退 CPU |
| `--device cpu` | 只需 `.[scan]`，使用 ONNX Runtime 和 [CED-Small](https://huggingface.co/mispeech/ced-small) 约 23 MB 权重 |
| `--device gpu` | 在同一环境装好支持显卡的 CUDA 版 PyTorch，然后安装 `python -m pip install -e ".[scan,cuda]"`，使用 [CED-Base](https://huggingface.co/mispeech/ced-base) 约 343 MB 权重。强制 GPU 时不可用会给出错误 |

CED 权重由小米团队发布，模型卡标注 Apache-2.0。程序校验 SHA-256，只读取指定的 HDF5 数值、ONNX 或 safetensors。安装版保存在安装目录下的 `models`。源码版默认缓存在 Windows 的 `%LOCALAPPDATA%\SongcutStudio\models`，其他平台通常在 `~/.cache/SongcutStudio/models`。离线使用前请用 `--setup` 预装目标设备对应的权重。下载失败时请检查能否访问 GitHub Releases（INA）和 Hugging Face（CED）。只有一种模型时，可显式选择该后端避免重复下载。

本地处理不上传音视频，**无需 DeepSeek 或千问**。CED 以 8 秒窗口、4 秒步长分析歌声、音乐和说话，再结合停顿调首尾。列表中的百分比是符合条件的窗口占比。伴奏中带人声、长时间 BGM 或无明显停顿的串烧仍可能误判。建议先试听再投稿。

### 可选联网查歌名

双击入口在找不到 Node 时尝试安装独立的 Node 运行环境。命令行用户可运行以下命令，第二行表示同意向网易云发送音频指纹。

```sh
python -m pip install -e ".[scan,identify]"
songcut-scan "录播.mp4" --identify --json "带歌名的候选.json"
```

首次识曲从 npm 获取 [ncm-audio-recognize 1.5.0](https://www.npmjs.com/package/ncm-audio-recognize/v/1.5.0) 的编码组件，校验后在本机运行。每个候选最多采样 3 处，每次从 12 秒窗口中提取 6 秒指纹。只提交指纹和匹配参数，无需填 Key。服务可用性取决于网易云，查询失败仍能剪辑。`matches` 保存待核实的歌名和歌手，不自动填入已确认歌名。用 `--setup --identify` 可提前下载组件和模型，不查询歌曲。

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

<a id="planner"></a>
## 8. 使用自主规划循环

在仓库根目录激活虚拟环境后运行 `python examples/plan_songs.py`。如果你看到第一次有 `retry_titles`、第二次没有，就跑通了[离线练习](beginner.md#planner)。这个例子不读取视频，也不联网。`python -m songcut_agent` 仍然运行前面的选歌和剪辑流程。

### 把自己的模型接进来

接入歌切应用时可以直接使用 `song_planner`。它提供[中文规划提示词和工具参数定义](../src/songcut_agent/songs.py)。你提供的 `chat` 函数接收两个参数，分别是提示词字符串和本轮请求字典，并返回解析好的 JSON 对象。以下示例假设你已经有 `chat` 和自己的工具实现。

```python
from songcut_agent import song_planner

loop = song_planner(chat, max_turns=6)
step = loop.start(
    "复核待定歌名，跳过已建项目，只把疑似完整的列给我选",
    {"类型": "录播", "可复核": 2, "候选数": 5},
    tools=["retry_titles", "count_candidates", "show_candidates"],
)
```

每轮只开放已实现且当前允许的工具。收到 `show_candidates` 时，按筛选参数展示候选、保留原编号，等待用户自己选择并结束此次规划。调用 `retry_titles` 时，先由应用确认联网范围，执行后再用 `resume` 交回统计结果。工具名和提示词不会自动安装识曲服务或调用平台接口。

### 自定义一套工具

从 [plan_songs.py](../examples/plan_songs.py) 的 `decide(request)` 开始改。把目标和工具说明交给模型，并让你的客户端将响应解析为一个 Python 字典。每次只返回一个动作。例如，模型要复核未建项目的片段时可以返回下面的 JSON。

```json
{"tool":"retry_titles","args":{"skip_existing":true}}
```

| 输入字段 | 含义 |
| --- | --- |
| `goal` | 这一次的用户目标 |
| `context` | 宿主应用提供的当前状态，例如待核数量 |
| `tools` | 本轮允许请求的工具名 |
| `history` | 每一步的 `tool`、`args`、执行前的 `context` 和工具实际返回的 `result` |
| `remaining` | 含本次在内的剩余规划次数 |

1. 每个目标创建一个 `PlanningLoop(decide, schemas, max_turns=6)`。`schemas` 是工具名与可选布尔参数名元组的映射，例如 `{"scan": (), "retry_titles": ("skip_existing",)}`。把各工具含义、允许的参数写入模型指令。
2. 用 `step = loop.start(goal, context, tools=["scan"])` 开始。`tools` 由你的应用决定，传空列表只允许提问或结束，省略则允许注册的全部工具。
3. 如果 `step.done` 为假，检查 `step.action` 和 `step.args`，按应用权限执行。需要联网、计费或上传时先征求用户确认。用户取消时丢弃本次循环。不要把模型返回的字符串当作命令执行。
4. 完成后用 `step = loop.resume(step, result, context, tools=available)` 交回真实结果、最新状态和下轮允许的工具，重复上一步。模型只能看到应用提供的数据。请先移除路径、密钥、原始字幕和无关隐私。
5. `ask` 和 `finish` 必须带简短的 `message`，都会结束这次规划。达到上限、状态未变又重复调用同一工具时，返回 `limit`。无效参数、越权调用和重复提交旧步骤会抛出 `ValueError`。

一个实例串行处理一个目标。默认最多调用规划函数 6 次，不限制工具内部的请求次数。规划使用内存检查点，退出后清空。跨次等待用户选歌和确认投稿可接入 [SongcutAgent 工作流](../README.md#在应用中接入)。

<a id="listening"></a>
## 9. 用复听意见辅助选歌

有些片段的歌名很确定，中途却插入了聊天。识别歌名和评估这段音频是否适合剪辑，是两个不同的任务。`listen` 用于后者。

复核流程参考了[春虫拾音的审阅设计](https://github.com/h625552911-spec/Chunchong-Shiyin/tree/v1.0.1)。它的可疑片段标记、原位试听和独立旁注适合人工校对。这里独立实现了复听接口，保留原始切点和歌名，不依赖春虫拾音的程序或权重。

### 先试离线检查

在仓库根目录运行 `python -m unittest discover -s tests -p test_listening.py`。测试使用模拟响应，无需联网。也可以在安装后的 Python 环境中运行下面的代码。

```python
from songcut_agent.listening import concerns

part = {"start": 10000, "end": 232000, "integrity": "疑似完整"}
note = {"voice": "有演唱", "integrity": "疑似完整",
        "talk": "短句", "sound": "清晰", "cue_sec": 42}
print(concerns(part, note))  # ['留意插话']
print(part["start"] + note["cue_sec"] * 1000)  # 原录播第 52000 毫秒
```

`cue_sec` 是片段内的相对秒数，可以为 `None`。原片区间使用毫秒。满 8 分钟的候选会提示留意连唱，程序不会自动拆段。没有复听意见时，`concerns(part)` 也可根据已有字段提示需要核对的地方。

### 接入千问 Omni

[复听模块](../src/songcut_agent/listening.py) 提供请求构造、响应校验和疑点规则。CLI 默认离线，库不会自行发起请求。宿主应用控制凭据、选段、联网、费用确认和存储。使用前请核对[百炼官方文档](https://help.aliyun.com/zh/model-studio/qwen-omni)。

1. 在 `song_planner` 的本轮工具列表加入 `listen`。唯一可选参数 `attention_only` 表示只复听有疑点的候选。由宿主限定当前项目和勾选范围，跳过已建和已复听的区间。
2. 先让用户确认具体区间、音频接收方、总时长和请求次数。每段会发送完整声音，包括可能的私人对话。只处理获授权的素材。
3. 每次提取一段不超过 10 分钟的单声道 MP3，移除元数据。将字节传给 `audio_request(mp3)` 生成请求体。宿主用对应区域的百炼 Chat Completions 接口提交，启用流式读取。
4. 检查 HTTP 状态后，将 SSE 响应逐行交给 `read_review(response.iter_lines(), duration_ms)`。返回值只保留上面示例中的五个字段。输出不完整、标签无效或定位越界时会抛出 `ValueError`。遇到失败请停止并核对用量，避免重复计费。
5. 将意见按素材标识、区间和模型版本另存。交回规划器的结果可以只含已复听数、推荐数和疑点数。不要把音频、路径和密钥放入规划历史。
6. 为 `count_candidates` 和 `show_candidates` 实现相应筛选。`attention_only` 看疑点，`listened_only` 看已有复听结果，`singing_only` 和 `no_talk_only` 分别筛有演唱和无明显插话的复听结果。`clean_only` 只保留已复听且无疑点的候选。展示时保留原编号，让用户试听确认。

<a id="direction"></a>
## 10. 选择歌切形式与单项调整

[形式规划模块](../src/songcut_agent/direction.py) 提供中文提示词与结果校验，宿主负责选择模型、判断授权、调用画图工具和渲染。命令行剪辑流程仍可离线运行。

1. 从项目设置读取形象生图授权，默认关闭。未授权时将 `allowed` 限定在 `live` 直播原画、`concert` 现场字幕、`stage` 常规歌切和 `radio` 复古港风电台。这四种形式保留录播人物，`shots` 必须为空。
2. 获得授权后还可以加入 `pv` 多图插画（6 镜）和 `op` 动漫关键帧（6 镜）。有叙事依据再加入 `mv` 高级叙事（8 镜，含开端、转折和结局）。使用 `DIRECTION` 请求方案前，告知用户要发送的歌曲信息、备注、字幕范围、音频特征摘要和费用。
3. 调用 `validate_direction(data, allowed=allowed, kinds=kinds, narrative=has_story_context)`。校验器只保留镜头类型和描述。七种形式均可返回 `"intro": {"enabled": true, "seconds": 8, "reason": "后段起伏明显"}`。时长只接受整数 6、8 或 12。旧方案没有 `intro` 时由宿主自行判断。
4. `plan_video` 可同时判断精彩前置。已有方案想单独判断时可开放 `auto_intro`，保留用户手选结果。宿主根据本地唱句、节拍和插话标记选取实际起止点，先试听衔接，再从原切点完整播放。忽略模型返回的路径和时间码。
5. 常规歌切缺背景时可开放 `background`，只画无人场景。多图、叙事和动漫形式可用 `draw_board` 补缺图。每次制作分镜和封面前重新检查形象授权，确认参考图、服务和张数。准备好背景、原画和所需字幕后再开放 `sample`。
6. 单独调整封面或歌词时可开放 `replace_cover` 或 `review_lyrics`。前者应保留成片和分镜，后者使用用户已有的字幕进行校时并请求试听确认。

运行 `python -m unittest discover -s tests -p test_direction.py` 可离线验证方案格式与工具范围。

<a id="refinement"></a>
## 11. 离线精修分段与识曲采样

[refinement.py](../src/songcut_agent/refinement.py) 只处理毫秒区间和文字，音频解码、音乐检测、转写与联网识曲由接入方提供。可先用下面的例子看看怎样缩短静音留白。

```python
from songcut_agent.refinement import refine_intervals, sample_windows

raw = [{"start": 0, "end": 45000, "song": ""}]
parts = refine_intervals(raw, transcript=[], quiet=[(0, 3000), (41000, 45000)],
                         duration=45000, protected=[])
print(parts[0]["start"], parts[0]["end"])  # 2650 41650
print(sample_windows(parts[0]["start"], parts[0]["end"], retry=True))
```

传入按时间排列、互不重叠的音乐区间。`transcript` 每行是 `[起点, 终点, 文字]`，`quiet` 来自本地音量分析。将已选用或已人工调整的起止值作为元组放入 `protected`。返回的 `raw_span` 记录调整前的区间，输入列表保持原样。

连唱拆分需要明显停顿和换歌提示，或较长停顿及两侧不同的重复唱句。漏歌补查从原区间外寻找有多句重复的连续转写，可用 `recover=False` 关闭。结果都是候选，仍需试听。宿主更新候选后应按区间重新匹配选中项，不沿用旧编号。

`sample_windows` 返回互不重叠的 12 秒采样起点，传入 `lines` 和 `speech` 可优先选转写较多、较少语音干扰的位置。建议先查前 3 处，证据不足时再查其余位置。`retry=True` 会改变优先顺序。调用联网服务前说明发送内容和次数。自主规划器中的 `refine` 对应本机精修，`scan` 可以包含精修和联网识曲，`retry_titles` 只改歌名资料。
