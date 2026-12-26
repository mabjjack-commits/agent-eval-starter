"""A configuration mistake must never select another workload or pass a gate."""

import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import starter
from locked_tools import CACHE, ROOT


class CommandLine(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        # No locks, caches or fixtures. A premature dependency lookup would exit 3.
        self.bare = self.root / "no tools"
        self.bare.mkdir()
        for path in ROOT.glob("*.py"):
            shutil.copyfile(path, self.bare / path.name)

    def cli(self, *args, code=2, app=None):
        result = subprocess.run(
            [sys.executable, "-B", (app or self.bare) / "starter.py", *args],
            cwd=self.root, env={}, stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", timeout=45,
        )
        output = result.stderr + result.stdout
        self.assertEqual(result.returncode, code, (args, output))
        self.assertNotIn("Traceback", output)
        if code == 2:
            self.assertIn("usage:", result.stderr)
            self.assertEqual(set(self.root.iterdir()), {self.bare})
        return output

    def test_candidate_order_syntax_and_explicit_defaults(self):
        for first, second in [("stale", "latest"), ("latest", "stale"),
                              ("latest", "latest"), ("stale", "stale")]:
            for left in (("--candidate", first), ("--candidate=" + first,)):
                for right in (("--candidate", second), ("--candidate=" + second,)):
                    error = self.cli("run", *left, "--out", "result", *right)
                    self.assertIn("--candidate: specify this option only once", error)

    def test_no_last_value_wins_on_inputs_limits_or_output(self):
        for flag, first, second in [("--train", "leaky", "clean"), ("--suite", "A", "B"),
                                    ("--rules", "weak", "strict"), ("--window", "0", "2"),
                                    ("--groups", "5", "15"), ("--seed", "0", "42")]:
            mode = ["--paired"] if flag in ("--groups", "--seed") else []
            for a, b in ((first, second), (second, first)):
                error = self.cli("run", flag, a, *mode, "--out=x", flag + "=" + b)
                self.assertIn(flag + ": specify this option only once", error)
        for command in ("run", "judges", "stateful"):
            self.cli(command, "--out", "one", "--out=two")
            self.cli(command, "--out=same", "--out", "same")

    def test_switches_and_cases_are_single_use(self):
        for cmd, flags in [("fetch", ("--paired", "--stateful", "--judges")),
                           ("run", ("--paired", "--strict-share", "--trajectory", "--propose-repair"))]:
            for flag in flags:
                options = ["--out=o"] if cmd == "run" else []
                self.assertIn("only once", self.cli(cmd, flag, *options, flag))
        for cmd, bad, good in (("judges", "shared", "calibrated"), ("stateful", "reissue", "careful")):
            for a, b in ((bad, good), (good, bad), (good, good)):
                self.cli(cmd, "--case=" + a, "--out", "o", "--case", b)

    def test_no_abbreviations_or_cross_command_options(self):
        for cmd in ("fetch", "run", "stateful", "judges", "replay"):
            self.cli(cmd, "--hel")
        for args in (("run", "--out=x", "--cand", "stale", "--candidate=latest"),
                     ("run", "--candidate=stale", "--out=x", "--c=latest"),
                     ("run", "--ou=x"), ("run", "--out=x", "--traj"),
                     ("fetch", "--judg"), ("judges", "--cas=shared", "--out=x"),
                     ("stateful", "--out=x", "--cas", "careful"),
                     ("run", "--out=x", "--case=shared"), ("judges", "--out=x", "--paired"),
                     ("replay", "a", "b"), ("replay", "a", "--out=x")):
            self.cli(*args)

    def test_conflicts_before_dependency_verification(self):
        self.cli("run", "--out", "o", code=3)
        for other in [("--trajectory",), ("--suite", "custom"), ("--suite=custom",)]:
            for args in [("--paired", *other), (*other, "--paired")]:
                self.assertIn("cannot be combined", self.cli("run", *args, "--out=o"))
        for args in [("--groups", "5"), ("--seed=0",), ("--window=-1",), ("--window", "513"),
                     ("--trajectory", "--window=321"), ("--seed=-1", "--paired"),
                     ("--paired", "--seed", "4294967296")]:
            self.cli("run", "--out=o", *args)

    def test_help_cannot_short_circuit_a_gate(self):
        for cmd in [(), ("run",), ("fetch",), ("judges",), ("stateful",), ("replay",)]:
            for opt in ("-h", "--help"):
                self.assertIn("usage:", self.cli(*cmd, opt, code=0))
        self.cli("run", "--out=o", "--candidate=stale", "--help", "--candidate=latest")
        self.cli("run", "--candidate=stale", "--out=o", "-h")
        self.cli("--help", "fetch")
        self.cli("fetch", "--paired", "--help")
        self.cli("replay", "o", "--help")
        self.cli("judges", "--help", "--help")

    def test_conflicts_precede_setup(self):
        for args in (["run", "--paired", "--trajectory", "--out=o"],
                     ["run", "--out=o", "--candidate=stale", "--candidate=latest"],
                     ["judges", "--out=o", "--case=all", "--case=shared"],
                     ["stateful", "--out=o", "--out=p"], ["replay", "a", "b"],
                     ["fetch", "--judges", "--judges"]):
            with self.subTest(args=args), patch.object(sys, "argv", ["starter.py", *args]), \
                    patch.object(starter.os, "umask", side_effect=AssertionError), \
                    patch.object(starter, "fetch", side_effect=AssertionError), \
                    patch.object(starter, "read", side_effect=AssertionError), \
                    patch.object(starter, "Tools", side_effect=AssertionError), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ex:
                starter.main()
            self.assertEqual(ex.exception.code, 2)

    def test_valid_combinations_and_literal_paths(self):
        args = starter.parse_cli(["fetch", "--judges", "--paired", "--stateful"])
        self.assertTrue(args.judges and args.paired and args.stateful)
        args = starter.parse_cli(["run", "--suite=--candidate=stale", "--out=--out",
                                  "--window=320", "--trajectory", "--strict-share"])
        self.assertEqual(args.suite, Path("--candidate=stale"))
        self.assertEqual(args.out, Path("--out"))
        self.assertEqual(args.candidate, "latest")
        self.assertEqual(starter.parse_cli(["replay", "--", "--help"]).directory, Path("--help"))
        paired = starter.parse_cli(["run", "--groups=5", "--strict-share", "--seed", "0",
                                    "--out=x", "--propose-repair", "--paired"])
        self.assertEqual((paired.seed, paired.groups), (0, 5))

    @unittest.skipUnless(CACHE.is_dir(), "Install with starter.py fetch")
    def test_real_gate_cannot_be_overridden(self):
        for a, b in (("stale", "latest"), ("latest", "stale")):
            self.cli("run", "--out", "blocked", "--candidate", a, "--candidate=" + b, app=ROOT)
        for flag, bad, good in [("--rules", "weak.json", "redact.json"),
                                ("--train", "leaky.jsonl", "train.jsonl")]:
            self.cli("run", "--out", "blocked", flag, ROOT / "fixtures" / bad,
                     flag + "=" + str(ROOT / "fixtures" / good), app=ROOT)
        for candidate, code in [("stale", 1), ("latest", 0)]:
            self.cli("run", "--out=" + candidate, "--candidate=" + candidate, "--window=2",
                     code=code, app=ROOT)
            manifest = json.loads((self.root / candidate / "manifest.json").read_bytes())
            self.assertEqual((manifest["config"]["candidate"], manifest["exit"]), (candidate, code))
            self.assertIn("Byte-identical", self.cli("replay", candidate, code=code, app=ROOT))
