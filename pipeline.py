"""Run the three upstream CLIs against one frozen set of inputs."""

import json
from pathlib import Path
import sys
import tempfile

from adapter import respond
from locked_tools import LOCK, REPLAY, ROOT, SPLIT, Tools, sha
from review import encode, jsonl, page, screen, summary, ReviewError

INPUTS = ("train.jsonl", "suite.json", "rules.json")
CANDIDATES = ("latest", "stale")
SOURCE = ("adapter.py", "locked_tools.py", "pipeline.py", "review.py", "starter.py")
MAX_INPUT = 512 * 1024
MAX_REQUESTS = 2 * 1024 * 1024


class InputError(Exception):
    """Safe stage diagnostics suitable for the console."""


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return result


def read(path, limit=MAX_INPUT):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Input must be a regular file.")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Input size limit exceeded.")
    return data


def write(path, data):
    path.write_text(encode(data), encoding="ascii")


def audit(tools, folder):
    rows = []
    for line in (folder / "train.jsonl").read_bytes().splitlines():
        row = json.loads(line, object_pairs_hook=unique)
        if not isinstance(row, dict) or set(row) != {"id", "text", "group"}:
            raise ValueError("Bad training row.")
        rows.append(dict(row, split="train"))
    events = json.loads((folder / "suite.json").read_bytes(), object_pairs_hook=unique)
    if not isinstance(events, list) or not all(isinstance(e, dict) for e in events):
        raise ValueError("Bad suite.")
    questions = [e for e in events if "probe" in e]
    if not rows or not 1 <= len(questions) <= 64 or len(events) > 512:
        raise ValueError("Check training data and suite size.")
    for q in questions:
        rows.append(dict(id=q["probe"], text=q["question"], group=q["session"], split="test"))
    projection = folder / "splits.jsonl"
    projection.write_text(jsonl(rows), encoding="ascii")
    result = json.loads(tools.call(SPLIT, "audit", projection, "--json", allowed=(0, 1)))
    write(folder / "audit.json", result)
    return result


def evaluate(tools, folder, candidate, window):
    suite = folder / "suite.json"
    exported = tools.call(REPLAY, "export", "--suite", suite)
    if len(exported) > MAX_REQUESTS:
        raise ValueError("Too much repeated history.")
    (folder / "requests.jsonl").write_bytes(exported)
    requests = [json.loads(line) for line in exported.splitlines()]
    runs = []
    for policy in ("recent", candidate):
        observations = [respond(req, policy, window) for req in requests]
        path = folder / f"{policy}.jsonl"
        path.write_text(jsonl(observations), encoding="ascii")
        score = json.loads(tools.call(
            REPLAY, "run", "--suite", suite, "--observations", path, "--format", "json",
        ))
        if len(score["results"]) != len(requests):
            raise ValueError("Incomplete score.")
        write(folder / f"{policy}.json", score)
        runs.append((policy, observations, score))
    diff = json.loads(tools.call(
        REPLAY, "compare", folder / "recent.json", folder / f"{candidate}.json",
        "--format", "json", allowed=(0, 1),
    ))
    write(folder / "comparison.json", diff)
    return requests, runs, diff


def run_stages(tools, folder, config):
    try:
        split = audit(tools, folder)
    except (ValueError, TypeError, KeyError) as exc:
        raise InputError("Split audit failed. Check train fields, unique IDs and suite questions.") from exc
    if not split["passed"]:
        return 1, f"Split rejected ({split['findings']} findings). See private/audit.json."
    try:
        requests, runs, diff = evaluate(tools, folder, **config)
    except (ValueError, TypeError, KeyError) as exc:
        raise InputError("Replay failed. Check event order, evidence IDs and size limits.") from exc
    scores = runs[1][2]["summary"]
    size = len(requests)
    failures = [k for k in ("retrieval", "available", "answer") if scores[k]["pass"] != size]
    detail = (f"Answer passes {runs[0][2]['summary']['answer']['pass']} -> "
              f"{scores['answer']['pass']}/{size}. Regressions {diff['regressions']}.")
    write(folder / "gate.json", {
        "regressions": diff["regressions"], "requires_all_pass": ["retrieval", "available", "answer"],
        "failed_metrics": failures, "probes": size,
    })
    if diff["regressions"] or failures:
        return 1, detail + " Gate failed. See private/gate.json and private/comparison.json."
    try:
        traces, counts = screen(tools, folder, requests, runs)
    except ReviewError as exc:
        return 4, detail + " " + str(exc)
    stats = summary(split, runs, diff, counts, config["window"])
    stage = folder / "packet"
    stage.mkdir()
    write(stage / "summary.json", stats)
    (stage / "report.html").write_text(page(stats, traces), encoding="utf-8")
    (stage / "traces.jsonl").write_text(jsonl(traces), encoding="ascii")
    return 0, detail + " Inspect review/report.html and both data files before sharing."


def inventory(root):
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("Artifact symlink.")
        if path.is_dir():
            continue
        if path != root / "manifest.json":
            result[path.relative_to(root).as_posix()] = sha(read(path, 16 * 1024 * 1024))
    return result


def execute(tools, out, inputs, config):
    candidate, window = config["candidate"], config["window"]
    if (set(config) != {"candidate", "window"} or candidate not in CANDIDATES
            or type(window) is not int or not 0 <= window <= 512):
        raise InputError("Choose a supported candidate and a window between 0 and 512.")
    # Use a new directory so a blocked run can never reuse a previous packet.
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    folder = out / "private"
    folder.mkdir(mode=0o700)
    for name, source in zip(INPUTS, inputs):
        (folder / name).write_bytes(read(source))
    code, message = run_stages(tools, folder, config)
    files = inventory(out)
    if code == 0:
        files = {k.replace("private/packet/", "review/", 1): v for k, v in files.items()}
    manifest = {
        "schema": 1, "config": config, "exit": code,
        "runtime": {"python": sys.version.split()[0]},
        "commits": {k: v["commit"] for k, v in tools.lock.items()},
        "lock_sha256": sha(LOCK.read_bytes()),
        "source_sha256": {f: sha((ROOT / f).read_bytes()) for f in SOURCE},
        "files_sha256": files,
    }
    write(out / "manifest.json", manifest)
    if code == 0:
        (folder / "packet").rename(out / "review")
    return code, message


def replay(tools, original):
    """Replay local snapshots only. Never invoke commands or paths from the manifest."""
    manifest = read(original / "manifest.json")
    info = json.loads(manifest, object_pairs_hook=unique)
    if inventory(original) != info["files_sha256"]:
        raise ValueError("Stored files differ.")
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp) / "rerun"
        inputs = [original / "private" / name for name in INPUTS]
        result, _ = execute(tools, dest, inputs, info["config"])
        if read(dest / "manifest.json") != manifest:
            raise ValueError("Manifest differs.")
        return result, f"Byte-identical replay. Original exit {result}."
