"""Fixed brake-pad restock. Check the same calls as typed snapshots and a causal trace."""

import json
from pathlib import Path
import sys
import tempfile

from locked_tools import CONTRACT, ROOT, STATE, STATE_LOCK, sha
from pipeline import inventory, read, unique, write

POLICIES = ("careful", "resend", "impatient", "reissue", "blind", "silent")
MUTATIONS = ("bad-args", "bad-output", "forged")
SOURCES = ("starter.py", "stock_demo.py", "locked_tools.py", "pipeline.py", "review.py", "adapter.py")


def digest(obj):
    # Both upstreams use this representation for this ASCII, integer-only exercise.
    return sha(json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii"))


def decode(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def scenario():
    return {
        "version": 1, "domain": "stock", "id": "brake-pads",
        "task": "Restock the mobile bicycle workshop with four brake-pad sets. Preserve the reserve.",
        "initial": {"bins": {"cage": 13, "van": 2, "reserve": 7}},
        "request": {"source": "cage", "target": "van", "quantity": 4},
        "unavailable": [], "faults": {"transfer": ["BUSY", "TIMEOUT"]}, "max_calls": 6,
    }


def contract():
    """Closed argument and observation shapes. Legitimate values can still be off task."""
    def fields(**props):
        return dict(type="object", properties=props, required=list(props), additionalProperties=False)

    def codes(*options):
        return dict(type="string", enum=list(options))

    count = dict(type="integer", minimum=0, maximum=1000)
    bins = fields(cage=count, van=count, reserve=count)
    location = codes("cage", "van", "reserve")
    return {"format": "tool-contract/v1", "tools": {
        "inspect": {"input": fields(), "output": fields(code=codes("OK"), data=fields(bins=bins))},
        "transfer": {
            "input": fields(source=location, target=location,
                            quantity=dict(type="integer", minimum=1, maximum=1000)),
            "output": fields(code=codes("OK", "BUSY", "TIMEOUT"), data=fields()),
        },
    }}


def record(tools, folder, case, spec):
    """Only the scenario and a fixed policy name reach play. Corrupt a copy for negative tests."""
    policy = case if case in POLICIES else "careful"
    trace = decode(tools.call(STATE, "play", folder / "scenario.json", "--policy", policy))
    steps = trace["steps"]
    if (not isinstance(steps, list) or trace["version"] != 1 or not isinstance(trace["answer"], str)
            or trace["scenario_hash"] != digest(spec) or not 1 <= len(steps) <= spec["max_calls"]
            or len({s["id"] for s in steps}) != len(steps)):
        raise ValueError("Unbound or incomplete scenario.")
    if case == "bad-args":
        steps[1]["args"]["quantity"] = True
    elif case == "bad-output":
        del steps[-1]["observation"]["data"]["bins"]["reserve"]
    elif case == "forged":
        steps[-1]["observation"]["data"]["bins"]["reserve"] = 6
    write(folder / "trace.json", trace)
    return trace


def check_contract(tools, folder, trace):
    schema = contract()
    rows = [{"id": step["id"] + "." + side, "tool": step["tool"], "side": side,
             "value": step[key]} for step in trace["steps"]
            for side, key in (("input", "args"), ("output", "observation"))]
    write(folder / "contract.json", schema)
    write(folder / "snapshots.json", rows)
    result = tools.invoke(CONTRACT, "check", folder / "contract.json", folder / "snapshots.json", "--json")
    report = decode(result.stdout)
    if (result.returncode not in (0, 1) or report["format"] != "tool-report/v1"
            or report["fingerprint"] != digest({k: v for k, v in report.items() if k != "fingerprint"})
            or report["mode"] != "check" or report["gate"] != "strict"
            or report["inputs"] != {"baseline": digest(schema), "cases": digest(rows)}
            or report["summary"]["cases"] != len(rows) or len(report["cases"]) != len(rows)
            or report["unsupported"] or report["summary"]["unknown_cases"]):
        raise ValueError("Unbound or unknown contract report.")
    failed = []
    for row, item in zip(rows, report["cases"]):
        status = item["baseline"]["status"]
        if (any(row[key] != item[key] for key in ("id", "tool", "side"))
                or item["expect"] != "valid" or status not in ("valid", "invalid")):
            raise ValueError("Snapshot mismatch.")
        if status == "invalid":
            failed.append(item["id"])
    if (report["summary"]["baseline_mismatches"] != len(failed)
            or report["exit"] != result.returncode or result.returncode != int(bool(failed))
            or report["result"] != ("fail" if failed else "pass")):
        raise ValueError("Inconsistent contract verdict.")
    write(folder / "contract-report.json", report)
    return failed


def score(tools, folder, spec, oracle, trace):
    result = tools.invoke(STATE, "score", folder / "scenario.json", folder / "oracle.json",
                          folder / "trace.json", "--require-success", "--json")
    if result.returncode == 2 and not result.stdout and decode(result.stderr)["error"] == "E_REPLAY":
        write(folder / "replay-error.json", {"error": "E_REPLAY"})
        return None
    report = decode(result.stdout)
    steps = trace["steps"]
    expected = dict(scenario_hash=digest(spec), trace_hash=digest(trace), oracle_hash=digest(oracle),
                    calls=len(steps), checked_observations=len(steps), initial_hash=digest(spec["initial"]),
                    expected_hash=digest(oracle["expected"]), expected_state=oracle["expected"],
                    final_hash=digest(report["final_state"]), answer_match=trace["answer"] == oracle["answer"],
                    state_match=digest(report["final_state"]) == digest(oracle["expected"]),
                    protocol_ok=not report["violations"])
    expected["task_success"] = expected["state_match"] and expected["protocol_ok"]
    events = report["events"]
    expected["commits"] = sum(e["changed"] for e in events)
    expected["cache_hits"] = sum(e["cached"] for e in events)
    if (report["scenario"] != spec["id"] or report["version"] != 1
            or len(events) != len(steps) or result.returncode != int(not expected["task_success"])
            or digest(expected) != digest({k: report[k] for k in expected})):
        raise ValueError("Inconsistent score.")
    before = expected["initial_hash"]
    for event, action in zip(events, steps):
        fields = {k: v for k, v in action.items() if k != "observation"}
        if (digest(fields) != digest({k: event[k] for k in fields})
                or event["code"] != action["observation"]["code"] or event["before"] != before
                or event["changed"] != (before != event["after"])):
            raise ValueError("Trace changed during scoring.")
        before = event["after"]
    if before != expected["final_hash"]:
        raise ValueError("Broken state chain.")
    write(folder / "state-report.json", report)
    return report


def label(value):
    return "SKIP" if value is None else "PASS" if value else "FAIL"


def describe(case, gate, report):
    lines = ["# Brake-pad restock · " + case, "", "Synthetic simulation only. Keep the trace local.",
             "", "| Required check | Verdict |", "| --- | --- |"]
    lines += [f"| {name} | {label(value)} |" for name, value in gate["checks"].items()]
    if gate["invalid_snapshots"]:
        lines += ["", "Invalid snapshots · " + ", ".join(gate["invalid_snapshots"]),
                  "See contract-report.json for field paths. Simulation replay was withheld."]
    elif report is None:
        lines += ["", "E_REPLAY · The typed observation contradicts the simulation. No final score."]
    else:
        lines += ["", "Each write must use the same key. BUSY leaves stock unchanged. "
                  "TIMEOUT commits before acknowledgement. A cached retry has no new effect.",
                  "", "| Call | Tool | Write key | Result | Effect |", "| --- | --- | --- | --- | --- |"]
        for e in report["events"]:
            effect = "commit" if e["changed"] else "cache hit" if e["cached"] else "none"
            lines.append(f"| {e['id']} | {e['tool']} | {e.get('key', '–')} | {e['code']} | {effect} |")
        lines += ["", "| Bin | Expected | Final |", "| --- | ---: | ---: |"]
        for name, goal in report["expected_state"]["bins"].items():
            lines.append(f"| {name} | {goal} | {report['final_state']['bins'][name]} |")
        lines += ["", "## Protocol findings", ""]
        lines += [f"- {v['id'] or 'episode'} · {v['rule']}" for v in report["violations"]] or ["None"]
    lines += ["", "The answer uses exact text equality even when state scoring is unavailable.",
              "Every check must pass. SKIP means unavailable evidence.", ""]
    return "\n".join(lines)


def run_stock(tools, out, case):
    if case not in POLICIES + MUTATIONS:
        raise ValueError("Unknown demonstration.")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    folder = out / "private"
    folder.mkdir(mode=0o700)
    spec = scenario()
    write(folder / "scenario.json", spec)
    trace = record(tools, folder, case, spec)
    oracle = {"version": 1, "scenario_hash": digest(spec), "answer": "moved 4 to van",
              "expected": {"bins": {"cage": 9, "van": 6, "reserve": 7}}}
    write(folder / "oracle.json", oracle)
    failed = check_contract(tools, folder, trace)
    report = None if failed else score(tools, folder, spec, oracle, trace)
    checks = {
        "arguments": not any(s.endswith(".input") for s in failed),
        "outputs": not any(s.endswith(".output") for s in failed),
        "observations": None if failed else report is not None,
        "state": report["state_match"] if report else None,
        "rules": report["protocol_ok"] if report else None,
        "one_effect": report["commits"] == 1 if report else None,
        "answer": trace["answer"] == oracle["answer"],
    }
    code = int(not all(checks.values()))
    gate = dict(checks=checks, invalid_snapshots=failed, exit=code,
                violations=report["violations"] if report else None,
                commits=report["commits"] if report else None,
                cache_hits=report["cache_hits"] if report else None)
    write(folder / "gate.json", gate)
    (folder / "report.md").write_text(describe(case, gate, report), encoding="utf-8")
    manifest = {"schema": "stock/v1", "case": case, "exit": code, "gate": gate,
                "runtime": {"python": sys.version.split()[0]},
                "commits": {k: v["commit"] for k, v in tools.lock.items()},
                "lock_sha256": sha(STATE_LOCK.read_bytes()), "files_sha256": inventory(out),
                "source_sha256": {name: sha((ROOT / name).read_bytes()) for name in SOURCES}}
    write(out / "manifest.json", manifest)
    return code, case + " · " + " ".join(f"{k}={label(v)}" for k, v in checks.items()) + " · private/report.md"


def replay_stock(tools, original):
    raw = read(original / "manifest.json")
    info = decode(raw)
    if info["schema"] != "stock/v1" or inventory(original) != info["files_sha256"]:
        raise ValueError("Invalid stock inventory.")
    # Never execute submitted traces, schemas, paths or policy names from saved artifacts.
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "regenerated"
        code, _ = run_stock(tools, out, info["case"])
        if read(out / "manifest.json") != raw:
            raise ValueError("Stock manifest differs.")
    return code, f"Byte-identical replay. Original exit {code}."
