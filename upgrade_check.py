"""Compare two reviewed, fixed dependency sets against synthetic Starter exercises."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

import locked_tools as deps
from locked_tools import CONTRACT, JUDGE, PAIRED, REPLAY, ROOT, SPLIT, STATE, TRACE
from judge_demo import run_judges
from paired_demo import BOOT_SEED, REPEATS, generate
from pipeline import InputError, run_stages, stages, write
from starter import PANELS
from stock_demo import run_stock

# Exact digests bind commits and the file allowlists before any request, path or import.
DEFAULTS = {
    "tools.lock.json": "d314790bba6aba38038c33cc6c55e19b5c62efe97faadd2980b3b3c63774410d",
    "paired.lock.json": "300ff30428635c9c95fc7bfd9ffae980e596c32a5563840a00b78b9aeb62eda0",
    "stateful.lock.json": "b285d5373b3aba129bf216dcd470c775d4f567704d95b114e159c2e8dc14bea8",
    "judges.lock.json": "fb172b435b326df43bc088ccf41b20a6720bb2664d80f82c0f5470f56c013b57",
}
CANDIDATE = {"candidate.lock.json": "e93571e02116ac50e59f6e456cb1706c81a620c575ce4d8d6f9cf7838d95362f"}
FIXTURES = {
    "handoff.json": "be8fa6982b59201faf922b7ce7902f46c8d209fc99d08b06346eae4474795ff4",
    "leaky.jsonl": "d33f1f7514363189f8eadb20570b03c7cb282facff2ee7699c213def95e9d5fd",
    "redact.json": "e50936d6ea6bcf9851f970edbd7b614ed606c35643b89b0f89adf6bd2c4c4504",
    "repair.json": "ec4ad02e7903d9d61a67fd18f6881c8201446d0d846e468619f61627c5070289",
    "train.jsonl": "f870f3f7ea1efb6f18f56944314894878d2531023712c2b894bba45e4e872a31"
}
CACHE = ROOT / ".upgrade-cache"
TOOLS = (REPLAY, SPLIT, TRACE, PAIRED, CONTRACT, STATE, JUDGE)
SETS = ("baseline", "candidate")
USAGE = """python3 upgrade_check.py fetch         download both frozen sets in isolation
python3 upgrade_check.py check [--json]  offline comparison, no installation
Exit 0 compatible, 1 incompatible, 2 invalid request or untested.
Only the listed synthetic cases are covered. No defaults are updated."""


def trusted(path, digest):
    if path.is_symlink() or not path.is_file():
        raise deps.DependencyError
    with path.open("rb") as stream:
        data = deps.bounded(stream)
    if deps.sha(data) != digest:
        raise deps.DependencyError
    return data


def load_set(files):
    result = {}
    for name, digest in files.items():
        data = trusted(ROOT / name, digest)
        result.update(json.loads(data, object_pairs_hook=deps.unique_keys))
    if set(result) != set(TOOLS):
        raise deps.DependencyError
    return result


def locks():
    old, new = load_set(DEFAULTS), load_set(CANDIDATE)
    for name in TOOLS:
        if old[name]["files"]["LICENSE"] != new[name]["files"]["LICENSE"]:
            raise deps.DependencyError
    return dict(baseline=old, candidate=new)


def verify(cache, sets, stage=None):
    if cache.is_symlink() or not cache.is_dir():
        raise deps.DependencyError
    for side, lock in sets.items():
        deps.verify(lock, stage / side if stage else None, cache / side)


def install(sets):
    if CACHE.exists() or CACHE.is_symlink():
        verify(CACHE, sets)
        return
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".upgrade-") as temp:
        stage = Path(temp) / "sets"
        for side, lock in sets.items():
            for name, pin in lock.items():
                deps.download(name, pin, stage / side)
        verify(stage, sets)
        stage.rename(CACHE)


class Engines(deps.Tools):
    """The full seven-tool snapshot was verified before starting either side."""

    def __init__(self, root, lock):
        self.root, self.lock = root, lock


def exercise(tools, path, case, fixtures):
    """Use the existing consumers and gates. All outputs are disposable."""
    if case in ("careful", "bad-args", "reissue"):
        code, _ = run_stock(tools, path, case)
        return code, json.loads((path / "private/gate.json").read_bytes())
    if case in ("calibrated", "missing"):
        code, _ = run_judges(tools, path, case, PANELS)
        return code, json.loads((path / "private/summary.json").read_bytes())
    path.mkdir()
    trajectory = case in ("trajectory", "leak")
    for target, source in [
        ("train.jsonl", "leaky.jsonl" if case == "leak" else "train.jsonl"),
        ("rules.json", "redact.json"),
        ("suite.json", "handoff.json" if trajectory else "repair.json"),
    ]:
        (path / target).write_bytes(fixtures[source])
    config = dict(candidate="stale" if case == "stale" else "latest", window=2,
                  trajectory=trajectory, propose_repair=case == "leak", strict_share=True)
    if case == "paired":
        config.update(seed=42, groups=15)
        write(path / "suite.json", generate(42, 15))
    code, _ = run_stages(tools, path, config)
    return code, stages(path, code)


EXERCISES = {"latest": 0, "stale": 1, "trajectory": 0, "leak": 1, "paired": 0,
             "careful": 0, "bad-args": 1, "reissue": 1, "calibrated": 0, "missing": 1}


def probes(root):
    """Both sides receive the same baseline-generated files, including negative controls."""
    ok, paired = root / "latest", root / "paired"
    fmt = ("--format", "json")
    yield REPLAY, "run", 0, ("run", "--suite", ok / "suite.json", "--observations",
                             ok / "latest.jsonl", *fmt), "schema summary results"
    for case, code in (("latest", 0), ("stale", 1)):
        folder = root / case
        yield REPLAY, case, code, ("compare", folder / "recent.json", folder / (case + ".json"),
                                   *fmt), "allowed regressions changes"
    for case, code in (("latest", 0), ("leak", 1)):
        yield SPLIT, case, code, ("audit", root / case / "splits.jsonl", "--json"), (
            "schema rows passed findings counts splits sha256")
    packet = ok / "packet/traces.jsonl"
    altered = root / "noncanonical.jsonl"
    altered.write_bytes(b" " + packet.read_bytes())
    for case, source, code in (("strict", packet, 0), ("extra-space", altered, 5)):
        yield TRACE, case, code, (source, "--check"), "policy result records counts first_record"
    a, b = paired / "pairs-baseline.jsonl", paired / "pairs-candidate.jsonl"
    for case, first, second, code in (("forward", a, b, 0), ("reversed", b, a, 1)):
        yield PAIRED, case, code, (first, second, "--kind", "binary", "--missing", "error",
                                   *fmt, "--repeats", str(REPEATS), "--seed", str(BOOT_SEED),
                                   "--direction", "higher", "--max-regression", "0"), (
            "schema_version kind metric unit coverage independence_unit independent_units "
            "table baseline_mean candidate_mean delta regression_policy gates mcnemar bootstrap tool_version")
    for case, code in (("careful", 0), ("bad-args", 1)):
        p = root / case / "private"
        yield CONTRACT, case, code, ("check", p / "contract.json", p / "snapshots.json", "--json"), (
            "format mode gate exit result inputs summary cases unsupported fingerprint")
    for case, code in (("careful", 0), ("reissue", 1)):
        p = root / case / "private"
        yield STATE, case, code, ("score", p / "scenario.json", p / "oracle.json",
                                  p / "trace.json", "--require-success", "--json"), (
            "version task_success answer_match state_match protocol_ok commits cache_hits "
            "final_state violations events")
    for case, code in (("calibrated", 0), ("missing", 2)):
        path = root / case / "private" / case / "ratings.jsonl"
        yield JUDGE, case, code, (path, "--raters", "A,B", "--labels", "accept,revise",
                                  "--weights", "nominal", "--missing", "error", *fmt), (
            "" if code else "schema_version version labels raters weights coverage marginals summary pairs")


def canonical(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True).encode("ascii")


def digest(value):
    return deps.sha(canonical(value))


def report_key(key):
    # A tool's self-reported exit can never replace the process return code.
    return "reported_exit" if key == "exit" else key


def measure(engine, tool, args, keys):
    result = engine.invoke(tool, *args)
    item = {"exit": result.returncode}
    if not keys:
        # Judge's reject-on-missing path deliberately emits no JSON.
        item["missing_rejected"] = not result.stdout and b"2 incomplete items." in result.stderr
        return item
    try:
        data = json.loads(result.stdout.decode("utf-8"), object_pairs_hook=deps.unique_keys)
        if not isinstance(data, dict):
            raise ValueError
        for key in keys.split():
            if key in data:
                value = data[key]
                item[report_key(key)] = {"sha256": digest(value)} if isinstance(value, (list, dict)) else value
        canonical(item)
    except (ValueError, RecursionError):
        return {"exit": result.returncode, "error": "invalid-json"}
    return item


def difference(old, new):
    """Compare typed JSON, so true, 1 and 1.0 do not silently match."""
    for key in dict.fromkeys([*old, *new]):
        if key not in old or key not in new or canonical(old[key]) != canonical(new[key]):
            return key
    return None


def compare_cli(engines, root, rows):
    for tool, label, code, args, keys in probes(root):
        old, new = (measure(engines[side], tool, args, keys) for side in SETS)
        if (old["exit"] != code or old.get("reported_exit", code) != code
                or not {report_key(key) for key in keys.split()} <= old.keys()
                or (not keys and not old["missing_rejected"])):
            raise BaselineError
        field = difference(old, new)
        row = rows[tool]
        row["probes"].append(dict(case=label, expected_exit=code, baseline=old,
                                  candidate=new, first_difference=field))
        if field and not row["first_difference"]:
            row["first_difference"] = label + "." + field
    for row in rows.values():
        exits = {p["expected_exit"] for p in row["probes"]}
        if 0 not in exits or len(exits) < 2:
            raise BaselineError
        row["status"] = "incompatible" if row["first_difference"] else "compatible"


class BaselineError(Exception):
    pass


def compare(sets, temp):
    verify(CACHE, sets, temp)
    folder = ROOT / "fixtures"
    if folder.is_symlink():
        raise BaselineError
    try:
        fixtures = {k: trusted(folder / k, v) for k, v in FIXTURES.items()}
    except deps.DependencyError as exc:
        raise BaselineError from exc
    engines = {side: Engines(temp / side, lock) for side, lock in sets.items()}
    rows = {}
    for name in TOOLS:
        old, new = [sets[s][name] for s in SETS]
        rows[name] = {
            "baseline": old["commit"], "candidate": new["commit"],
            "license_sha256": old["files"]["LICENSE"],
            "source": {s: {"file_count": len(sets[s][name]["files"]),
                           "files_digest": digest(sets[s][name]["files"])} for s in SETS},
            "probes": [], "first_difference": None,
        }
    base = temp / "old-runs"
    base.mkdir()
    consumers = {}
    for case, expected in EXERCISES.items():
        try:
            code, gate = exercise(engines["baseline"], base / case, case, fixtures)
        except (InputError, ValueError, TypeError, KeyError, IndexError) as exc:
            raise BaselineError from exc
        if code != expected:
            raise BaselineError
        consumers[case] = {"baseline": {"exit": code, "gate_sha256": digest(gate)}}
    compare_cli(engines, base, rows)
    new_root = temp / "new-runs"
    new_root.mkdir()
    for case, item in consumers.items():
        try:
            code, gate = exercise(engines["candidate"], new_root / case, case, fixtures)
            result = {"exit": code, "gate_sha256": digest(gate)}
        except (InputError, ValueError, TypeError, KeyError, IndexError):
            # No completed exercise. Do not invent an upstream exit status.
            result = {"exit": None, "error": "consumer-rejected"}
        item["candidate"] = result
        field = difference(item["baseline"], result)
        item["first_difference"] = result.get("error", field)
        item["status"] = "incompatible" if field else "compatible"
    first = next((name + "." + row["first_difference"]
                  for name, row in [*rows.items(), *consumers.items()] if row["first_difference"]), None)
    return {"status": "incompatible" if first else "compatible", "exit": int(bool(first)),
            "first_difference": first, "tools": rows, "exercises": consumers}


def display(report):
    if report["status"] == "untested":
        print("UNTESTED", report["reason"], "No compatibility verdict. See upgrade_check.py --help.")
        return
    print("Both sets verified against fixed source and MIT license hashes.")
    print("Synthetic CLI probes      baseline -> candidate   exits (old/new)   result")
    for name, row in report["tools"].items():
        exits = " ".join(f"{p['baseline']['exit']}/{p['candidate']['exit']}" for p in row["probes"])
        print(f"{name:24}  {row['baseline'][:9]} -> {row['candidate'][:9]}  {exits:16} {row['status']}")
        for probe in row["probes"]:
            field = probe["first_difference"]
            if field:
                print(" ", probe["case"], field, probe["baseline"].get(field),
                      "->", probe["candidate"].get(field))
    print("Starter consumers (baseline/candidate)")
    for case, item in report["exercises"].items():
        second = item["candidate"]
        value = second.get("error", second["exit"])
        print(f"  {case:12} {item['baseline']['exit']}/{value}  {item['status']}")
    print(report["status"].upper(), report["first_difference"] or "listed checks only")


def main(argv):
    if argv in (["--help"], ["-h"]):
        print(USAGE)
        return 0
    if argv not in (["fetch"], ["check"], ["check", "--json"]):
        print(USAGE, file=sys.stderr)
        return 2
    os.umask(0o077)
    reason = "lock"
    try:
        sets = locks()
        if argv == ["fetch"]:
            reason = "fetch-or-existing-cache"
            install(sets)
            print("Both source sets verified. Run python3 upgrade_check.py check offline.")
            return 0
        reason = "cache"
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".upgrade-") as temp:
            report = compare(sets, Path(temp))
    except (deps.DependencyError, OSError, EOFError, tarfile.TarError, KeyError, BaselineError,
            subprocess.TimeoutExpired) as exc:
        if isinstance(exc, BaselineError):
            reason = "baseline"
        elif isinstance(exc, subprocess.TimeoutExpired):
            reason = "timeout"
        elif argv != ["fetch"] and isinstance(exc, OSError):
            reason = "filesystem"
        report = {"status": "untested", "exit": 2, "reason": reason,
                  "tools": {name: {"status": "untested"} for name in TOOLS}, "exercises": {}}
    report.update(schema="starter-upgrade/v1", python=sys.version.split()[0],
                  expected_lock_sha256={**DEFAULTS, **CANDIDATE})
    if "--json" in argv:
        print(json.dumps(report, allow_nan=False, sort_keys=True))
    else:
        display(report)
    return report["exit"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
