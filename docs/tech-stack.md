# 声帧 Agent 技术栈

[项目首页](../README.md) · [桌面操作](desktop.md) · [安装和更新](windows.md) · [MCP 工具](mcp.md)

## 自动歌切如何规划

固定指令「自动歌切」使用[两段有界的 LangGraph 工作流](../src/songcut_agent/autocut.py)。录播阶段根据候选数量、网络许可、识曲证据和剩余采样位置决定初查、补查与复核，内部精修循环处理本地检查和调整。用户选歌建项目后，单曲阶段按素材和权限依次准备视频方案、精彩前置、分镜、字幕、小样和封面。「自动歌切」可以自动合并证据充分的同次演唱片段。联网、付费和上传由桌面端征求确认。通用自由对话仍使用原来的六轮规划器。

## 从录播到单曲

1. **音频提取**　FFprobe 读取媒体信息，FFmpeg 将首条音轨解码为 16 kHz 单声道音频，分块送给本地模型。
2. **INA 音乐分段**　内置实现使用 [inaSpeechSegmenter](https://github.com/ina-foss/inaSpeechSegmenter) 的语音／音乐卷积神经网络（CNN）权重。h5py 读取经校验的 HDF5 数值，程序在内存中建立 ONNX 计算图。NumPy 提取对数梅尔频谱特征，ONNX Runtime 在 CPU 上每 100 毫秒评估一次。能量检测和 Viterbi 解码把结果整理成静音、说话和音乐区间。
3. **CED 复核**　桌面版执行「精修分段」时，结合歌声、音乐、说话、停顿和已有转写修正切点，标记可能的插话并补查漏歌。内置 CED-Small 使用 CPU，配置 PyTorch、CUDA 和相应权重后可使用 CED-Base。命令行默认组合两步，单独粗分使用 `--backend ina`。
4. **歌名核实**　分段能回答「哪里可能在唱」，歌名需要另外核实。经用户授权，Node.js 和 WebAssembly 在本机生成音频指纹，再向网易云查询候选名。歌词可用 LRCLIB 辅助核对。自动歌切时，长段先检查两端，再补查中间。出现两组按时间连续的不同歌名时，结合停顿、说话、音色变化或歌声间隔定位分界，分开计算各自的识曲证据。伴奏、翻唱和串烧可能导致误匹配。
5. **选歌与制作**　用户试听并确认要建的单曲。Agent 可以结合主播授权、现有素材与歌词语境选择七种视频形式，并独立判断是否加入精彩前置。导出后可以进行投稿预检。

[分段实现](../src/songcut_agent/ina.py) · [切点精修](../src/songcut_agent/refinement.py) · [指纹识曲](../src/songcut_agent/fingerprint.py) · [视频形式决策](../src/songcut_agent/direction.py)

## 智能精修与音频修复

LangGraph 可在录播项目调用 `polish`，在单曲调用 `repair_speech`。两种工具也有本地命令，不依赖云端规划。外层规划保留 6 步限制，精修工具内部独立运行 1 至 4 轮。每次调整后按素材和新时间区间匹配历史复听记录，检查新增缺陷并回退。模型不能代替用户确认上传。

[同曲和边界判断](../src/songcut_agent/quality.py) · [复查循环](../src/songcut_desktop/polish.py) · [自动去插话与音轨输出](../src/songcut_desktop/speech_edit.py) · [使用与限制](quality.md)

## 组件与职责

| 模块 | 使用的技术 | 负责什么 |
| --- | --- | --- |
| 桌面 Agent | Python 3.12、PySide6、Qt Multimedia | 项目列表、对话、试听、时间轴编辑 |
| Agent | LangGraph、[PlanningLoop](../src/songcut_agent/planner.py)、[SongcutAgent](../src/songcut_agent/workflow.py) | 根据执行结果规划下一步，在选歌和操作确认处暂停和恢复 |
| 数据 | SQLite、LangGraph SQLite 检查点 | 本机项目、聊天和工作流进度。单轮规划循环使用内存检查点 |
| 外部工具 | MCP Python SDK、FastMCP、stdio | 查询项目、提交待用户确认的操作请求 |
| 视频与封面 | FFmpeg、FFprobe、OpenCV、Pillow | 剪辑、字幕和画面合成、封面排版。H.264 编码可用 NVENC 或 CPU 的 libx264 |
| 本机转写 | Whisper Large-v3 Turbo、whisper.cpp、pywhispercpp | Windows 安装版含 CPU 推理和量化模型。可另配 PyTorch / CUDA 环境 |
| 局部伴奏分离 | MDX-Net、ONNX Runtime | 权重首次使用时单独准备，亦兼容已有 Demucs |
| 可选云服务 | DeepSeek、千问 Omni、千问图像、可灵 | 自主规划、短段识曲和授权生图，使用者自行配置账号和密钥 |
| 投稿 | Playwright、Google Chrome | 连接用户登录的 B 站投稿页，用户确认上传并完成最终发布 |
| Windows 发行 | C#、WinForms、嵌入式 CPython、GitHub Releases | 在线和离线安装均可自选目录。固定启动器读取 `runtime/active.txt`，按 SHA-256 校验依赖、模型和更新包 |

**最低使用条件**　Windows x64 在线和离线安装包都包含 INA 和 CED-Small。在线版下载组件时支持国内镜像自动切换。仅用 CPU 就能分段、试听、手动剪辑和原画导出，不需要付费 API。使用自主规划须配置自己的 DeepSeek 密钥。未配置千问时可继续本地复核。

[项目依赖](../pyproject.toml) · [Windows 依赖清单](../packaging/windows/wheels.lock) · [第三方组件与许可](../packaging/windows/THIRD_PARTY.md)
