"""Read-only batch acceptance for explicit local Agent Eval Starter directories."""

import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile

STARTER = Path(__file__).resolve().with_name("starter.py")
SCRATCH = Path("/tmp").resolve()
MAX_RUNS = 8
MAX_ENTRIES = 128
MAX_FILE = 16 * 1024**2
MAX_TOTAL = 32 * 1024**2
MAX_MANIFEST = 512 * 1024
SECONDS = 90
# Keep the console vocabulary independent of input text, IDs and filenames.
POLICIES = ("latest", "stale")
STOCK_CASES = ("careful", "resend", "impatient", "reissue", "blind", "silent",
               "bad-args", "bad-output", "forged")
PANELS = ("calibrated", "shared", "split", "missing", "constant", "single", "all")
PLAN_SCHEMA = "required-runs/v1"
MAX_PLAN = 16 * 1024
MODES = {"run": POLICIES, "trajectory": POLICIES, "paired": POLICIES,
         "stateful": STOCK_CASES, "judges": PANELS}
INPUTS = {"stateful": ("scenario.json", "contract.json", "oracle.json"),
          "judges": ("tasks.json", "oracle.json")}
DEFAULT_INPUTS = ("train.jsonl", "suite.json", "rules.json")
HELP = """usage: python3 review_runs.py [--json] [--require FILE] [--] DIR [DIR ...]
       python3 review_runs.py --emit-requirements [--] DIR [DIR ...]
--require checks an ordered, independently reviewed required-runs/v1 file.
--emit-requirements prints a draft with input hashes from distinct verified passes.
Review 1 to 8 distinct, stable synthetic run directories in argument order.
Use physical paths without symlinks or '..'. No fetch, edits or uploads.
Exit 0 = accepted, 1 = verified failure or mismatch, 2 = unverifiable or invalid request."""


class InvalidRequest(Exception):
    """Use only fixed diagnostic codes, never exception text or path arguments."""


class Unverified(Exception):
    """Only fixed reason codes from this module may reach the report."""


def local_path(arg):
    if not arg.strip() or arg.startswith("//") or len(arg) > 4096:
        raise InvalidRequest
    path = Path(arg).absolute()
    if ".." in path.parts or len(path.parts) > 128:
        raise InvalidRequest
    return path


def arguments(argv):
    paths = []
    flags = True
    machine = emit = False
    plan = None
    args = iter(argv)
    for arg in args:
        if flags and arg == "--":
            flags = False
        elif flags and arg.startswith("-"):
            if arg == "--json" and not machine:
                machine = True
            elif arg == "--emit-requirements" and not emit:
                emit = True
            elif (arg == "--require" or arg.startswith("--require=")) and plan is None:
                value = next(args, "") if arg == "--require" else arg.partition("=")[2]
                if value.startswith("-"):
                    raise InvalidRequest
                plan = local_path(value)
            else:
                raise InvalidRequest
        else:
            if len(paths) >= MAX_RUNS:
                raise InvalidRequest
            paths.append(local_path(arg))
    if not paths or (emit and (machine or plan is not None)):
        raise InvalidRequest
    return machine, emit, plan, paths


def identity(path, excluded=()):
    """Do not follow a link anywhere in the supplied path."""
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) in excluded:
            raise Unverified("unsafe-path")
    return info.st_dev, info.st_ino


def preflight(paths):
    seen = set()
    requests = []
    for index, path in enumerate(paths):
        if path == SCRATCH or path in SCRATCH.parents:
            raise InvalidRequest
        for earlier in paths[:index]:
            if path == earlier or path in earlier.parents or earlier in path.parents:
                raise InvalidRequest
        try:
            key = identity(path)
        except (OSError, Unverified, ValueError):
            key = None
        if key is not None:
            if key in seen:
                raise InvalidRequest
            seen.add(key)
        requests.append((path, key))
    return requests


def unique(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise Unverified("invalid-manifest")
    return value


def regular(path, limit):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Unverified("unsafe-entry")
    if info.st_size > limit:
        raise Unverified("size-limit")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        if not os.path.samestat(info, os.fstat(f.fileno())):
            raise Unverified("changed")
        data = f.read(limit + 1)
    if len(data) != info.st_size:
        raise Unverified("changed")
    return data


def snapshot(root, key, dest=None):
    """Bound traversal, never use manifest strings as paths, never copy links."""
    if key is None or identity(root) != key:
        raise Unverified("unavailable-path")
    raw = regular(root / "manifest.json", MAX_MANIFEST)
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    if not isinstance(doc, dict) or doc.get("schema") not in (2, "stock/v1", "judges/v1"):
        raise Unverified("unsupported-schema")
    if doc.get("runtime") != {"python": sys.version.split()[0]}:
        raise Unverified("runtime-mismatch")
    if type(doc.get("exit")) is not int or doc["exit"] not in (0, 1, 4):
        raise Unverified("invalid-manifest")
    expected = doc["files_sha256"]
    if not isinstance(expected, dict) or not 0 < len(expected) <= MAX_ENTRIES:
        raise Unverified("invalid-manifest")
    if dest is not None:
        dest.mkdir(mode=0o700)
        (dest / "manifest.json").write_bytes(raw)
    remaining = MAX_TOTAL - len(raw)
    pending = [root]
    count = 0
    actual = {}
    while pending:
        directory = pending.pop()
        empty = True
        with os.scandir(directory) as stream:
            for entry in stream:
                empty = False
                count += 1
                if count > MAX_ENTRIES:
                    raise Unverified("entry-limit")
                path = Path(entry.path)
                rel = path.relative_to(root)
                if rel.parts == ("manifest.json",):
                    continue
                if rel.parts[0] not in ("private", "review"):
                    raise Unverified("inventory-mismatch")
                if entry.is_dir(follow_symlinks=False):
                    if len(rel.parts) > 2:
                        raise Unverified("depth-limit")
                    if dest is not None:
                        (dest / rel).mkdir()
                    pending.append(path)
                    continue
                name = rel.as_posix()
                if name not in expected:
                    raise Unverified("inventory-mismatch")
                data = regular(path, min(remaining, MAX_FILE))
                remaining -= len(data)
                actual[name] = hashlib.sha256(data).hexdigest()
                if actual[name] != expected[name]:
                    raise Unverified("inventory-mismatch")
                if dest is not None:
                    # Exclusive creation also catches case collisions on the staging filesystem.
                    with (dest / rel).open("xb") as out:
                        out.write(data)
        if empty:
            raise Unverified("inventory-mismatch")
    if actual != expected or identity(root) != key or regular(root / "manifest.json", MAX_MANIFEST) != raw:
        raise Unverified("inventory-mismatch")
    return raw, doc


def replay_copy(folder):
    """Only the original CLI can certify that a full replay reached the final comparison."""
    with subprocess.Popen(
        [sys.executable, "-B", "-S", "-X", "utf8", STARTER, "replay", folder],
        cwd=folder.parent, env={"TMPDIR": str(folder.parent)}, start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as process:
        try:
            output, _ = process.communicate(timeout=SECONDS)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise Unverified("timeout")
        code = process.returncode
    if code == 3:
        raise Unverified("dependency")
    # The special exit 4 can also mean that replay blocked a modified strict trace.
    if code not in (0, 1, 4) or output != f"Byte-identical replay. Original exit {code}.\n".encode():
        raise Unverified("replay-mismatch")
    return code


def gate(doc):
    """Read only fixed fields from evidence already matched against a fresh replay."""
    if doc["schema"] == "stock/v1":
        checks = doc["gate"]["checks"]
        required = ("arguments", "outputs", "observations", "state", "rules", "one_effect", "answer")
        for check in required:
            if checks[check] is not True:
                return "stateful", 1, check
        return "stateful", 0, "all"
    if doc["schema"] == "judges/v1":
        panels = doc["gate"]
        if not panels:
            raise Unverified("gate-mismatch")
        if any(v is not True for v in panels.values()):
            return "judges", 1, "ratings"
        return "judges", 0, "all"
    config = doc["config"]
    mode = "paired" if "groups" in config else "trajectory" if config["trajectory"] else "run"
    stages = doc["stages"]
    if stages["audit"]["passed"] is not True:
        return mode, 1, "split"
    score = stages["scoring"]
    if not score or score["probes"] <= 0:
        raise Unverified("gate-mismatch")
    if score["regressions"] or score["failed_metrics"]:
        return mode, 1, "scoring"
    if mode == "paired" and stages["paired"]["observed_gate"]["passed"] is not True:
        return mode, 1, "scoring"
    if stages["review"] == "withheld":
        return mode, 4, "sharing"
    if stages["review"] != "ready_for_inspection" or stages["check"]["result"] != "conforms":
        raise Unverified("gate-mismatch")
    return mode, 0, "all"


def variant(doc, mode):
    if mode == "stateful":
        name, allowed = doc["case"], STOCK_CASES
    elif mode == "judges":
        name, allowed = doc["case"], PANELS
    else:
        name, allowed = doc["config"]["candidate"], POLICIES
    if name not in allowed:
        raise Unverified("unsupported-variant")
    return name


def valid_requirement(item):
    if not isinstance(item, dict) or set(item) != {"mode", "variant", "settings", "inputs_sha256"}:
        return False
    mode, opts, hashes = item["mode"], item["settings"], item["inputs_sha256"]
    if not isinstance(mode, str) or item["variant"] not in MODES.get(mode, ()):
        return False
    if (not isinstance(opts, dict) or not isinstance(hashes, dict)
            or set(hashes) != set(INPUTS.get(mode, DEFAULT_INPUTS))
            or not all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h) for h in hashes.values())):
        return False
    if mode in ("stateful", "judges"):
        return not opts
    keys = {"strict_share", "window", "propose_repair"}
    if mode == "paired":
        keys.update(("groups", "seed"))
        if (type(opts.get("groups")) is not int or opts["groups"] not in (5, 10, 15, 20)
                or type(opts.get("seed")) is not int or not 0 <= opts["seed"] < 2**32):
            return False
    return (set(opts) == keys and type(opts["strict_share"]) is bool
            and (mode == "run" or opts["strict_share"])
            and type(opts["propose_repair"]) is bool
            and type(opts["window"]) is int and 0 <= opts["window"] <= (320 if mode == "trajectory" else 512))


def distinct(items):
    return all(item not in items[:i] for i, item in enumerate(items))


def load_plan(path, requests):
    try:
        identity(path.parent, excluded={key for _, key in requests if key is not None})
        raw = regular(path, MAX_PLAN)
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (Unverified, OSError, ValueError, RecursionError, OverflowError):
        raise InvalidRequest("invalid-requirements") from None
    if (not isinstance(doc, dict) or set(doc) != {"schema", "runs"} or doc["schema"] != PLAN_SCHEMA
            or not isinstance(doc["runs"], list) or not 1 <= len(doc["runs"]) <= MAX_RUNS
            or not all(map(valid_requirement, doc["runs"])) or not distinct(doc["runs"])):
        raise InvalidRequest("invalid-requirements")
    if len(doc["runs"]) != len(requests):
        raise InvalidRequest("run-count-mismatch")
    return doc["runs"]


def requirement(doc, mode, label):
    # Only after replay. Never include paths, user-defined fields or unverified hashes.
    settings = {k: v for k, v in doc.get("config", {}).items() if k not in ("candidate", "trajectory")}
    hashes = {name: doc["files_sha256"]["private/" + name] for name in INPUTS.get(mode, DEFAULT_INPUTS)}
    item = dict(mode=mode, variant=label, settings=settings, inputs_sha256=hashes)
    if not valid_requirement(item):
        raise Unverified("unsupported-requirement")
    return item


def match(actual, expected):
    if actual is None:
        return "unverifiable"
    for key, reason in (("mode", "mode-mismatch"), ("variant", "variant-mismatch"),
                        ("settings", "settings-mismatch"), ("inputs_sha256", "inputs-mismatch")):
        if actual[key] != expected[key]:
            return reason
    return "matched"


def inspect_run(path, key, index, details=None):
    """Keep optional coverage evidence separate from the public result row."""
    row = dict(index=index, status="unverifiable", mode=None, variant=None,
               original_exit=None, gate=None, reason=None)
    if key is None:
        row["reason"] = "unavailable-path"
        return row
    try:
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            folder = Path(tmp) / "copy"
            raw, doc = snapshot(path, key, folder)
            code = replay_copy(folder)
            if snapshot(path, key)[0] != raw:
                raise Unverified("changed")
            mode, expected, check = gate(doc)
            label = variant(doc, mode)
            if doc["exit"] != code or expected != code:
                raise Unverified("gate-mismatch")
        if details is not None:
            details[index] = requirement(doc, mode, label)
    except Unverified as exc:
        row["reason"] = exc.args[0]
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        row["reason"] = "invalid-or-unreadable"
    else:
        row.update(mode=mode, variant=label, original_exit=code, gate=check,
                   status="verified-fail" if code else "verified-pass")
    return row


def summarize(rows):
    counts = {s: sum(r["status"] == s for r in rows)
              for s in ("verified-pass", "verified-fail", "unverifiable")}
    if not rows or counts["verified-pass"] + counts["verified-fail"] != len(rows):
        code = 2
    else:
        code = int(counts["verified-fail"] > 0 or any(
            r.get("requirement", "matched") != "matched" for r in rows))
    return dict(schema="review-runs/v1", exit=code, accepted=code == 0,
                counts=counts, runs=rows, error=None if rows else "invalid-request")


def render(report):
    if report["error"]:
        return "BLOCKED  " + report["error"] + "\n" + HELP
    lines = ["#  mode        variant      status          original exit  gate or reason"]
    if "requirement" in report["runs"][0]:
        lines[0] += "  requirement"
    for row in report["runs"]:
        original = row["original_exit"]
        lines.append(f"{row['index']}  {row['mode'] or '-':11} {row['variant'] or '-':12} "
                     f"{row['status']:15} "
                     f"{original if original is not None else '-'}              {row['gate'] or row['reason']}")
        if "requirement" in row:
            lines[-1] += "  " + row["requirement"]
    decision = "ACCEPTED" if report["accepted"] else "BLOCKED"
    lines.append(decision + "  " + "  ".join(f"{k}={v}" for k, v in report["counts"].items()))
    return "\n".join(lines)


def main(argv):
    if argv in (["--help"], ["-h"]):
        print(HELP)
        return 0
    try:
        machine, emit, plan, paths = arguments(argv)
        requests = preflight(paths)
        expected = load_plan(plan, requests) if plan else None
    except (InvalidRequest, OSError, ValueError) as exc:
        options = argv[:argv.index("--") if "--" in argv else len(argv)]
        machine, emit = "--json" in options, "--emit-requirements" in options
        report = summarize([])
        if isinstance(exc, InvalidRequest) and exc.args:
            report["error"] = exc.args[0]
    else:
        details = {} if emit or expected else None
        rows = [inspect_run(path, key, i, details) for i, (path, key) in enumerate(requests, 1)]
        if expected:
            for row, wanted in zip(rows, expected):
                row["requirement"] = match(details.get(row["index"]), wanted)
        report = summarize(rows)
        if emit and report["accepted"]:
            items = [details[row["index"]] for row in rows]
            if not distinct(items):
                print("BLOCKED  duplicate-requirement", file=sys.stderr)
                return 2
            print(json.dumps(dict(schema=PLAN_SCHEMA, runs=items), sort_keys=True, indent=2))
            return 0
    if emit:
        print(render(report), file=sys.stderr)
    else:
        print(json.dumps(report, sort_keys=True) if machine else render(report))
    return report["exit"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
