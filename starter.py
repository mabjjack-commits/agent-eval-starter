"""Local synthetic regression pipeline for after-hours bike repairs."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from locked_tools import DependencyError, ROOT, Tools, fetch
from pipeline import CANDIDATES, InputError, execute, replay


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("fetch", help="download and verify pinned sources once")
    run = commands.add_parser("run", help="audit, score, compare and screen offline")
    run.add_argument("--out", type=Path, required=True, help="new output directory")
    run.add_argument("--train", type=Path, default=ROOT / "fixtures/train.jsonl")
    run.add_argument("--suite", type=Path, help="override the selected demo suite")
    run.add_argument("--trajectory", action="store_true",
                     help="feed each reply back into the next same-ticket request")
    run.add_argument("--strict-share", action="store_true",
                     help="write canonical metrics-v1 traces (always enabled for --trajectory)")
    run.add_argument("--propose-repair", action="store_true",
                     help="on leakage, write a separate split proposal and still stop")
    run.add_argument("--rules", type=Path, default=ROOT / "fixtures/redact.json")
    run.add_argument("--candidate", choices=CANDIDATES, default="latest")
    run.add_argument("--window", type=int, default=2, help="recent messages, 0..512 or 0..320 in trajectory mode")
    check = commands.add_parser("replay", help="verify and rerun an existing local manifest")
    check.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.action == "fetch":
            fetch()
            return 0
        with tempfile.TemporaryDirectory() as temp:
            tools = Tools(Path(temp))
            if args.action == "run":
                fixture = "handoff.json" if args.trajectory else "repair.json"
                suite = args.suite or ROOT / "fixtures" / fixture
                code, msg = execute(
                    tools, args.out.absolute(), (args.train, suite, args.rules),
                    {"candidate": args.candidate, "window": args.window,
                     "trajectory": args.trajectory, "propose_repair": args.propose_repair,
                     "strict_share": args.trajectory or args.strict_share},
                )
            else:
                code, msg = replay(tools, args.directory.absolute())
        print(msg)
        return code
    except DependencyError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    except InputError as exc:
        print(str(exc), file=sys.stderr)
    except FileExistsError:
        print("Output exists. Choose a new directory.", file=sys.stderr)
    except (OSError, TypeError, KeyError, ValueError, RecursionError, subprocess.TimeoutExpired):
        if args.action == "replay":
            print("Replay failed. Check stored files, code and Python version.", file=sys.stderr)
        else:
            print("Invalid input, filesystem or tool error. Check schemas and limits.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
