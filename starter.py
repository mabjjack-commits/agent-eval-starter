"""Local synthetic regression pipeline for after-hours bike repairs."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from locked_tools import DependencyError, ROOT, Tools, fetch
from pipeline import CANDIDATES, InputError, execute, read, replay, unique


PANELS = ("calibrated", "shared", "split", "missing", "constant", "single")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    install = commands.add_parser("fetch", allow_abbrev=False, help="download and verify pinned sources once")
    install.add_argument("--paired", action="store_true", help="include grouped comparison tools")
    install.add_argument("--stateful", action="store_true",
                         help="include the stock tools (alone if no other flags)")
    install.add_argument("--judges", action="store_true",
                         help="include Judge Agreement Lab (alone if no other flags)")
    panel = commands.add_parser("judges", allow_abbrev=False,
                                help="compare two scripted reviewers against a synthetic answer key")
    panel.add_argument("--out", type=Path, required=True, help="new private output directory")
    panel.add_argument("--case", action="append", choices=(*PANELS, "all"),
                       help="one panel (default calibrated) or all panels, including failures")
    episode = commands.add_parser("stateful", allow_abbrev=False,
                                help="verify one built-in stock transfer and its tool contract")
    episode.add_argument("--out", type=Path, required=True, help="new private output directory")
    episode.add_argument("--case", action="append",
                       choices=("careful", "resend", "impatient", "reissue", "blind", "silent",
                                "bad-args", "bad-output", "forged"))
    run = commands.add_parser("run", help="audit, score, compare and screen offline")
    run.add_argument("--out", type=Path, required=True, help="new output directory")
    run.add_argument("--train", type=Path, default=ROOT / "fixtures/train.jsonl")
    run.add_argument("--suite", type=Path, help="override the selected demo suite")
    run.add_argument("--paired", action="store_true", help="compare identical synthetic questions in blocks")
    run.add_argument("--groups", type=int, choices=(5, 10, 15, 20), help="paired blocks (default 15)")
    run.add_argument("--seed", type=int, help="paired scenario seed (default 42)")
    run.add_argument("--trajectory", action="store_true",
                     help="feed each reply back into the next same-ticket request")
    run.add_argument("--strict-share", action="store_true",
                     help="write canonical metrics-v1 traces (automatic for --trajectory and --paired)")
    run.add_argument("--propose-repair", action="store_true",
                     help="on leakage, write a separate split proposal and still stop")
    run.add_argument("--rules", type=Path, default=ROOT / "fixtures/redact.json")
    run.add_argument("--candidate", choices=CANDIDATES, default="latest")
    run.add_argument("--window", type=int, default=2, help="recent messages, 0..512 or 0..320 in trajectory mode")
    check = commands.add_parser("replay", help="verify and rerun an existing local manifest")
    check.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.action in ("stateful", "judges"):
        if args.case and len(args.case) > 1:
            parser.error("Use exactly one case per run.")
        args.case = args.case[0] if args.case else ("careful" if args.action == "stateful" else "calibrated")
    os.umask(0o077)
    try:
        if args.action == "fetch":
            fetch(args.paired, args.stateful, args.judges)
            return 0
        with tempfile.TemporaryDirectory() as temp:
            stock = args.action == "stateful"
            judges = args.action == "judges"
            if args.action == "replay":
                directory = args.directory.absolute()
                if directory.is_symlink():
                    raise ValueError
                manifest = json.loads(read(directory / "manifest.json").decode("utf-8"),
                                      object_pairs_hook=unique)
                if not isinstance(manifest, dict) or manifest.get("schema") not in (2, "stock/v1", "judges/v1"):
                    raise InputError("Use the matching starter release to replay this manifest.")
                stock = manifest["schema"] == "stock/v1"
                judges = manifest["schema"] == "judges/v1"
            tools = Tools(Path(temp), stateful=stock, judges=judges)
            if judges:
                from judge_demo import run_judges, replay_judges
                if args.action == "judges":
                    code, msg = run_judges(tools, args.out.absolute(), args.case, PANELS)
                else:
                    code, msg = replay_judges(tools, directory, PANELS)
            elif stock:
                from stock_demo import run_stock, replay_stock
                if args.action == "stateful":
                    code, msg = run_stock(tools, args.out.absolute(), args.case)
                else:
                    code, msg = replay_stock(tools, directory)
            elif args.action == "run":
                fixture = "handoff.json" if args.trajectory else "repair.json"
                suite = args.suite or ROOT / "fixtures" / fixture
                config = {"candidate": args.candidate, "window": args.window,
                          "trajectory": args.trajectory, "propose_repair": args.propose_repair,
                          "strict_share": args.trajectory or args.strict_share or args.paired}
                if args.paired:
                    if args.suite or args.trajectory:
                        raise InputError("Paired runs require generated, fixed questions.")
                    suite = None
                    config.update(groups=args.groups or 15, seed=42 if args.seed is None else args.seed)
                elif args.groups is not None or args.seed is not None:
                    raise InputError("--groups and --seed require --paired.")
                code, msg = execute(tools, args.out.absolute(), (args.train, suite, args.rules), config)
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
