# 将声帧工具接入 MCP 客户端

[首页](../README.md) · [安装说明](usage.md#install) · [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)

你可以让支持 MCP 的客户端帮你查找候选、查看复听意见，或提出操作请求。客户端启动一个本机 Python 子进程，双方通过标准输入输出（stdio）传递消息。服务不监听网络端口，不需要把 API Key 写进客户端配置。

## 第一次使用，先看两段模拟候选

在仓库根目录进入虚拟环境，安装可选依赖。

```sh
python -m pip install -e ".[mcp]"
python -c "import sys; print(sys.executable)"
```

把上一行得到的 Python 绝对路径填到客户端的 `command`。以下是常见的 JSON 配置示例。Windows 路径可用正斜杠。将这一项合并到已有配置中，保留其他服务。

```json
{
  "mcpServers": {
    "songcut-agent": {
      "command": "C:/path/to/songcut-agent/.venv/Scripts/python.exe",
      "args": ["-I", "-B", "-X", "utf8", "-m", "songcut_agent.mcp_server", "--demo"]
    }
  }
}
```

重载客户端后，试着说「用声帧列出录播，只看有疑点的片段，告诉我原编号和起止秒数」。演示录播 ID 是 `demo`，第二段在第 75 秒至第 125 秒。演示使用临时数据，退出后清空。直接在命令行启动服务会等待客户端输入。可以运行 `songcut-mcp --help` 查看参数。

## 选择数据来源和权限

| 启动参数 | 数据来源 | 工具数量 |
| --- | --- | --- |
| `--demo` | 临时演示项目 | 3 个查询工具 |
| `--agent` | 安装目录内的 `projects`，未安装时使用 `%LOCALAPPDATA%/SongcutAgent` | 3 个查询工具 |
| `--studio` | 旧版桌面工作区 `%LOCALAPPDATA%/SongcutStudio` | 3 个查询工具 |
| `--workspace 绝对目录` | 指定包含 `studio.db` 的声帧工作区，传目录而非数据库文件名 | 3 个查询工具 |
| `--agent --requests`、`--studio --requests` 或 `--workspace 绝对目录 --requests` | 同上，另外允许提交、查询和撤回请求 | 6 个工具 |

双击 `Songcut.cmd` 启动过开源桌面版后，客户端可使用项目中 `.venv/Scripts/songcut-mcp.exe` 和参数 `["--agent","--requests"]`。同时使用源码版与安装版时，`--agent` 优先连接安装版。用 `--workspace` 可以明确指定包含 `studio.db` 的目录。只选择一种数据来源。使用真实工作区需要已初始化的声帧桌面版，开源命令行示例生成的工作流检查点和 `studio.db` 用途不同。若客户端没有传入 `LOCALAPPDATA`，使用 `--workspace`。请求模式还需要带有 MCP 确认入口的声帧 Agent 桌面端来执行操作。

**数据范围**　只将真实工作区连接给可信客户端。查询结果会返回项目名（未命名的录播用文件名去扩展名）、歌曲、原唱、状态、时间和复听标签等，客户端可能把这些结果发送给自己的模型。项目库以只读方式打开，工具不返回源文件路径字段、字幕正文、聊天记录、账号设置或音视频文件。工具参数不接受文件路径、脚本、模型指令或批准标志。

## 六个工具

| 工具 | 参数及作用 |
| --- | --- |
| `songcut_list_projects` | 按最近保存顺序列出项目。`kind` 支持 `all / recording / clip / product` |
| `songcut_get_project` | 用 `project_id` 查询状态、关联单曲数和 `revision` |
| `songcut_list_candidates` | 用录播 `project_id` 查询原编号、毫秒区间、已建单曲 ID 和复听定位。`view` 支持 `all / priority / unverified / attention / reviewed / clean`。`skip_existing=true` 跳过已建片段 |
| `songcut_request` | 传 `project_id`、`revision`、`action` 和适用的 `numbers`。返回 `request_id` 和状态 |
| `songcut_request_status` | 传 `request_id` 查状态，完成后重新获取项目和候选 |
| `songcut_cancel_request` | 传 `request_id` 撤回尚未确认的请求。执行中请在桌面端停止 |

两个列表工具均支持 `offset` 和 `limit`。偏移量从 0 开始，默认每页 30 项，最多 100 项。编号从 1 开始，筛选和翻页不会改变原编号。`unverified` 只说明歌名缺乏可靠证据，实际复核还会跳过手改和受保护的片段。`clean` 仅显示复听后无疑点的候选。`review.cue_ms` 是相对整场录播起点的绝对毫秒数。

## 从查询到确认

1. 调用 `songcut_list_projects` 找到录播，再调用 `songcut_list_candidates`。从同一次返回中取得项目 ID、版本、原编号。
2. 让用户选择候选。若选第 2 和第 5 段，调用 `songcut_request` 时传入如下参数，替换为真实 ID 和版本。

```json
{"project_id":"录播ID","revision":"查询得到的版本","action":"build","numbers":[2,5]}
```

3. 在声帧 Agent 左侧点「MCP 待确认」，核对项目和编号。确认后执行，取消会拒绝当前请求。涉及联网和费用的操作保留各自的确认步骤。
4. 用 `songcut_request_status` 查询结果。项目变化时重新读取，避免把昨天的编号套到今天的候选上。

| 项目 | 可申请的操作 |
| --- | --- |
| 录播 | `local_scan` 本地分段、`scan` 综合选曲、`retry_titles` 复核待定歌名、`listen` 复听、`build` 建单曲项目 |
| 单曲 | `sample` 制作小样、`export` 导出正片、`check` 投稿预检 |
| 已有成品 | `check` 投稿预检 |

`listen` 必须指定 1–10 段，`build` 必须指定 1–50 段，其他操作省略 `numbers`。不接受重复、越界或已经建过项目的区间。MCP 不开放上传、最终发布、删除、任意命令执行或覆盖已有成片。

## 等待和异常

- `pending` 正在等人确认，`running` 已开始，`completed` 已完成该操作。复核完成不保证所有歌名都已确认。
- `declined` 表示桌面拒绝，`cancelled` 表示客户端撤回，`expired` 表示等待超过 30 分钟，`stale` 表示项目已变化或请求失效。
- `not_completed`、`failed` 或 `unknown` 时，先在声帧查看进度和已经保存的结果。中断后不会自动重试收费操作。创建超过 24 小时仍显示执行中的记录，查询时会返回 `unknown`。
- 请求保存在工作区的 `songcut-requests.sqlite`，同时最多 20 条待确认请求。相同的待确认请求会返回同一 ID。提交新请求时清理超过 7 天的历史记录。
