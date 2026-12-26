# 第一次学 Agent，先让程序等你选歌

[返回首页](../README.md) · [使用手册](usage.md) · [练习源码](../examples/first_workflow.py)

一场录播里有三首歌。你只想剪第一首和第三首，但现在没空听完。关掉程序，明天回来输入「选第 1、3 首」，程序还记得昨天的歌单吗？

这篇教程带你亲手试一次。**不用准备视频，不用注册模型账号，也不用先学会 Python。** 先跑通练习，再看文末的几行代码。

## 1. 先看这张歌单

想象你刚看完一段 60 秒的录播，手动记下了三个片段。

| 你看到的编号 | 在原视频里的位置 | 程序记录的起止毫秒 |
| :---: | --- | --- |
| 1 | 第 0 秒到第 10 秒 | `(0, 10000)` |
| 2 | 第 20 秒到第 30 秒 | `(20000, 30000)` |
| 3 | 第 40 秒到第 60 秒 | `(40000, 60000)` |

在这个例子里，**你决定剪哪首，Agent 记住现在该做什么，剪辑工具负责处理视频**。练习用上表代替识曲工具，用打印清单代替实际剪辑。

```mermaid
flowchart TD
    A["scan · 取得三个时间段"] --> B["select · 等你选歌"]
    B --> C{"收到的编号都在歌单里吗？"}
    C -->|没有或有误| B
    C -->|选 1、3| D["build · 整理选中的两个片段"]
    D --> E["created · 清单已完成"]
```

图中的每个工作步骤叫作**节点**，箭头表示下一步能去哪里。这套规则由 LangGraph 执行。本例用固定规则理解选歌指令，所以不需要大语言模型。

## 2. 第一次运行，故意停在一半

先按[使用手册的安装步骤](usage.md#install)装好项目。以下命令在仓库根目录执行，那里能看到 `pyproject.toml` 和 `examples` 文件夹。

每组命令只运行与你系统相符的一行。如果你用 Windows，选 PowerShell 那一行。命令中 `.venv` 后面的路径指向刚才安装好依赖的 Python。

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe examples/first_workflow.py
```

**macOS / Linux**

```sh
.venv/bin/python examples/first_workflow.py
```

你会看到这几行。

```text
select | 等你选歌
  1  0 秒到 10 秒
  2  20 秒到 30 秒
  3  40 秒到 60 秒
进度已保存在 lesson.sqlite。下次运行时加上 --pick "选第 1、3 首"。
```

此时命令已经结束，屏幕又出现了可输入命令的提示符。**现在可以关掉终端。** 仓库根目录多了一个 `lesson.sqlite` 文件，里面存着练习编号、候选区间和当前进度。请保留它。

## 3. 第二次运行，接着选歌

重新在同一个仓库根目录打开终端。先试着选第 4 首，看看程序会不会把它当成第 3 首。

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe examples/first_workflow.py --pick "选第4首"
```

**macOS / Linux**

```sh
.venv/bin/python examples/first_workflow.py --pick "选第4首"
```

只有三首，所以你会看到「进度仍停在 select」。换成有效编号再试。

**Windows PowerShell**

```powershell
.\.venv\Scripts\python.exe examples/first_workflow.py --pick "选第 1、3 首"
```

**macOS / Linux**

```sh
.venv/bin/python examples/first_workflow.py --pick "选第 1、3 首"
```

这次请看末尾的三行。

```text
build | 选中的毫秒区间 [(0, 10000), (40000, 60000)]
created | 本轮已完成，选中的编号为 1 3
这是模拟练习，没有导出视频。换一个 --session 名称可以再练一次。
```

核对一下，中间那段 `(20000, 30000)` 没有出现在清单里。再运行一次同样的命令，只会显示本轮结果，不会再执行一次 `build`。

> **想重新选？** 在第一次和第二次的命令末尾都加上 `--session lesson-2`。新练习和旧练习共用一个数据库，各自保留进度。若第二次又回到新歌单，请检查两次运行的文件夹和练习编号是否相同。

## 4. 刚才发生了什么

| 术语 | 在这个练习里怎么理解 |
| --- | --- |
| 工作流 | 按顺序取得候选、等待选择、整理清单、结束 |
| 状态 | 已经知道的内容，例如三段时间、你选的编号、是否已完成 |
| 线程 ID | 用来找回这一轮练习的名字，默认值是 `lesson-1` |
| 检查点 | 每次推进后存下的进度版本。程序可以据此认出过期的答复 |
| 中断与恢复 | 程序在 `select` 等待你，再拿着你的选择继续 |
| 工具 | 执行具体工作的一段程序，例如负责转码的 FFmpeg |

打开[练习源码](../examples/first_workflow.py)。初学时只需要找到下面四处，代码片段用于对照阅读。

**① 找回练习。** `agent.current(args.session)` 先查这轮有没有进度。查不到时，`agent.start(args.session, "projects")` 才开始一轮新任务。这里的 `projects` 允许多选。

**② 交给 Agent 一张歌单。** `agent.resume(step, [(0, 10000), ...])` 把三个区间交给当前步骤。返回的新 `step.action` 是 `select`，表示接下来要等人选择。

**③ 把一句话变成编号。** `parse_selection("选第 1、3 首")` 得到 `[1, 3]`。解析器负责读懂写法，工作流会检查这些编号在当前歌单里是否有效。换成「不要选第 1 首」不会触发选歌。

**④ 整理片段并报告完成。** `step.intervals[n - 1]` 按编号取片段。Python 从 0 开始数，所以用户说的第 1 首对应位置 0，第 3 首对应位置 2。清单整理好后，`agent.resume(step, True)` 才把流程推进到 `created`。

## 5. 为什么还要人确认

刚才走的是建项目流程 `projects`。另一条流程 `produce` 每次处理一首歌。已有成片会跳过导出，补齐资料并通过预检后，流程停在 `confirm_upload`。

- 用户拒绝，流程以 `declined` 结束。
- 用户同意，工作流请接入它的应用执行 `upload_draft`。应用报告成功后进入 `review`，留给用户复核。

核心包只记录这些决定。实际识曲、上传和网页操作需要接入相应工具。**跑完本教程不会访问投稿账号，也不会发布视频。**

## 6. 给自己出三道题

1. 将第二轮选择改成 `"选第 2、2 首"`，清单里有几段？
2. 第 3 首的终点是 60 秒，为什么成片只有 20 秒？
3. 如果导出工具报错了，还应该向工作流报告 `True` 吗？

<details>
<summary>展开看答案</summary>

1. 一段。相同编号会去重。已完成的练习需要换一个新的 `--session` 再试。
2. 片段从第 40 秒开始，时长是 60 − 40 = 20 秒。
3. 不应该。保留当前步骤，先检查错误和已有输出，成功后再回报。涉及上传时也要先检查原稿件，避免重复操作。

</details>

**下一步**　想看到真实的 MKV 文件，可以跟着[使用手册剪第一段视频](usage.md#cut)。想进一步读源码，建议从[命令行入口](../src/songcut_agent/__main__.py)开始，再看[选歌解析](../src/songcut_agent/selection.py)、[工作流](../src/songcut_agent/workflow.py)和[剪辑工具](../src/songcut_agent/media.py)。

<a id="planner"></a>
## 7. 给 Agent 同一个目标，试两种结果

你说「复核没把握的歌名，跳过已建项目，然后让我选」。程序还不知道有几首需要复核。它可以先看扫描结果，再决定要不要调用识曲工具。这个反复做决定、执行、看结果的过程，就是 **Agent Loop**。

安装后在仓库根目录运行[这个练习](../examples/plan_songs.py)。

```powershell
.\.venv\Scripts\python.exe examples/plan_songs.py
```

macOS 或 Linux 使用 `.venv/bin/python examples/plan_songs.py`。程序会连续模拟两次，最后打印选歌提示后退出，无需输入编号。

| 扫描返回了什么 | 下一步 | 什么时候停 |
| --- | --- | --- |
| 有 2 段待核 | 调用 `retry_titles`，跳过已建项目 | 复核后请你试听 |
| 有 0 段待核 | 直接请你试听 | 立即停下 |

打开练习源码，找到 `run(2)`，把 2 改成 0 再运行。两次结果现在应该一样了。试着找到 `decide` 的判断条件，看看它读的是哪一次工具结果。

练习用几行规则代替模型，扫描和复核都用模拟数字。接入模型时，模型负责提出下一步，应用负责检查能不能做、征求必要的确认、执行工具并返回结果。比如你点了取消，应用就结束规划。想了解传给模型的内容，可以看[接口用法](usage.md#planner)。
