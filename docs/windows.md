# Windows 安装与更新

[下载 Windows 版](https://github.com/wadxad/songcut-agent/releases/latest) · [桌面使用指南](desktop.md) · [返回项目首页](../README.md)

## 第一次使用

在最新版发布页的 **Assets** 中任选一个安装包。GitHub 自动生成的 `Source code` 是给开发者的源码。

| 安装包后缀 | 下载大小 | 安装时的网络要求 |
| --- | --- | --- |
| `win-x64-Offline.exe` | 约 1,671 MB | 无需联网。内置运行组件、INA、CED-Small、Whisper Large-v3 Turbo 和两套对齐模型，可用 U 盘带到另一台电脑。 |
| `win-x64-Online.exe` | 约 34 MB | 已内置两个分段模型，首次安装联网下载约 982 MB（运行组件约 408 MB、Whisper 模型约 574 MB），支持国内镜像自动切换。 |

1. 双击 EXE，在「安装目录」里输入路径，或点击「浏览」。建议选一个只有你能访问的空文件夹，如 `D:\SongcutAgent`。如果选择了已有文件的文件夹，浏览器会建议使用其下的 `SongcutAgent` 子目录。检查显示的完整路径再继续。
2. 目标盘至少预留 4 GB，另给项目和成片留足空间。支持 Windows 10 / 11 x64，使用系统的 .NET Framework 4.8。安装器内置独立 Python，不改系统 PATH。请使用本地可写目录，避开系统目录、网络盘、目录链接和过长路径。
3. 有旧项目时，先关闭旧 Agent，确认是否勾选「复制原项目、设置和加密密钥」。选择是否创建桌面快捷方式，点击「安装并启动」。完成自检后 Agent 会自动打开。
4. 以后双击桌面上的 **Songcut Agent** 或安装目录内的 **SongcutAgent.exe**。模型准备完成后，点击「导入录播」，输入主播名并发送「本地分段」，即可离线选歌和剪辑。

本地流程不需要 API Key。可按需在左下角「模型与路径设置」填入自己的密钥。联机识曲、生图和投稿需要网络，第三方服务费用由使用者自行承担。安装器不包含账号、API Key、Chrome、CUDA 或 Demucs。需要歌词时自动对词。需要使用已有显卡转写环境的用户请参考[桌面指南](desktop.md#本地模型和不同电脑)。

## 下载与校验

程序未作 Windows 代码签名。请核对仓库和文件来源。发布页另附 `SHA256SUMS.txt`。在下载目录打开 PowerShell，计算安装器的 SHA-256，与校验文件中的值比较。若不一致，请停止使用该文件。

```powershell
Get-FileHash -Algorithm SHA256 .\Songcut-Agent-*-win-x64-*.exe
```

### 在线版如何切换国内镜像

安装器先访问 PyPI 官方文件源。如果连接超时、下载中断或文件校验失败，会自动改用国内镜像，无需手动配置。初始顺序如下。

1. PyPI 官方源　`files.pythonhosted.org`
2. 清华大学　`pypi.tuna.tsinghua.edu.cn`
3. 阿里云　`mirrors.aliyun.com`
4. 华为云　`mirrors.huaweicloud.com`

当前首选源失败后会排到队尾，后续组件会优先用新的源。进度条上方会显示切换提示，详情保存在安装目录内的 `logs\setup.log`。切换仅影响本次安装，不会修改系统代理或 pip 设置。所有来源都按同一份[依赖清单](../packaging/windows/wheels.lock)核对文件大小和 SHA-256。

离线版内置 URKTV 普通话歌声模型与本地千问对齐模型，在线版在允许自动服务时按需下载（约 63 MB 和 592 MB），校验后保存在 models/align。MDX 人声分离权重仍为可选下载，首次使用约 67 MB。没有分离模型时可对原录播做分段复核。新查网站歌词需要联网。

两个安装包都内置 INA 和 CED-Small。离线版还内置 Whisper Large-v3 Turbo 多语种量化模型。在线版安装时从 [Hugging Face](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-large-v3-turbo-q5_0.bin) 下载，失败后切换 HF-Mirror。安装器按 [setup_runtime.py](../packaging/windows/setup_runtime.py) 中固定的大小与 SHA-256 校验。验证通过后会加载模型自检。

两版安装后均可离线转写。Whisper 提供文字和时间线索，识别歌名还需要历史记录、指纹或其他证据。Agent「检查更新」仍连接 GitHub Releases，首次按需联网识曲会从 npm 下载指纹编码器。

## 排错与修复

- **下载中断**　重新打开 EXE，点击「安装并启动」。安装器会复用已校验的完整文件，损坏或未完成的包会重新下载。如果所有源都不可用，可将离线版复制到本机，选择原安装目录继续。
- **模型文件损坏或缺失**　关闭 Agent，重新打开安装器并选择原目录。安装器会校验并补齐分段和 Whisper 模型。在线版修复 Whisper 模型时需要联网。
- **Agent 启动失败**　先关闭 Agent，在安装包所在目录打开 PowerShell，按下载版本运行下列命令之一，点击「修复并启动」。修复会重新准备依赖。建议保留创建快捷方式的勾选，让桌面入口指向新环境。
- **排查安装日志**　在选定目录里打开 `logs\setup.log`。对外反馈前请遮盖用户名、目录等个人信息。

```powershell
.\Songcut-Agent-2.3.2-win-x64-Online.exe --repair
.\Songcut-Agent-2.3.2-win-x64-Offline.exe --repair
```

## 下载到哪里了

假如你选了 `D:\SongcutAgent`，打开「模型与路径设置 → 存储与缓存」可查看以下目录的大小，点击「打开安装目录」即可找到文件。

| 子目录 | 保存内容 |
| --- | --- |
| `runtime` | 独立 Python、界面、FFmpeg、推理组件及程序代码 |
| `models` | INA、CED-Small 和 `whisper/ggml-large-v3-turbo-q5_0.bin` 等本地模型 |
| `projects` | 项目、对话、工作流状态、MCP 请求和本机转写字幕 |
| `config` | 设置、Windows 当前用户加密的密钥、投稿浏览器资料 |
| `cache` | `downloads` 中的依赖包、`temp` 中的临时文件、分段和歌词分析结果 |
| `updates` | 从 Agent「检查更新」下载的新版安装包 |
| `logs` | 安装日志 `setup.log` |
| `output` | 默认作品位置，可在设置里另选目录 |

在全新电脑上选择其他磁盘时，安装器只在 `%LOCALAPPDATA%\SongcutAgent\install.path` 记录上次安装路径。保留目录里的 `.songcut-root` 和 `runtime\active.txt`。网页下载的原始 EXE 仍在浏览器指定的位置。录播、外部素材、另配的工具和自定义输出仍使用各自的路径。

安装成功后会清掉本次安装的依赖包。中断时保留已完成的下载，重试前会重新校验。点「清理缓存」并确认，可清理分段和歌词分析缓存、已知依赖包和更新安装包。会保留模型、项目、设置、成片和临时工作目录。请先结束正在进行的任务。

## 更新和换盘

- **原地更新**　点击 Agent 左下角「检查更新」，选择在线版或离线版。校验文件大小和 SHA-256 后，确认退出并启动安装器。安装器会带入原路径。离线电脑可复制新版 Offline.exe 和校验文件，核对后关闭 Agent，再运行安装器。
- **从旧版升级或换盘**　先备份重要项目。使用同一 Windows 账号，在安装器选择目标目录，勾选复制选项。安装器复制项目数据库、工作流、请求、转写字幕、设置和已加密的密钥，保留原件。目标已有项目或设置时不会合并覆盖。浏览器登录资料不跨目录复制，投稿时可能需要重新登录。打开几个旧项目检查录播、字幕和导出路径，原录播和成片不会随安装自动搬家。
- **节省空间**　1.2.0 及以后版本会在 Python、依赖清单和本地文件校验一致时复用组件。新环境自检通过并切换后，只清理同一安装目录中有完整校验记录且内容未变的旧运行环境。Agent 会尝试清理有下载校验记录的已安装更新包。更早版本的运行目录、原始数据和旧版共享模型都会保留。
- **移除程序**　先退出并备份整个工作区，尤其是 `projects`、`config`、`output` 和外部引用的录播。只移除程序可删除桌面快捷方式、`SongcutAgent.exe` 和 `runtime`。直接删除整个安装目录会丢失工作区。
- **连接 MCP**　在 `runtime\active.txt` 查看当前版本目录名。客户端使用该版本目录里的 `python.exe`，参数为 `["-I","-B","-X","utf8","-m","songcut_agent.mcp_server","--agent","--requests"]`。更新后如目录变化，请更新客户端命令。

## 给维护者

在 Windows x64 上使用已装好桌面开发依赖的 Python 3.12，确保有 .NET Framework 4.8 的 C# 编译器。构建脚本只从 Git 跟踪的桌面和核心文件中选择 Python 源码和指定 SVG。它从官方来源下载并按固定摘要校验 CPython 嵌入包与 pip，保留相关许可文件。输出位于 `dist`。请勿把开发机的虚拟环境和配置作为发布资产。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 packaging\windows\build.py
```

构建时同步更新 pyproject.toml 和 src/songcut_desktop/__init__.py 的版本。脚本准备离线依赖与三个模型，输出两个 EXE 和 SHA256SUMS.txt。保留脚本生成的文件名，使用 `v主版本.次版本.补丁号` 标签发布正式版。两个 EXE 均须提供 SHA-256 摘要。请在草稿中上传并核对两个 EXE 和 SHA256SUMS.txt 后再公开发布。

安装器的 `--check` 参数会在上次使用的目录或 `--dir` 指定的目录实际安装或校验运行环境（带 `--import` 时复制旧数据），准备模型并用空白临时工作区启动自检，不创建快捷方式。独立测试时加上 `--isolated` 并用 `--dir` 指定尚不存在的新目录，避免复用原安装或修改上次安装路径。退出码 0 表示自检及模型准备完成，1 表示安装或自检失败。上面的修复命令请按实际下载的版本和文件名替换。
