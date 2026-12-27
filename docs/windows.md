# Windows 安装与更新

[下载 Windows 版](https://github.com/wadxad/songcut-agent/releases/latest) · [桌面使用指南](desktop.md) · [返回项目首页](../README.md)

## 第一次使用

在最新版发布页的 **Assets** 中任选一个安装包。GitHub 自动生成的 `Source code` 是给开发者的源码。

| 安装包后缀 | 下载大小 | 安装时的网络要求 |
| --- | --- | --- |
| `win-x64-Offline.exe` | 约 448 MB | 无需联网。内置运行组件、INA 分段模型与 CED-Small，可用 U 盘带到另一台电脑。 |
| `win-x64-Online.exe` | 约 13 MB | 首次安装需联网下载约 435 MB，适合能稳定访问外部组件源的电脑。 |

1. 两版功能相同。建议在系统盘预留至少 3 GB，另给录播和导出文件留足空间。
2. 双击 EXE，选择是否创建桌面快捷方式，点击「安装并启动」。安装器自带独立的 64 位 Python，不改系统 PATH。支持 Windows 10 / 11 x64，使用系统的 .NET Framework 4.8。
3. 等待组件校验、安装和自检完成，工作台会自动打开。
4. 以后双击桌面上的 **Songcut Agent** 或同一个 EXE 即可启动。模型准备完成后，「本地分段」「精修分段」和原画导出可离线使用。点击「导入录播」，发送「主播：示例歌手」，换成自己的名称，然后发送「本地分段」。

本地流程不需要 API Key。可按需在左下角「模型与路径设置」填入自己的密钥。联机识曲、模型复听、生图和投稿需要网络，第三方服务费用由使用者自行承担。安装器不包含账号、API Key、Chrome、CUDA、Whisper 或 Demucs。可直接导入已有 SRT。需要额外转写环境的用户请参考[桌面指南](desktop.md#本地模型和不同电脑)。

## 下载与校验

程序未作 Windows 代码签名。请核对仓库和文件来源。发布页另附 `SHA256SUMS.txt`。在下载目录打开 PowerShell，计算安装器的 SHA-256，与校验文件中的值比较。若不一致，请停止使用该文件。

```powershell
Get-FileHash -Algorithm SHA256 .\Songcut-Agent-*-win-x64-*.exe
```

在线安装器从 PyPI 文件服务下载固定版本的 Windows 包，失败时尝试清华大学 PyPI 镜像。两版都按[依赖清单](../packaging/windows/wheels.lock)核对大小和 SHA-256。音乐分段模型来自 GitHub Releases，CED-Small 来自 Hugging Face。按需联网识曲时才会从 npm 下载指纹编码器。

## 排错与修复

- **下载中断**　重新打开 EXE，点击「安装并启动」。安装器会复用已校验的完整文件，损坏或未完成的包会重新下载。请检查以上站点的网络连通性和系统盘空间。
- **模型下载失败**　可以先手动填写起止时间剪辑。网络恢复后关闭桌面版，在安装器所在目录打开 PowerShell，运行下方第一条命令并点击启动按钮。
- **工作台启动失败**　先关闭工作台，再运行第二条命令，点击「修复并启动」。修复会重新准备依赖。建议保留创建快捷方式的勾选，让桌面入口指向新环境。
- **排查安装日志**　在资源管理器地址栏输入 `%LOCALAPPDATA%\SongcutAgent`，打开 `setup.log`。对外反馈前请遮盖用户名、目录等个人信息。

```powershell
.\Songcut-Agent-1.1.0-win-x64-Online.exe --models
.\Songcut-Agent-1.1.0-win-x64-Offline.exe --repair
```

## 数据、更新与卸载

- **在线更新**　结束当前任务，点击左下角「检查更新」。仅在点击后查询 GitHub 最新稳定版。选择安装包并确认，下载到 `%LOCALAPPDATA%\SongcutAgent\updates`。如 GitHub API 暂时不可用，程序会读取本仓库最新正式版的跳转地址与 SHA256SUMS.txt，并按下载响应提供的大小进行检查。文件大小和 SHA-256 校验通过后，才会询问是否关闭工作台并打开安装器。选择「否」可留待稍后安装。
- **离线更新**　在联网电脑下载新版 Offline.exe 和校验文件，复制到目标电脑，核对后关闭旧版，运行新版安装器。两种更新方式都建议勾选「创建桌面快捷方式」，然后点击「安装并启动」。新旧版本分开安装，公用开源桌面版的项目和本机设置。旧安装包仍会打开旧版，请从更新后的快捷方式启动。重要项目建议先备份。
- 运行环境位于 `%LOCALAPPDATA%\SongcutAgent\runtime`。下载缓存位于同级 `downloads` 目录。安装器不会替换系统 Python 或写入系统环境变量。
- 只想移除软件时，关闭程序后可以移除快捷方式、安装器、`runtime`、`updates` 和 `downloads`。请保留它们的父目录，里面还有项目、聊天、密钥和登录资料。`%LOCALAPPDATA%\SongcutStudio\models` 中的模型缓存可能同时供源码版使用。
- 需要 MCP 时，从桌面快捷方式的属性查看所在目录，客户端命令使用同目录的 `python.exe`，参数为 `["-I","-B","-X","utf8","-m","songcut_agent.mcp_server","--agent","--requests"]`。更新后如目录变化，记得更新客户端命令。

## 给维护者

在 Windows x64 上使用已装好桌面开发依赖的 Python 3.12，确保有 .NET Framework 4.8 的 C# 编译器。构建脚本只从 Git 跟踪的桌面和核心文件中选择 Python 源码和指定 SVG。它从官方来源下载并按固定摘要校验 CPython 嵌入包与 pip，保留相关许可文件。输出位于 `dist`。请勿把开发机的虚拟环境和配置作为发布资产。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 packaging\windows\build.py
```

构建时同步更新 pyproject.toml 和 src/songcut_desktop/__init__.py 的版本。脚本准备离线依赖与两个模型，输出两个 EXE 和 SHA256SUMS.txt。保留脚本生成的文件名，使用 `v主版本.次版本.补丁号` 标签发布正式版。两个 EXE 均须提供 SHA-256 摘要。请在草稿中上传并核对两个 EXE 和 SHA256SUMS.txt 后再公开发布。

安装器的 `--check` 参数会在当前用户目录安装或校验运行环境，准备模型并用空白临时工作区启动自检，不创建快捷方式。退出码 0 表示自检及模型准备完成，1 表示安装或自检失败，2 表示存在未准备好的模型。上面的修复命令请按实际下载的版本和文件名替换，在线版和离线版均支持这两个参数。
