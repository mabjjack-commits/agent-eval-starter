"""Reproducible integration tutorial with synthetic bike workshop tasks."""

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


class Once(argparse.Action):
    """Track occurrences separately from values, including explicit defaults and zero."""

    def __call__(self, parser, namespace, values, option_string=None):
        seen = vars(namespace).setdefault("_specified", set())
        if self.dest in seen:
            raise argparse.ArgumentError(self, "specify this option only once")
        seen.add(self.dest)
        setattr(namespace, self.dest, True if self.nargs == 0 else values)


class Command(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs, allow_abbrev=False, add_help=False)
        # argparse's normal help action exits 0 even on an otherwise invalid invocation.
        self.add_argument("-h", "--help", action="store_true", default=argparse.SUPPRESS,
                          help="show help for this command alone")

    def option(self, name, **kwargs):
        self.add_argument(name, action=Once, **kwargs)

    def flag(self, name, **kwargs):
        self.option(name, nargs=0, default=False, **kwargs)


def parse_cli(argv):
    parser = Command(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    install = commands.add_parser("fetch", help="download and verify pinned sources once")
    install.flag("--paired", help="include grouped comparison tools")
    install.flag("--stateful", help="include the stock tools (alone if no other flags)")
    install.flag("--judges", help="include Judge Agreement Lab (alone if no other flags)")
    panel = commands.add_parser("judges",
                                help="compare two scripted reviewers against a synthetic answer key")
    panel.option("--out", type=Path, required=True, help="new private output directory")
    panel.option("--case", default="calibrated", choices=(*PANELS, "all"),
                 help="one panel (default calibrated) or all panels, including failures")
    episode = commands.add_parser("stateful",
                                  help="verify one built-in stock transfer and its tool contract")
    episode.option("--out", type=Path, required=True, help="new private output directory")
    episode.option("--case", default="careful",
                   choices=("careful", "resend", "impatient", "reissue", "blind", "silent",
                            "bad-args", "bad-output", "forged"))
    run = commands.add_parser("run", help="audit, score, compare and screen offline")
    run.option("--out", type=Path, required=True, help="new output directory")
    run.option("--train", type=Path, default=ROOT / "fixtures/train.jsonl")
    run.option("--suite", type=Path, help="override the selected demo suite")
    run.flag("--paired", help="compare identical synthetic questions in blocks")
    run.option("--groups", type=int, choices=(5, 10, 15, 20), help="paired blocks (default 15)")
    run.option("--seed", type=int, help="paired scenario seed (default 42)")
    run.flag("--trajectory",
             help="feed each reply back into the next same-ticket request")
    run.flag("--strict-share",
             help="write canonical metrics-v1 traces (automatic for --trajectory and --paired)")
    run.flag("--propose-repair",
             help="on leakage, write a separate split proposal and still stop")
    run.option("--rules", type=Path, default=ROOT / "fixtures/redact.json")
    run.option("--candidate", choices=CANDIDATES, default="latest")
    run.option("--window", type=int, default=2, help="recent messages, 0..512 or 0..320 in trajectory mode")
    check = commands.add_parser("replay", help="verify and rerun an existing local manifest")
    check.add_argument("directory", type=Path)
    if argv and argv[-1] in ("-h", "--help"):
        target = parser if len(argv) == 1 else commands.choices.get(argv[0])
        if len(argv) <= 2 and target is not None:
            target.print_help()
            target.exit()
    args = parser.parse_args(argv)
    if hasattr(args, "help"):
        parser.error("Request help separately from an operation.")
    if args.action == "run":
        if args.paired and (args.suite is not None or args.trajectory):
            run.error("--paired cannot be combined with --suite or --trajectory.")
        if not args.paired and (args.groups is not None or args.seed is not None):
            run.error("--groups and --seed require --paired.")
        limit = 320 if args.trajectory else 512
        if not 0 <= args.window <= limit:
            run.error(f"--window must be between 0 and {limit}.")
        if args.seed is not None and not 0 <= args.seed < 2**32:
            run.error("--seed must be between 0 and 4294967295.")
    return args


def main():
    args = parse_cli(sys.argv[1:])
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
                    suite = None
                    config.update(groups=args.groups or 15, seed=42 if args.seed is None else args.seed)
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
