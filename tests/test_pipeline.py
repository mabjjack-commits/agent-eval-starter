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


    def test_feedback_and_canonical_packet(self):
        self.pipeline("--trajectory")
        requests = lines(self.private / "latest-requests.jsonl")
        replies = lines(self.private / "latest.jsonl")
        self.assertEqual([r["turn"] for r in requests], list(range(1, 9)))
        for req, reply in zip(requests, replies):
            self.assertEqual(set(req), {"turn", "protocol", "session", "question", "messages",
                                        "request_id"})
            self.assertEqual(req["request_id"], reply["request_id"])
            self.assertLessEqual(len(req["messages"]), 2)
        self.assertEqual(requests[2]["messages"][-1]["id"], "turn-1-a")
        self.assertEqual(requests[2]["messages"][-1]["text"], replies[0]["answer"])
        self.assertEqual(requests[4]["messages"][-1]["id"], "turn-2-a")
        self.assertEqual(replies[5]["answer"], "AMBER-2")
        self.assertEqual(replies[6]["retrieved"], ["turn-6-a"])
        self.assertEqual(replies[7]["retrieved"], ["move-a"])
        self.assertNotIn("turn-6-a", [m["id"] for m in requests[6]["messages"]])
        self.assertTrue((self.private / "evidence.html").is_file())
        self.assertEqual(load(self.private / "check.json")["result"], "conforms")
        self.assertGreater(load(self.private / "projection.json")["counts"]["omitted_field"], 0)
        metrics = self.review / "traces.jsonl"
        packet = lines(metrics)
        self.assertEqual(len(packet), 16)
        reports = [load(self.private / f"{name}.json") for name in ("recent", "latest")]
        for i, event in enumerate(packet):
            score = reports[i // 8]["results"][i % 8]
            expected = [{"status": "ok" if score[m]["status"] == "pass" else "error"}
                        for m in ("history", "retrieval", "available", "answer")]
            self.assertEqual(event, {"step": i % 8 + 1, "events": expected})
        bundle = "".join(f.read_text(encoding="utf-8") for f in self.review.iterdir())
        for raw in ("AMBER-2", "wheel-17", "turn-6-a", "DEMO-DISPATCH-", "rider@",
                    "SYNTHETIC-ONLY", "repaired lamp", "request_id", "echo-wheel"):
            self.assertNotIn(raw, bundle)
        self.assertIn("Byte-identical", self.cli("replay", self.output))
        # Even a value-equivalent pretty-printed export fails canonical checking.
        original = metrics.read_bytes()
        metrics.write_bytes(original.replace(b'":', b'": ', 1))
        self.assertIn("TraceSafe", self.cli("replay", self.output, code=4))
        metrics.write_bytes(original.replace(b'"step":1', b'"step":1,"note":"CANARY"', 1))
        self.assertNotIn("CANARY", self.cli("replay", self.output, code=4))
        # A different but schema-valid value is caught by manifest verification.
        metrics.write_bytes(original.replace(b'"ok"', b'"error"', 1))
        self.cli("replay", self.output, code=2)

    def test_score_gain_cannot_hide_a_correction_regression(self):
        self.pipeline("--trajectory", "--candidate", "stale", code=1)
        score = load(self.private / "stale.json")
        self.assertEqual(score["summary"]["answer"]["pass"], 7)
        self.assertEqual(load(self.private / "recent.json")["summary"]["answer"]["pass"], 6)
        self.assertEqual(load(self.private / "comparison.json")["regressions"], 1)
        self.assertEqual(score["results"][3]["retrieval"]["blocked"], ["turn-3-a"])
        self.assertEqual(score["results"][3]["answer"]["status"], "fail")
        self.assertEqual(score["results"][5]["answer"]["status"], "pass")
        baseline = lines(self.private / "recent-requests.jsonl")
        bad = lines(self.private / "stale-requests.jsonl")
        self.assertEqual(baseline[4], bad[4])  # Other ticket stays isolated.
        self.assertNotEqual(baseline[5]["request_id"], bad[5]["request_id"])
        self.assertEqual(bad[5]["messages"][-1]["text"], "JADE-8")
        self.assertIn("reply 4", (self.private / "report.md").read_text(encoding="utf-8"))
        self.assertFalse((self.private / "trace.jsonl").exists())
        self.assertIn("Byte-identical", self.cli("replay", self.output, code=1))

    def test_invalid_trajectory_copy_rejected(self):
        data = load(self.app / "fixtures/handoff.json")
        echo = next(q for q in data if q.get("probe") == "echo-wheel")
        echo.update(copy="turn-2-a", required=["turn-2-a"])
        path = self.work / "foreign.json"
        path.write_text(json.dumps(data))
        self.pipeline("--trajectory", "--suite", path, code=2)
        self.assertFalse((self.private / "recent-requests.jsonl").exists())
        self.cli("run", "--trajectory", "--window", "321", "--out", self.work / "big", code=2)

    def test_no_hidden_memory_with_zero_window(self):
        self.pipeline("--trajectory", "--window", "0", code=1)
        self.assertTrue(all(not r["messages"] for r in lines(self.private / "latest-requests.jsonl")))
        self.assertEqual(lines(self.private / "latest.jsonl")[0]["answer"], "NONE")
        self.assertIn("retrieval", load(self.private / "gate.json")["failed_metrics"])

    def test_repair_proposes_and_stops(self):
        train = self.app / "fixtures/leaky.jsonl"
        original = train.read_bytes()
        log = self.pipeline("--trajectory", "--propose-repair", "--train", train, code=1)
        self.assertIn("train -> test", log)
        self.assertEqual(train.read_bytes(), original)
        proposal = self.private / "proposal"
        plan = load(proposal / "repair.json")
        check = load(proposal / "audit.json")
        self.assertEqual(plan["before"], load(self.private / "audit.json"))
        self.assertEqual(plan["after"], check)
        self.assertTrue(check["passed"])
        self.assertEqual(plan["from_train"], 1)
        self.assertFalse(load(proposal / "status.json")["scored"])
        self.assertTrue(plan["policy"]["lock_near"])
        before = lines(self.private / "splits.jsonl")
        after = lines(proposal / "candidate.jsonl")
        self.assertEqual(next(r["split"] for r in before if r["id"] == "old-ticket"), "train")
        self.assertEqual(next(r["split"] for r in after if r["id"] == "old-ticket"), "test")
        self.assertFalse((self.private / "recent.json").exists())
        self.assertIn("Byte-identical", self.cli("replay", self.output, code=1))
        # The split proposal is neither a training file nor an executable suite.
        self.cli("run", "--train", proposal / "candidate.jsonl", "--out", self.work / "bad", code=2)

    def test_repair_with_indivisible_group_has_no_candidate(self):
        suite = self.edit_suite(lambda data: data.__delitem__(slice(3, None)))
        train = self.work / "one.jsonl"
        train.write_text('{"id":"old","text":"unrelated","group":"wheel-17"}\n')
        self.pipeline("--propose-repair", "--train", train, "--suite", suite, code=1)
        proposal = self.private / "proposal"
        self.assertFalse(load(proposal / "status.json")["created"])
        self.assertFalse((proposal / "candidate.jsonl").exists())
        self.assertFalse((self.private / "requests.jsonl").exists())

    def test_check_is_independent_of_export_and_scores(self):
        from locked_tools import Tools
        from pipeline import execute

        class Altered(Tools):
            def call(self, tool, *args, **kwargs):
                output = super().call(tool, *args, **kwargs)
                if "--strict" in args:
                    path = args[-1]
                    path.write_bytes(path.read_bytes().replace(b'"ok"', b'"error"', 1))
                return output

        settings = dict(candidate="latest", window=2, trajectory=False, propose_repair=False,
                        strict_share=True)
        inputs = [self.app / "fixtures" / name for name in ("train.jsonl", "repair.json", "redact.json")]
        code, msg = execute(Altered(self.work / "tools"), self.output, inputs, settings)
        self.assertEqual(code, 4)
        self.assertIn("differ from the scores", msg)
        self.assertEqual(load(self.private / "check.json")["result"], "conforms")
        self.assertFalse(self.review.exists())

    def test_strict_share_with_independent_questions(self):
        self.pipeline("--strict-share")
        manifest = load(self.output / "manifest.json")
        self.assertFalse(manifest["config"]["trajectory"])
        self.assertEqual(manifest["stages"]["audit"]["findings"], 0)
        self.assertEqual(manifest["stages"]["check"]["result"], "conforms")
        self.assertEqual(manifest["stages"]["scoring"]["probes"], 7)
        self.assertIsNone(manifest["stages"]["proposal"])
        self.assertEqual(len(lines(self.review / "traces.jsonl")), 14)
        self.assertEqual(load(self.review / "summary.json")["trace_format"], "metrics-v1")
        self.assertIn("Byte-identical", self.cli("replay", self.output))
        (self.review / "traces.jsonl").write_text("broken")
        self.cli("replay", self.output, code=4)

    def test_lock_rejects_duplicate_commits(self):
        lock = self.app / "tools.lock.json"
        lock.write_text(lock.read_text().replace('"commit":', '"commit": "' + "1" * 40
                                                + '", "commit":', 1))
        self.pipeline(code=3)
        self.assertFalse(self.output.exists())


    def test_real_unreadable_directory_cannot_pass_replay(self):
        self.pipeline()
        extra = self.review / "extra"
        extra.mkdir()
        (extra / "hidden").write_text("synthetic")
        try:
            extra.chmod(0)
            try:
                list(extra.iterdir())
            except PermissionError:
                log = self.cli("replay", self.output, code=2)
                self.assertNotIn("Byte-identical", log)
            else:
                self.skipTest("Directory is still readable by this account. See injected failure test.")
        finally:
            extra.chmod(0o700)

    def test_scan_error_propagates_even_for_privileged_accounts(self):
        import os
        from unittest.mock import patch
        from pipeline import inventory

        self.review.mkdir(parents=True)
        (self.review / "hidden").write_text("synthetic")
        scan = os.scandir

        def denied(path):
            if Path(path) == self.review:
                raise PermissionError("synthetic failure")
            return scan(path)

        with patch("pipeline.os.scandir", side_effect=denied):
            with self.assertRaises(PermissionError):
                inventory(self.output)

    def test_replay_rejects_empty_directories_and_links(self):
        self.pipeline("--strict-share")
        extra = self.review / "empty"
        extra.mkdir()
        self.cli("replay", self.output, code=2)
        extra.rmdir()
        (self.review / "pointer").symlink_to(self.private, target_is_directory=True)
        self.cli("replay", self.output, code=2)

    def test_training_encoding_is_not_guessed(self):
        row = '{"id":"old","group":"other","text":"synthetic"}'
        train = self.work / "train.jsonl"
        for encoding in ("utf-16", "utf-16-le", "utf-32", "utf-8-sig"):
            with self.subTest(encoding=encoding):
                train.write_bytes(row.encode(encoding))
                target = self.work / encoding
                self.cli("run", "--train", train, "--out", target, code=2)
                self.assertFalse((target / "review").exists())
                self.assertFalse((target / "private/audit.json").exists())

    def test_training_schema_is_enforced_before_projection(self):
        row = {"id": "old", "group": "other", "text": "demo"}
        train = self.work / "bad.jsonl"
        for i, value in enumerate([[], dict(row, group=1), dict(row, text="   "),
                                   dict(row, split="test"), dict(row, id=None)]):
            with self.subTest(index=i):
                train.write_text(json.dumps(value))
                target = self.work / str(i)
                self.cli("run", "--train", train, "--out", target, "--trajectory", code=2)
                self.assertFalse((target / "private/splits.jsonl").exists())

    def test_suite_and_rules_require_utf8_even_on_failed_audit(self):
        for name, flag in (("repair.json", "--suite"), ("redact.json", "--rules")):
            path = self.work / name
            path.write_bytes((self.app / "fixtures" / name).read_text(encoding="utf-8").encode("utf-16"))
            target = self.work / (name + "-out")
            self.cli("run", flag, path, "--out", target, "--train", self.app / "fixtures/leaky.jsonl",
                     "--propose-repair", code=2)
            self.assertFalse((target / "private/proposal").exists())

    def test_kelvin_sign_not_accepted_as_ascii_in_either_mode(self):
        data = load(self.app / "fixtures/repair.json")[:3]
        data[1]["text"] = "Pickup locker = \u212a-7"
        data[2]["answers"] = ["K-7"]
        path = self.work / "kelvin.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        for mode in ([], ["--trajectory"]):
            target = self.work / ("feedback" if mode else "independent")
            self.cli("run", "--suite", path, "--out", target, *mode, code=1)
            self.assertFalse((target / "review").exists())
            self.assertEqual(lines(target / "private/latest.jsonl")[0]["answer"], "NONE")
            self.assertIn("answer", load(target / "private/gate.json")["failed_metrics"])

    def test_ascii_case_matching_preserves_unicode_dialogue_and_utf8_training(self):
        data = load(self.app / "fixtures/repair.json")[:3]
        data[0]["text"] = "取车柜在入口左侧。"
        data[1]["text"] = "PICKUP LOCKER = k-7"
        data[2]["answers"] = ["K-7"]
        suite = self.work / "control.json"
        suite.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        train = self.work / "utf8.jsonl"
        row = {"id": "utf8", "group": "shop", "text": "能修灯吗？\u2028谢谢"}
        train.write_bytes((json.dumps(row, ensure_ascii=False) + "\r\n").encode("utf-8"))
        self.pipeline("--train", train, "--suite", suite)
        self.assertEqual(lines(self.private / "latest.jsonl")[0]["answer"], "k-7")

    def test_fact_parser_rejects_unicode_case_equivalents(self):
        from adapter import FACT
        for char in "\u212a\u017f\u0130\u0131":
            self.assertIsNone(FACT.fullmatch(f"Pickup locker = {char}-7"))
        self.assertIsNone(FACT.fullmatch("Pic\u212aup locker = K-7"))
        self.assertTrue(FACT.fullmatch("Pickup locker = b-9"))


if __name__ == "__main__":
    unittest.main()
