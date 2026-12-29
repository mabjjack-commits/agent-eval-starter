# Can a clean split hide a label conflict?

[中文](#中文) · [Runnable example](fold_review.py)

A support team routes duplicate charges to **billing**. Three of six synthetic tickets start with the same question, “I was charged twice”, copied from one script with changes in case or spacing. One opening was labeled **returns**. Each ticket also has a different follow-up.

From the Starter root, use the usual cache. Skip the first command if already fetched. The example runs offline, uses a temporary directory and needs no extra packages.

```sh
python3 starter.py fetch
python3 -IBS examples/fold_review.py
```

| Grouping | Test rows by fold | Folds blocked by the split audit | Scripts with inconsistent opening labels |
|---|---|---|---|
| Ticket | 4, 4, 4 | 3 of 3 | p |
| Source script | 6, 4, 2 | 0 of 3 | p |
| Same script groups after human review | 6, 4, 2 | 0 of 3 | None |

Only the grouping changes between the first two rows. Each ticket stays intact. The first design puts a copy of the question on both sides of every fold. The [locked Guard](../tools.lock.json) reports one normalized collision and one label conflict per fold. These counts reuse the same records. In the second design all three tickets travel together. The folds are less balanced and the contradictory labels stay on one side.

The example also checks the opening labels for each source script across the whole corpus. This separate check catches the outstanding disagreement. The final control applies the fictional routing rule to ticket c. In real data, check context and policy versions before editing a label. Identical wording can have different correct answers.

**Reusing this check.** Keep your existing splitter. Export one train/test assignment per fold with stable IDs, text, original ticket groups and labels. Audit each assignment separately. Group by script only if you want to estimate performance on unseen scripts. If your existing checks cover the required grouping and labels, no additional tool is needed.

The example replays test memberships from [GroupKFold](https://scikit-learn.org/1.10/modules/generated/sklearn.model_selection.GroupKFold.html) 1.10.0. To regenerate them in a separate environment with that version, run this Python snippet. The two inputs encode ticket IDs and script IDs in row order. Neither uses the labels.

```python
from sklearn.model_selection import GroupKFold

tickets = "aabbccddeeff"
for groups in (tickets, "ppppppxxyyzz"):
    folds = GroupKFold(3).split(range(12), groups=list(groups))
    print(["".join(sorted({tickets[i] for i in test})) for _, test in folds])
# ['cf', 'be', 'ad']
# ['abc', 'df', 'e']
```

Exit 0 means all expected controls were reproduced, including the blocked folds. Exit 2 indicates a comparison or usage error and 3 indicates a dependency error. This fixture cannot establish semantic independence or erase prior training exposure.

## 中文

六张虚构工单各有两个问题。前三张来自同一份客服话术 p，开场都是“我被扣了两次款”，只差大小写或空格。虚构业务规则将重复扣款分给账务组，其中一条却标给了退货组。请在项目根目录运行上方两条命令。已有默认缓存可跳过第一条。

- **按工单分组**，各折测试集均为 4 行。工单没有跨集，三折却都触发一次归一化碰撞和一次标签冲突。各折复用了原始记录。
- **只改分组，按话术来源划分**，测试集变成 6、4、2 行。三折都通过跨集检查，原来的标签矛盾仍在。脚本另外核对全量数据中同一话术的开场标签，仍标出 p。
- **按虚构规则人工复核**，只修正工单 c 的开场标签。全量检查这时才通过。真实数据需先确认上下文和政策版本，不能按多数票直接改标签。

沿用现有划分器即可。每折单独导出稳定 ID、原始工单组、文本、标签和训练或测试归属。只有评估目标要求泛化到未见话术时，才按话术分组。已有同等检查可跳过本练习。

脚本使用已锁定的 Guard 和预先计算的成员表，无需安装额外依赖。上方可选代码可用 scikit-learn 1.10.0 独立重建分折。退出 0 表示复现了包括拦截在内的预期现象，2 表示输入或核对错误，3 表示依赖出错。本例不能排除语义泄漏或消除历史训练暴露。
