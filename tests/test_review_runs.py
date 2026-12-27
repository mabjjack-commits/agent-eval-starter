"""Batch acceptance through the public CLI. Use only disposable synthetic runs."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import review_runs as batch
from locked_tools import ROOT, CACHE, JUDGE_CACHE, PAIRED_CACHE, STATE_CACHE

PRIVATE = "do-not-emit-4519"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(root):
    result = {}
    for path in [root, *root.rglob("*")]:
        info = path.lstat()
        result[path.relative_to(root)] = (info.st_ino, info.st_mode, info.st_mtime_ns,
                                         digest(path) if path.is_file() else None)
    return result


def rewrite(root, edit):
    path = root / "manifest.json"
    doc = json.loads(path.read_bytes())
    edit(doc)
    path.write_text(json.dumps(doc, sort_keys=True, indent=2) + "\n", encoding="ascii")


class Helpers:
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve() / PRIVATE
        self.root.mkdir()

    def invoke(self, *args, code=2, app=ROOT, machine=True, env=None):
        result = subprocess.run(
            [sys.executable, "-B", app / "review_runs.py", *(["--json"] if machine else []), *args],
            cwd=self.root, env=env or {}, stdin=subprocess.DEVNULL, capture_output=True,
            timeout=90, encoding="utf-8",
        )
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(PRIVATE, result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        if not machine:
            return result.stdout
        report = json.loads(result.stdout)
        self.assertEqual(report["schema"], "review-runs/v1")
        self.assertEqual(report["exit"], code)
        self.assertIs(report["accepted"], code == 0)
        self.assertEqual(sum(report["counts"].values()), len(report["runs"]))
        return report

    def create(self, name, *args, code=0):
        dest = self.root / name
        result = subprocess.run(
            [sys.executable, "-B", ROOT / "starter.py", *args, "--out", dest],
            cwd=self.root, env={}, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
        )
        self.assertEqual(result.returncode, code, result.stderr)
        return dest


class Requests(Helpers, unittest.TestCase):
    def test_empty_duplicate_overlapping_and_ambiguous_requests(self):
        base = self.root / "sample"
        base.mkdir()
        for args in [(), ("",), ("--json", "sample"), ("--js", "sample"),
                     ("--out", PRIVATE), ("sample", base), ("sample/.", "sample/"),
                     ("sample", "sample/inside"), ("sample/../sample",), ("a/" * 129,), ("b" * 4097,),
                     ("--" + PRIVATE,), tuple(str(i) for i in range(batch.MAX_RUNS + 1))]:
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertEqual(result["runs"], [])
                self.assertEqual(result["error"], "invalid-request")
        self.assertIn("BLOCKED", self.invoke(machine=False))
        self.assertIn("usage:", self.invoke("--help", machine=False, code=0))

    def test_no_search_or_untrusted_diagnostics(self):
        bad = self.root / "bad"
        bad.mkdir()
        path = bad / "manifest.json"
        path.write_text('{"schema":2,"schema":"' + PRIVATE + '"}')
        with patch.object(batch.os, "scandir", side_effect=AssertionError):
            with self.assertRaises(batch.Unverified):
                batch.snapshot(bad, batch.identity(bad))
        path.write_text(json.dumps({"schema": PRIVATE, "exit": 0, "passed": True}))
        file = self.root / "file"
        file.write_text(PRIVATE)
        result = self.invoke(bad, "missing", file)
        self.assertEqual(result["counts"]["unverifiable"], 3)
        for row in result["runs"]:
            self.assertIsNone(row["mode"])
            self.assertIsNone(row["original_exit"])
        self.invoke(bad, file, machine=False)

    def test_fake_success_without_replay_confirmation(self):
        for code, output in [(0, b""), (1, b"failed"), (4, b"TraceSafe blocked this packet."),
                             (2, b"Byte-identical replay. Original exit 2.\n")]:
            with patch.object(batch.subprocess, "Popen") as popen:
                worker = popen.return_value.__enter__.return_value
                worker.communicate.return_value = (output, None)
                worker.returncode = code
                with self.assertRaises(batch.Unverified):
                    batch.replay_copy(self.root)

    def test_size_depth_and_entry_caps(self):
        d = self.root / "bounded"
        d.mkdir()
        manifest = d / "manifest.json"
        manifest.write_bytes(b"x" * (batch.MAX_MANIFEST + 1))
        self.assertEqual(self.invoke(d)["runs"][0]["reason"], "size-limit")
        manifest.write_text(json.dumps(dict(schema=2, runtime=dict(python=sys.version.split()[0]),
                                            exit=0, files_sha256={"private/item": "fake"})))
        nested = d / "private/one/two"
        nested.mkdir(parents=True)
        self.assertEqual(self.invoke(d)["runs"][0]["reason"], "depth-limit")
        nested.rmdir()
        nested.parent.rmdir()
        item = d / "private/item"
        with item.open("wb") as f:
            f.truncate(batch.MAX_FILE + 1)
        self.assertEqual(self.invoke(d)["runs"][0]["reason"], "size-limit")
        with patch.object(batch, "MAX_ENTRIES", 1):
            with self.assertRaisesRegex(batch.Unverified, "entry-limit"):
                batch.snapshot(d, batch.identity(d))

    def test_unknown_names_status_and_size_budget_fail_closed(self):
        self.assertFalse(batch.summarize([{"status": PRIVATE}])["accepted"])
        with self.assertRaises(batch.Unverified):
            batch.variant({"case": PRIVATE}, "judges")
        root = self.root / "too-much"
        (root / "private").mkdir(parents=True)
        path = root / "private/item"
        path.write_bytes(b"12345")
        raw = json.dumps(dict(schema=2, runtime=dict(python=sys.version.split()[0]),
                              exit=0, files_sha256={"private/item": digest(path)})).encode()
        (root / "manifest.json").write_bytes(raw)
        with patch.object(batch, "MAX_TOTAL", len(raw) + 4):
            with self.assertRaisesRegex(batch.Unverified, "size-limit"):
                batch.snapshot(root, batch.identity(root))

    def test_timeout_withholds_a_verdict(self):
        with patch.object(batch, "SECONDS", 0):
            with self.assertRaisesRegex(batch.Unverified, "timeout"):
                batch.replay_copy(self.root)


@unittest.skipUnless(CACHE.is_dir(), "Install with starter.py fetch")
class Acceptance(Helpers, unittest.TestCase):
    def test_pass_failure_and_tamper_in_one_read_only_batch(self):
        passed = self.create("a " + PRIVATE, "run")
        failed = self.create("b", "run", "--candidate=stale", code=1)
        bad = self.root / "c"
        shutil.copytree(passed, bad)
        (bad / "private/report.md").write_text(PRIVATE)
        before = inventory(self.root)
        report = self.invoke(failed, bad, passed, env={"TMPDIR": str(passed)})
        self.assertEqual([r["status"] for r in report["runs"]],
                         ["verified-fail", "unverifiable", "verified-pass"])
        self.assertEqual([r["original_exit"] for r in report["runs"]], [1, None, 0])
        self.assertEqual([r["variant"] for r in report["runs"]], ["stale", None, "latest"])
        self.assertEqual([r["index"] for r in report["runs"]], [1, 2, 3])
        self.assertEqual(report["runs"][0]["gate"], "scoring")
        self.assertEqual(report["runs"][1]["reason"], "inventory-mismatch")
        text = self.invoke(failed, bad, passed, machine=False)
        for name in ("verified-pass=1", "verified-fail=1", "unverifiable=1", "BLOCKED"):
            self.assertIn(name, text)
        self.assertEqual(self.invoke(failed, passed, code=1)["counts"]["verified-pass"], 1)
        self.assertTrue(self.invoke(passed, code=0)["accepted"])
        self.assertEqual(inventory(self.root), before)

    def test_rehashed_evidence_self_report_and_version_drift(self):
        original = self.create("fail", "run", "--candidate=stale", code=1)
        def forged(doc):
            doc["exit"] = 0
            doc["stages"]["scoring"].update(regressions=0, failed_metrics=[])
            doc["stages"]["review"] = "ready_for_inspection"
        def rehash(doc):
            (changed / "private/report.md").write_text(PRIVATE)
            doc["files_sha256"]["private/report.md"] = digest(changed / "private/report.md")
        targets = []
        for i, edit in enumerate([forged, rehash, lambda d: d["source_sha256"].update({"starter.py": "0"*64}),
                                  lambda d: d["runtime"].update(python=PRIVATE),
                                  lambda d: d["commits"].update({"context-replay-lab": PRIVATE}),
                                  lambda d: d["config"].update(trajectory=True)]):
            changed = self.root / str(i)
            shutil.copytree(original, changed)
            rewrite(changed, edit)
            targets.append(changed)
        rows = self.invoke(*targets)["runs"]
        self.assertTrue(all(r["status"] == "unverifiable" and r["gate"] is None for r in rows))
        self.assertEqual(rows[3]["reason"], "runtime-mismatch")

    def test_true_share_failure_and_modified_strict_trace(self):
        weak = self.create("weak", "run", "--rules", ROOT / "fixtures/weak.json", code=4)
        split = self.create("split", "run", "--train", ROOT / "fixtures/leaky.jsonl", code=1)
        strict = self.create("strict", "run", "--strict-share")
        trace = strict / "review/traces.jsonl"
        trace.write_text(PRIVATE)
        rewrite(strict, lambda d: d["files_sha256"].update({"review/traces.jsonl": digest(trace)}))
        rows = self.invoke(weak, strict, split)["runs"]
        self.assertEqual([r["gate"] for r in rows], ["sharing", None, "split"])
        self.assertEqual([r["original_exit"] for r in rows], [4, None, 1])
        self.assertEqual(rows[1]["reason"], "replay-mismatch")

    def test_no_links_fifos_or_unlisted_entries(self):
        d = self.create("real", "run")
        link = self.root / "alias"
        link.symlink_to(d, target_is_directory=True)
        parent = self.root / "alias-parent"
        parent.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(self.invoke(link, parent / "real")["counts"]["unverifiable"], 2)
        target = d / "private/report.md"
        target.unlink()
        target.symlink_to(d / "private/gate.json")
        self.assertEqual(self.invoke(d)["runs"][0]["reason"], "unsafe-entry")
        target.unlink()
        os.mkfifo(target)
        self.assertEqual(self.invoke(d)["runs"][0]["reason"], "unsafe-entry")
        target.unlink()
        os.link(d / "private/gate.json", target)
        self.assertEqual(self.invoke(d)["runs"][0]["reason"], "unsafe-entry")

    def test_invalidated_during_replay(self):
        run = self.create("real", "run")
        def change(_):
            (run / "private/report.md").write_text(PRIVATE)
            return 0
        with patch.object(batch, "replay_copy", side_effect=change):
            row = batch.inspect_run(run, batch.identity(run), 1)
        self.assertEqual(row["status"], "unverifiable")

    def test_dependency_missing_or_modified(self):
        good = self.create("good", "run")
        app = self.root / "copy"
        app.mkdir()
        for f in [*ROOT.glob("*.py"), ROOT / "tools.lock.json"]:
            shutil.copyfile(f, app / f.name)
        self.assertEqual(self.invoke(good, app=app)["runs"][0]["reason"], "dependency")
        self.assertFalse((app / CACHE.name).exists())
        shutil.copytree(CACHE, app / CACHE.name)
        (app / CACHE.name / "evalsplit-guard/LICENSE").write_text(PRIVATE)
        self.assertEqual(self.invoke(good, app=app)["runs"][0]["reason"], "dependency")

    @unittest.skipUnless(all(p.is_dir() for p in (PAIRED_CACHE, STATE_CACHE, JUDGE_CACHE)),
                         "Install all optional caches")
    def test_cross_mode_acceptance_and_mixed_dependencies(self):
        specs = [["run"], ["run", "--trajectory"], ["run", "--paired", "--groups=5"],
                 ["stateful"], ["judges"]]
        paths = [self.create(str(i), *argv) for i, argv in enumerate(specs)]
        rows = self.invoke(*paths, code=0)["runs"]
        self.assertEqual([r["mode"] for r in rows], ["run", "trajectory", "paired", "stateful", "judges"])
        bad = self.create("double", "stateful", "--case=reissue", code=1)
        bias = self.create("biased", "judges", "--case=shared", code=1)
        rows = self.invoke(bad, bias, code=1)["runs"]
        self.assertEqual([r["gate"] for r in rows], ["state", "ratings"])
        app = self.root / "only-judges"
        app.mkdir()
        for f in [*ROOT.glob("*.py"), *ROOT.glob("*.lock.json")]:
            shutil.copyfile(f, app / f.name)
        shutil.copytree(JUDGE_CACHE, app / JUDGE_CACHE.name)
        rows = self.invoke(*paths, app=app)["runs"]
        self.assertEqual([r["reason"] for r in rows], ["dependency"] * 4 + [None])
        self.assertEqual(rows[-1]["status"], "verified-pass")


PLAN = ROOT / "ci/required-runs.json"


class RequirementsInput(Helpers, unittest.TestCase):
    def test_invalid_or_ambiguous_request_stops_before_replay(self):
        for args in [("--require",), ("--require=", "missing"), ("--req", PLAN, "missing"),
                     ("--require", PLAN, "--require=x", "missing"),
                     ("--require=x", "missing", "--require", PLAN),
                     ("--require", "../plan", "missing"), ("--require", PLAN, "--json", "missing")]:
            with self.subTest(args=args):
                self.assertEqual(self.invoke(*args)["error"], "invalid-request")
        self.assertEqual(self.invoke("--require", PLAN, "missing")["error"], "run-count-mismatch")

    def test_strict_plan_format_and_file_bounds(self):
        path = self.root / PRIVATE
        good = json.loads(PLAN.read_bytes())
        item = good["runs"][2]
        single = dict(schema=batch.PLAN_SCHEMA, runs=[item])
        bad_docs = [None, {}, dict(single, extra=PRIVATE), dict(single, schema="v2"),
                    dict(single, runs=[]), dict(single, runs=[item, item]), dict(single, runs=[item] * 9)]
        for change in [dict(mode=[]), dict(variant=PRIVATE), dict(inputs_sha256={}),
                       dict(inputs_sha256=dict(item["inputs_sha256"], **{"train.jsonl": "A"*64})),
                       dict(path=PRIVATE), dict(settings=None)]:
            bad_docs.append(dict(single, runs=[dict(item, **change)]))
        for change in [dict(seed=True), dict(groups=15.0), dict(seed=2**32), dict(groups=6),
                       dict(strict_share=False), dict(propose_repair=0), dict(window=513),
                       dict(window=1.0), dict(unknown=True)]:
            bad_docs.append(dict(single, runs=[dict(item, settings=dict(item["settings"], **change))]))
        raw = json.dumps(single)
        for data in [json.dumps(doc).encode() for doc in bad_docs] + [
                raw.encode("utf-16"), raw.encode("utf-8-sig"), raw.encode() + b" " * batch.MAX_PLAN,
                raw.replace('"window": 2', '"window": 1, "window": 2').encode(),
                raw.replace('"seed": 42', '"seed": NaN').encode()]:
            with self.subTest(data=data[:50]):
                path.write_bytes(data)
                result = self.invoke("--require", path, "missing")
                self.assertEqual(result["error"], "invalid-requirements")
                self.assertEqual(result["runs"], [])
        path.write_text(raw)
        alias = self.root / "link"
        alias.symlink_to(path)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        for invalid in (alias, fifo, self.root / "absent"):
            self.assertEqual(self.invoke("--require", invalid, "missing")["error"], "invalid-requirements")
        self.assertEqual(self.invoke("--require", path, self.root)["error"], "invalid-requirements")
        os.link(path, self.root / "hard")
        self.assertEqual(self.invoke("--require", path, "missing")["error"], "invalid-requirements")


@unittest.skipUnless(CACHE.is_dir(), "Install with starter.py fetch")
class RequiredRuns(Helpers, unittest.TestCase):
    def draft(self, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-B", ROOT / "review_runs.py", "--emit-requirements", *args],
            cwd=self.root, env={}, capture_output=True, timeout=90, encoding="utf-8")
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        for secret in (PRIVATE, "wheel-17", "JADE-8", str(self.root)):
            self.assertNotIn(secret, result.stdout + result.stderr)
        if code:
            self.assertEqual(result.stdout, "")
            self.assertIn("BLOCKED", result.stderr)
        else:
            self.assertEqual(result.stderr, "")
            return result.stdout

    def test_require_distinct_inputs_and_settings_even_when_all_pass(self):
        normal = self.create("normal", "run")
        strict = self.create("strict", "run", "--strict-share")
        copy = self.root / "copy"
        shutil.copytree(normal, copy)
        plan = self.root / "plan"
        plan.write_text(self.draft(normal, strict))
        before = inventory(self.root)
        legacy = self.invoke(normal, copy, code=0)
        self.assertNotIn("requirement", legacy["runs"][0])
        good = self.invoke(f"--require={plan}", "--", normal, strict, code=0)
        self.assertEqual([r["requirement"] for r in good["runs"]], ["matched"] * 2)
        bad = self.invoke("--require", plan, normal, copy, code=1)
        self.assertEqual(bad["counts"]["verified-pass"], 2)
        self.assertEqual([r["requirement"] for r in bad["runs"]], ["matched", "settings-mismatch"])
        self.assertEqual(self.invoke("--require", plan, normal)["error"], "run-count-mismatch")
        self.assertEqual(self.invoke("--require", plan, normal, strict, copy)["error"], "run-count-mismatch")
        self.draft(normal, copy, code=2)
        self.assertEqual(inventory(self.root), before)

    def test_bind_custom_synthetic_inputs_and_withhold_hashes_in_results(self):
        train = self.root / "custom.jsonl"
        train.write_bytes((ROOT / "fixtures/train.jsonl").read_bytes().replace(b"sample-1", PRIVATE.encode()))
        custom = self.create("custom", "run", "--train", train)
        standard = self.create("stock", "run")
        plan = self.root / "plan"
        plan.write_text(self.draft(custom))
        self.assertIn(digest(train), plan.read_text())
        self.invoke("--require", plan, custom, code=0)
        app = self.root / "without-cache"
        app.mkdir()
        for source in [*ROOT.glob("*.py"), ROOT / "tools.lock.json"]:
            shutil.copyfile(source, app / source.name)
        missing = self.invoke("--require", plan, custom, app=app)["runs"][0]
        self.assertEqual((missing["requirement"], missing["reason"]), ("unverifiable", "dependency"))
        self.assertFalse((app / CACHE.name).exists())
        result = self.invoke("--require", plan, standard, code=1)
        self.assertEqual(result["runs"][0]["requirement"], "inputs-mismatch")
        text = self.invoke("--require", plan, standard, machine=False, code=1)
        self.assertIn("inputs-mismatch", text)
        self.assertNotIn(digest(train), text + json.dumps(result))

    def test_verified_regression_never_waived_and_unverifiable_takes_priority(self):
        stale = self.create("fail", "run", "--candidate", "stale", code=1)
        good = self.create("good", "run")
        self.draft(stale, code=1)
        plan = self.root / "plan"
        doc = json.loads(self.draft(good))
        doc["runs"][0]["variant"] = "stale"
        plan.write_text(json.dumps(doc))
        row = self.invoke("--require", plan, stale, code=1)["runs"][0]
        self.assertEqual((row["status"], row["requirement"]), ("verified-fail", "matched"))
        self.assertEqual(self.invoke("--require", plan, good, code=1)["runs"][0]["requirement"],
                         "variant-mismatch")
        doc["runs"].append(json.loads(PLAN.read_bytes())["runs"][1])
        plan.write_text(json.dumps(doc))
        (good / "private/report.md").write_text(PRIVATE)
        rows = self.invoke("--require", plan, stale, good)["runs"]
        self.assertEqual([r["requirement"] for r in rows], ["matched", "unverifiable"])
        self.assertIsNone(rows[1]["mode"])
        self.draft(good, code=2)
        for extra in [("--json",), ("--emit-requirements",), ("--require", plan)]:
            self.draft(*extra, stale, code=2)

    @unittest.skipUnless(all(p.is_dir() for p in (PAIRED_CACHE, STATE_CACHE, JUDGE_CACHE)),
                         "Install all optional caches")
    def test_frozen_ci_coverage_and_seed_change(self):
        paths = [self.create(str(i), *args) for i, args in enumerate([
            ["run"], ["run", "--trajectory"], ["run", "--paired"], ["stateful"], ["judges"]])]
        self.assertEqual(self.draft(*paths), PLAN.read_text())
        self.invoke("--require", PLAN, *paths, code=0)
        other = self.create("other", "run", "--paired", "--seed=7")
        rows = self.invoke("--require", PLAN, paths[1], paths[0], other, *paths[3:], code=1)["runs"]
        self.assertEqual([r["requirement"] for r in rows],
                         ["mode-mismatch", "mode-mismatch", "settings-mismatch", "matched", "matched"])
