"""Read-only batch acceptance for explicit local Agent Eval Starter directories."""

import hashlib
import json
import os
from pathlib import Path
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
HELP = """usage: python3 review_runs.py [--json] [--] DIR [DIR ...]
Review 1 to 8 distinct, stable synthetic run directories in argument order.
Use physical paths without symlinks or '..'. No fetch, edits or uploads.
Exit 0 = all verified-pass, 1 = verified-fail, 2 = unverifiable or invalid request."""


class InvalidRequest(Exception):
    pass


class Unverified(Exception):
    """Only fixed reason codes from this module may reach the report."""


def arguments(argv):
    paths = []
    flags = True
    machine = False
    for arg in argv:
        if flags and arg == "--":
            flags = False
        elif flags and arg.startswith("-"):
            if arg != "--json" or machine:
                raise InvalidRequest
            machine = True
        else:
            if len(paths) >= MAX_RUNS or not arg.strip() or arg.startswith("//") or len(arg) > 4096:
                raise InvalidRequest
            path = Path(arg).absolute()
            if ".." in path.parts or len(path.parts) > 128:
                raise InvalidRequest
            paths.append(path)
    if not paths:
        raise InvalidRequest
    return machine, paths


def identity(path):
    """Do not follow a link anywhere in the supplied path."""
    for component in (*reversed(path.parents), path):
        info = component.lstat()
        if not stat.S_ISDIR(info.st_mode):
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


def inspect_run(path, key, index):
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
        code = int(counts["verified-fail"] > 0)
    return dict(schema="review-runs/v1", exit=code, accepted=code == 0,
                counts=counts, runs=rows, error=None if rows else "invalid-request")


def render(report):
    if report["error"]:
        return "BLOCKED  invalid-request\n" + HELP
    lines = ["#  mode        variant      status          original exit  gate or reason"]
    for row in report["runs"]:
        original = row["original_exit"]
        lines.append(f"{row['index']}  {row['mode'] or '-':11} {row['variant'] or '-':12} "
                     f"{row['status']:15} "
                     f"{original if original is not None else '-'}              {row['gate'] or row['reason']}")
    decision = "ACCEPTED" if report["accepted"] else "BLOCKED"
    lines.append(decision + "  " + "  ".join(f"{k}={v}" for k, v in report["counts"].items()))
    return "\n".join(lines)


def main(argv):
    if argv in (["--help"], ["-h"]):
        print(HELP)
        return 0
    try:
        machine, paths = arguments(argv)
        requests = preflight(paths)
    except (InvalidRequest, OSError, ValueError):
        machine = "--json" in argv[:argv.index("--") if "--" in argv else len(argv)]
        report = summarize([])
    else:
        report = summarize([inspect_run(path, key, i) for i, (path, key) in enumerate(requests, 1)])
    print(json.dumps(report, sort_keys=True) if machine else render(report))
    return report["exit"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
