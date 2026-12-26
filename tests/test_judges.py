"""Check the two reviewers against a fixed, independently tabulated answer key."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import judge_demo as demo
import locked_tools as deps
from pipeline import inventory, write
from review import jsonl

PIN = "e567153f60b81b80b5425d08b77b0dad20e23704"


def load(path):
    return json.loads(path.read_bytes())


class Fixture(unittest.TestCase):
    def test_key_and_observables(self):
        roster = demo.tasks()
        self.assertEqual(list(roster), [f"p{i:02}" for i in range(1, 13)])
        self.assertEqual([demo.oracle(t)["label"] for t in roster.values()], ["accept", "revise"] * 6)
        for task in roster.values():
            self.assertEqual(set(task), {"ordered", "packed", "paid", "proposal", "stamp"})
            self.assertEqual(demo.oracle(task), demo.oracle(dict(task, stamp=not task["stamp"])))
        with patch.object(demo, "oracle", side_effect=AssertionError):
            for case in demo.NOTES:
                self.assertTrue(demo.ratings(case, roster))

    def test_optional_fetch(self):
        self.assertEqual(load(deps.JUDGE_LOCK)[deps.JUDGE]["commit"], PIN)
        for paired, stock, want in (
            (False, False, [deps.JUDGE_CACHE]),
            (False, True, [deps.STATE_CACHE, deps.JUDGE_CACHE]),
            (True, False, [deps.CACHE, deps.PAIRED_CACHE, deps.JUDGE_CACHE]),
            (True, True, [deps.CACHE, deps.STATE_CACHE, deps.PAIRED_CACHE, deps.JUDGE_CACHE]),
        ):
            with patch.object(deps, "install") as install:
                deps.fetch(paired, stock, judges=True)
                self.assertEqual([c.args[1] for c in install.call_args_list], want)

    def test_no_implicit_fetch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(deps, "build_opener") as opener:
            with patch.object(deps, "JUDGE_CACHE", Path(tmp) / "missing"):
                with self.assertRaises(deps.DependencyError):
                    deps.Tools(Path(tmp), judges=True)
            opener.assert_not_called()


@unittest.skipUnless(deps.JUDGE_CACHE.is_dir(), "Install with starter.py fetch --judges")
class Panels(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = deps.ROOT
        self.roster = demo.tasks()
        self.key = {i: demo.oracle(t) for i, t in self.roster.items()}

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, "-B", self.app / "starter.py", *args],
                           env={}, cwd=self.root, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=30, encoding="utf-8")
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout + p.stderr

    def panel(self, case):
        out = self.root / ("review " + case)
        code = 0 if case == "calibrated" else 1
        self.cli("judges", "--case", case, "--out", out, code=code)
        self.assertEqual({f.name for f in out.iterdir()}, {"manifest.json", "private"})
        manifest = load(out / "manifest.json")
        self.assertEqual(manifest["schema"], "judges/v1")
        self.assertEqual(manifest["commits"], {deps.JUDGE: PIN})
        self.assertEqual(manifest["files_sha256"], inventory(out))
        self.assertEqual(manifest["exit"], code)
        self.assertEqual(load(out / "private/tasks.json"), self.roster)
        self.assertEqual(load(out / "private/oracle.json"), self.key)
        self.assertIn("Byte-identical replay", self.cli("replay", out, code=code))
        return out, load(out / "private/summary.json")

    def test_identical_agreement_opposite_gates(self):
        good, a = self.panel("calibrated")
        bad, b = self.panel("shared")
        self.assertEqual(load(good / "private/calibrated/agreement.json"),
                         load(bad / "private/shared/agreement.json"))
        a, b = a["calibrated"], b["shared"]
        self.assertEqual(a["agreement"]["kappa"], 1)
        self.assertEqual(b["agreement"]["exact_agreement"], 1)
        self.assertTrue(a["passed"])
        self.assertFalse(b["passed"])
        for r in "AB":
            self.assertEqual(a["by_rater"][r]["accuracy"], 1)
            self.assertEqual(b["by_rater"][r]["accuracy"], 0.5)
            self.assertEqual(b["by_rater"][r]["wrong_items"], [f"p{i:02}" for i in range(3, 9)])

    def test_different_bias_same_accuracy(self):
        _, results = self.panel("split")
        s = results["split"]
        self.assertEqual(s["table"], [[4, 0], [4, 4]])
        self.assertEqual((s["row_rater"], s["column_rater"], s["labels"]),
                         ("A", "B", ["accept", "revise"]))
        self.assertEqual(s["agreement"]["exact_agreement"], 8 / 12)
        self.assertEqual(s["agreement"]["expected_agreement"], 4 / 9)
        self.assertEqual(s["agreement"]["kappa"], 0.4)
        for r, accepts, rejects in [("A", 0, 2), ("B", 2, 0)]:
            v = s["by_rater"][r]
            self.assertEqual((v["accuracy"], v["false_accept"], v["false_revise"]),
                             (10 / 12, accepts, rejects))

    def test_missing_denominators(self):
        out, results = self.panel("missing")
        s = results["missing"]
        c = load(out / "private/missing/agreement.json")["coverage"]
        self.assertEqual((c["records"], c["observed_items"], c["dropped_items"]), (18, 10, 2))
        self.assertEqual(c["missing_by_rater"], dict(A=1, B=1))
        self.assertEqual(s["items"], 12)
        self.assertEqual(s["unrated"], ["p03", "p10"])
        self.assertEqual(s["agreement"]["kappa"], 1)
        self.assertFalse(s["passed"])
        for r in "AB":
            self.assertEqual(len(s["missing"][r]), 3)
            self.assertEqual(s["by_rater"][r]["accuracy"], 8 / 9)
            self.assertEqual(s["on_complete"][r]["rated"], 8)
            self.assertEqual(s["on_complete"][r]["accuracy"], 1)

    def test_coverage_alone_blocks_a_pass(self):
        tools = deps.Tools(self.root / "stage", judges=True)
        rows = demo.ratings("calibrated", self.roster)
        for count in (1, 2):
            s = demo.evaluate(tools, self.root / str(count), rows[count:], self.key)
            self.assertEqual(s["checks"], dict(full_coverage=False, no_observed_errors=True))
            self.assertEqual(s["agreement"]["kappa"], 1)
            self.assertFalse(s["passed"])

    def test_undefined_kappa(self):
        for case, reason, raw in [("constant", "zero_expected_disagreement", 1),
                                  ("single", "single_item", 0)]:
            out, results = self.panel(case)
            s = results[case]["agreement"]
            self.assertEqual(s["exact_agreement"], raw)
            self.assertIsNone(s["kappa"])
            self.assertEqual(s["kappa_status"], reason)
            self.assertIn(f"NA ({reason})", (out / "private/report.md").read_text(encoding="utf-8"))

    def test_combined_and_default(self):
        out, results = self.panel("all")
        self.assertEqual(set(results), set(demo.NOTES))
        self.assertEqual([k for k, v in results.items() if v["passed"]], ["calibrated"])
        default = self.root / "default"
        self.cli("judges", "--out", default)
        self.assertEqual(load(default / "private/summary.json"), {"calibrated": results["calibrated"]})
        self.cli("judges", "--out", out, code=2)

    def test_invalid_options(self):
        for args in [("--train", "x"), ("--case", "unknown"), ("--case", "split", "--case", "calibrated"),
                     ("--min-kappa", "0.5"), ("--paired",)]:
            self.cli("judges", "--out", "bad", *args, code=2)
            self.assertFalse((self.root / "bad").exists())

    def test_upstream_rejects_invalid_or_empty_pairs(self):
        tools = deps.Tools(self.root / "stage", judges=True)
        rows = demo.ratings("calibrated", self.roster)
        path = self.root / "test.jsonl"
        for data, policy, code in [(rows, "error", 0), (rows[1:], "error", 2), (rows[::2], "drop", 2),
                                   (rows + rows[:1], "drop", 2), ([dict(rows[0], label=None)] + rows[1:], "drop", 2)]:
            path.write_text(jsonl(data), encoding="ascii")
            result = tools.invoke(deps.JUDGE, path, "--raters", "A,B", "--labels", "accept,revise",
                                  "--format", "json", "--missing", policy)
            self.assertEqual(result.returncode, code, result.stderr)

    def test_conflicting_cli_evidence(self):
        out, _ = self.panel("split")
        cells = {i: {} for i in self.roster}
        for row in demo.ratings("split", self.roster):
            cells[row["item"]][row["rater"]] = row["label"]
        for field, key, value in [("summary", "kappa", 1), ("summary", "exact_agreement", True),
                                  ("coverage", "missing_by_rater", {"A": 1, "B": 0}),
                                  ("pairs", "table", [[4, 4], [0, 4]])]:
            report = load(out / "private/split/agreement.json")
            target = report[field][0] if field == "pairs" else report[field]
            target[key] = value
            with self.assertRaises(ValueError):
                demo.check_report(report, cells)

    def test_drift_even_after_inventory_rewrite(self):
        out, _ = self.panel("calibrated")
        tasks = load(out / "private/tasks.json")
        tasks["p01"]["paid"] = False
        write(out / "private/tasks.json", tasks)
        self.cli("replay", out, code=2)
        meta = load(out / "manifest.json")
        meta["files_sha256"] = inventory(out)
        write(out / "manifest.json", meta)
        self.cli("replay", out, code=2)
        meta["case"] = "../escape"
        write(out / "manifest.json", meta)
        self.cli("replay", out, code=2)

    def test_isolated_cache_missing_and_corrupted(self):
        self.app = self.root / "app"
        self.app.mkdir()
        for f in [*deps.ROOT.glob("*.py"), deps.JUDGE_LOCK]:
            shutil.copyfile(f, self.app / f.name)
        self.assertIn("fetch --judges", self.cli("judges", "--out", "a", code=3))
        self.assertFalse((self.root / "a").exists())
        cache = self.app / deps.JUDGE_CACHE.name
        shutil.copytree(deps.JUDGE_CACHE, cache)
        self.cli("judges", "--out", "a")
        self.cli("replay", "a")
        for rel in ("LICENSE", "judge_agreement_lab/metrics.py"):
            f = cache / deps.JUDGE / rel
            original = f.read_bytes()
            f.write_bytes(original + b" ")
            self.cli("judges", "--out", "b", code=3)
            self.cli("replay", "a", code=3)
            self.assertFalse((self.root / "b").exists())
            f.write_bytes(original)
        (self.app / deps.JUDGE_LOCK.name).write_bytes(b"{}")
        self.cli("judges", "--out", "b", code=3)
