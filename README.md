# Agent Eval Starter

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

Every passing run applies masking and exact-field checks, projects ordered scores with TraceSafe `--strict`, then invokes its separate `--check` and compares every event with the original score. With `--strict-share` or `--trajectory`, the **exact checked bytes** become `review/traces.jsonl`. Replay checks them again. Records are ordered by baseline then candidate, with one-based `step` restarting for each. The four events are history, retrieval, available and answer. The states `ok`, `error` and `skipped` map to pass, fail and unknown. A schema-valid change still fails the manifest comparison.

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
| 0 | Run passed, or fetch completed | Inspect all three files in `review/` after a run |
| 1 | Split finding, probe regression or failed candidate requirement | `private/audit.json`, `gate.json` and `comparison.json` when reached |
| 2 | Bad input, existing output, runtime error or replay mismatch | Check schemas, limits, file inventory and interpreter version |
| 3 | Missing, modified or unavailable dependency | Move any existing `.tools/` aside and explicitly fetch again from a trusted checkout |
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

Manifest schema 2 includes the split digest, optional proposal outcome, score gate, strict export and independent check. A null stage was skipped. Run earlier schema 1 manifests with the [original starter](https://github.com/mabjjack-commits/agent-eval-starter/tree/1efaad8ae994e1b41e4170621ba16aee6533bcff) and its original lock. Keep a separate cache for each version.

`replay` verifies the local file inventory, runs again in a temporary directory using the saved inputs and compares the full manifest, including source and file SHA-256 values, pinned commits, configuration and exact Python version. A matching replay returns the **original exit code**, including 1 or 4. Extra files, scan errors, empty directories, symlinks and special files invalidate the inventory. Check stable local directories only. This comparison does not detect concurrent writes reliably or compare permissions. Use the same runtime. Manifests detect drift and are unsigned. Replay only your own trusted runs.

`fetch` contacts GitHub codeload for the three fixed commits. It checks each listed regular file against SHA-256 before installing source and original licenses. No archive scripts or installers are run. Every evaluation copies verified bytes into a fresh directory and invokes the upstream CLIs with isolated Python. The lock and local project code are trusted inputs. [Third-party notices](THIRD_PARTY.md) preserve all three MIT licenses.

To review a lock update, compare the upstream sources and licenses at the exact commits, check the file allowlist in `locked_tools.py`, then independently hash the source files including the offline viewer assets. Use a fresh cache, run both exercises and the negative tests, and compare the original seven scores before adopting a new lock. Never regenerate hashes merely to silence a failed download.

[CI](.github/workflows/ci.yml) targets a standard Ubuntu runner on public repositories. It fetches explicitly, runs the demo, verifies replay and runs the tests. It uploads no artifacts.
