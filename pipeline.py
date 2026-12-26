"""Run the verified upstream CLIs against one frozen set of inputs."""

import io
import json
import os
import stat
from pathlib import Path
import sys
import tempfile

from adapter import TicketMemory, respond
from locked_tools import LOCK, PAIRED_LOCK, REPLAY, ROOT, SPLIT, TRACE, sha
from review import encode, jsonl, page, screen, summary, ReviewError, strict_export, local_report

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
    # Passing bytes to json.loads would auto-detect UTF-16 and UTF-32.
    text = (folder / "train.jsonl").read_bytes().decode("utf-8")
    for line in io.StringIO(text, newline=""):
        row = json.loads(line, object_pairs_hook=unique)
        if (not isinstance(row, dict) or set(row) != {"id", "text", "group"}
                or any(not isinstance(v, str) or not v.strip() for v in row.values())):
            raise ValueError("Bad training row.")
        rows.append(dict(row, split="train"))
    events = json.loads((folder / "suite.json").read_text(encoding="utf-8"), object_pairs_hook=unique)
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


def propose(tools, folder, audit_result):
    """Never replace a leaking input, relabel a suite, or feed a proposal to scoring."""
    target = folder / "proposal"
    target.mkdir()
    original, candidate = folder / "splits.jsonl", target / "candidate.jsonl"
    result = tools.call(SPLIT, "repair", original, candidate, "--lock-near", "--json",
                        allowed=(0, 1, 2))
    if not result:
        write(target / "status.json", {"created": False, "reason": "no_plan_or_input_error"})
        return "No proposal produced. Check component count and limits."
    plan = json.loads(result)
    write(target / "repair.json", plan)
    check = json.loads(tools.call(SPLIT, "audit", candidate, "--json", allowed=(0, 1)))
    write(target / "audit.json", check)
    # Compare the actual files, not just the optimizer's claimed move count.
    def index(path):
        rows = [json.loads(line, object_pairs_hook=unique) for line in path.read_bytes().splitlines()]
        table = {r["id"]: r for r in rows}
        if len(table) != len(rows):
            raise ValueError("Duplicate proposal ID.")
        return table

    before, after = index(original), index(candidate)
    moves = [{"id": k, "from": before[k]["split"], "to": after[k]["split"]}
             for k in sorted(before) if before[k]["split"] != after[k]["split"]]
    promoted = sum(m["from"] == "train" and m["to"] == "test" for m in moves)
    if (plan["before"] != audit_result or plan["after"] != check
            or set(before) != set(after) or len(moves) != plan["moved"]
            or promoted != plan["from_train"]
            or any(after[k] != dict(before[k], split=after[k]["split"]) for k in before)):
        raise ValueError("Inconsistent repair evidence.")
    write(target / "status.json", {
        "created": True, "candidate_passed": plan["passed"] and check["passed"],
        "scored": False, "moves": moves, "train_to_test": promoted,
    })
    text = f"Proposal only. {len(moves)} moved, {check['findings']} findings after re-audit."
    if promoted:
        text += f" WARNING: {promoted} train -> test. Rebuild before evaluation."
    return text


def sequential(tools, folder, policy, window):
    """Rebuild each prefix with the upstream CLI. No labels enter the responder."""
    responder = TicketMemory(policy)
    path = folder / f"{policy}.jsonl"
    path.touch(exist_ok=False)
    options = ("--suite", folder / "suite.json", "--window", str(window), "--replies", path)
    requests, replies = [], []
    total = 0
    for _ in range(65):
        data = tools.call(REPLAY, "trajectory", "next", *options)
        request = json.loads(data)
        if request == {"done": True}:
            break
        total += len(data)
        if total > MAX_REQUESTS or request["turn"] != len(requests) + 1:
            raise ValueError("Invalid trajectory prefix.")
        reply = responder.respond(request)
        requests.append(request)
        replies.append(reply)
        with path.open("a", encoding="ascii") as stream:
            stream.write(jsonl([reply]))
    else:
        raise ValueError("Trajectory did not terminate.")
    (folder / f"{policy}-requests.jsonl").write_text(jsonl(requests), encoding="ascii")
    score = json.loads(tools.call(REPLAY, "trajectory", "score", *options, "--format", "json"))
    return requests, replies, score


def evaluate(tools, folder, candidate, window, trajectory):
    suite = folder / "suite.json"
    if not trajectory:
        exported = tools.call(REPLAY, "export", "--suite", suite)
        if len(exported) > MAX_REQUESTS:
            raise ValueError("Too much repeated history.")
        (folder / "requests.jsonl").write_bytes(exported)
        shared = [json.loads(line) for line in exported.splitlines()]
    runs, requests = [], {}
    for policy in ("recent", candidate):
        if trajectory:
            reqs, observations, score = sequential(tools, folder, policy, window)
        else:
            reqs = shared
            observations = [respond(req, policy, window) for req in reqs]
            path = folder / f"{policy}.jsonl"
            path.write_text(jsonl(observations), encoding="ascii")
            score = json.loads(tools.call(
                REPLAY, "run", "--suite", suite, "--observations", path, "--format", "json",
            ))
        if len(score["results"]) != len(reqs) or len(observations) != len(reqs):
            raise ValueError("Incomplete score.")
        write(folder / f"{policy}.json", score)
        requests[policy] = reqs
        runs.append((policy, observations, score))
    reports = (folder / "recent.json", folder / f"{candidate}.json")
    diff = json.loads(tools.call(REPLAY, "compare", *reports, "--format", "json", allowed=(0, 1)))
    write(folder / "comparison.json", diff)
    (folder / "evidence.html").write_bytes(tools.call(REPLAY, "view", *reports))
    return requests, runs, diff


def run_stages(tools, folder, config):
    try:
        split = audit(tools, folder)
    except (ValueError, TypeError, KeyError) as exc:
        raise InputError("Split audit failed. Check train fields, unique IDs and suite questions.") from exc
    if not split["passed"]:
        message = f"Split rejected ({split['findings']} findings). See private/audit.json."
        if config["propose_repair"]:
            message += " " + propose(tools, folder, split)
        return 1, message
    try:
        requests, runs, diff = evaluate(
            tools, folder, config["candidate"], config["window"], config["trajectory"],
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise InputError("Replay failed. Check event order, evidence IDs and size limits.") from exc
    paired = None
    if "groups" in config:
        from paired_demo import compare
        try:
            paired = compare(tools, folder, requests, runs, config["groups"], config["seed"])
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise InputError("Paired comparison failed. Verify request IDs, groups and scores.") from exc
    scores = runs[1][2]["summary"]
    size = len(requests["recent"])
    failures = [k for k in ("retrieval", "available", "answer") if scores[k]["pass"] != size]
    detail = (f"Answer passes {runs[0][2]['summary']['answer']['pass']} -> "
              f"{scores['answer']['pass']}/{size}. Regressions {diff['regressions']}.")
    if paired:
        detail += (f" {paired['pairs']} pairs in {paired['groups']} scenarios. "
                   f"Answer delta {paired['delta'] * 100:+.2f} percentage points.")
    if paired and not paired["observed_gate"]["passed"]:
        failures.append("answer_rate_delta")
    write(folder / "gate.json", {
        "regressions": diff["regressions"], "requires_all_pass": ["retrieval", "available", "answer"],
        "failed_metrics": failures, "probes": size,
    })
    if diff["regressions"] or failures:
        return 1, detail + " Gate failed. See private/gate.json and private/comparison.json."
    try:
        traces, counts = screen(tools, folder, requests, runs)
        strict = strict_export(tools, folder, traces)
    except ReviewError as exc:
        return 4, detail + " " + str(exc)
    stats = summary(split, runs, diff, counts, config["window"])
    if paired:
        stats["paired"] = paired
    stats["trajectory"] = config["trajectory"]
    stats["strict_check"] = strict
    stats["trace_format"] = "metrics-v1" if config["strict_share"] else "masked"
    stage = folder / "packet"
    stage.mkdir()
    write(stage / "summary.json", stats)
    (stage / "report.html").write_text(page(stats, traces), encoding="utf-8")
    if config["strict_share"]:
        # Preserve exactly the canonical bytes that passed --check.
        (folder / "metrics.jsonl").rename(stage / "traces.jsonl")
    else:
        (stage / "traces.jsonl").write_text(jsonl(traces), encoding="ascii")
    return 0, detail + " Inspect review/report.html and both data files before sharing."


def inventory(root):
    """Enumerate every artifact or fail. Recursive globbing can hide scan errors."""
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("Expected a real run directory.")
    result = {}
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            children = sorted(entries, key=lambda entry: entry.name)
        if not children:
            raise ValueError("Unexpected empty directory.")
        for entry in children:
            path = Path(entry.path)
            mode = entry.stat(follow_symlinks=False).st_mode
            if stat.S_ISDIR(mode):
                pending.append(path)
            elif not stat.S_ISREG(mode):
                raise ValueError("Symlinks and special files are not artifacts.")
            elif path != root / "manifest.json":
                result[path.relative_to(root).as_posix()] = sha(read(path, 16 * 1024 * 1024))
    return result


def stages(folder, code):
    """Index the private audit and decision evidence without copying any IDs."""
    def data(name):
        path = folder / name
        return json.loads(path.read_bytes()) if path.exists() else None

    split = data("audit.json")
    repair = data("proposal/status.json")
    gate = data("gate.json")
    return {
        "audit": {"passed": split["passed"], "findings": split["findings"],
                  "rows": split["rows"], "sha256": split["sha256"]},
        "proposal": None if repair is None else {
            key: repair[key] for key in ("created", "candidate_passed", "train_to_test", "scored")
            if key in repair
        },
        "scoring": gate,
        "projection": data("projection.json"),
        "check": data("check.json"),
        "review": "ready_for_inspection" if code == 0 else "withheld",
    }


def execute(tools, out, inputs, config):
    candidate, window = config["candidate"], config["window"]
    keys = {"candidate", "window", "trajectory", "propose_repair", "strict_share"}
    paired = "groups" in config
    if paired:
        keys.update(("seed", "groups"))
    if (set(config) != keys
            or type(config["trajectory"]) is not bool or type(config["propose_repair"]) is not bool
            or type(config["strict_share"]) is not bool
            or (config["trajectory"] and not config["strict_share"])
            or candidate not in CANDIDATES
            or type(window) is not int or not 0 <= window <= (320 if config["trajectory"] else 512)):
        raise InputError("Check candidate and window (0..320 in trajectory mode, 0..512 otherwise).")
    if paired:
        if (config["trajectory"] or not config["strict_share"]
                or type(config["groups"]) is not int or config["groups"] not in (5, 10, 15, 20)
                or type(config["seed"]) is not int or not 0 <= config["seed"] < 2**32):
            raise InputError("Invalid paired configuration. Use a seed between 0 and 4294967295.")
        tools.enable_paired()
    # Use a new directory so a blocked run can never reuse a previous packet.
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    folder = out / "private"
    folder.mkdir(mode=0o700)
    for name, source in zip(INPUTS, inputs):
        if paired and name == "suite.json":
            from paired_demo import generate
            write(folder / name, generate(config["seed"], config["groups"]))
            if source is not None and read(source) != (folder / name).read_bytes():
                raise InputError("Stored suite differs from the seeded scenario generator.")
            continue
        content = read(source)
        try:
            if content.decode("utf-8").startswith("\ufeff"):
                raise InputError("Inputs must be UTF-8 without a byte order mark.")
        except UnicodeDecodeError as exc:
            raise InputError("Inputs must be UTF-8 without a byte order mark.") from exc
        (folder / name).write_bytes(content)
    code, message = run_stages(tools, folder, config)
    (folder / "report.md").write_text(local_report(folder, config, code, message), encoding="utf-8")
    files = inventory(out)
    if code == 0:
        files = {k.replace("private/packet/", "review/", 1): v for k, v in files.items()}
    manifest = {
        "schema": 2, "config": config, "exit": code,
        "stages": stages(folder, code),
        "runtime": {"python": sys.version.split()[0]},
        "commits": {k: v["commit"] for k, v in tools.lock.items()},
        "lock_sha256": sha(LOCK.read_bytes()),
        "source_sha256": {f: sha((ROOT / f).read_bytes()) for f in SOURCE},
        "files_sha256": files,
    }
    if paired:
        manifest["source_sha256"]["paired_demo.py"] = sha((ROOT / "paired_demo.py").read_bytes())
        manifest["paired_lock_sha256"] = sha(PAIRED_LOCK.read_bytes())
        manifest["stages"]["paired"] = (json.loads((folder / "paired-summary.json").read_bytes())
                                        if (folder / "paired-summary.json").exists() else None)
    write(out / "manifest.json", manifest)
    if code == 0:
        (folder / "packet").rename(out / "review")
    return code, message


def replay(tools, original):
    """Replay local snapshots only. Never invoke commands or paths from the manifest."""
    if original.is_symlink():
        raise ValueError("Expected a real run directory.")
    manifest = read(original / "manifest.json")
    info = json.loads(manifest.decode("utf-8"), object_pairs_hook=unique)
    if info["schema"] != 2:
        raise InputError("Use the matching starter release to replay this manifest.")
    if info["exit"] == 0 and info["config"]["strict_share"]:
        export = original / "review/traces.jsonl"
        if export.parent.is_symlink() or export.is_symlink() or not export.is_file():
            return 4, "Missing or unsafe review file. Do not share this packet."
        result = tools.call(TRACE, export, "--check", allowed=(0, 3, 5))
        if not result or json.loads(result)["result"] != "conforms":
            return 4, "TraceSafe blocked this packet. Do not share it."
    if inventory(original) != info["files_sha256"]:
        raise ValueError("Stored files differ.")
    with tempfile.TemporaryDirectory() as temp:
        dest = Path(temp) / "rerun"
        inputs = [original / "private" / name for name in INPUTS]
        result, _ = execute(tools, dest, inputs, info["config"])
        if read(dest / "manifest.json") != manifest:
            raise ValueError("Manifest differs.")
        return result, f"Byte-identical replay. Original exit {result}."
