# Agent Eval Starter

[简体中文](README.zh-CN.md) · MIT · Python standard library · No API keys

A mechanic moves a repaired wheel from locker JADE-8 to AMBER-2. The assistant can see the correction, yet a stale lookup sends the rider to the original locker. **Which step failed?** Replay two interleaved repair tickets, inspect the evidence behind each answer and test whether a trace is ready for human review.

All tickets, contacts and credentials are fictional. The adapter uses deterministic string rules. The counts below measure the included seven checks only. No model is trained or called.

## Quick start

Run from the project root with Python 3.9+ on macOS or Linux. The filesystem must support hard links. No package installation is required.

```sh
python3 starter.py fetch
python3 starter.py run --out runs/demo
python3 starter.py replay runs/demo
```

Only `fetch` needs network access. Inspect [the lock](tools.lock.json) and [installer](locked_tools.py) before running it. To move to an offline machine, copy this project with its verified `.tools/` directory. A missing cache never triggers an automatic download.

Open `runs/demo/review/report.html` locally. The last row shows how many probes passed with the recent window alone and with the newest matching record retrieved. These are the expected results at the default two-message window.

| Policy | History | Retrieval | Available | Answer | Regressions vs recent |
| --- | ---: | ---: | ---: | ---: | ---: |
| recent | 5/7 | 1/7 | 5/7 | 5/7 | baseline |
| latest | 5/7 | 7/7 | 7/7 | 7/7 | 0 |
| stale | 5/7 | 4/7 | 6/7 | 4/7 | 2 |

The unassigned ticket needs no evidence and expects `NONE`. That explains the one retrieval pass with an empty retrieval list. History can fail even when retrieval repairs the answer.

## Break the pipeline on purpose

Each command below should exit nonzero. Use a **new output directory** each time. No failing run produces `review/`.

```sh
python3 starter.py run --out runs/leak --train fixtures/leaky.jsonl
python3 starter.py run --out runs/bug --candidate stale
python3 starter.py run --out runs/unsafe --rules fixtures/weak.json
```

| Exit | Meaning | Where to look |
| ---: | --- | --- |
| 0 | Run passed, or fetch completed | Inspect all three files in `review/` after a run |
| 1 | Split finding, probe regression or failed candidate requirement | `private/audit.json`, `gate.json` and `comparison.json` when reached |
| 2 | Bad input, existing output, runtime error or replay mismatch | Check schemas, limits, file inventory and interpreter version |
| 3 | Missing, modified or unavailable dependency | Move any existing `.tools/` aside and explicitly fetch again from a trusted checkout |
| 4 | Redaction failed or the resulting records violated the allowlist | Inspect rules and `private/redaction.json` if present |

1. The leaky input adds a duplicate question from the same ticket. The two findings are one exact match and one shared group. Export stops.
2. In the stale run, inspect `private/stale.json` for `corrected`. History includes `a7`, retrieval returns disallowed `a2`, available evidence passes and the answer fails. The same error occurs on `rescheduled`. A lookup can also improve one delayed answer, so the gate counts regressions per probe and metric even when other cells improve.
3. The weak policy leaves the nested observation visible. TraceSafe can apply that policy successfully. The starter independently rejects the result.

## How the stages connect

- [EvalSplit Guard](https://github.com/mabjjack-commits/evalsplit-guard/tree/70492620c1e3fb561ab83306f4631128ff7de40b) audits the reference training rows and the **actual test questions** from the suite, grouped by session. Any finding blocks the run. The default near-match threshold is 0.8 using character trigrams. This checks questions and group overlap only. Dialogue bodies and semantic paraphrases can escape detection. The training file is used only for this audit.
- [Context Replay Lab](https://github.com/mabjjack-commits/context-replay-lab/tree/0c28fbbc415059a2df273f2f2790b7df2cb16e55) exports unlabeled prefix requests. [The adapter](adapter.py) filters by session and reads recent turns plus optional lookup hits. Each policy returns observed IDs and an answer bound to the same request ID. The upstream scorer measures required history, retrieval including blocked hits, union coverage including session isolation, and trimmed case-insensitive answer matching. Its comparator checks the same suite. Zero regressions across all four metrics and all candidate retrieval, available and answer cells passing are required. Unknowns cannot satisfy those requirements.
- [TraceSafe](https://github.com/mabjjack-commits/trace-safe-cli/tree/5dbef63436e85378302c10f878cdc0f83102c218) previews and masks one raw record per policy per question. Built-in rules mask payloads, email and authorization. Explicit paths mask session and observation. A literal masks a dispatch note. Each transformed row must equal an independently constructed record containing only ordinal, policy, four statuses and seven fixed masks. Only then does the starter assemble the review packet.

**Keep `private/` and `manifest.json` local.** They contain input copies, raw traces or identifying hashes. Even `private/masked.jsonl` can contain unmasked values from a failed check. Only `review/report.html`, `review/summary.json` and `review/traces.jsonl` are intended for manual review before sharing. There is no upload step. Use synthetic data only. Pattern matching cannot guarantee anonymity. Keep outputs under ignored `runs/` and custom inputs outside version control.

## Change a case

```sh
python3 starter.py run --out runs/short --window 0
python3 starter.py run --out runs/custom --suite fixtures/repair.json --train fixtures/train.jsonl
python3 -m unittest discover -s tests -v
```

- [Training rows](fixtures/train.jsonl) use one JSON object per line with exactly `id`, `group` and `text`. Keep row IDs distinct from test probe IDs. [The suite](fixtures/repair.json) is an ordered JSON array of messages and labeled probes. Required and avoided IDs must already exist in that session. Change the first expected answer alone to `WRONG`. Both policies will miss it, and the absolute gate should still block the run even with zero regressions.
- To add a fact, give an assistant message the exact form `Pickup locker = AMBER-2` or `Collection time = 20:10`. Values accept ASCII letters, digits, colons and hyphens. Questions must mention the field name. The adapter returns locker then time, using `NONE` for each absent value. `--window` accepts 0–512. Edit `respond` to experiment with another local policy. Keep `request_id` and `probe`, report observed history and retrieved message IDs, and return a string answer. No command is loaded from a fixture.
- Each input is limited to 512 KiB, the suite to 512 events and 1–64 probes, and exported requests to 2 MiB. Upstream limits also apply, including 64 KiB for redaction rules and 8 MiB for traces. Use valid UTF-8 JSON. A malformed run may leave an incomplete private directory.

## Reproduce the evidence

`replay` verifies the local file inventory, runs again in a temporary directory using the saved inputs and compares the full manifest, including source and file SHA-256 values, pinned commits, configuration and exact Python version. A matching replay returns the **original exit code**, including 1 or 4. Extra files or changed code can cause a mismatch. Use the same runtime. Manifests detect drift and are unsigned. Replay only your own trusted runs.

`fetch` contacts GitHub codeload for the three fixed commits. It checks each listed regular file against SHA-256 before installing source and original licenses. No archive scripts or installers are run. Every evaluation copies verified bytes into a fresh directory and invokes the upstream CLIs with isolated Python. The lock and local project code are trusted inputs. [Third-party notices](THIRD_PARTY.md) preserve all three MIT licenses.

[CI](.github/workflows/ci.yml) targets a standard Ubuntu runner on public repositories. It fetches explicitly, runs the demo, verifies replay and runs the tests. It uploads no artifacts.
