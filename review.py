"""Build a human review packet using only generated ordinals, states and counts."""

from html import escape
import json

from locked_tools import TRACE

METRICS = ("history", "retrieval", "available", "answer")
PROTECTED = (
    "messages", "prompt", "email", "authorization", "session", "observation", "dispatch_note",
)


class ReviewError(Exception):
    pass


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, indent=2) + "\n"


def jsonl(rows):
    return "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows)


def records(requests, runs):
    """Construct the raw trace and a separate exact allowlist for each record."""
    for policy, observations, report in runs:
        for i, (req, obs, result) in enumerate(zip(requests[policy], observations, report["results"]), 1):
            states = {key: result[key]["status"] for key in METRICS}
            public = {"case": i, "policy": policy, **states}
            raw = dict(public, session=req["session"], messages=req["messages"],
                       prompt=req["question"], observation=obs, email="rider@example.invalid",
                       authorization="Bearer SYNTHETIC-ONLY", dispatch_note=f"DEMO-DISPATCH-{i}")
            yield raw, {**public, **dict.fromkeys(PROTECTED, "[MASKED]")}


def screen(tools, private, requests, runs):
    raw, expected = zip(*records(requests, runs))
    source = private / "trace.jsonl"
    masked = private / "masked.jsonl"
    source.write_text(jsonl(raw), encoding="ascii")
    args = (TRACE, source, "--rules", private / "rules.json")
    try:
        preview = json.loads(tools.call(*args, "--dry-run"))
        actual = json.loads(tools.call(*args, "--out", masked))
        (private / "redaction.json").write_text(encode(actual), encoding="ascii")
        clean = [json.loads(line) for line in masked.read_bytes().splitlines()]
        if (preview != actual or actual["records"] != len(expected)
                or encode(clean) != encode(expected)):
            raise ReviewError("Trace differs from the strict mask policy.")
        return clean, actual
    except ValueError as exc:
        raise ReviewError("TraceSafe could not apply the rules. Check paths and limits.") from exc


def summary(audit, runs, diff, redaction, window):
    return {
        "scope": "Synthetic bike repair exercise. Deterministic rules. No model.",
        "window": window,
        "split": {"rows": audit["splits"], "findings": audit["findings"]},
        "policies": {policy: report["summary"] for policy, _, report in runs},
        "changed_cells": len(diff["changes"]),
        "regressions": diff["regressions"],
        "redaction": {"records": redaction["records"], "counts": redaction["counts"]},
    }


def paired_notes(data):
    table, band = data["table"], data["interval_95"]
    observed = (f"{data['pairs']} matched answers in {data['groups']} scenarios. "
                f"Candidate minus recent {100 * data['delta']:+.2f} percentage points. "
                f"{table['fail_pass']} gained, {table['pass_fail']} lost.")
    if band is None:
        uncertainty = "Interval withheld because fewer than 10 scenarios were generated."
    else:
        uncertainty = (f"Exploratory 95% whole-scenario percentile range "
                       f"[{100 * band[0]:+.2f}, {100 * band[1]:+.2f}] percentage points "
                       f"({data['replicates']} draws, seed {data['bootstrap_seed']}). "
                       "Fewer than 30 blocks. Coverage may be poor.")
        if band[0] == band[1]:
            uncertainty += " The range collapsed. This does not imply certainty."
    caution = ("The sampling model assumes independent scenarios. Three answers per scenario share context. Repeated templates and synthetic inputs "
               "limit interpretation. No p-value or interval controls the regression gate.")
    verdict = "passed" if data["observed_gate"]["passed"] else "failed"
    policy = (f"Observed pass rate must stay level or improve. Aggregate check {verdict}. "
              "Individual regressions still block review.")
    return [observed, policy, uncertainty, caution]


def paired_panel(data):
    notes = "".join(f"<p>{escape(line)}</p>" for line in paired_notes(data))
    rows = "".join(f"<tr><th scope='row'>{escape(name)}</th><td>{row['pairs']}</td>"
                   f"<td>{row['baseline']}</td><td>{row['candidate']}</td></tr>"
                   for name, row in data["family_counts"].items())
    return (f"<h2>Paired answer changes</h2>{notes}"
            "<section><table><thead><tr><th>Family</th><th>Pairs</th><th>Recent passes</th>"
            f"<th>Candidate passes</th></tr></thead><tbody>{rows}</tbody></table></section>"
            '<p lang="zh-CN">同一场景三题一起重采样。区间仅用于探索，不能推断真实模型表现。</p>')


def page(stats, traces):
    before, after = stats["policies"]
    count = len(traces) // 2
    pairs = list(zip(traces[:count], traces[count:]))
    headings, totals, rows = [], [], []
    for metric in METRICS:
        headings.append(f'<th scope="col">{metric.title()}</th>')
        a, b = (p[metric]["pass"] for p in stats["policies"].values())
        totals.append(f"<td>{a} → {b} / {count}</td>")
    for left, right in pairs:
        cells = []
        for key in METRICS:
            start, end = left[key], right[key]
            label = f"{start} → {end}" if start != end else end
            cells.append(f'<td class="{escape(end)}">{escape(label)}</td>')
        rows.append(f'<tr><th scope="row">#{left["case"]:02d}</th>{"".join(cells)}</tr>')
    masks = stats["redaction"]
    mode = "Sequential feedback" if stats["trajectory"] else "Independent questions"
    trace_type = stats["trace_format"]
    advice = ("A repeat can pass even when the earlier answer was wrong. "
              "Read the correction and final slip checks together." if stats["trajectory"]
              else "These questions are independent. Generated replies never enter later history.")
    panel = ""
    if "paired" in stats:
        mode = "Matched fixed questions"
        advice = "Both policies see the same unlabeled requests. Each scenario contributes three rows."
        panel = paired_panel(stats["paired"])
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Bike repair · Agent Eval Starter</title>
<style>
body{{margin:0 auto;padding:6vw 5vw;max-width:58rem;font:17px/1.55 system-ui;
background:#fbfaf6;color:#172c32}}h1{{font-size:clamp(2rem,5vw,3.4rem);line-height:1.1;margin:.4em 0}}
header,footer{{border-top:3px solid #183c43;padding-top:1rem}}small{{font-weight:bold;letter-spacing:.1em}}
section{{overflow-x:auto;margin:2rem 0}}table{{border-collapse:collapse;width:100%;text-align:left;
white-space:nowrap;font-variant-numeric:tabular-nums}}td,th{{padding:.7rem;border-bottom:1px solid #ccd4d0}}
thead{{background:#183c43;color:white}}tfoot{{background:#e5eee9;font-weight:bold}}
.pass{{color:#14644a}}.fail{{color:#963c16;background:#fff0dc}}p{{max-width:48rem}}
</style>
<header><small>AGENT EVAL STARTER &nbsp; / &nbsp; SYNTHETIC REPLAY</small>
<h1>After-hours bike pickup</h1>
<p>{count} questions · {stats['split']['findings']} split findings ·
{stats['changed_cells']} changed cells · {stats['regressions']} regressions</p></header>
<main><h2>{escape(before)} → {escape(after)}</h2>
<p>{mode} · Recent window · {stats['window']} messages per ticket</p>
{panel}
<p>Each row follows the original question order. A single state means both policies agree.
The last row counts passes before and after. No model was run.</p>
<p>{advice}</p>
<section><table><thead><tr><th scope="col">Case</th>{''.join(headings)}</tr></thead>
<tbody>{''.join(rows)}</tbody><tfoot><tr><th scope="row">Passed</th>{''.join(totals)}</tr></tfoot></table></section>
<p><b>History</b> checks the recent window alone. <b>Retrieval</b> checks required and
disallowed hits. <b>Available</b> checks combined coverage and session isolation.
<b>Answer</b> compares the final string. An empty evidence requirement can pass without a hit.</p>
<p lang="zh-CN">每行对应一道合成题，依次核对近期历史、检索、合并证据和答案。单一状态代表两版一致。
历史窗口漏掉早期消息时，检索仍可补齐证据。结果仅用于验证规则和流水线。</p></main>
<footer>{masks['records']} trace records · {sum(masks['counts'].values())} masked values.
Metrics passed the TraceSafe check. Trace format · {trace_type}.
Record order follows the two policies above. Events follow the table columns from left to right.
Review all files before sharing. Counts and event order can still be identifying.</footer></html>
"""


def strict_export(tools, private, traces):
    """Project validated observations to ordered events and independently check the bytes."""
    states = {"pass": "ok", "fail": "error", "unknown": "skipped"}
    expected = [
        {"step": row["case"], "events": [{"status": states[row[key]]} for key in METRICS]}
        for row in traces
    ]
    source, export = private / "projection.jsonl", private / "metrics.jsonl"
    source.write_text(jsonl([{**row, **metrics} for row, metrics in zip(traces, expected)]),
                      encoding="ascii")
    try:
        projection = json.loads(tools.call(
            TRACE, source, "--strict", "--out", export, allowed=(0, 5),
        ))
        (private / "projection.json").write_text(encode(projection), encoding="ascii")
        if projection["result"] != "projectable":
            raise ReviewError("Strict projection rejected a metric.")
        check = json.loads(tools.call(TRACE, export, "--check", allowed=(0, 5)))
        (private / "check.json").write_text(encode(check), encoding="ascii")
        if (check["result"] != "conforms" or check["policy"] != "metrics-v1"
                or check["records"] != len(expected)):
            raise ReviewError("TraceSafe blocked the metrics packet.")
        actual = [json.loads(line) for line in export.read_bytes().splitlines()]
        if encode(actual) != encode(expected):
            raise ReviewError("Projected metrics differ from the scores.")
        return check
    except (KeyError, ValueError) as exc:
        raise ReviewError("Strict trace screening failed.") from exc


def local_report(folder, config, code, message):
    """A private explanation also exists for blocked runs. Never copy input text here."""
    def read(name):
        return json.loads((folder / name).read_bytes())

    split = read("audit.json")
    mode = "Sequential feedback" if config["trajectory"] else "Independent questions"
    if "groups" in config:
        mode = f"Paired scenarios · generation seed {config['seed']}"
    lines = [
        "# Bike repair · private run report", "", f"{mode} · window {config['window']} · exit {code}",
        "", message, "", "## Split audit", "",
        f"{split['rows']} rows, {split['findings']} findings. See audit.json for sample IDs.",
    ]
    proposal = folder / "proposal/status.json"
    if proposal.exists() and read("proposal/status.json")["created"]:
        status = read("proposal/status.json")
        checked = read("proposal/audit.json")
        moves = status["moves"]
        lines += [
            "", "## Repartition proposal", "",
            f"{len(moves)} rows moved. Independent audit found {checked['findings']} issues.",
            f"Candidate gate passed: {status['candidate_passed']}. Candidate scored: no.",
            f"Training rows moved into test: {status['train_to_test']}.",
            "Never treat previously seen examples as a fresh holdout. Review proposal/repair.json.",
            "Rebuild both training data and evaluation suites before any new evaluation.",
        ]
    if (folder / "paired-summary.json").exists():
        lines += ["", "## Paired answer changes", "", *paired_notes(read("paired-summary.json")),
                  "", "Full statistics and warnings are in paired.json."]
    if (folder / "gate.json").exists():
        gate = read("gate.json")
        lines += ["", "## Evidence", "",
                  "Cells show baseline → candidate. Open evidence.html locally for missing and blocked IDs.",
                  f"Required metrics failing: {', '.join(gate['failed_metrics']) or 'none'}.",
                  "", "| Turn | Target | History | Retrieval | Available | Answer |",
                  "| ---: | --- | --- | --- | --- | --- |"]
        probes = [q for q in read("suite.json") if "probe" in q]
        before = read("recent.json")["results"]
        after = read(config["candidate"] + ".json")["results"]
        for i, (q, a, b) in enumerate(zip(probes, before, after), 1):
            target = "fixed"
            if "copy" in q:
                target = "reply " + q["copy"].split("-")[1]
            cells = [f"{a[k]['status']} → {b[k]['status']}" for k in METRICS]
            lines.append(f"| {i} | {target} | " + " | ".join(cells) + " |")
        if config["trajectory"]:
            lines += ["", "Copy checks compare with each policy's own earlier reply. "
                      "An incorrect answer can be repeated faithfully. Inspect fixed targets too."]
    if code == 0:
        lines += ["", "## Review", "",
                  "Mask allowlist, strict projection and independent metrics-v1 check passed.",
                  "Check the review directory manually. Keep this report and all raw files private."]
    else:
        lines += ["", "Review packet withheld."]
    return "\n".join(lines) + "\n"
