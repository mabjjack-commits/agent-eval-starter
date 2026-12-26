"""Offline checks for the opt-in upgrade comparison."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import upgrade_check as checker
from locked_tools import PAIRED, ROOT, sha


def inventory(root):
    return {p.relative_to(root): (p.stat().st_ino, p.stat().st_mtime_ns,
                                  sha(p.read_bytes()) if p.is_file() else None)
            for p in root.rglob("*")}


class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name)
        for source in [*ROOT.glob("*.py"), *ROOT.glob("*.lock.json")]:
            shutil.copyfile(source, self.app / source.name)
        shutil.copytree(ROOT / "fixtures", self.app / "fixtures")
        self.cache = self.app / checker.CACHE.name
        for name in (".tools", ".stateful-tools", ".paired-tools", ".judge-tools", "runs"):
            folder = self.app / name
            folder.mkdir()
            (folder / "sentinel").write_bytes(b"keep-default-unchanged")

    def cli(self, *args, code=2):
        before = inventory(self.app)
        result = subprocess.run([sys.executable, "-B", self.app / "upgrade_check.py", *args],
                                cwd=self.app, capture_output=True, timeout=120, env={})
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(inventory(self.app), before)
        self.assertNotIn(str(self.app).encode(), result.stdout + result.stderr)
        return result.stdout

    def untested(self, reason):
        r = json.loads(self.cli("check", "--json"))
        self.assertEqual((r["exit"], r["status"], r["reason"]), (2, "untested", reason))
        self.assertEqual(set(r["tools"]), set(checker.TOOLS))
        self.assertTrue(all(row == {"status": "untested"} for row in r["tools"].values()))

    def test_missing_cache_does_not_fetch_or_borrow_defaults(self):
        self.untested("cache")
        self.assertFalse(self.cache.exists())

    def test_invalid_syntax_before_fetch(self):
        for args in ([], ["fetch", "fetch"], ["check", "--json", "--json"],
                     ["check", "--js"], ["fetch", "--json"], ["check", "--help"],
                     ["--help", "fetch"], ["fetch", "--ref=main"], ["check", "check"]):
            with self.subTest(args=args):
                self.assertEqual(self.cli(*args), b"")
        self.cli("--help", code=0)

    def test_wrong_but_well_formed_commit_and_default_drift(self):
        for name in ("candidate.lock.json", "paired.lock.json"):
            file = self.app / name
            body = file.read_bytes()
            source = json.loads(body)[PAIRED]["commit"].encode()
            file.write_bytes(body.replace(source, b"d" * 40))
            self.untested("lock")
            self.assertIn(b"UNTESTED lock", self.cli("fetch"))
            file.write_bytes(body)

    def test_no_repair_or_overwrite_of_existing_cache(self):
        self.cache.mkdir()
        (self.cache / "sentinel").write_text("keep")
        self.assertIn(b"UNTESTED", self.cli("fetch"))
        self.untested("cache")

    def test_reject_cache_link(self):
        self.cache.symlink_to(self.app / ".tools", target_is_directory=True)
        self.assertIn(b"UNTESTED", self.cli("fetch"))
        self.untested("cache")

    def test_integrity_rejection_precedes_first_subprocess(self):
        sets = checker.locks()
        with patch.object(checker, "CACHE", self.cache), patch.object(checker.Engines, "invoke") as call:
            with self.assertRaises(checker.deps.DependencyError):
                checker.compare(sets, self.app)
            call.assert_not_called()

    def test_failed_download_does_not_publish_partial_set(self):
        def fail(name, pin, path):
            path.mkdir(parents=True)
            (path / "partial").write_text("incomplete")
            raise checker.deps.DependencyError

        with patch.object(checker, "CACHE", self.cache), patch.object(checker, "ROOT", self.app), \
                patch.object(checker.deps, "download", side_effect=fail):
            before = inventory(self.app)
            with self.assertRaises(checker.deps.DependencyError):
                checker.install(checker.locks())
            self.assertEqual(inventory(self.app), before)

    def test_report_exit_cannot_override_process_failure(self):
        with patch.object(checker.Engines, "invoke") as invoke:
            invoke.return_value = subprocess.CompletedProcess([], 1, stdout=b'{"exit":0}')
            record = checker.measure(checker.Engines(None, {}), checker.CONTRACT, (), "exit")
        self.assertEqual(record, {"exit": 1, "reported_exit": 0})
        self.assertEqual(checker.difference({"exit": 0, "reported_exit": 0}, record), "exit")

    def test_typed_first_difference(self):
        difference = checker.difference
        self.assertEqual(difference({"exit": 1, "ok": True}, {"exit": 0, "ok": 1}), "exit")
        self.assertEqual(difference({"ok": True}, {"ok": 1}), "ok")
        self.assertEqual(difference({"schema": None}, {}), "schema")
        self.assertIsNone(difference({"ok": True}, {"ok": True}))

    @unittest.skipUnless(checker.CACHE.is_dir(), "run python3 upgrade_check.py fetch")
    def test_source_license_fixture_and_cache_isolation(self):
        shutil.copytree(checker.CACHE, self.cache)
        self.cli("fetch", code=0)
        for side in checker.SETS:
            for name in ("LICENSE", "paired_eval_stats/stats.py"):
                path = self.cache / side / PAIRED / name
                data = path.read_bytes()
                path.write_bytes(data + b"\n")
                self.untested("cache")
                self.assertIn(b"UNTESTED", self.cli("fetch"))
                path.write_bytes(data)
        (self.app / "fixtures/train.jsonl").write_text("unexpected")
        self.untested("baseline")

    @unittest.skipUnless(checker.CACHE.is_dir(), "run python3 upgrade_check.py fetch")
    def test_real_cli_and_consumers_block_version_drift(self):
        shutil.copytree(checker.CACHE, self.cache)
        d = json.loads(self.cli("check", "--json", code=1))
        self.assertEqual(d["schema"], "starter-upgrade/v1")
        self.assertEqual(d["first_difference"], PAIRED + ".forward.tool_version")
        self.assertEqual((d["status"], d["exit"]), ("incompatible", 1))
        self.assertEqual(set(d["tools"]), set(checker.TOOLS))
        self.assertEqual(sum(len(row["probes"]) for row in d["tools"].values()), 15)
        for name, row in d["tools"].items():
            self.assertEqual(row["status"], "incompatible" if name == PAIRED else "compatible")
            for probe in row["probes"]:
                for side in checker.SETS:
                    self.assertEqual(probe[side]["exit"], probe["expected_exit"])
                a, b = probe["baseline"], probe["candidate"]
                if name == PAIRED:
                    self.assertEqual((a.pop("tool_version"), b.pop("tool_version")), ("0.2.0", "0.3.0"))
                    self.assertEqual(a["independent_units"], 15)
                    self.assertEqual(a["delta"], (-1 if a["exit"] else 1) * (10 / 45))
                self.assertEqual(a, b)
        self.assertEqual(set(d["exercises"]), set(checker.EXERCISES))
        for case, item in d["exercises"].items():
            if case == "paired":
                self.assertEqual(item["candidate"], {"exit": None, "error": "consumer-rejected"})
            else:
                self.assertEqual(item["candidate"], item["baseline"])

    @unittest.skipUnless(checker.CACHE.is_dir(), "run python3 upgrade_check.py fetch")
    def test_identical_baseline_control_passes_all_checks(self):
        # Positive control only. The CLI has no switch to substitute either lock.
        baseline = checker.locks()["baseline"]
        for side in checker.SETS:
            shutil.copytree(checker.CACHE / "baseline", self.cache / side)
        with patch.object(checker, "CACHE", self.cache), tempfile.TemporaryDirectory() as work:
            actual = checker.compare(dict.fromkeys(checker.SETS, baseline), Path(work))
        self.assertEqual((actual["exit"], actual["status"]), (0, "compatible"))
        self.assertIsNone(actual["first_difference"])
        self.assertEqual(len(actual["tools"]), 7)
        self.assertEqual(len(actual["exercises"]), 10)
