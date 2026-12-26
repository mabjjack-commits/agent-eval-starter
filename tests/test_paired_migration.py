"""Adapting a specific, reviewed release must never relax historical replay."""

import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import paired_migration as migration
from paired_migration import checks, PAIRED, ROOT


class Offline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name)
        for src in [*ROOT.glob("*.py"), *ROOT.glob("*.lock.json")]:
            shutil.copyfile(src, self.app / src.name)
        shutil.copytree(ROOT / "fixtures", self.app / "fixtures")

    def cli(self, *args, expected=2):
        proc = subprocess.run([sys.executable, "-B", "paired_migration.py", *args], env={},
                              cwd=self.app, capture_output=True, timeout=150)
        self.assertEqual(proc.returncode, expected, proc.stderr)
        if expected:
            self.assertFalse(proc.stdout)
        self.assertNotIn(str(self.app).encode(), proc.stdout + proc.stderr)
        self.assertFalse(list(self.app.glob(".upgrade-*/old-runs")))
        return proc

    def test_reject_options_and_no_implicit_install(self):
        for args in ([], ["run", "run"], ["verify", "a", "a"], ["verify", "--help"],
                     ["run", "--candidate=main"], ["run", "--help"], ["--help", "run"]):
            self.assertIn(b"python3", self.cli(*args).stderr)
        self.assertIn(b"Unverified", self.cli("run").stderr)
        self.assertFalse((self.app / checks.CACHE.name).exists())

    def test_other_schema_duplicates_and_link(self):
        report = self.app / "old.json"
        for body in [b'{"schema":2}', b'{"schema":"starter-upgrade/v1"}',
                     b'{"schema":"starter-paired-migration/v1","schema":"a"}',
                     b'{"schema":"starter-paired-migration/v1","score":NaN}']:
            report.write_bytes(body)
            self.cli("verify", report)
            self.assertEqual(report.read_bytes(), body)
        (self.app / "alias").symlink_to(report)
        self.cli("verify", "alias")

    def test_wrong_public_commit_before_execution(self):
        locks = checks.locks()
        locks["candidate"][PAIRED]["commit"] = "1" * 40
        with patch.object(checks, "locks", return_value=locks), patch.object(checks, "compare") as compare:
            with self.assertRaises(migration.DependencyError):
                migration.run(self.app)
            compare.assert_not_called()

    def test_history_still_rejects_version_drift(self):
        self.assertEqual(checks.locks()["baseline"][PAIRED]["commit"], migration.COMMITS["baseline"])
        lock = self.app / "candidate.lock.json"
        lock.write_bytes(lock.read_bytes().replace(migration.COMMITS["candidate"].encode(), b"0" * 40))
        self.assertIn(b"Unverified", self.cli("run").stderr)

    @unittest.skipUnless(checks.CACHE.is_dir(), "run python3 upgrade_check.py fetch")
    def test_cache_swap_and_borrowing_defaults_rejected(self):
        isolated = self.app / checks.CACHE.name
        shutil.copytree(checks.CACHE, isolated)
        target = isolated / "candidate" / PAIRED
        target.rename(self.app / "backup")
        default = self.app / ".paired-tools" / PAIRED
        shutil.copytree(self.app / "backup", default)
        self.cli("run")
        target.symlink_to(default, target_is_directory=True)
        self.cli("run")
        target.unlink()
        shutil.copytree(isolated / "baseline" / PAIRED, target)
        self.cli("run")

    @unittest.skipUnless(checks.CACHE.is_dir(), "run python3 upgrade_check.py fetch")
    def test_real_migration_recheck_and_tamper(self):
        shutil.copytree(checks.CACHE, self.app / checks.CACHE.name)
        raw = self.cli("run", expected=0).stdout
        obj = json.loads(raw)
        self.assertEqual(obj["legacy"]["exit"], 1)
        self.assertEqual(obj["legacy"]["first_difference"], PAIRED + ".forward.tool_version")
        result = obj["adapted"]
        self.assertEqual(result["exit"], 0)
        self.assertEqual(result["exercise_exits"], checks.EXERCISES)
        self.assertEqual(len(result["probe_exits"]), 15)
        self.assertEqual(result["stages"]["check"]["result"], "conforms")
        self.assertEqual(result["stages"]["scoring"]["regressions"], 0)
        self.assertEqual(obj["python"], sys.version.split()[0])
        self.assertEqual(obj["source_sha256"]["paired_migration.py"],
                         migration.sha((self.app / "paired_migration.py").read_bytes()))
        self.assertEqual(obj["lock_sha256"], {**checks.DEFAULTS, **checks.CANDIDATE})
        for side, commit in migration.COMMITS.items():
            self.assertEqual(obj["commits"][side][PAIRED], commit)
        for direction, sign in [("forward", 1), ("reversed", -1)]:
            value = result["paired"][direction]
            self.assertEqual((value["tool_version"], value["delta"]), ("0.3.0", sign * 10 / 45))
            self.assertEqual(value["gates"][0]["passed"], sign == 1)
        file = self.app / "proof.json"
        file.write_bytes(raw)
        self.cli("verify", file, expected=0)
        self.assertEqual(file.read_bytes(), raw)
        result["paired"]["forward"]["bootstrap"]["low"] = 0.0
        changed = migration.encode(obj).encode("ascii")
        file.write_bytes(changed)
        self.cli("verify", file)
        self.assertEqual(file.read_bytes(), changed)
        for folder in (".tools", ".paired-tools", ".stateful-tools", ".judge-tools", "runs"):
            self.assertFalse((self.app / folder).exists())


class Contract(unittest.TestCase):
    def proc(self, doc, code=0):
        return subprocess.CompletedProcess([], code, stdout=checks.canonical(doc))

    def test_no_future_version_or_schema_coercion(self):
        for version, schema in [("0.2.0", 1), ("0.3.1", 1), ("0.3.0", 2),
                                ("0.3.0", True), ("0.3.0", 1.0), ("0.3.0", "1")]:
            doc = dict.fromkeys(migration.FIELDS)
            doc.update(tool_version=version, schema_version=schema)
            with self.assertRaisesRegex(migration.Blocked, "paired-version"):
                migration.unpack(self.proc(doc), 0, "0.3.0")

    def test_invalid_json_or_process_exit(self):
        for raw in [b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e999}', b'[]', b'{}']:
            with self.assertRaises(migration.Blocked):
                migration.unpack(subprocess.CompletedProcess([], 0, stdout=raw), 0, "0.3.0")
        with self.assertRaisesRegex(migration.Blocked, "paired-exit"):
            migration.unpack(self.proc({}, 1), 0, "0.3.0")

    def test_portable_report_requires_all_fields_and_nested_types(self):
        old = dict.fromkeys(migration.FIELDS)
        old.update(tool_version="0.2.0", schema_version=1, warnings=["example"],
                   gates=[{"passed": True}], coverage={"matched": 45})
        for mutation in ({"extra": 1}, {"warnings": []}, {"gates": [{"passed": 1}]},
                         {"coverage": {"matched": 45.0}}, {"delta": 1}, {"metric": "other"}, None):
            new = copy.deepcopy(old)
            new["tool_version"] = "0.3.0"
            if mutation is None:
                del new["scope"]
            else:
                new.update(mutation)
            with self.assertRaises(migration.Blocked):
                migration.consume(self.proc(old), self.proc(new), 0)
