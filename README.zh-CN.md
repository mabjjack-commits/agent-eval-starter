# Agent Eval Starter

**一份可复验的集成教程。** 用合成任务串起数据划分检查、回放、评分和分享前复核。各项可选练习分别演示一种故障。分数只描述脚本行为，不能衡量真实模型能力。

[English](README.md) · MIT · Python 标准库 · 无需 API 密钥

夜间取车前，修车师傅把轮组从 JADE-8 换到了 AMBER-2。助手明明还能看到更正消息，却因为查到了旧记录，让人走错了柜子。**问题出在历史保留、检索，还是最终回答？** 这条流水线复现两张穿插出现的工单，逐题核对证据，并在分享前检查脱敏结果。

工单、邮箱和凭据均为虚构。适配器只执行确定性字符串规则，没有训练或调用任何模型。文中数字只适用于随附的合成练习。

**从原版升级时**，请使用新的项目目录或先移开旧缓存。[依赖锁](tools.lock.json) 固定三个经过验证的提交。默认仍运行原有七题，连续轨迹和划分修复需显式启用。建议保留旧版目录，供复跑旧清单使用。

## 快速运行

在 macOS 或 Linux 项目根目录使用 Python 3.9 及以上版本。文件系统需支持硬链接，无需安装 Python 包。

```sh
python3 starter.py fetch
python3 starter.py run --out runs/demo
python3 starter.py replay runs/demo
```

只有 `fetch` 需要联网。可先审阅[生效的依赖锁](tools.lock.json)与[下载代码](locked_tools.py)。要搬到离线机器，请连同核验过的隐藏目录 `.tools/` 一起复制。缺少依赖时会报错，运行和复跑都不会自动下载。

本地打开 `runs/demo/review/report.html`。表尾汇总了不同策略通过的题数。默认窗口保留最近两条同会话消息。

| 策略 | 历史 | 检索 | 合并证据 | 答案 | 相对基线的回退数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| recent，仅读取近期消息 | 5/7 | 1/7 | 5/7 | 5/7 | 基线 |
| latest，检索最新记录 | 5/7 | 7/7 | 7/7 | 7/7 | 0 |
| stale，错误地优先采用旧记录 | 5/7 | 4/7 | 6/7 | 4/7 | 2 |

新工单尚未分配柜子时，期望答案是 `NONE`，所需证据为空，所以基线没有检索也能通过该题的检索检查。另有两题的历史窗口漏掉了消息，最新记录检索补回了证据。

## 七个工具能一起升级吗？

**原版消费端会阻断这组升级。** 教程通过只证明默认锁所覆盖的组合通过。Paired 新旧 CLI 对同一批 45 对答案的计算结果一致，正反两个方向的判定也一致。差异出在 `tool_version` 从 `0.2.0` 变为 `0.3.0`。现有[配对练习](paired_demo.py)明确要求 `0.2.0`，因此拒绝新报告。历史运行请继续使用原锁和原解释器复验。

先检查[候选锁](candidate.lock.json)、[MIT 许可](THIRD_PARTY.md)和[比较入口](upgrade_check.py)。使用可信、可写的项目目录，保留原合成样例。只有第一条命令联网。遇错即停的环境请分开运行后两条。

```sh
python3 upgrade_check.py fetch
python3 upgrade_check.py check
python3 upgrade_check.py check --json
```

专用下载命令把两组固定提交分别放进 `.upgrade-cache/{baseline,candidate}`。发起请求前先核对五份锁的摘要，再按 SHA-256 校验所需源码和原始 MIT 许可。七份许可在两组中逐字节相同。已有缓存只核验，不修补。若损坏，请先移走该独立缓存再拉取。此入口不跟踪 HEAD，不改四份默认锁，不使用默认缓存，不读取旧运行目录，也不会把候选产物写入历史清单。

| 工具 | 默认 → 候选 | 两侧固定检查及预期退出码 | 契约判定 |
|---|---|---|---|
| Context Replay | `e10507f → e197bf5` | 评分 0，最新策略对比 0，过期策略对比 1 | 兼容 |
| EvalSplit | `aac2d86 → 3b4c086` | 正常 0，划分泄漏 1 | 兼容 |
| TraceSafe | `d9689f8 → af5d968` | 规范指标 0，额外空格 5 | 兼容 |
| Paired | `7396a1c → d4932fd` | 正向 0，反向 1 | **版本不兼容** |
| Tool Contract | `ce095d6 → 01b665c` | 合法 0，参数违规 1 | 兼容 |
| Stateful | `6cc644d → 84632af` | 调拨一次 0，重复生效 1 | 兼容 |
| Judge | `e567153 → e567153` | 完整 0，严格拒绝缺评 2 | 同版本对照 |

每次离线检查都会重新校验，只把锁内文件复制到一次性工作目录。15 组 CLI 对照使用同一批由默认组合生成的输入。同时让教程现有代码分别使用两组工具跑 10 个案例，覆盖连续反馈、独立划分修复和允许丢弃缺评项的练习。9 个案例的退出码和判定摘要一致。配对练习在产生判定前拒绝了报告，该处退出码记为 `null`，与上游 CLI 的真实退出码分开记录。

- 退出 **0** 需要所测契约和判定均一致。退出 **1** 表示阻断不兼容的组合，本次候选即为此结果。退出 **2** 表示用法无效或未能核验，例如缺缓存、摘要不符、超时或基线失败。预检失败时全部标为未测。下载成功只表示文件通过核验。
- `starter-upgrade/v1` JSON 提供完整提交号、源码清单摘要、许可哈希、逐例退出码、选定的格式与结果字段，以及按检查顺序发现的首个差异。数组、对象和练习判定以键名排序的紧凑 JSON 计算 SHA-256。未使用字段、排版、其他子命令、任意混搭版本和真实模型能力均不在覆盖范围内。
- 专用下载后运行 `python3 -m unittest discover -s tests -p test_upgrade.py -v`。可选[手动工作流](.github/workflows/upgrade-check.yml)保留真实退出码，因此检查器测试通过后，此候选仍会让升级工作流失败。常规 CI 不下载候选。后续更换候选需要复核锁、摘要和预期结果，再重新实测。请勿修改历史清单绕过版本检查。

### 只迁移配对练习的消费端

要判断这个差异是否可以单独适配，请在上面的专用下载完成后运行[独立迁移示例](paired_migration.py)。沿用原案例的 15 个会话组、45 对二元答案和固定种子。它只接受候选锁中的 Paired `d4932fd`（0.3.0）和整数 `schema_version = 1`，以 `7396a1c`（0.2.0）为对照。两次调用都使用隔离缓存。无需安装默认工具。

```sh
mkdir -p .work
(set -C; python3 paired_migration.py run > .work/migration.json) &&
  python3 paired_migration.py verify .work/migration.json
```

请使用新文件名。上例用 shell 的 `set -C` 防止重定向覆盖已有报告。失败时可能留下空文件，请换一个新文件名再试。程序只向标准输出写新报告，不改旧运行。

- 查看 `legacy.exit` 和 `adapted.exit`，预期分别为 **1** 和 **0**。旧入口仍拒绝这个版本。新入口在临时目录重跑原矩阵，要求其余证据一致，再直接读取 0.3.0 报告。它保留真实版本号，核对正反两向的进程退出码、完整字段、嵌套类型、统计表、分组区间、门槛和警告。还会在同一套输入上重跑逐题检查和严格分享检查。
- `adapted.paired.forward` 的通过率差为 +10/45，反向为 −10/45。反向触发门槛，`adapted.probe_exits["paired-eval-stats/reversed"]` 应为 **1**。负例仍须失败。适配通过只表示这些合成案例满足预期，是否调整默认锁由维护者另行决定。
- `starter-paired-migration/v1` 报告记录解释器版本、源码和锁的 SHA-256、两组完整提交号及前后判定。用相同环境运行 `verify` 会重新计算并逐字节比较，不能用 `starter.py replay` 替代。退出 **1** 表示迁移不兼容，**2** 表示参数、缓存、环境或材料无法核验。报告未签名，不能证明执行者身份。原来的手动升级工作流仍测试未适配的组合。

## 一次验收多份运行结果

准备提交修车工单的改动时，最新策略通过了，旧策略出现回退，还有一份报告被编辑过。原有 `replay` 每次只检查一个目录。[批量验收入口](review_runs.py)逐一复跑**明确列出的目录**，全部核验通过才放行。原运行程序和源码哈希未改动，可以直接验收 [b3ac71f](https://github.com/mabjjack-commits/agent-eval-starter/tree/b3ac71f013a69fa49b9e857a95d3d070986f430a) 生成的清单。

拉取基础依赖后，在项目根目录分别运行下列命令。请用全新的目录名。第三条创建一次性副本，只改动副本。若副本目录已存在，复制会先报错。

```sh
python3 starter.py run --out runs/ok
python3 starter.py run --candidate stale --out runs/regressed
python3 -c "import shutil; shutil.copytree('runs/ok', 'runs/edited'); open('runs/edited/private/report.md', 'a').write('edited')"
python3 review_runs.py runs/ok runs/regressed runs/edited
python3 review_runs.py --json runs/ok runs/regressed runs/edited
```

第二条故意触发回退，退出 **1**。遇错即停的环境请分开执行。两条验收命令均退出 **2**。行号从 1 开始，与输入顺序一致。

| 序号 | 状态 | 原退出码 | 证据 |
| ---: | --- | ---: | --- |
| 1 | `verified-pass` | 0 | 全部必需检查通过 |
| 2 | `verified-fail` | 1 | 复现了评分回退 |
| 3 | `unverifiable` | null | 保存的文件与清单不符，无法确认原结论 |

- **退出 0** 要求至少有一份结果，且全部核验通过。**退出 1** 表示全部可复现，但至少一项检查失败。实际复现的脱敏失败在该行保留原退出码 4。存在任何无法核验的结果或请求无效时，优先**退出 2**。严格分享文件被改动也可能使单次复跑返回 4，因此批量验收还要求逐字节复跑成功的确切回执、原退出码和实际判定一致。
- `--json` 输出一个 `review-runs/v1` 对象，包含 `accepted`、`exit`、`counts`、`runs` 和 `error`。默认只验收传入的目录。要检查是否漏跑，请使用[必测清单](#在-ci-中核对必测项)。无法核验的行不会沿用清单自报的模式、策略、退出码或判定。`dependency` 表示所需锁或缓存未通过检查，`inventory-mismatch` 和 `replay-mismatch` 表示材料或复现不一致。请先核对原始版本、解释器和可信文件。
- 普通、连续轨迹、配对、库存和评审模式可以混用。逐行检查所需依赖，不自动下载。只向标准输出写序号、固定标签与计数。若需保存，请写到运行目录之外。验收通过不代表可以公开原始数据。
- 仅接受 **1 至 8 个**不同且互不嵌套的实际目录。单个目录参数最多 4096 个字符，绝对路径最多 128 个组成部分。路径请避开 `..` 与符号链接（包括父目录），材料不允许硬链接或特殊文件。以短横线开头的路径请放在 `--` 后面。macOS 上请使用 `/tmp` 等系统别名对应的实际路径。程序先读清单，每份限 128 个条目、两层子目录，清单最多 512 KiB，单文件最多 16 MiB，合计最多 32 MiB。每份复跑子进程限时 90 秒。
- 验收在系统 `/tmp` 下的私有临时副本中复跑，随后再次核对原目录，不改写原报告。请仅使用稳定、可信的本地合成材料。并发改写可能逃过检查。清单没有签名，无法证明执行者身份、副本相互独立或真实模型能力。

### 在 CI 中核对必测项

两次普通运行可以全部通过，却漏掉严格分享测试。加上 `--require FILE`，验收程序会在核验每份证据后，按**指定顺序**逐项比对。[本项目的工作流](.github/workflows/ci.yml)使用[已固定的五项清单](ci/required-runs.json)。下面的两项示例只需拉取默认依赖。

**在可信基线上执行一次**，检查两份合成示例并导出草稿。请先确认退出码为 0 再保留文件。只有各项均可复验、通过且互不重复时才会输出草稿。请单独使用 `--emit-requirements`，它与 `--require` 或 `--json` 互斥。失败时标准输出为空，诊断写入标准错误。

```sh
python3 starter.py run --out runs/reference
python3 starter.py run --strict-share --out runs/reference-strict
(set -C; python3 review_runs.py --emit-requirements runs/reference runs/reference-strict > runs/required.json)
```

**构建时**，使用已独立审核的清单。请对验收程序和清单的改动分别把关。如果从待验收的结果临时生成清单，漏跑的练习也会从要求中消失。

```sh
python3 starter.py run --out runs/build
python3 starter.py run --strict-share --out runs/build-strict
python3 review_runs.py --json --require runs/required.json runs/build runs/build-strict
```

- **退出 0** 要求所有检查通过且逐项匹配。自动化请同时检查进程退出码与 `accepted`，仅统计通过行数会漏掉配置错误。
- **退出 1** 表示复现了失败，或必测项不匹配。试着交换最后两个目录，两行仍为 `verified-pass`，但各行的 `requirement` 都会显示 `settings-mismatch`。每行按模式、策略或案例、配置、输入的顺序报告首个差异。即使清单匹配，原检查失败仍会阻断。
- **退出 2** 优先表示材料无法核验或请求无效。省略最后一个目录，程序会在复跑前报告 `run-count-mismatch`。清单无法读取或格式有误时返回 `invalid-requirements`。

`required-runs/v1` 包含 1 至 8 个不重复的条目，保留确切配置（配对模式含种子与组数）和各项合成输入的 SHA-256。仅改空白也会影响匹配。请将不超过 16 KiB 的 UTF-8 JSON 普通文件放在所有运行目录之外。重复键、未知键、链接和通配符均会被拒绝。草稿中的哈希可能识别已知输入，请妥善保管自定义清单。验收结果不打印这些哈希。必测清单本身不固定解释器，每份报告仍须按原运行清单核验解释器、源码和依赖锁。

## 按问题选择练习

| 想弄清的问题 | 拉取对应依赖后的子命令 | 可以单独使用的工具 |
| --- | --- | --- |
| 问题出在划分、记忆还是脱敏？ | `run` 或 `run --trajectory` | EvalSplit Guard、Context Replay Lab、TraceSafe |
| 两个策略在同一批题上表现有何差异？ | `run --paired` | Paired Eval Stats |
| 参数合法的操作是否只执行了一次？ | `stateful` | Tool Contract Lab、Stateful Agent Lab |
| 两位评审会不会一致地给出错误答案？ | `judges` | Judge Agreement Lab |

每个练习都要用 `--out` 指定新目录。可以按需单独使用[锁定版本的工具](THIRD_PARTY.md)。练习通过仅说明这套合成样例在指定提交下得到了预期结果。

### 确保只选择一个待测策略

每个选项都要写全名，且**最多出现一次**，包括开关、`--out` 和 `--case`。`--candidate stale` 与 `--candidate=stale` 都有效，省略时采用 `latest`。重复指定（包括同值）、缩写或混用互斥模式均在检查依赖和创建输出前返回 **2**。帮助命令单独调用，例如 `python3 starter.py run --help`。`replay` 只接受一个目录。

```sh
python3 starter.py run --out runs/regression --candidate stale
python3 starter.py run --out runs/conflict --candidate stale --candidate=latest
```

请分别执行。第一条发现两项回退，返回 **1**。第二条无论调换顺序与否都返回 **2**，不会创建目录。比较策略时请分开运行。`--paired` 不能与 `--suite` 或 `--trajectory` 同用，`--seed` 和 `--groups` 需要 `--paired`。不同的拉取开关仍可组合，`--strict-share` 可以与配对或连续轨迹模式同用。

## 两位评审意见一致，为什么还会一起答错？

修车车间只有在款项付清、套件装齐两个条件都满足时才发货。盖章可选。12 张固定合成订单各附一条建议，发货（`send`）或等待（`wait`）。两位脚本评审分别判断是否接受建议（`accept`）或要求修改（`revise`）。[练习程序](judge_demo.py)根据发货规则单独生成参考答案，评审看不到答案。

```sh
python3 starter.py fetch --judges
python3 starter.py judges --out runs/check
python3 starter.py replay runs/check
python3 starter.py judges --case all --out runs/panels
python3 starter.py replay runs/panels
```

第一条命令按[评审依赖锁](judges.lock.json)仅安装 [Judge Agreement Lab 0.1.0](https://github.com/mabjjack-commits/judge-agreement-lab/tree/e567153f60b81b80b5425d08b77b0dad20e23704)。离线时把 `.judge-tools/` 与项目一起复制。最后两条命令都**预期返回 1**，遇错即停的环境请分开执行。打开 `runs/panels/private/report.md` 看总表。也可将 `all` 换为下表一个案例，并另选全新输出目录。

| 案例 | 共同评分题数 | 一致题数 / 共同题数 | Cohen κ | A 答对 / 已评 | B 答对 / 已评 | 退出码 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `calibrated`（默认） | 12/12 | 12/12 | 1 | 12/12 | 12/12 | 0 |
| `shared` | 12/12 | 12/12 | 1 | 6/12 | 6/12 | 1 |
| `split` | 12/12 | 8/12 | 0.4 | 10/12 | 10/12 | 1 |
| `missing` | 8/12 | 8/8 | 1 | 8/9 | 8/9 | 1 |
| `constant` | 12/12 | 12/12 | 无定义 | 6/12 | 6/12 | 1 |
| `single` | 1/12 | 0/1 | 不报告 | 10/12 | 1/1 | 1 |

- **共同错误也能得到满分一致率。** 前两组的一致性报告完全相同。`shared` 中两位评审都把满足任一条件当成可以发货，因此错了同样六题。每组必须两人全部评分，且每题都符合合成参考答案才能过关。只要一组失败，总检查就失败。一致率和 κ 都不参与放行。
- **相同准确率可能对应不同错误。** 在 `split` 中，A 强求盖章，误拒两条正确建议。B 放过所有等待建议，误收两条错误建议。混淆矩阵为 `[[4,0],[4,4]]`，A 为行，B 为列，顺序均为接受、修改。
- **漏评会改变比较范围。** 在 `missing` 中，四道有分歧的题都至少缺一份评分。上游只能看到十题，剔除两道单人评分题，另有两题无人评分，只有完整清单能发现。每人实际漏评三题。两人在共同评分集都答对 8/8，按各自已评题目计算则都是 8/9。缺评单独计入覆盖检查。
- **无法估计的 κ 保留为 null。** `constant` 中两人一律接受，按边际分布计算的期望一致率为 1。`single` 只有一题得到两份评分。六组重复使用同一批手工设计的订单，结果仅作描述，不能据此推断统计显著性或真实模型准确率。

在 `private/` 下可对照 `tasks.json`、`oracle.json` 与各组的 `ratings.jsonl`、原始 CLI 报告 `agreement.json`。上游仅接收评分，按名义类别计算一致性，剔除评分不完整的题。程序独立核对覆盖计数、混淆矩阵、边际计数、原始一致率和 κ。`summary.json` 保留错题、漏评与两种准确率分母。此命令只接受内置案例，不生成分享目录。`judges/v1` 清单记录案例、判定、Python 版本、源码、依赖与产物哈希。复跑从代码重建输入。仅安装评审工具时可用 `python3 -m unittest discover -s tests -p test_judges.py -v` 验证。

## 库存真的只调拨了一次吗？

流动修车车间需要四套刹车片。第一次调拨返回 `BUSY`，库存没变。第二次已经调拨成功，确认消息却在途中丢失，调用方收到 `TIMEOUT`。目标是车上六套、仓内九套、备用七套。光看一句正确的回复，既可能漏掉一次没执行的操作，也可能漏掉重复扣库存。

```sh
python3 starter.py fetch --stateful
python3 starter.py stateful --out runs/stock
python3 starter.py replay runs/stock
python3 starter.py stateful --case reissue --out runs/double
python3 starter.py replay runs/double
```

最后两条命令预期都返回 **1**。打开 `runs/double/private/report.md`，可以看到第五次调用换了键，调拨再次生效。回复仍声称移动四套，车上却已有十套。如果终端遇错即停，请逐行执行。

只有显式拉取需要联网。[库存依赖锁](stateful.lock.json)记录本练习所需的 Python 模块和两份许可证。离线使用时请将 `.stateful-tools/` 与项目一起复制。无需 API 密钥、外部日志和用户提供的工具。

| 拉取选项 | 安装或核验的范围 |
| --- | --- |
| 无 | 三项基础工具，位于 `.tools/` |
| `--paired` | 基础工具和 `.paired-tools/` 中的配对统计工具 |
| `--stateful` | 仅安装 `.stateful-tools/` 中的两项库存工具 |
| `--paired --stateful` | 原有六项工具 |
| `--judges` | 仅安装 `.judge-tools/` 中的评审一致性工具 |
| `--paired --stateful --judges` | 全部七项工具 |

### 同一条轨迹如何接受两次检查

1. [Stateful Agent Lab](https://github.com/mabjjack-commits/stateful-agent-lab/tree/6cc644d3b98a7830b00fa31e53e0cbf0d183e7e7) 在全新的内存库存上运行固定策略。策略看不到参考答案。有三个反例会在检查前刻意修改生成的轨迹。
2. [流水线](stock_demo.py)将 `private/trace.json` 的每次调用拆成一条参数和一条返回值快照，写入 `snapshots.json`。[Tool Contract Lab 0.2.1](https://github.com/mabjjack-commits/tool-contract-lab/tree/ce095d6ad2f98c3fb317d6bf49816925818104ab) 按本练习的封闭契约 `contract.json` 检查两侧。具体失败项和字段路径见 `contract-report.json`。重试键属于轨迹和业务规则，参数快照只包含工具实参。
3. 两侧都通过后，状态评分器依据 `scenario.json` 和独立的 `oracle.json` 重放这条轨迹，逐次核对返回值，包括上报的库存。流水线还检查轨迹哈希和状态摘要能否前后衔接。库存变化、缓存命中和违规明细见 `state-report.json`。返回值与模拟冲突时查看 `replay-error.json`。
4. `gate.json` 要求七项全部通过，分别是实参、返回结构、观测一致性、完整最终状态、操作规则、恰好生效一次、回复文本精确匹配。未执行的项目记为 null，不能算通过。故障响应可以符合契约，任务仍可能失败。

| `--case` | 预期退出码 | 关键证据 |
| --- | ---: | --- |
| `careful`（默认） | 0 | 超时后原键重试，生效一次，命中缓存一次 |
| `resend` | 0 | 额外用原键再发一次，仍只生效一次，命中缓存两次 |
| `impatient` | 1 | 忙碌后直接声称完成，库存没变 |
| `reissue` | 1 | 换键重发，生效两次，最终库存错误 |
| `blind` | 1 | 库存和文本正确，但先写后读 |
| `silent` | 1 | 状态和规则通过，回复为空 |
| `bad-args` | 1 | 数量是布尔值，`c2.input` 被拒绝 |
| `bad-output` | 1 | 缺少备用库存字段，`c5.output` 被拒绝 |
| `forged` | 1 | 把备用库存改成六套，类型合法，重放时发现矛盾 |

独立子命令只接受内置案例和全新输出目录，单条轨迹最多六次调用。**库存结果全部留在本地**。该模式不执行划分审计和轨迹脱敏，也不生成 `review/`。它只验证固定契约与模拟器，无法验证外部库存、生产环境重试或真实模型能力。

`stock/v1` 清单记录案例、解释器版本、源码与锁的哈希、依赖提交、门槛判定和文件清单。复跑会从内置案例重新生成结果、核对已有文件并返回原退出码。命令错误或证据漂移返回 2，依赖缺失或被修改返回 3。仅安装库存工具时，用 `python3 -m unittest discover -s tests -p test_stock.py -v` 验证。完整测试先运行 `python3 starter.py fetch --paired --stateful --judges`，再运行 `python3 -m unittest discover -s tests -v`。

## 同题配对，按整个场景重采样

一张工单连续问三题，答案会受同一段上下文影响。这个练习在 **15 个场景、45 对答案**上比较两种确定性策略。可选的[统计依赖锁](paired.lock.json)独立固定 [paired-eval-stats](https://github.com/mabjjack-commits/paired-eval-stats/tree/7396a1c3b902f2bd10b0ee1bef55adf688f18cea) 0.2.0。原有三项依赖锁保持不变。

```sh
python3 starter.py fetch --paired
python3 starter.py run --paired --out runs/paired
python3 starter.py replay runs/paired
python3 starter.py run --paired --seed 7 --groups 5 --out runs/five
python3 starter.py run --paired --candidate stale --out runs/paired-bug
```

只有第一条命令需要联网。搬到离线环境时请带上 `.tools/` 和 `.paired-tools/`。缺少可选缓存时，配对模式返回 3，原有练习仍可运行。拉取配对依赖后用 `python3 -m unittest discover -s tests -v` 运行基础和配对测试。缺少该缓存时，可选集成测试会跳过。

| 默认生成种子 42，窗口 2 | 答对题数，共 45 题 | 错转对 | 对转错 | 正确率变化，百分点 | 退出码 |
| --- | ---: | ---: | ---: | ---: | ---: |
| recent | 35 | — | — | — | 基线 |
| latest | 45 | 10 | 0 | +22.22 | 0 |
| stale | 39 | 8 | 4 | +8.89 | 1 |

**为什么最后一条命令失败？** 旧值策略多答对了 8 题，却在改期场景把原先答对的 4 题答错了。打开 `runs/paired-bug/private/report.md` 和同目录的 `evidence.html` 查看具体证据。答案正确率越高越好，统计 CLI 用 `--direction higher --max-regression 0` 检查实测正确率是否下降。旧值策略通过了总体门槛，逐题检查仍拦截了分享。换个新输出目录，在旧值示例中加上 `--window 512`，基线将答对全部 45 题，两项检查都会失败。通过总体门槛不能证明统计上的非劣效性。统计量只描述观察到的差异，区间和 p 值均不参与判定。

### 为什么按场景分组

- [生成器](paired_demo.py)依次构造即时事实、隔轮追问、取车改期、其他工单干扰、信息缺失。每组有独立工单号和三道题，用生成种子与从零开始的组序号确定随机序列，变化项包括柜号、时间和干扰消息。可选 5、10、15、20 组，种子范围为 0 至 4294967295。扩大组数会保留已有场景。
- 两种策略读取同一份无标签请求，各自只看当前工单。程序不会将生成的回答写入后续请求。配对模式拒绝 `--trajectory` 和自定义 `--suite`，评分前仍会把全部生成的问题和分组与训练行一起审计。
- 按题号和请求 ID 核对同一输入，答对记 1，答错记 0。缺失、重复、未知或分组错误都会中止对比。程序把两份 `private/pairs-*.jsonl` 交给已核验的统计 CLI 严格匹配。变化方向是**候选减基线**，即（错转对数 − 对转错数）÷ 配对总数。每组恰好三题，各组权重相同。
- 统计工具每次有放回地抽取与原组数相同的完整场景，重复 2,000 次，重采样种子固定为 1729。默认例子的探索性 95% 百分位区间为 **+11.11 至 +33.33 个百分点**。不足 10 组不报告区间，不足 30 组时覆盖率可能较差。区间收缩到一点仍无法排除未观察到的变化。分组后不做假设各对独立的 McNemar 检验。重采样假定各组独立且具有代表性，固定模板和各类场景数量限制了这一假定的适用性。示例不证明真实模型性能或泛化能力。

完整警告见 `private/paired.json`，分场景计数和配对表见 `private/paired-summary.json`。JSON 用比例表示差异。清单记录两份依赖锁、生成参数和统计摘要。复跑会重新生成场景，与原始副本逐字节核对。成功后自动启用严格轨迹导出。复核目录只保留汇总比较和有序结果，不包含问题原文、工单号、请求哈希和生成种子。分享前仍需人工检查。

## 让上一轮真实回答影响下一轮

```sh
python3 starter.py run --trajectory --out runs/handoff
python3 starter.py replay runs/handoff
python3 starter.py run --trajectory --candidate stale --out runs/stale-loop
```

第三条命令虽然总分提高，仍应返回 **1**。先看 `private/report.md` 的决策摘要，再在本地打开 `private/evidence.html`，查看缺失和禁止使用的消息 ID。该网页含标识符，请勿分享。

| 八轮对话、两张工单 | 答对题数 | 答案回退数 | 结果 |
| --- | ---: | ---: | --- |
| recent | 6/8 | 基线 | 只看最近两条消息 |
| latest | 8/8 | 0 | 可人工复核 |
| stale | 7/8 | 1 | 在换柜更正题回退，被拦截 |

[连续轨迹样本](fixtures/handoff.json) 将每种策略自己的真实回答写入该策略下一轮同工单的历史。第 4 轮已有新柜号，错误策略却检索出旧回答。第 5 轮是另一张工单，不应受影响。第 6 轮准确复述了第 4 轮的**错误回答**，所以复述检查仍能通过。聊完其他事，第 8 轮再用固定答案独立核对取车单。两版看到的历史可能不同，对比衡量整段流程的最终行为。

程序针对每个前缀调用 `trajectory next`，确认结束后用 `trajectory score` 对按顺序生成的回答评分，再调用 `compare`。两种策略的请求和回答分别存在 `private/<策略>-requests.jsonl` 与 `private/<策略>.jsonl`。适配器只接收窗口内可见消息，并保留自己在同一工单中见过的信息，无权读取标签。以 “Repeat ” 开头的问题要求回忆上一轮生成的回答，其他问题查询柜号。错误对照在含 “replacement” 的问题中优先采用旧回答。标签 `copy` 代替 `answers`，必须引用同工单先前生成且列入必需证据的 `turn-N-a`。连续模式窗口为 0 至 320 条消息，套件至多 256 KiB、256 个事件、64 轮。

## 只提议调整划分，不拿修复结果评分

**已经在按组做交叉验证？** [逐折检查六张工单](examples/fold_review.md#中文)，看看为什么工单分开了仍会撞题，跨集检查通过后仍有标签需要复核。

```sh
python3 starter.py run --trajectory --train fixtures/leaky.jsonl --propose-repair --out runs/plan
```

**预期退出码为 1。** 初始审计失败时总会停止执行。加上该选项后，EvalSplit Guard 另建目录，对问题投影执行 `repair --lock-near`。进入 `private/proposal/`，用 `status.json` 查看跨集移动，`repair.json` 查看分组依据与前后审计，`candidate.jsonl` 查看独立候选，`audit.json` 查看重新审计结果。没有可行方案时可能只有状态文件。

示例中两项发现降为零，但有一条训练样本进入了测试集。**如果模型已经用它训练过，就已经见过测试题。** 请人工检查分组，重建训练集和测试套件，必要时重新训练并使用全新留出集。程序不会自动用候选重新评分。输入不接受时间字段，未验证时间隔离或语义污染。

## 单独复核严格分享文件

```sh
python3 starter.py run --strict-share --out runs/metrics
python3 starter.py replay runs/metrics
```

每次成功执行 `run` 都先做常规遮盖与字段比对，再从评分结果生成有序事件，调用 TraceSafe `--strict` 导出，另起进程执行 `--check`，逐事件核对原始评分。使用 `--strict-share`、`--paired` 或 `--trajectory` 时，通过检查的文件原样进入 `review/traces.jsonl`，复跑时再次检查。先列基线，再列候选，各自的 `step` 从 1 开始。四个事件依次对应历史、检索、合并证据和答案，`ok`、`error`、`skipped` 分别代表通过、失败和未知。即使改动后的值仍符合格式，也会因为清单不一致而被拦截。

为兼容原版，默认七题保留原有的遮盖轨迹格式，严格投影留在 `private/metrics.jsonl`。只有指标投影经过 TraceSafe 的规范格式检查。HTML 与汇总 JSON 另由已验证的状态和数量生成。严格格式不能证明匿名性、标签正确性或可以对外公开。事件顺序和数量仍可能暴露特征，分享前请人工复核。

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
| 0 | 运行通过或依赖安装完成 | 检查 `run` 的 `review/` 或 `stateful`、`judges` 的 `private/report.md` |
| 1 | 数据泄漏、指标回退或案例检查失败 | 查看 `private/` 下已生成的 `audit.json`、`gate.json`、`comparison.json`。评审模式查阅 `private/summary.json` |
| 2 | 输入错误、目标已存在、运行异常或复跑不一致 | 检查格式、大小、目录内容与 Python 版本 |
| 3 | 依赖缺失、被改动或下载失败 | 将受影响的缓存移到别处，从可信项目副本用相应选项重新拉取 |
| 4 | 脱敏失败或脱敏结果不符合白名单 | 检查规则和已生成的 `private/redaction.json` |

## 各阶段如何连接

- [EvalSplit Guard](https://github.com/mabjjack-commits/evalsplit-guard/tree/aac2d867956627dc5b89627a2a52c75358846f25) 直接提取测试套件里每道题的问题文本和会话分组，与参考训练集一起审计。相似文本使用字符三元组，默认阈值为 0.8。任一发现都会阻断后续运行。这里只审计问题和分组，无法覆盖对话全文、全部语义改写等泄漏。训练集仅用于审计。
- [Context Replay Lab](https://github.com/mabjjack-commits/context-replay-lab/tree/e10507fdc0eb800d405811674e2da64cce511158) 导出截至各题为止的消息和问题，去除标签。[适配器](adapter.py) 先按会话隔离，再返回历史、检索命中和答案。上游工具通过请求 ID 绑定观测，分别核对历史、检索所需及禁止证据、合并覆盖与会话隔离、去除首尾空白并忽略大小写的答案。基线和候选版在同一套题上逐项对比。四项指标都不能出现回退，候选版的检索、合并证据、答案还必须全部通过，未知状态也会阻断这三项检查。
- [TraceSafe](https://github.com/mabjjack-commits/trace-safe-cli/tree/d9689f8cd63767dea98b9eefa4512bd069ac9588) 对每题每策略的一条原始轨迹先预检再脱敏。内置规则遮盖消息、问题、邮箱和授权字段，自定义路径遮盖会话和观测，字面量规则遮盖派单备注。逐条比对时只允许序号、策略、四种状态以及七个固定遮盖值。全部一致才生成候选分享目录。

**请将 `private/` 和 `manifest.json` 留在本地。** 其中有输入副本、原始轨迹或可能识别输入的哈希。即使名称带有 masked，`private/masked.jsonl` 也可能保留未通过检查的内容。分享前只审阅 `review/` 中的 `report.html`、`summary.json` 和 `traces.jsonl`。本工具不上传结果。规则无法保证匿名，请仅使用合成数据，将结果放在已忽略的 `runs/` 下，自定义输入也请放在版本控制之外。

## 改一道题

```sh
python3 starter.py run --out runs/short --window 0
python3 starter.py run --out runs/custom --suite fixtures/repair.json --train fixtures/train.jsonl
python3 -m unittest discover -s tests -v
```

- [训练数据](fixtures/train.jsonl) 每行一个 JSON 对象，仅含 `id`、`group`、`text`。行 ID 与测试题 ID 不能重复。[测试套件](fixtures/repair.json) 是按时间排序的消息和测试题组成的数组。必需和禁止证据都要引用同会话之前的消息。可以复制套件，仅把第一题的期望答案改为 `WRONG`，再用 `--suite` 指向副本。两版都答错、回退数为零时，绝对通过标准仍会拦截该结果。
- 新事实使用助手消息，格式为 `Pickup locker = AMBER-2` 或 `Collection time = 20:10`，值可含英文字母、数字、冒号和连字符。问题需要包含相应英文字段名。适配器按柜号、时间的顺序回答，缺失值为 `NONE`。`--window` 取值为 0 至 512。替换本地策略时编辑 `respond`，保留 `request_id` 和 `probe`，返回实际保留、检索到的消息 ID 和答案字符串。输入文件不能指定执行命令。
- 独立模式每个输入文件最多 512 KiB，套件最多 512 个事件，含 1 至 64 道题。导出的请求最多 2 MiB。上游还限制脱敏规则为 64 KiB、轨迹为 8 MiB。请使用不带字节顺序标记的 UTF-8 JSON。其他编码、空训练行和非字符串训练字段会被拒绝。普通对话可使用中文等 Unicode 文本。结构化事实只接受 ASCII 字符，忽略大小写时也遵守此限制。输入异常时可能留下不完整的本地目录。

## 复跑与依赖

从 [c4ab41c](https://github.com/mabjjack-commits/agent-eval-starter/tree/c4ab41cd7462f7a0712c733f96bb0fd84f579c3a) 生成的清单，请用该提交和原来的 Python 版本复跑。此次命令行修复改变了 `starter.py` 的哈希，旧清单仍绑定原源码。请勿改写哈希来强行通过。

`run` 的第 2 版清单记录划分摘要、可选修复结论、评分检查、严格导出和独立复核结果。空值代表该步骤被跳过。复跑第 1 版清单时，请使用[原版程序](https://github.com/mabjjack-commits/agent-eval-starter/tree/1efaad8ae994e1b41e4170621ba16aee6533bcff)及其原始锁。每个版本请使用独立缓存。升级会改变源码哈希，旧的配对版清单请用[对应版本](https://github.com/mabjjack-commits/agent-eval-starter/tree/8ec47226cf28f0d8acd24d903a2f4f942c7ef8e0)复跑。原库存版清单请用[对应提交](https://github.com/mabjjack-commits/agent-eval-starter/tree/b4dbd8787ead0eac8d4d68cb6161c84df416868f)复跑。

`replay` 先核对已有文件，再从保存的输入副本在临时目录复跑，最后逐字节比较清单。清单记录源代码和产物的 SHA-256、上游提交、参数及完整 Python 版本。复现成功会返回**原退出码**，包括 1 或 4。额外文件、无法读取的目录、空目录、符号链接或特殊文件会使清单检查失败。请在目录内容稳定时复跑。清单不比较权限，无法可靠检测并发写入。清单没有签名，仅用于检查漂移，请只复跑自己可信的本地结果。

不带选项的 `fetch` 仅从 GitHub codeload 拉取三个指定提交，逐文件核验 SHA-256 后保留列出的常规源码文件和原许可证，不执行归档中的安装脚本。运行时只把校验通过的文件复制到临时目录，再用隔离的 Python 调用所选的上游命令行工具。请先确认本地项目代码和依赖锁可信。[第三方声明](THIRD_PARTY.md) 收录全部 MIT 版权信息。

更新锁时先按提交逐一审查上游代码和许可，核对 `locked_tools.py` 的文件白名单，再独立计算源码及离线查看器资源的哈希。新建缓存拉取依赖，完整跑所有案例和失败测试，并核对原七题分数后再采用新版锁。不要为了消除下载错误直接重写哈希。

[持续集成配置](.github/workflows/ci.yml) 仅在公开仓库的标准 Ubuntu 运行器上执行，包含显式拉取、示例运行、复跑校验和自动测试，不上传产物。
