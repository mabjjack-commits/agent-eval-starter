"""Small, explicit installer for the source-only CLI dependencies."""

import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import URLError
from urllib.request import build_opener, HTTPRedirectHandler

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / ".tools"
LOCK = ROOT / "tools.lock.json"
REPLAY = "context-replay-lab"
SPLIT = "evalsplit-guard"
TRACE = "trace-safe-cli"
PAIRED = "paired-eval-stats"
PAIRED_CACHE = ROOT / ".paired-tools"
PAIRED_LOCK = ROOT / "paired.lock.json"
PAIRED_FILES = {PAIRED: {"LICENSE"} | {
    f"paired_eval_stats/{name}.py" for name in ("__init__", "__main__", "cli", "data", "stats")
}}
FILES = {
    SPLIT: {"LICENSE", "evalsplit_guard.py"},
    TRACE: {"LICENSE", "tracesafe.py"},
    REPLAY: {"LICENSE", "context_replay_lab/viewer.js", "context_replay_lab/viewer.css"} | {
        f"context_replay_lab/{name}.py"
        for name in ("__init__", "__main__", "cli", "engine", "protocol", "report", "scenarios",
                     "trajectory", "viewer")
    },
}
LIMIT = 4 * 1024 * 1024


class DependencyError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique_keys(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError
    return obj


def pins(path=LOCK, files=FILES):
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        if set(data) != set(files):
            raise ValueError
        for name, expected in files.items():
            item = data[name]
            if set(item) != {"commit", "files"} or set(item["files"]) != expected:
                raise ValueError
            if not re.fullmatch("[0-9a-f]{40}", item["commit"]):
                raise ValueError
            if any(not re.fullmatch("[0-9a-f]{64}", d) for d in item["files"].values()):
                raise ValueError
        return data
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
        raise DependencyError(f"Invalid {path.name}. Restore a trusted copy.") from exc


def bounded(stream):
    data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise DependencyError("Upstream size limit exceeded.")
    return data


def download(name, pin, stage):
    """Only copy named regular files. Never unpack an archive as a tree."""
    commit = pin["commit"]
    url = f"https://codeload.github.com/mabjjack-commits/{name}/tar.gz/{commit}"
    with build_opener(NoRedirect()).open(url, timeout=30) as response:
        compressed = bounded(response)
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as source:
        data = bounded(source)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        for rel, expected in pin["files"].items():
            member = archive.getmember(f"{name}-{commit}/{rel}")
            if not member.isfile():
                raise DependencyError(f"Unexpected archive member in {name}.")
            content = bounded(archive.extractfile(member))
            if sha(content) != expected:
                raise DependencyError(f"Download hash mismatch for {name}/{rel}.")
            path = stage / name / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)


def fetch(paired=False):
    install(pins(), CACHE)
    if paired:
        install(pins(PAIRED_LOCK, PAIRED_FILES), PAIRED_CACHE)


def install(lock, cache):
    if cache.exists() or cache.is_symlink():
        verify(lock, cache=cache)
        print("Already installed. All locked files verified.")
        return
    try:
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".fetch-") as temp:
            stage = Path(temp) / "cache"
            for name, pin in lock.items():
                print(f"Fetching {name} at {pin['commit']}", flush=True)
                download(name, pin, stage)
            stage.rename(cache)
    except (OSError, URLError, EOFError, KeyError, tarfile.TarError) as exc:
        raise DependencyError("Fetch failed. Check GitHub connectivity and retry fetch.") from exc
    print("Installed and verified. Run and replay are offline.")


def verify(lock, stage=None, cache=CACHE):
    """Copy exactly the bytes verified, excluding untracked modules and .pyc files."""
    for name, pin in lock.items():
        for rel, expected in pin["files"].items():
            source = cache / name / rel
            try:
                if not source.is_file() or any(
                    p.is_symlink() for p in (source, source.parent, cache / name, cache)
                ):
                    raise OSError
                with source.open("rb") as stream:
                    content = bounded(stream)
                if sha(content) != expected:
                    raise OSError
            except OSError as exc:
                raise DependencyError(
                    f"Missing or modified {name}/{rel}. Move any existing {cache.name} aside "
                    "and run python3 starter.py fetch" + (" --paired." if name == PAIRED else ".")
                ) from exc
            if stage:
                dest = stage / name / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(content)


class Tools:
    def __init__(self, stage):
        self.root = stage
        self.lock = pins()
        verify(self.lock, stage)

    def enable_paired(self):
        extra = pins(PAIRED_LOCK, PAIRED_FILES)
        verify(extra, self.root, PAIRED_CACHE)
        self.lock.update(extra)

    def call(self, tool, *args, allowed=(0,)):
        base = self.root / tool
        if tool not in self.lock:
            raise DependencyError("Tool has not been verified.")
        if tool in (REPLAY, PAIRED):
            entry = "context_replay_lab" if tool == REPLAY else "paired_eval_stats"
            # -I excludes the working directory. Import only the verified package.
            launch = ["-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); "
                      f"import runpy; runpy.run_module('{entry}', run_name='__main__')", base]
        else:
            launch = [base / ("evalsplit_guard.py" if tool == SPLIT else "tracesafe.py")]
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", *launch, *args],
            cwd=self.root, env={}, stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
        )
        if result.returncode not in allowed:
            # Upstream stderr can contain private input. Only return a fixed diagnostic.
            raise ValueError(f"{tool} rejected input (exit {result.returncode}).")
        return result.stdout
