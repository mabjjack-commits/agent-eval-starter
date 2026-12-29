# Agent Eval Starter

**A reproducible integration tutorial.** Follow one synthetic task from split checks through replay, scoring and review. The optional exercises isolate different failure modes. All scores describe scripted examples only.

[简体中文](README.zh-CN.md) · MIT · Python standard library · No API keys

A mechanic moves a repaired wheel from locker JADE-8 to AMBER-2. The assistant can see the correction, yet a stale lookup sends the rider to the original locker. **Which step failed?** Replay two interleaved repair tickets, inspect the evidence behind each answer and test whether a trace is ready for human review.

All tickets, contacts and credentials are fictional. The adapter uses deterministic string rules. All counts refer only to the included synthetic exercises. No model is trained or called.

**Upgrading from the original release?** Use a fresh checkout or move your old dependency cache aside. The [lock](tools.lock.json) pins the three tested commits. The seven-question exercise remains the default. Sequential replay and split proposals are opt-in. Keep your old checkout to replay earlier manifests.

## Quick start

Run from the project root with Python 3.9+ on macOS or Linux. The filesystem must support hard links. No package installation is required.

```sh
python3 starter.py fetch
python3 starter.py run --out runs/demo
python3 starter.py replay runs/demo
```

Only `fetch` needs network access. Inspect [the active lock](tools.lock.json) and [installer](locked_tools.py) before running it. To move to an offline machine, copy this project with its verified `.tools/` directory. A missing cache never triggers an automatic download.

Open `runs/demo/review/report.html` locally. The last row shows how many probes passed with the recent window alone and with the newest matching record retrieved. These are the expected results at the default two-message window.

| Policy | History | Retrieval | Available | Answer | Regressions vs recent |
| --- | ---: | ---: | ---: | ---: | ---: |
| recent | 5/7 | 1/7 | 5/7 | 5/7 | baseline |
| latest | 5/7 | 7/7 | 7/7 | 7/7 | 0 |
| stale | 5/7 | 4/7 | 6/7 | 4/7 | 2 |

The unassigned ticket needs no evidence and expects `NONE`. That explains the one retrieval pass with an empty retrieval list. History can fail even when retrieval repairs the answer.

## Can I upgrade the seven tools together?

**The original consumer blocks this upgrade.** A passing tutorial covers the default locks only. In this comparison the Paired CLI still gives the same 45-pair result and the same decision in both directions. Its `tool_version` changed from `0.2.0` to `0.3.0`. The existing [consumer](paired_demo.py) explicitly requires `0.2.0`, so the paired exercise cannot finish. Keep the defaults for historical replay.

Inspect [the proposed pins](candidate.lock.json), [MIT notices](THIRD_PARTY.md) and [checker](upgrade_check.py) first. Use a trusted, writable checkout with unchanged synthetic fixtures. Only the first command uses the network. Run each check separately if your shell stops on errors.

```sh
python3 upgrade_check.py fetch
python3 upgrade_check.py check
python3 upgrade_check.py check --json
```

The dedicated fetch copies both fixed sets into `.upgrade-cache/{baseline,candidate}`. It verifies the five lock digests before any request and the selected source files and original MIT licenses against SHA-256. Both sides have identical license bytes. An existing cache is verified in place and never repaired. Move a damaged cache aside before fetching again. Neither command follows HEAD, changes the four default locks, uses the normal caches, or reads old runs. No candidate report is promoted to a replay manifest.

| CLI | Baseline → candidate | Fixed probes and expected exits on both sides | Contract |
|---|---|---|---|
| Context Replay | `e10507f → e197bf5` | Score 0, current comparison 0, stale comparison 1 | Compatible |
| EvalSplit | `aac2d86 → 3b4c086` | Clean 0, leaked split 1 | Compatible |
| TraceSafe | `d9689f8 → af5d968` | Canonical metrics 0, added space 5 | Compatible |
| Paired | `7396a1c → d4932fd` | Forward 0, reversed 1 | **Incompatible version** |
| Tool Contract | `ce095d6 → 01b665c` | Valid 0, bad argument 1 | Compatible |
| Stateful | `6cc644d → 84632af` | One transfer 0, duplicate effect 1 | Compatible |
| Judge | `e567153 → e567153` | Complete 0, reject missing 2 | Unchanged control |

Each offline check revalidates and stages only locked files in a disposable directory. The 15 paired CLI probes use the same baseline-generated inputs. Ten exercises also run the existing Starter consumers against both sets, including trajectory feedback, a separate split repair and the missing-ratings exercise with dropping enabled. Nine exercise decisions and gate digests match. The paired consumer rejects the report before producing a gate. Its exit is recorded as `null` so it cannot be confused with the upstream CLI exit.

- Exit **0** requires matching tested contracts and decisions. Exit **1** blocks an incompatible proposal, including the current one. Exit **2** means invalid usage or untested evidence, such as a missing cache, digest mismatch, timeout or failed baseline. A failed preflight leaves all tools untested. Fetch success only verifies files.
- `starter-upgrade/v1` JSON includes full commits, source inventory digests, license hashes, per-case exits, selected schema and result fields, and the first difference in probe order. Arrays, objects and exercise decisions are compared by SHA-256 of sorted compact JSON. Unused fields, presentation, other subcommands, arbitrary combinations and real model behavior are outside this check.
- Run `python3 -m unittest discover -s tests -p test_upgrade.py -v` after the dedicated fetch. The [manual workflow](.github/workflows/upgrade-check.yml) propagates the gate exit, so this candidate fails that workflow even when the checker tests pass. Normal CI does not download the proposal. Future proposals need a reviewed lock and digest change, new expectations and a fresh comparison. Never change historical manifests to bypass version checks.

### Migrate just the paired consumer

After the dedicated fetch above, run the [isolated migration](paired_migration.py) on the same 15 session groups, 45 binary pairs and fixed seed. It accepts only the candidate lock's Paired `d4932fd` (0.3.0) with integer `schema_version = 1`, using `7396a1c` (0.2.0) as the reference. Both use the isolated cache. No default installation is needed.

```sh
mkdir -p .work
(set -C; python3 paired_migration.py run > .work/migration.json) &&
  python3 paired_migration.py verify .work/migration.json
```

Choose a new filename. The shell's `set -C` prevents redirection from overwriting an existing report. If a failure leaves an empty file, use a fresh name. The command streams a new report to stdout and leaves previous runs alone.

- Expect **1** in `legacy.exit` and **0** in `adapted.exit`. The legacy check still rejects the upgrade. The adapter reruns that matrix in a temporary directory, requires all other evidence to match, and consumes the actual 0.3.0 report. It preserves the original version and checks both directions for process exits, complete fields, nested types, paired statistics, grouped intervals, gates and warnings. Per-probe and strict sharing checks run again on the same inputs.
- `adapted.paired.forward` gives a pass-rate change of +10/45. Reversing the inputs gives −10/45 and must fail the gate. Look for **1** in `adapted.probe_exits["paired-eval-stats/reversed"]`. Success covers only these synthetic exercises. Changing default pins remains a separate maintainer decision.
- The `starter-paired-migration/v1` report records the interpreter version, source and lock SHA-256 hashes, both sets of full commits and both decisions. Use `verify` in the same environment to recompute and compare exact bytes. It has its own format outside `starter.py replay`. Exit **1** indicates incompatibility and **2** means invalid arguments or unverifiable cache, environment or evidence. The report is unsigned and cannot authenticate the operator. The manual upgrade workflow still checks the unadapted combination.

## Decide whether a set of runs can pass together

Suppose a change to the repair desk is ready for review. The latest policy passed, a stale policy regressed and the third report was edited. A single `replay` checks one directory. [The batch reviewer](review_runs.py) replays **every explicitly listed directory** and accepts the batch only if every run is verified and passed. It works with existing [b3ac71f](https://github.com/mabjjack-commits/agent-eval-starter/tree/b3ac71f013a69fa49b9e857a95d3d070986f430a) runs because the original runner and its source hashes are unchanged.

After the base fetch, run this synthetic example in the project root. Use fresh output names. The third directory is a disposable copy. Copying stops if the destination already exists.

```sh
python3 starter.py run --out runs/ok
python3 starter.py run --candidate stale --out runs/regressed
python3 -c "import shutil; shutil.copytree('runs/ok', 'runs/edited'); open('runs/edited/private/report.md', 'a').write('edited')"
python3 review_runs.py runs/ok runs/regressed runs/edited
python3 review_runs.py --json runs/ok runs/regressed runs/edited
```

The stale run intentionally exits **1**. Run commands separately if your shell stops on errors. Both reviews exit **2**. The rows are in argument order, numbered from one.

| Row | Status | Original exit | Evidence |
| ---: | --- | ---: | --- |
| 1 | `verified-pass` | 0 | All required gates passed |
| 2 | `verified-fail` | 1 | The scoring regression reproduced |
| 3 | `unverifiable` | null | The saved artifact no longer matches its inventory |

- **0** requires at least one run and only verified passes. **1** means all runs were verified but one or more failed. A reproduced sharing failure keeps original exit 4 in its row. **2** takes priority for any unverifiable run or invalid request. A changed strict trace can also cause single-run exit 4, so the batch requires the exact successful replay confirmation as well as the original exit and gate decision.
- `--json` prints one `review-runs/v1` object with `accepted`, `exit`, `counts`, `runs` and `error`. By default only supplied runs are reviewed. Use [a CI plan](#require-the-right-runs-in-ci) to catch omissions. Unverified rows withhold mode, variant, exit and gate. `dependency` means a required lock or cache could not be verified. `inventory-mismatch` and `replay-mismatch` indicate evidence or reproduction problems. Check the original checkout, interpreter and trusted files before retrying.
- Mix regular, trajectory, paired, stateful and judge exercises as needed. Only required caches are checked per row. The reviewer never fetches. It reports only ordinals, fixed labels and counts. It writes to stdout. Keep the result outside run directories. A reproduced pass gives no permission to share the underlying data.
- Supply **1–8** distinct, non-overlapping physical directories. Limit each argument to 4,096 characters and each absolute path to 128 components. Avoid `..`, symlinks (including parent components), hard-linked files and special entries. Use `--` before paths starting with a dash. On macOS, resolve system aliases such as `/tmp` to their physical paths. The reviewer reads the manifest first and bounds each run to 128 entries, two nested directory levels, 512 KiB for the manifest, 16 MiB per file and 32 MiB total. The replay subprocess has 90 seconds per run.
- Each replay uses a private temporary copy under the system `/tmp` directory and checks the original inventory again afterward. No original report is edited. Use stable, trusted local synthetic runs only. Concurrent writes can evade detection. Unsigned manifests cannot prove who ran the exercise, that copies are independent, or that a real model performed well.

### Require the right runs in CI

Two ordinary runs can both pass and still leave strict sharing untested. With `--require FILE`, the reviewer checks exactly the approved runs **in order**, after verifying the evidence for each. The [workflow](.github/workflows/ci.yml) uses a [frozen five-exercise plan](ci/required-runs.json). For a smaller project, try this with just the default fetch.

**Once on a trusted baseline**, review the two synthetic examples and export a draft. Check the exit code before keeping the file. Only distinct verified passes can produce a draft. Use `--emit-requirements` alone, without `--require` or `--json`. On failure stdout stays empty and diagnostics go to stderr.

```sh
python3 starter.py run --out runs/reference
python3 starter.py run --strict-share --out runs/reference-strict
(set -C; python3 review_runs.py --emit-requirements runs/reference runs/reference-strict > runs/required.json)
```

**In the build**, use a separately approved copy of the plan. Keep the reviewer and plan under trusted change control. Generating the plan from the same build would let a missing exercise approve itself.

```sh
python3 starter.py run --out runs/build
python3 starter.py run --strict-share --out runs/build-strict
python3 review_runs.py --json --require runs/required.json runs/build runs/build-strict
```

- **0** requires every gate to pass and every row to match. In JSON check `accepted` and the process exit, not just the pass count.
- **1** means a verified failure or a coverage mismatch. Try swapping the last two directories. Both rows still say `verified-pass`, but each row’s `requirement` says `settings-mismatch`. The first difference per row is reported in order of mode, variant, settings and inputs. A match never excuses a failing gate.
- **2** takes priority for unverifiable evidence or invalid requests. Omit the last directory to see `run-count-mismatch` before any replay. An unreadable or malformed plan gives `invalid-requirements`.

The `required-runs/v1` file holds 1–8 distinct entries, with exact settings (including seed and groups when paired) and SHA-256 hashes of the named synthetic inputs. Even whitespace changes count. Use a regular UTF-8 JSON file up to 16 KiB outside all run directories. Duplicate or unknown keys, links and wildcards are rejected. A draft includes hashes that can identify known inputs. Keep custom plans private. Check results omit those hashes. The plan does not pin the interpreter or replace manifest verification. Each replay still requires the original runtime, code and locks.

## Choose an exercise

| Question | Starter command after the matching fetch | Tools to inspect separately |
| --- | --- | --- |
| Did a split, memory or masking check fail? | `run` or `run --trajectory` | EvalSplit Guard, Context Replay Lab, TraceSafe |
| Did the two policies differ on the same items? | `run --paired` | Paired Eval Stats |
| Was a valid call applied exactly once? | `stateful` | Tool Contract Lab, Stateful Agent Lab |
| Did both reviewers agree on an incorrect answer? | `judges` | Judge Agreement Lab |

Each exercise needs `--out` and a new directory. The [pinned tools](THIRD_PARTY.md) can also be used individually. A successful run covers only these fixtures and selected commits.

### Keep the selected policy unambiguous

Spell every option in full and use it **at most once**, including flags, `--out` and `--case`. Both `--candidate stale` and `--candidate=stale` work. Omitting it selects `latest`. Repeating an option even with the same value, abbreviating it or mixing incompatible modes returns **2** before dependency checks or output creation. Ask for help separately with `python3 starter.py run --help`. Use `replay` with one directory.

```sh
python3 starter.py run --out runs/regression --candidate stale
python3 starter.py run --out runs/conflict --candidate stale --candidate=latest
```

Run these separately. The first returns **1** with two regressions. The second returns **2** in either order and creates no directory. Pass one policy per invocation. Keep paired generation separate from `--suite` and `--trajectory`. Both `--seed` and `--groups` require `--paired`. Distinct fetch flags still combine, and `--strict-share` works with either paired or trajectory mode.

## Can two reviewers agree and both be wrong?

A bicycle workshop ships a kit order only when it is paid and fully packed. Each of 12 fixed orders includes a proposed action, `send` or `wait`. A stamp is optional. Two scripted reviewers each mark each proposal `accept` or `revise`. The [exercise](judge_demo.py) computes a separate answer key from the dispatch rule. Neither reviewer gets the key.

```sh
python3 starter.py fetch --judges
python3 starter.py judges --out runs/check
python3 starter.py replay runs/check
python3 starter.py judges --case all --out runs/panels
python3 starter.py replay runs/panels
```

The first command installs only [Judge Agreement Lab 0.1.0](https://github.com/mabjjack-commits/judge-agreement-lab/tree/e567153f60b81b80b5425d08b77b0dad20e23704) from the [judge lock](judges.lock.json). Take `.judge-tools/` with this project to work offline. The last two commands each return **1 by design**. Run them separately if your shell stops on errors. Open `runs/panels/private/report.md` or use one case name in place of `all` with a new output directory.

| Case | Jointly rated | Raw matches | Cohen κ | A correct / rated | B correct / rated | Exit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `calibrated` (default) | 12/12 | 12/12 | 1 | 12/12 | 12/12 | 0 |
| `shared` | 12/12 | 12/12 | 1 | 6/12 | 6/12 | 1 |
| `split` | 12/12 | 8/12 | 0.4 | 10/12 | 10/12 | 1 |
| `missing` | 8/12 | 8/8 | 1 | 8/9 | 8/9 | 1 |
| `constant` | 12/12 | 12/12 | undefined | 6/12 | 6/12 | 1 |
| `single` | 1/12 | 0/1 | withheld | 10/12 | 1/1 | 1 |

- **Agreement can hide a shared mistake.** The first two panels have identical agreement reports. In `shared`, both reviewers allow dispatch when either prerequisite holds. They make the same six mistakes. Only complete coverage and zero errors against the synthetic key pass. Every selected panel must pass. Agreement never sets the gate.
- **The direction of errors matters.** In `split`, A wrongly requires a stamp and rejects two valid proposals. B accepts any wait and approves two invalid proposals. The matrix is `[[4,0],[4,4]]` with A rows and B columns, both ordered accept then revise.
- **Missingness changes the comparison.** In `missing`, at least one rating disappears on each disputed order. The CLI sees ten orders and drops two incomplete ones. The full roster adds two orders with no ratings. Each reviewer missed three. On the eight jointly rated items both score 8/8. Individual accuracy uses all nine ratings each supplied. Missing labels count only toward coverage.
- **Undefined κ stays null.** In `constant` both always accept, so chance agreement equals one. In `single` only one order has two ratings. Even a defined κ is descriptive here. These hand-built cases share orders and provide no statistical significance or real model accuracy estimate.

Under `private/`, compare `tasks.json` and `oracle.json` with each panel's `ratings.jsonl` and original CLI `agreement.json`. Only ratings go to the CLI. It uses nominal weights and drops incomplete orders for agreement. The starter independently checks the counts, matrix, marginals, raw agreement and κ. Inspect `summary.json` for errors by item, coverage and both accuracy denominators. This command accepts only built-in cases and produces no share packet. The `judges/v1` manifest binds the case, gate, Python version, sources, dependency and artifact hashes. Replay rebuilds the inputs from code. With only this cache, run `python3 -m unittest discover -s tests -p test_judges.py -v`.

## Did the transfer happen exactly once?

The mobile workshop needs four brake-pad sets. The first transfer returns `BUSY` without changing stock. The second commits the transfer but returns `TIMEOUT`. The van should end with six sets, the cage with nine and the reserve with seven. A correct message alone can hide both a missed write and a duplicate write.

```sh
python3 starter.py fetch --stateful
python3 starter.py stateful --out runs/stock
python3 starter.py replay runs/stock
python3 starter.py stateful --case reissue --out runs/double
python3 starter.py replay runs/double
```

The last two commands each return **1** by design. In `runs/double/private/report.md`, the fifth call uses a new key and commits a second time. The van now holds ten sets even though the claim still says four were moved. Run each command separately if your shell stops on errors.

Only the explicit fetch needs a network. The [stock lock](stateful.lock.json) covers the Python modules required by these commands and both licenses. Copy `.stateful-tools/` with this project to work offline. No API keys, external logs or user-supplied tools are needed.

| Fetch options | Installed or verified |
| --- | --- |
| none | Base three tools in `.tools/` |
| `--paired` | Base plus grouped statistics in `.paired-tools/` |
| `--stateful` | Only the two stock tools in `.stateful-tools/` |
| `--paired --stateful` | Base, paired and stock tools |
| `--judges` | Only Judge Agreement Lab in `.judge-tools/` |
| `--paired --stateful --judges` | All seven tools |

### Read one trace in two ways

1. [Stateful Agent Lab](https://github.com/mabjjack-commits/stateful-agent-lab/tree/6cc644d3b98a7830b00fa31e53e0cbf0d183e7e7) runs a scripted policy on a fresh, in-memory scenario. The policy has no oracle. Three negative cases deliberately alter the resulting trace before checks.
2. The [starter](stock_demo.py) maps every call in `private/trace.json` to an argument and an observation in `snapshots.json`. [Tool Contract Lab 0.2.1](https://github.com/mabjjack-commits/tool-contract-lab/tree/ce095d6ad2f98c3fb317d6bf49816925818104ab) checks both against the closed, exercise-specific shapes in `contract.json`. Inspect `contract-report.json` for failing IDs and field paths. The key belongs to the trace envelope and retry rules. Only the decoded arguments go into each input snapshot.
3. After both sides pass, the state scorer replays the exact trace against `scenario.json` and a separate `oracle.json`. Every observation must match, including the reported inventory. The starter checks trace binding and the state digest chain. See `state-report.json` for changes, cache hits and rule violations, or `replay-error.json` for a conflicting observation.
4. `gate.json` requires all seven checks to pass. These cover arguments, outputs, observation consistency, the entire final state, protocol rules, exactly one effect and exact answer text. A skipped check is null and cannot pass. A fault response can satisfy its contract while the overall task still fails.

| `--case` | Expected exit | Decisive evidence |
| --- | ---: | --- |
| `careful` (default) | 0 | Same-key retry after timeout. One commit, one cache hit |
| `resend` | 0 | Extra same-key call. One commit, two cache hits |
| `impatient` | 1 | Claims success after BUSY. No inventory change |
| `reissue` | 1 | New key produces two commits and a wrong final state |
| `blind` | 1 | Correct stock and text, write before read |
| `silent` | 1 | State and protocol pass, answer is empty |
| `bad-args` | 1 | Boolean quantity fails at `c2.input` |
| `bad-output` | 1 | Missing reserve fails at `c5.output` |
| `forged` | 1 | Reserve of six passes the type check, then fails replay |

This separate subcommand accepts only a built-in case and a fresh output directory. There are at most six calls. **All stock artifacts stay private.** There is no split audit, trace redaction or `review/` directory in this mode. The exercise checks a simulator and fixed contract only. It cannot verify an external inventory, production retries or model ability.

The `stock/v1` manifest binds the case, interpreter, source and lock hashes, commits, gate and file inventory. Replay regenerates from a built-in case, verifies the saved artifacts and returns the original exit. Bad options or changed evidence return 2. Missing or modified dependencies return 3. With just the stock tools, test with `python3 -m unittest discover -s tests -p test_stock.py -v`. For all tests use `python3 starter.py fetch --paired --stateful --judges` then `python3 -m unittest discover -s tests -v`.

## Compare the same questions in groups

One ticket can generate three related answers. Counting all three as independent would lose the shared context. This example compares two deterministic policies on **15 scenarios and 45 matched answers**. The optional [statistics lock](paired.lock.json) pins [paired-eval-stats](https://github.com/mabjjack-commits/paired-eval-stats/tree/7396a1c3b902f2bd10b0ee1bef55adf688f18cea) at version 0.2.0. The base lock is unchanged.

```sh
python3 starter.py fetch --paired
python3 starter.py run --paired --out runs/paired
python3 starter.py replay runs/paired
python3 starter.py run --paired --seed 7 --groups 5 --out runs/five
python3 starter.py run --paired --candidate stale --out runs/paired-bug
```

Only the first command needs the network. Copy both `.tools/` and `.paired-tools/` for an offline machine. Without the optional cache, paired runs exit 3 and the original exercises remain available. Run `python3 -m unittest discover -s tests -v` after the paired fetch for the base and paired tests. Optional integration tests skip when that cache is absent.

| Default seed 42, window 2 | Correct / 45 | Gained | Lost | Change in percentage points | Exit |
| --- | ---: | ---: | ---: | ---: | ---: |
| recent | 35 | — | — | — | baseline |
| latest | 45 | 10 | 0 | +22.22 | 0 |
| stale | 39 | 8 | 4 | +8.89 | 1 |

**Why does the last command fail?** The stale policy gains eight answers but loses four on revised times. Open `runs/paired-bug/private/report.md` and `private/evidence.html` there. For answer pass rates higher is better. The CLI applies `--direction higher --max-regression 0` to the observed change. This aggregate check passes for stale. Any per-probe regression still blocks the packet. Add `--window 512` to the stale run with a fresh output directory to see both checks fail. The baseline then answers all 45 correctly. A passing aggregate check does not establish statistical non-inferiority. The statistic describes the size of an observed difference. No p-value or interval decides the gate.

### What is paired

- The [generator](paired_demo.py) cycles through immediate facts, a delayed follow-up, a revised collection time, a competing ticket and missing information. Every scenario has its own ticket, three probes and a random stream derived from the seed and zero-based index. The stream varies lockers, times and distractions. Choose 5, 10, 15 or 20 groups and a seed from 0 to 4294967295. Increasing the group count preserves the earlier scenarios.
- Both policies receive the same exported, unlabeled requests. Each filters the prefix to the current ticket. No generated reply enters a later request. This mode rejects `--trajectory` and custom `--suite` inputs. Training rows are still audited against all generated questions and groups before scoring.
- Match each probe and request ID across policies. Encode answer pass as 1 and fail as 0. Missing, repeated, unknown or misgrouped results abort the comparison. The two `private/pairs-*.jsonl` files go to the verified CLI with strict matching. The signed change is **candidate minus recent**, or (gains − losses) / matched answers. Each scenario has the same weight because all contain three answers.
- The CLI resamples whole scenarios with replacement, 2,000 draws of the original group count, bootstrap seed 1729. At defaults the exploratory 95% percentile interval is **+11.11 to +33.33 percentage points**. Fewer than 10 groups withhold the interval. Below 30 groups coverage may be poor. A collapsed interval cannot show unseen variation. Grouped runs omit the independent-pair McNemar test. Resampling assumes independent, representative groups. Repeated templates and fixed family counts limit that assumption. This exercise supports no claim about a model, population or generalization.

Read `private/paired.json` for full warnings and `private/paired-summary.json` for family counts and the paired table. JSON uses fractions. The manifest records both locks, the generation settings and the score summary. Replay regenerates the suite and checks it against the saved copy. A passing run uses strict trace export. The review packet contains aggregate comparisons and ordered outcomes. It excludes raw prompts, ticket IDs, request hashes and the generation seed. Inspect it manually before sharing.

## Replay a conversation with feedback

```sh
python3 starter.py run --trajectory --out runs/handoff
python3 starter.py replay runs/handoff
python3 starter.py run --trajectory --candidate stale --out runs/stale-loop
```

The last command should exit **1**, even though its answer count improves. Look at `private/report.md` for the decision, then open `private/evidence.html` for the precise missing and disallowed message IDs. The HTML is local and includes identifiers. Do not share it.

| Eight turns, two tickets | Correct answers | Answer regressions | Outcome |
| --- | ---: | ---: | --- |
| recent | 6/8 | baseline | only the last two messages |
| latest | 8/8 | 0 | ready for review |
| stale | 7/8 | 1 | blocked at the locker correction |

The [handoff suite](fixtures/handoff.json) inserts each policy's real reply into its own next same-ticket request. On turn 4 the stale policy retrieves the old reply despite the new locker notice. Turn 5 belongs to another ticket. Turn 6 can repeat the **wrong** answer faithfully and pass its copy check. After a detour, turn 8 uses a fixed target to verify the current desk record independently. The two policies can see different histories. These comparisons measure end-to-end outcomes.

The driver calls `trajectory next` once per prefix, checks for completion, calls `trajectory score` on the ordered replies and runs `compare`. Each policy has separate `private/<policy>-requests.jsonl` and `private/<policy>.jsonl` files. The adapter sees only the window and its own per-ticket memory. It never reads labels. In this demo a question beginning with “Repeat ” recalls the preceding generated reply. Other turns ask for the desk locker. The stale control favors an old reply for “replacement”. A `copy` label must point to a required earlier same-ticket `turn-N-a` and replaces `answers`. This mode accepts 0–320 window messages, at most 256 events, a 256 KiB suite and 64 turns.

## Propose a split change without scoring it

**Already using grouped cross-validation?** [Audit all three folds](examples/fold_review.md) to see why separating tickets can still leak a repeated question, and why a passing split check can leave contradictory labels.

```sh
python3 starter.py run --trajectory --train fixtures/leaky.jsonl --propose-repair --out runs/plan
```

**Expected exit 1.** A failed original audit always stops execution. On failure this flag asks EvalSplit Guard to `repair --lock-near` the question projection in a separate directory. Read `private/proposal/status.json` for moves, `repair.json` for components and before/after audits, `candidate.jsonl` for the proposed rows, and `audit.json` for the independent recheck. If there is no feasible plan, only the status file may be present.

Here the original two findings drop to zero by moving one training example into test. **A model already trained on it has seen the test question.** Do not reuse the proposal as a test suite. Review the groups, reconstruct the datasets, retrain where applicable and use a fresh holdout. The starter never scores a proposal. It accepts no time fields and does not evaluate chronological safety or semantic contamination.

## Inspect a strict trace

```sh
python3 starter.py run --strict-share --out runs/metrics
python3 starter.py replay runs/metrics
```

Every passing `run` exercise applies masking and exact-field checks, projects ordered scores with TraceSafe `--strict`, then invokes its separate `--check` and compares every event with the original score. With `--strict-share`, `--paired` or `--trajectory`, the **exact checked bytes** become `review/traces.jsonl`. Replay checks them again. Records are ordered by baseline then candidate, with one-based `step` restarting for each. The four events are history, retrieval, available and answer. The states `ok`, `error` and `skipped` map to pass, fail and unknown. A schema-valid change still fails the manifest comparison.

For compatibility, the default seven-question run preserves the old masked trace layout. Its metrics-v1 file stays in `private/metrics.jsonl`. Only that projection goes through TraceSafe's canonical checker. The HTML and summary are generated separately from validated statuses and counts. Strict format checks cannot establish anonymity, correctness of annotations or safety to publish. Event order and counts may be identifying. Always review manually.

## Break the pipeline on purpose

Each command below should exit nonzero. Use a **new output directory** each time. No failing run produces `review/`.

```sh
python3 starter.py run --out runs/leak --train fixtures/leaky.jsonl
python3 starter.py run --out runs/bug --candidate stale
python3 starter.py run --out runs/unsafe --rules fixtures/weak.json
```

| Exit | Meaning | Where to look |
| ---: | --- | --- |
| 0 | Run passed, or fetch completed | Inspect `review/` for `run`, or `private/report.md` for `stateful` or `judges` |
| 1 | Split finding, probe regression or failed exercise check | `private/audit.json`, `gate.json` and `comparison.json` when reached. For judges see `private/summary.json` |
| 2 | Bad input, existing output, runtime error or replay mismatch | Check schemas, limits, file inventory and interpreter version |
| 3 | Missing, modified or unavailable dependency | Move the affected cache aside, then repeat the matching fetch from a trusted checkout |
| 4 | Redaction failed or the resulting records violated the allowlist | Inspect rules and `private/redaction.json` if present |

1. The leaky input adds a duplicate question from the same ticket. The two findings are one exact match and one shared group. Export stops.
2. In the stale run, inspect `private/stale.json` for `corrected`. History includes `a7`, retrieval returns disallowed `a2`, available evidence passes and the answer fails. The same error occurs on `rescheduled`. A lookup can also improve one delayed answer, so the gate counts regressions per probe and metric even when other cells improve.
3. The weak policy leaves the nested observation visible. TraceSafe can apply that policy successfully. The starter independently rejects the result.

## How the stages connect

- [EvalSplit Guard](https://github.com/mabjjack-commits/evalsplit-guard/tree/aac2d867956627dc5b89627a2a52c75358846f25) audits the reference training rows and the **actual test questions** from the suite, grouped by session. Any finding blocks the run. The default near-match threshold is 0.8 using character trigrams. This checks questions and group overlap only. Dialogue bodies and semantic paraphrases can escape detection. The training file is used only for this audit.
- [Context Replay Lab](https://github.com/mabjjack-commits/context-replay-lab/tree/e10507fdc0eb800d405811674e2da64cce511158) exports unlabeled prefix requests. [The adapter](adapter.py) filters by session and reads recent turns plus optional lookup hits. Each policy returns observed IDs and an answer bound to the same request ID. The upstream scorer measures required history, retrieval including blocked hits, union coverage including session isolation, and trimmed case-insensitive answer matching. Its comparator checks the same suite. Zero regressions across all four metrics and all candidate retrieval, available and answer cells passing are required. Unknowns cannot satisfy those requirements.
- [TraceSafe](https://github.com/mabjjack-commits/trace-safe-cli/tree/d9689f8cd63767dea98b9eefa4512bd069ac9588) previews and masks one raw record per policy per question. Built-in rules mask payloads, email and authorization. Explicit paths mask session and observation. A literal masks a dispatch note. Each transformed row must equal an independently constructed record containing only ordinal, policy, four statuses and seven fixed masks. Only then does the starter assemble the review packet.

**Keep `private/` and `manifest.json` local.** They contain input copies, raw traces or identifying hashes. Even `private/masked.jsonl` can contain unmasked values from a failed check. Only `review/report.html`, `review/summary.json` and `review/traces.jsonl` are intended for manual review before sharing. There is no upload step. Use synthetic data only. Pattern matching cannot guarantee anonymity. Keep outputs under ignored `runs/` and custom inputs outside version control.

## Change a case

```sh
python3 starter.py run --out runs/short --window 0
python3 starter.py run --out runs/custom --suite fixtures/repair.json --train fixtures/train.jsonl
python3 -m unittest discover -s tests -v
```

- [Training rows](fixtures/train.jsonl) use one JSON object per line with exactly `id`, `group` and `text`. Keep row IDs distinct from test probe IDs. [The suite](fixtures/repair.json) is an ordered JSON array of messages and labeled probes. Required and avoided IDs must already exist in that session. Change the first expected answer alone to `WRONG`. Both policies will miss it, and the absolute gate should still block the run even with zero regressions.
- To add a fact, give an assistant message the exact form `Pickup locker = AMBER-2` or `Collection time = 20:10`. Values accept ASCII letters, digits, colons and hyphens. Questions must mention the field name. The adapter returns locker then time, using `NONE` for each absent value. `--window` accepts 0–512. Edit `respond` to experiment with another local policy. Keep `request_id` and `probe`, report observed history and retrieved message IDs, and return a string answer. No command is loaded from a fixture.
- In independent mode each input is limited to 512 KiB, the suite to 512 events and 1–64 probes, and exported requests to 2 MiB. Upstream limits also apply, including 64 KiB for redaction rules and 8 MiB for traces. Use UTF-8 JSON without a byte order mark. Other encodings, blank training rows and non-string training values are rejected. Unicode is welcome in dialogue text. Only ASCII characters are accepted in the structured fact syntax, even for case-insensitive matches. A malformed run may leave an incomplete private directory.

## Reproduce the evidence

For runs created with [c4ab41c](https://github.com/mabjjack-commits/agent-eval-starter/tree/c4ab41cd7462f7a0712c733f96bb0fd84f579c3a), replay with that checkout and its original Python version. The CLI fix changes the hash of `starter.py`. Existing manifests remain bound to their original source. Do not edit their hashes to force a match.

For `run`, manifest schema 2 includes the split digest, optional proposal outcome, score gate, strict export and independent check. A null stage was skipped. Run earlier schema 1 manifests with the [original starter](https://github.com/mabjjack-commits/agent-eval-starter/tree/1efaad8ae994e1b41e4170621ba16aee6533bcff) and its original lock. Keep a separate cache for each version. Source hashes change across releases. Use the [matching paired release](https://github.com/mabjjack-commits/agent-eval-starter/tree/8ec47226cf28f0d8acd24d903a2f4f942c7ef8e0) for its existing manifests. Keep the [stock release](https://github.com/mabjjack-commits/agent-eval-starter/tree/b4dbd8787ead0eac8d4d68cb6161c84df416868f) for runs made with it.

`replay` verifies the local file inventory, runs again in a temporary directory using the saved inputs and compares the full manifest, including source and file SHA-256 values, pinned commits, configuration and exact Python version. A matching replay returns the **original exit code**, including 1 or 4. Extra files, scan errors, empty directories, symlinks and special files invalidate the inventory. Check stable local directories only. This comparison does not detect concurrent writes reliably or compare permissions. Use the same runtime. Manifests detect drift and are unsigned. Replay only your own trusted runs.

Without flags, `fetch` contacts GitHub codeload for the three fixed commits. It checks each listed regular file against SHA-256 before installing source and original licenses. No archive scripts or installers are run. Every evaluation copies verified bytes into a fresh directory and invokes the upstream CLIs with isolated Python. The lock and local project code are trusted inputs. [Third-party notices](THIRD_PARTY.md) preserve the MIT licenses, including the optional statistics, stock and judge dependencies.

To review a lock update, compare the upstream sources and licenses at the exact commits, check the file allowlist in `locked_tools.py`, then independently hash the source files including the offline viewer assets. Use a fresh cache, run all exercises and the negative tests, and compare the original seven scores before adopting a new lock. Never regenerate hashes merely to silence a failed download.

[CI](.github/workflows/ci.yml) targets a standard Ubuntu runner on public repositories. It fetches explicitly, runs all five modes, verifies replay and runs the tests. It uploads no artifacts.
