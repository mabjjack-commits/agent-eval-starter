# Agent Eval Starter

[English](README.md) · MIT · Python 标准库 · 无需 API 密钥

夜间取车前，修车师傅把轮组从 JADE-8 换到了 AMBER-2。助手明明还能看到更正消息，却因为查到了旧记录，让人走错了柜子。**问题出在历史保留、检索，还是最终回答？** 这条流水线复现两张穿插出现的工单，逐题核对证据，并在分享前检查脱敏结果。

工单、邮箱和凭据均为虚构。适配器只执行确定性字符串规则，没有训练或调用任何模型。下列数字只适用于随附的七道合成题。

## 快速运行

在 macOS 或 Linux 项目根目录使用 Python 3.9 及以上版本。文件系统需支持硬链接，无需安装 Python 包。

```sh
python3 starter.py fetch
python3 starter.py run --out runs/demo
python3 starter.py replay runs/demo
```

只有 `fetch` 需要联网。可先审阅[依赖锁](tools.lock.json)与[下载代码](locked_tools.py)。要搬到离线机器，请连同核验过的隐藏目录 `.tools/` 一起复制。缺少依赖时会报错，运行和复跑都不会自动下载。

本地打开 `runs/demo/review/report.html`。表尾汇总了不同策略通过的题数。默认窗口保留最近两条同会话消息。

| 策略 | 历史 | 检索 | 合并证据 | 答案 | 相对基线的回退数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| recent，仅读取近期消息 | 5/7 | 1/7 | 5/7 | 5/7 | 基线 |
| latest，检索最新记录 | 5/7 | 7/7 | 7/7 | 7/7 | 0 |
| stale，错误地优先采用旧记录 | 5/7 | 4/7 | 6/7 | 4/7 | 2 |

新工单尚未分配柜子时，期望答案是 `NONE`，所需证据为空，所以基线没有检索也能通过该题的检索检查。另有两题的历史窗口漏掉了消息，最新记录检索补回了证据。

## 复现三个失败场景

以下命令应分别返回 1、1、4。每次运行都要指定**尚不存在的目录**。失败时不会生成 `review/`。

```sh
python3 starter.py run --out runs/leak --train fixtures/leaky.jsonl
python3 starter.py run --out runs/bug --candidate stale
python3 starter.py run --out runs/unsafe --rules fixtures/weak.json
```

1. 泄漏样本把同一工单的一道测试题混入训练集，触发一次文本完全相同和一次分组重叠。流水线在导出请求之前停止。
2. 查阅 `runs/bug/private/stale.json` 的 `corrected` 行。近期消息里已有 `a7`，检索却返回了禁止使用的 `a2`。合并证据检查通过，答案仍然错误。`rescheduled` 也发生了回退。虽然旧版检索还答对了一道基线没答对的题，逐题检查仍能发现这两处退步。
3. 弱规则漏掉了嵌套的观测记录。TraceSafe 能按规则成功执行，随后独立的字段和值检查会拦截结果。

| 退出码 | 含义 | 本地排查方向 |
| ---: | --- | --- |
| 0 | 运行通过或依赖安装完成 | 运行成功后人工检查 `review/` 内全部三个文件 |
| 1 | 数据泄漏、指标回退或候选版未达到要求 | 查看 `private/` 下已生成的 `audit.json`、`gate.json`、`comparison.json` |
| 2 | 输入错误、目标已存在、运行异常或复跑不一致 | 检查格式、大小、目录内容与 Python 版本 |
| 3 | 依赖缺失、被改动或下载失败 | 将原 `.tools/` 移到别处，从可信项目副本重新执行 `fetch` |
| 4 | 脱敏失败或脱敏结果不符合白名单 | 检查规则和已生成的 `private/redaction.json` |

## 各阶段如何连接

- [EvalSplit Guard](https://github.com/mabjjack-commits/evalsplit-guard/tree/70492620c1e3fb561ab83306f4631128ff7de40b) 直接提取测试套件里每道题的问题文本和会话分组，与参考训练集一起审计。相似文本使用字符三元组，默认阈值为 0.8。任一发现都会阻断后续运行。这里只审计问题和分组，无法覆盖对话全文、全部语义改写等泄漏。训练集仅用于审计。
- [Context Replay Lab](https://github.com/mabjjack-commits/context-replay-lab/tree/0c28fbbc415059a2df273f2f2790b7df2cb16e55) 导出截至各题为止的消息和问题，去除标签。[适配器](adapter.py) 先按会话隔离，再返回历史、检索命中和答案。上游工具通过请求 ID 绑定观测，分别核对历史、检索所需及禁止证据、合并覆盖与会话隔离、去除首尾空白并忽略大小写的答案。基线和候选版在同一套题上逐项对比。四项指标都不能出现回退，候选版的检索、合并证据、答案还必须全部通过，未知状态也会阻断这三项检查。
- [TraceSafe](https://github.com/mabjjack-commits/trace-safe-cli/tree/5dbef63436e85378302c10f878cdc0f83102c218) 对每题每策略的一条原始轨迹先预检再脱敏。内置规则遮盖消息、问题、邮箱和授权字段，自定义路径遮盖会话和观测，字面量规则遮盖派单备注。逐条比对时只允许序号、策略、四种状态以及七个固定遮盖值。全部一致才生成候选分享目录。

**请将 `private/` 和 `manifest.json` 留在本地。** 其中有输入副本、原始轨迹或可能识别输入的哈希。即使名称带有 masked，`private/masked.jsonl` 也可能保留未通过检查的内容。分享前只审阅 `review/` 中的 `report.html`、`summary.json` 和 `traces.jsonl`。本工具不上传结果。规则无法保证匿名，请仅使用合成数据，将结果放在已忽略的 `runs/` 下，自定义输入也请放在版本控制之外。

## 改一道题

```sh
python3 starter.py run --out runs/short --window 0
python3 starter.py run --out runs/custom --suite fixtures/repair.json --train fixtures/train.jsonl
python3 -m unittest discover -s tests -v
```

- [训练数据](fixtures/train.jsonl) 每行一个 JSON 对象，仅含 `id`、`group`、`text`。行 ID 与测试题 ID 不能重复。[测试套件](fixtures/repair.json) 是按时间排序的消息和测试题组成的数组。必需和禁止证据都要引用同会话之前的消息。可以复制套件，仅把第一题的期望答案改为 `WRONG`，再用 `--suite` 指向副本。两版都答错、回退数为零时，绝对通过标准仍会拦截该结果。
- 新事实使用助手消息，格式为 `Pickup locker = AMBER-2` 或 `Collection time = 20:10`，值可含英文字母、数字、冒号和连字符。问题需要包含相应英文字段名。适配器按柜号、时间的顺序回答，缺失值为 `NONE`。`--window` 取值为 0 至 512。替换本地策略时编辑 `respond`，保留 `request_id` 和 `probe`，返回实际保留、检索到的消息 ID 和答案字符串。输入文件不能指定执行命令。
- 每个输入文件最多 512 KiB，套件最多 512 个事件，含 1 至 64 道题。导出的请求最多 2 MiB。上游还限制脱敏规则为 64 KiB、轨迹为 8 MiB。请使用 UTF-8 JSON。输入异常时可能留下不完整的本地目录。

## 复跑与依赖

`replay` 先核对已有文件，再从保存的输入副本在临时目录复跑，最后逐字节比较清单。清单记录源代码和产物的 SHA-256、上游提交、参数及完整 Python 版本。复现成功会返回**原退出码**，包括 1 或 4。新增文件、修改代码或更换运行时都可能让检查失败。清单没有签名，仅用于检查漂移，请只复跑自己可信的本地结果。

`fetch` 仅从 GitHub codeload 拉取三个指定提交，逐文件核验 SHA-256 后保留列出的常规源码文件和原许可证，不执行归档中的安装脚本。运行时只把校验通过的文件复制到临时目录，再用隔离的 Python 调用三个上游命令行工具。请先确认本地项目代码和依赖锁可信。[第三方声明](THIRD_PARTY.md) 收录全部 MIT 版权信息。

[持续集成配置](.github/workflows/ci.yml) 仅在公开仓库的标准 Ubuntu 运行器上执行，包含显式拉取、示例运行、复跑校验和自动测试，不上传产物。
