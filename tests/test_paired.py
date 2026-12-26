"""Synthetic, grouped comparisons through the starter and the verified statistics CLI."""

from collections import Counter
import json
from pathlib import Path
import random
import shutil
from statistics import quantiles
import subprocess
import sys
import tempfile
import unittest

from locked_tools import ROOT, PAIRED, PAIRED_CACHE, PAIRED_LOCK, Tools, sha
from paired_demo import generate, project
from review import jsonl


def load(path):
    return json.loads(path.read_bytes())


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


class Generation(unittest.TestCase):
    def test_blocks_are_stable_and_seed_controls_content(self):
        sample = generate(0, 5)
        self.assertEqual(sample, generate(0, 5))
        self.assertEqual(sample, generate(0, 20)[:len(sample)])
        self.assertNotEqual(sample[0]["text"], generate(1, 5)[0]["text"])
        probes = [row for row in sample if "probe" in row]
        self.assertEqual(len({q["probe"] for q in probes}), 15)
        self.assertEqual(Counter(q["session"] for q in probes), {f"t0-{n}": 3 for n in range(1, 6)})
        self.assertIn(probes[6]["required"][0], probes[7]["avoid"])
        self.assertNotEqual(probes[6]["answers"], probes[7]["answers"])
        self.assertEqual(probes[7]["answers"], probes[8]["answers"])
        self.assertTrue(any(row["session"] == "t0-4-other" for row in sample))
        self.assertEqual(probes[13]["answers"], ["NONE"])

    def test_refuse_incomplete_ambiguous_or_unknown_answers(self):
        req = dict(probe="q", session="g", request_id="r")
        obs = dict(probe="q", request_id="r")
        result = dict(probe="q", answer={"status": "pass"})
        for requests, replies, scores in (
            ([req], [], [result]),
            ([req], [obs], []),
            ([req, req], [obs, obs], [result, result]),
            ([dict(req, session=" ")], [obs], [result]),
            ([req], [dict(obs, request_id="other")], [result]),
            ([req], [obs], [dict(result, probe="other")]),
            ([req], [obs], [dict(result, answer={"status": "unknown"})]),
        ):
            with self.subTest(requests=requests, replies=replies, scores=scores):
                with self.assertRaises(ValueError):
                    project(requests, ("recent", replies, {"results": scores}))


@unittest.skipUnless(PAIRED_CACHE.is_dir(), "Install the optional cache with starter.py fetch --paired")
class Paired(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.app = ROOT
        self.out = self.work / "paired run"
        self.private = self.out / "private"
        self.review = self.out / "review"

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, "-B", self.app / "starter.py", *args],
                           cwd=self.work, env={}, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout

    def run_pair(self, *args, code=0):
        self.cli("run", "--paired", "--out", self.out, *args, code=code)
        self.assertEqual(self.review.exists(), code == 0)

    def test_paired_evidence_and_whole_group_bootstrap(self):
        self.run_pair()
        report = load(self.private / "paired.json")
        manifest = load(self.out / "manifest.json")
        self.assertEqual(manifest["paired_lock_sha256"], sha(PAIRED_LOCK.read_bytes()))
        self.assertEqual(manifest["commits"][PAIRED], load(PAIRED_LOCK)[PAIRED]["commit"])
        self.assertEqual(manifest["config"]["seed"], 42)
        data = load(self.review / "summary.json")
        s = data["paired"]
        self.assertEqual(manifest["stages"]["paired"], s)
        self.assertEqual(s["table"], dict(pass_pass=35, fail_pass=10, pass_fail=0, fail_fail=0))
        self.assertEqual(s["delta"], 10 / 45)
        self.assertEqual([s["groups"], s["pairs"]], [15, 45])
        self.assertEqual(sorted(x["pairs"] for x in s["family_counts"].values()), [9] * 5)
        self.assertEqual(s["family_counts"]["Delayed pickup"]["baseline"], 4)
        self.assertIsNone(report["mcnemar"])
        self.assertEqual(report["gates"], [dict(rule="min_delta", threshold="0", passed=True)])
        self.assertEqual(report["regression_policy"]["direction"], "higher")
        self.assertEqual(report["tool_version"], "0.2.0")
        self.assertEqual(report["independence_unit"], "group")
        self.assertEqual(data["trace_format"], "metrics-v1")
        self.assertEqual(data["strict_check"]["records"], 90)
        requests = lines(self.private / "requests.jsonl")
        for name in ("recent", "latest"):
            replies = lines(self.private / (name + ".jsonl"))
            self.assertEqual([r["request_id"] for r in replies], [q["request_id"] for q in requests])
        baseline = lines(self.private / "pairs-baseline.jsonl")
        candidate = lines(self.private / "pairs-candidate.jsonl")
        changes = Counter()
        for q, a, b in zip(requests, baseline, candidate):
            self.assertEqual((a["id"], a["group"]), (q["probe"], q["session"]))
            self.assertEqual((a["id"], a["group"]), (b["id"], b["group"]))
            changes[a["group"]] += b["value"] - a["value"]
        # Reconstruct whole-scenario draws independently from the matched binary rows.
        rng = random.Random(1729)
        blocks = [changes[k] for k in sorted(changes)]
        self.assertEqual(len(blocks), 15)
        draws = [sum(rng.choice(blocks) for _ in range(15)) / 45 for _ in range(2000)]
        bounds = quantiles(draws, n=40, method="inclusive")
        self.assertAlmostEqual(s["interval_95"][0], bounds[0])
        self.assertAlmostEqual(s["interval_95"][1], bounds[-1])
        packet = b"".join(p.read_bytes() for p in self.review.iterdir())
        for marker in ("t42-", "R-596", "pickup locker", "example.invalid", requests[0]["request_id"]):
            self.assertNotIn(marker.encode(), packet)
        self.assertIn(b"Coverage may be poor", packet)
        self.assertIn("Byte-identical", self.cli("replay", self.out))

    def test_improved_average_still_blocks_losses(self):
        self.run_pair("--candidate", "stale", code=1)
        s = load(self.private / "paired-summary.json")
        self.assertEqual(s["table"], dict(pass_pass=31, fail_pass=8, pass_fail=4, fail_fail=2))
        self.assertGreater(s["delta"], 0)
        self.assertTrue(s["observed_gate"]["passed"])
        self.assertEqual(load(self.private / "gate.json")["regressions"], 4)
        self.assertIn("Byte-identical", self.cli("replay", self.out, code=1))

    def test_negative_change_fails_the_aggregate_and_per_probe_checks(self):
        self.run_pair("--candidate", "stale", "--window", "512", code=1)
        s = load(self.private / "paired-summary.json")
        self.assertEqual(s["delta"], -6 / 45)
        self.assertFalse(s["observed_gate"]["passed"])
        self.assertEqual(s["table"]["pass_fail"], 6)
        self.assertIn("answer_rate_delta", load(self.private / "gate.json")["failed_metrics"])

    def test_real_cli_direction_boundary_and_duplicate_flags(self):
        tools = Tools(self.work / "verified")
        tools.enable_paired()
        left, right = self.work / "base.jsonl", self.work / "candidate.jsonl"
        a = dict(id="one", group="x", metric="answer", unit="pass", value=1)
        b = dict(a, id="two")
        left.write_text(jsonl([a, b]), encoding="ascii")
        right.write_text(jsonl([a, dict(b, value=0)]), encoding="ascii")
        flags = ("--kind", "binary", "--format", "json", "--direction", "higher")
        for limit, status in (("0.5", 0), ("0.499999999", 1)):
            result = json.loads(tools.call(PAIRED, left, right, *flags, "--max-regression", limit,
                                           allowed=(status,)))
            self.assertEqual(result["delta"], -0.5)
            self.assertEqual(result["gates"][0]["passed"], status == 0)
            self.assertIsNone(result["bootstrap"])
            self.assertTrue(any("25%" in w for w in result["warnings"]))
        for extra in (("--max-regression=1",), ("--direction=higher",), ("--min-delta", "0")):
            tools.call(PAIRED, left, right, *flags, "--max-regression", "0", *extra, allowed=(2,))
        tools.call(PAIRED, left, right, *flags[:-1], "lower", "--max-regression", "0", allowed=(2,))

    def test_small_sample_withheld_and_seed_bound_to_replay(self):
        self.run_pair("--groups", "5", "--seed", "0")
        s = load(self.private / "paired-summary.json")
        self.assertIsNone(s["interval_95"])
        self.assertEqual(s["replicates"], 0)
        self.assertIn("Interval withheld", (self.review / "report.html").read_text(encoding="utf8"))
        self.assertEqual(load(self.private / "suite.json"), generate(0, 5))
        path = self.out / "manifest.json"
        manifest = load(path)
        manifest["config"]["seed"] = 1
        path.write_text(json.dumps(manifest), encoding="ascii")
        self.cli("replay", self.out, code=2)

    def test_equal_answers_with_large_window(self):
        self.run_pair("--groups", "10", "--seed", "4294967295", "--window", "512")
        s = load(self.private / "paired-summary.json")
        self.assertEqual(s["interval_95"], [0, 0])
        self.assertTrue(s["observed_gate"]["passed"])
        self.assertIn("collapsed", (self.review / "report.html").read_text(encoding="utf8"))

    def test_split_guard_runs_before_pairing(self):
        train = self.work / "train.jsonl"
        train.write_text(jsonl([dict(id="x", text="Unrelated fact", group="t42-1")]), encoding="ascii")
        self.run_pair("--train", train, code=1)
        self.assertIsNone(load(self.out / "manifest.json")["stages"]["paired"])
        self.assertFalse((self.private / "requests.jsonl").exists())

    def test_mask_failure_keeps_statistics_private(self):
        self.run_pair("--rules", ROOT / "fixtures/weak.json", code=4)
        self.assertTrue((self.private / "paired.json").exists())

    def test_refuse_non_generated_or_invalid_options(self):
        for options in (("--trajectory",), ("--suite", ROOT / "fixtures/repair.json"),
                        ("--seed", "-1"), ("--seed", "4294967296"), ("--groups", "6")):
            with self.subTest(options=options):
                self.run_pair(*options, code=2)
        self.cli("run", "--out", self.out, "--seed", "0", code=2)
        self.assertFalse(self.out.exists())

    def test_missing_and_modified_paired_cache_and_lock(self):
        self.app = self.work / "copy"
        self.app.mkdir()
        shutil.copytree(ROOT / ".tools", self.app / ".tools")
        for src in [*ROOT.glob("*.py"), ROOT / "tools.lock.json", PAIRED_LOCK]:
            shutil.copyfile(src, self.app / src.name)
        self.run_pair(code=3)
        cache = self.app / PAIRED_CACHE.name
        shutil.copytree(PAIRED_CACHE, cache)
        module = cache / PAIRED / "paired_eval_stats/stats.py"
        module.write_bytes(module.read_bytes() + b"# drift")
        self.run_pair(code=3)
        self.cli("fetch", "--paired", code=3)
        (self.app / PAIRED_LOCK.name).write_bytes(b"{}")
        self.run_pair(code=3)
        self.assertFalse(self.out.exists())

    def test_real_cli_refuses_missing_duplicate_or_ungrouped_rows(self):
        stage = self.work / "verified"
        tools = Tools(stage)
        tools.enable_paired()
        left, right = self.work / "a.jsonl", self.work / "b.jsonl"
        a = dict(id="one", group="x", metric="answer", unit="pass", value=1)
        b = dict(a, id="two")
        plain = {k: v for k, v in a.items() if k != "group"}
        options = ("--kind", "binary", "--missing", "error", "--format", "json",
                   "--seed", "1729", "--repeats", "2000")
        for path in (left, right):
            path.write_text(jsonl([a, b]), encoding="ascii")
        control = json.loads(tools.call(PAIRED, left, right, *options))
        self.assertEqual(control["coverage"]["matched"], 2)
        for baseline, candidate in (([a, b], [a]), ([a], [a, a]), ([a], [dict(a, group="y")]),
                                    ([a], [plain]), ([plain], [plain])):
            with self.subTest(baseline=baseline, candidate=candidate):
                left.write_text(jsonl(baseline), encoding="ascii")
                right.write_text(jsonl(candidate), encoding="ascii")
                tools.call(PAIRED, left, right, *options, allowed=(2,))
