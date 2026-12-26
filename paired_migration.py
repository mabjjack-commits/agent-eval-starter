"""Offline, side-by-side migration of one fixed grouped binary comparison."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile

import upgrade_check as checks
from locked_tools import DependencyError, PAIRED, ROOT, sha, unique_keys
from pipeline import INPUTS, SOURCE, InputError, read, run_stages, stages
from review import encode

USAGE = """python3 paired_migration.py run              write a new JSON report to stdout
python3 paired_migration.py verify FILE.json re-run and compare exact bytes
Requires python3 upgrade_check.py fetch. No installation or default lock changes.
0 matched, 1 incompatible, 2 invalid request, evidence or environment."""
COMMITS = {"baseline": "7396a1c3b902f2bd10b0ee1bef55adf688f18cea",
           "candidate": "d4932fd00e8dee649d871e1b72f534f3e87d7bed"}
SOURCES = (*SOURCE, "paired_demo.py", "stock_demo.py", "judge_demo.py",
           "upgrade_check.py", "paired_migration.py")
FIELDS = set("""schema_version tool_version kind metric unit coverage independence_unit
                independent_units baseline_mean candidate_mean delta table gates regression_policy
                mcnemar bootstrap estimand scope warnings""".split())
SCHEMA = "starter-paired-migration/v1"


class Blocked(Exception):
    """Only fixed diagnostic labels are shown."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def decode(raw):
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    checks.canonical(doc)  # rejects nonfinite values, including overflow
    return doc


def unpack(proc, expected_exit, version):
    require(proc.returncode == expected_exit, "paired-exit")
    try:
        doc = decode(proc.stdout)
    except (ValueError, RecursionError) as exc:
        raise Blocked("paired-json") from exc
    require(isinstance(doc, dict) and set(doc) == FIELDS, "paired-fields")
    require(doc["tool_version"] == version and type(doc["schema_version"]) is int
            and doc["schema_version"] == 1, "paired-version")
    return doc


def consume(old, new, expected_exit):
    """Accept one exact version transition. Keep both original reports intact."""
    reference = unpack(old, expected_exit, "0.2.0")
    doc = unpack(new, expected_exit, "0.3.0")
    # The baseline is the real locked CLI on the same rows. Compare every other
    # value, including nested types, interval, warnings and direction policy.
    for key in sorted(FIELDS - {"tool_version"}):
        require(checks.canonical(reference[key]) == checks.canonical(doc[key]), key)
    table = doc["table"]
    delta = (table["fail_pass"] - table["pass_fail"]) / 45
    require(doc["kind"] == "binary" and doc["metric"] == "answer" and doc["unit"] == "pass"
            and doc["independence_unit"] == "group" and doc["independent_units"] == 15
            and doc["coverage"]["matched"] == 45 and doc["mcnemar"] is None
            and doc["regression_policy"]["direction"] == "higher"
            and doc["regression_policy"]["max_regression"] == "0"
            and doc["gates"] == [{"rule": "min_delta", "threshold": "0", "passed": not expected_exit}]
            and sum(table.values()) == 45 and doc["delta"] == delta
            and int(delta < 0) == expected_exit, "paired-semantics")
    return doc


def inspect_before(matrix):
    """No unrelated incompatibility may be waived by the adapter."""
    require(matrix["exit"] == 1 and matrix["first_difference"] == PAIRED + ".forward.tool_version"
            and set(matrix["tools"]) == set(checks.TOOLS)
            and set(matrix["exercises"]) == set(checks.EXERCISES), "legacy-matrix")
    exits = {}
    for name, row in matrix["tools"].items():
        for test in row["probes"]:
            a, b = test["baseline"], test["candidate"]
            require(a["exit"] == b["exit"] == test["expected_exit"], "probe-exit")
            require(checks.difference(a, b) == ("tool_version" if name == PAIRED else None),
                    "probe-fields")
            if name == PAIRED:
                require((a["tool_version"], b["tool_version"]) == ("0.2.0", "0.3.0"),
                        "paired-version")
            exits[name + "/" + test["case"]] = b["exit"]
    require(len(exits) == 15, "probe-coverage")
    for case, result in matrix["exercises"].items():
        if case == "paired":
            require(result["candidate"] == {"exit": None, "error": "consumer-rejected"},
                    "legacy-paired")
        else:
            require(result["candidate"] == result["baseline"], "exercise-" + case)
    return exits


def adapted(sets, temp, matrix):
    old = temp / "old-runs/paired"
    attempted = temp / "new-runs/paired"
    engines = [checks.Engines(temp / side, sets[side]) for side in checks.SETS]
    # Both legacy consumers produced these rows via paired_demo.project before
    # the candidate stopped. Never accept or rewrite a stored user run.
    for name in (*INPUTS, "pairs-baseline.jsonl", "pairs-candidate.jsonl"):
        require(read(old / name) == read(attempted / name), "paired-input")
    comparisons = {}
    for tool, case, code, args, _ in checks.probes(temp / "old-runs"):
        if tool != PAIRED:
            continue
        inputs = (attempted / args[0].name, attempted / args[1].name)
        a, b = (engine.invoke(PAIRED, *inputs, *args[2:]) for engine in engines)
        comparisons[case] = consume(a, b, code)
        if case == "forward":
            require(checks.canonical(decode(a.stdout)) == checks.canonical(decode(read(old / "paired.json"))),
                    "reference-drift")
    require(set(comparisons) == {"forward", "reversed"}, "paired-directions")

    # Run all ordinary per-probe and strict export checks on the exact suite.
    # The grouped gate above is separate so the old parser never sees a
    # rewritten version string. No share packet escapes this temporary tree.
    folder = temp / "adapted"
    folder.mkdir()
    for name in INPUTS:
        (folder / name).write_bytes(read(attempted / name))
    config = dict(candidate="latest", window=2, trajectory=False, strict_share=True,
                  propose_repair=False)
    code, _ = run_stages(engines[1], folder, config)
    require(code == 0, "item-or-share-gate")
    for name in ("requests.jsonl", "recent.jsonl", "latest.jsonl", "recent.json", "latest.json"):
        require(read(folder / name) == read(attempted / name), "paired-evidence")
    gate = stages(folder, code)
    require(checks.digest(gate) == matrix["exercises"]["paired"]["baseline"]["gate_sha256"],
            "paired-gates")
    return comparisons, gate, code


def run(temp):
    sets = checks.locks()
    if any(sets[side][PAIRED]["commit"] != commit for side, commit in COMMITS.items()):
        raise DependencyError
    matrix = checks.compare(sets, temp)
    probes = inspect_before(matrix)
    reports, gate, paired_exit = adapted(sets, temp, matrix)
    exercises = {name: row["candidate"]["exit"] for name, row in matrix["exercises"].items()}
    exercises["paired"] = paired_exit
    return dict(schema=SCHEMA, python=sys.version.split()[0],
                source_sha256={name: sha(read(ROOT / name)) for name in SOURCES},
                lock_sha256={**checks.DEFAULTS, **checks.CANDIDATE},
                commits={side: {k: v["commit"] for k, v in lock.items()} for side, lock in sets.items()},
                legacy=dict(exit=matrix["exit"], first_difference=matrix["first_difference"],
                            matrix_sha256=checks.digest(matrix)),
                adapted=dict(exit=0, probe_exits=probes, exercise_exits=exercises,
                             paired=reports, stages=gate),
                scope="Fixed synthetic comparison only. No change to default dependencies.")


def main(args):
    if args in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    verify = len(args) == 2 and args[0] == "verify" and not args[1].startswith("-")
    if args != ["run"] and not verify:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if verify:
            saved = read(Path(args[1]), 128 * 1024)
            doc = decode(saved)
            if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
                raise ValueError
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".upgrade-") as tmp:
            raw = encode(run(Path(tmp))).encode("ascii")
        if verify:
            if raw != saved:
                raise ValueError
            print("Verified migration report byte for byte. Defaults unchanged.")
        else:
            sys.stdout.buffer.write(raw)
        return 0
    except Blocked as exc:
        print("Migration blocked:", exc, file=sys.stderr)
        return 1
    except (DependencyError, checks.BaselineError, InputError, subprocess.TimeoutExpired,
            OSError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        print("Unverified. Check locks, isolated cache, runtime and report.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
