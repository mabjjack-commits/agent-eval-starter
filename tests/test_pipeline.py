"""End-to-end tests. Install the locked files once before running this suite."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_bytes())


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


class Pipeline(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.app = self.work / "starter copy"
        self.app.mkdir()
        for name in ("fixtures", ".tools"):
            shutil.copytree(ROOT / name, self.app / name)
        for f in [*ROOT.glob("*.py"), ROOT / "tools.lock.json"]:
            shutil.copyfile(f, self.app / f.name)
        self.output = self.work / "run"
        self.private = self.output / "private"
        self.review = self.output / "review"

    def cli(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, self.app / "starter.py", *args], cwd=self.work,
            capture_output=True, text=True, env={}, timeout=60, stdin=subprocess.DEVNULL,
        )
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, text)
        self.assertNotIn("Traceback", text)
        return text

    def pipeline(self, *args, code=0):
        log = self.cli("run", "--out", self.output, *args, code=code)
        self.assertEqual(self.review.exists(), code == 0)
        return log

    def test_clean_scores_evidence_and_replay(self):
        self.pipeline()
        self.assertEqual(load(self.private / "audit.json")["splits"], {"train": 3, "test": 7})
        self.assertEqual(load(self.private / "comparison.json")["regressions"], 0)
        requests = lines(self.private / "requests.jsonl")
        self.assertEqual(len(requests), 7)
        for row in requests:
            self.assertEqual(set(row), {"question", "probe", "session", "request_id", "messages"})
        self.assertNotIn("a7", {m["id"] for m in requests[0]["messages"]})
        results = {r["probe"]: r for r in lines(self.private / "latest.jsonl")}
        self.assertEqual(results["after-detour"]["history"], ["a4", "a5"])
        self.assertEqual(results["after-detour"]["retrieved"], ["a2"])
        self.assertEqual(results["unassigned"]["answer"], "NONE")
        self.assertEqual(results["handoff"]["retrieved"], ["a7", "a8"])
        self.assertEqual(results["corrected"]["answer"], "AMBER-2")
        self.assertEqual(results["rescheduled"]["answer"], "20:35")
        stats = load(self.review / "summary.json")
        self.assertEqual(stats["policies"]["recent"]["answer"]["pass"], 5)
        self.assertEqual(stats["policies"]["latest"]["answer"]["pass"], 7)
        self.assertEqual(stats["policies"]["latest"]["history"]["fail"], 2)
        self.assertEqual(stats["redaction"]["records"], 14)
        self.assertEqual(sum(stats["redaction"]["counts"].values()), 98)
        self.assertIn("Byte-identical", self.cli("replay", self.output))

    def test_split_gate_stops_before_export(self):
        self.pipeline("--train", self.app / "fixtures/leaky.jsonl", code=1)
        self.assertFalse((self.private / "requests.jsonl").exists())
        self.assertEqual(load(self.private / "audit.json")["counts"], {"exact": 1, "group": 1})
        self.assertIn("Byte-identical", self.cli("replay", self.output, code=1))

    def test_stale_regressions(self):
        self.pipeline("--candidate", "stale", code=1)
        diff = load(self.private / "comparison.json")
        self.assertEqual(diff["regressions"], 2)
        self.assertEqual({r["probe"] for r in diff["changes"] if r["regression"]},
                         {"corrected", "rescheduled"})
        row = load(self.private / "stale.json")["results"][2]
        self.assertEqual(row["available"]["status"], "pass")
        self.assertEqual(row["retrieval"]["blocked"], ["a2"])
        self.assertEqual(row["answer"]["status"], "fail")
        self.assertFalse((self.private / "trace.jsonl").exists())

    def edit_suite(self, change):
        data = load(self.app / "fixtures/repair.json")
        change(data)
        path = self.work / "custom.json"
        path.write_text(json.dumps(data), encoding="ascii")
        return path

    def test_changed_label_does_not_teach_adapter(self):
        path = self.edit_suite(lambda data: data[2].update(answers=["WRONG"]))
        self.pipeline("--suite", path, code=1)
        self.assertEqual(lines(self.private / "latest.jsonl")[0]["answer"], "JADE-8")
        self.assertEqual(load(self.private / "comparison.json")["regressions"], 0)
        self.assertEqual(load(self.private / "latest.json")["summary"]["answer"]["fail"], 1)

    def test_custom_question_changes_audit(self):
        path = self.edit_suite(lambda data: data[2].update(
            question="  is THE cargo trailer rated for two grocery BAGS? "))
        self.pipeline("--suite", path, code=1)
        self.assertEqual(load(self.private / "audit.json")["counts"], {"normalized": 1})

    def test_zero_window_and_private_canary(self):
        def edit(data):
            data[0]["text"] = "synthetic <script>alert(42)</script> 隐私"
            data[2]["probe"] = "private-canary"

        path = self.edit_suite(edit)
        self.pipeline("--suite", path, "--window", "0")
        self.assertEqual(lines(self.private / "recent.jsonl")[0]["history"], [])
        self.assertEqual(load(self.review / "summary.json")["window"], 0)
        self.assertEqual(len(list(self.review.iterdir())), 3)
        bundle = "".join(f.read_text(encoding="utf-8") for f in self.review.iterdir())
        for secret in ("wheel-17", "JADE-8", "private-canary", "example.invalid", "SYNTHETIC-ONLY",
                       "DEMO-DISPATCH-", "alert(42)", "script>", "request_id", "headlamp"):
            self.assertNotIn(secret, bundle)
        self.assertIn("alert(42)", (self.private / "trace.jsonl").read_text())
        for row in lines(self.review / "traces.jsonl"):
            for key in ("email", "session", "observation", "messages", "prompt",
                        "authorization", "dispatch_note"):
                self.assertEqual(row[key], "[MASKED]")
        path.write_text("[]")
        self.assertIn("Byte-identical", self.cli("replay", self.output))

    def test_weak_rules_are_blocked_after_masking(self):
        self.pipeline("--rules", self.app / "fixtures/weak.json", code=4)
        row = lines(self.private / "masked.jsonl")[0]
        self.assertEqual(row["observation"]["answer"], "JADE-8")
        self.assertIn("Byte-identical", self.cli("replay", self.output, code=4))

    def test_unmatched_path_blocks_export(self):
        rules = self.work / "custom.json"
        rules.write_text('{"paths":["/missing"]}')
        self.pipeline("--rules", rules, code=4)
        self.assertFalse((self.private / "masked.jsonl").exists())

    def test_input_validation_and_diagnostics(self):
        path = self.edit_suite(lambda data: data[2].update(required=["a7"]))
        self.pipeline("--suite", path, code=2)
        self.assertFalse((self.output / "manifest.json").exists())
        self.cli("run", "--out", self.work / "negative", "--window", "-1", code=2)
        path.write_text('{"synthetic-secret":1,"synthetic-secret":2}')
        log = self.cli("run", "--out", self.work / "invalid", "--train", path, code=2)
        self.assertNotIn("synthetic-secret", log)

    def test_no_overwrite_and_manifest_tamper(self):
        self.pipeline()
        html = self.review / "report.html"
        html.write_text("marker")
        self.cli("run", "--out", self.output, code=2)
        self.assertEqual(html.read_text(), "marker")
        self.cli("replay", self.output, code=2)

    def test_modified_dependency_cannot_execute(self):
        tool = self.app / ".tools/evalsplit-guard/evalsplit_guard.py"
        marker = self.work / "executed"
        tool.write_text(f"open({str(marker)!r}, 'w').close()")
        self.pipeline(code=3)
        self.assertFalse(marker.exists())
        self.assertFalse(self.output.exists())
        self.cli("fetch", code=3)
        tool.unlink()
        self.pipeline(code=3)

    def test_extra_modules_excluded_and_cached_fetch(self):
        tool = self.app / ".tools/context-replay-lab/json.py"
        tool.write_text("raise RuntimeError()")
        self.assertIn("Already installed", self.cli("fetch"))
        self.pipeline()

    def test_invalid_lock_rejected_offline(self):
        lock = self.app / "tools.lock.json"
        data = load(lock)
        data["other-project"] = data.pop("trace-safe-cli")
        lock.write_text(json.dumps(data))
        self.cli("fetch", code=3)
        self.pipeline(code=3)


if __name__ == "__main__":
    unittest.main()
