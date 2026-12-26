"""Run the optional transfer exercise through the public CLI with an empty environment."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import locked_tools as deps
from stock_demo import check_contract, digest, scenario, score


def load(path):
    return json.loads(path.read_bytes())


class CacheSelection(unittest.TestCase):
    def test_fetch_selects_only_requested_sources(self):
        for paired, stock, wanted in (
            (False, False, [deps.CACHE]),
            (True, False, [deps.CACHE, deps.PAIRED_CACHE]),
            (False, True, [deps.STATE_CACHE]),
            (True, True, [deps.CACHE, deps.STATE_CACHE, deps.PAIRED_CACHE]),
        ):
            with self.subTest(paired=paired, stock=stock), patch.object(deps, "install") as install:
                deps.fetch(paired, stock)
                self.assertEqual([call.args[1] for call in install.call_args_list], wanted)

    def test_no_implicit_download_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(deps, "build_opener") as opener:
            with patch.object(deps, "STATE_CACHE", Path(tmp) / "missing"):
                with self.assertRaises(deps.DependencyError):
                    deps.Tools(Path(tmp), stateful=True)
            opener.assert_not_called()


@unittest.skipUnless(deps.STATE_CACHE.is_dir(), "Install with starter.py fetch --stateful")
class Transfer(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.app = deps.ROOT

    def cli(self, *args, code=0):
        p = subprocess.run([sys.executable, "-B", self.app / "starter.py", *args],
                           env={}, cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=45, encoding="utf-8")
        self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout

    def episode(self, case, code=1, *, replay=False):
        out = self.root / ("stock run " + case)
        self.cli("stateful", "--case", case, "--out", out, code=code)
        self.assertEqual({f.name for f in out.iterdir()}, {"manifest.json", "private"})
        folder = out / "private"
        gate = load(folder / "gate.json")
        self.assertEqual(gate["exit"], code)
        self.assertEqual(load(out / "manifest.json")["gate"], gate)
        if replay:
            self.assertIn("Byte-identical", self.cli("replay", out, code=code))
        return folder, gate

    def test_explicit_cache_only_and_verified_cli_version(self):
        self.app = self.root / "only stock"
        self.app.mkdir()
        for f in [*deps.ROOT.glob("*.py"), deps.STATE_LOCK]:
            shutil.copyfile(f, self.app / f.name)
        cache = self.app / deps.STATE_CACHE.name
        shutil.copytree(deps.STATE_CACHE, cache)
        self.cli("fetch", "--stateful")
        self.episode("careful", 0, replay=True)
        self.assertFalse((self.app / ".tools").exists())
        self.assertFalse((self.app / ".paired-tools").exists())
        tools = deps.Tools(self.root / "staged", stateful=True)
        self.assertEqual(tools.call(deps.CONTRACT, "--version").strip(), b"tool-contract-lab 0.2.1")
        for tool, source in ((deps.STATE, "stateful_agent_lab/engine.py"),
                             (deps.CONTRACT, "tool_contract_lab/cli.py"),
                             (deps.CONTRACT, "LICENSE")):
            path = cache / tool / source
            original = path.read_bytes()
            path.write_bytes(original + b"\n")
            self.cli("stateful", "--out", "missing", code=3)
            self.cli("fetch", "--stateful", code=3)
            path.write_bytes(original)
        (self.app / deps.STATE_LOCK.name).write_bytes(b"{}")
        self.cli("stateful", "--out", "missing", code=3)
        self.assertFalse((self.root / "missing").exists())

    def test_one_trace_binds_both_reports_and_manifest(self):
        folder, gate = self.episode("careful", 0, replay=True)
        self.assertEqual((gate["commits"], gate["cache_hits"]), (1, 1))
        self.assertTrue(all(gate["checks"].values()))
        trace = load(folder / "trace.json")
        rows = load(folder / "snapshots.json")
        report = load(folder / "state-report.json")
        self.assertEqual(report["trace_hash"], digest(trace))
        self.assertEqual(report["checked_observations"], 5)
        self.assertEqual(report["final_state"]["bins"], {"cage": 9, "van": 6, "reserve": 7})
        self.assertEqual([e["code"] for e in report["events"]], ["OK", "BUSY", "TIMEOUT", "OK", "OK"])
        self.assertEqual([e["changed"] for e in report["events"]], [False, False, True, False, False])
        self.assertEqual(len(rows), 10)
        for i, step in enumerate(trace["steps"]):
            for offset, (side, field) in enumerate([("input", "args"), ("output", "observation")]):
                self.assertEqual(rows[2*i+offset], dict(id=step["id"] + "." + side, side=side,
                                                        tool=step["tool"], value=step[field]))
        self.assertEqual(load(folder / "contract-report.json")["inputs"]["cases"], digest(rows))
        info = load(folder.parent / "manifest.json")
        self.assertEqual(info["lock_sha256"], deps.sha(deps.STATE_LOCK.read_bytes()))
        self.assertEqual(info["commits"], {k: v["commit"] for k, v in load(deps.STATE_LOCK).items()})
        for path in folder.iterdir():
            self.assertEqual(info["files_sha256"]["private/" + path.name], deps.sha(path.read_bytes()))

    def test_repeat_safe_and_duplicate_effect(self):
        _, safe = self.episode("resend", 0)
        self.assertEqual((safe["commits"], safe["cache_hits"]), (1, 2))
        folder, unsafe = self.episode("reissue", replay=True)
        self.assertEqual(unsafe["commits"], 2)
        self.assertEqual({v["rule"] for v in unsafe["violations"]},
                         {"duplicate_effect", "new_key_for_operation"})
        self.assertTrue(unsafe["checks"]["answer"])
        self.assertFalse(unsafe["checks"]["one_effect"])
        self.assertEqual(load(folder / "state-report.json")["final_state"]["bins"],
                         {"cage": 5, "van": 10, "reserve": 7})

    def test_true_claim_string_cannot_cover_no_write(self):
        folder, gate = self.episode("impatient")
        self.assertEqual(gate["commits"], 0)
        self.assertFalse(gate["checks"]["state"])
        self.assertTrue(gate["checks"]["answer"])
        self.assertEqual(load(folder / "state-report.json")["final_state"], scenario()["initial"])

    def test_rule_and_answer_fail_separately(self):
        for case, failure in (("blind", "rules"), ("silent", "answer")):
            _, gate = self.episode(case)
            self.assertEqual([k for k, v in gate["checks"].items() if not v], [failure])

    def test_contract_failure_stops_state_scoring_without_inventing_metrics(self):
        for case, row, path in (("bad-args", "c2.input", "/quantity"),
                                ("bad-output", "c5.output", "/data/bins/reserve")):
            folder, gate = self.episode(case, replay=True)
            self.assertEqual(gate["invalid_snapshots"], [row])
            evidence = load(folder / "contract-report.json")["cases"]
            failed = [c for c in evidence if c["baseline"]["status"] == "invalid"]
            self.assertEqual(failed[0]["baseline"]["issues"][0]["path"], path)
            self.assertFalse((folder / "state-report.json").exists())
            self.assertIsNone(gate["commits"])
            for name in ("observations", "state", "rules", "one_effect"):
                self.assertIsNone(gate["checks"][name])

    def test_typed_but_forged_observation(self):
        folder, gate = self.episode("forged", replay=True)
        self.assertEqual(load(folder / "contract-report.json")["result"], "pass")
        self.assertEqual(load(folder / "replay-error.json"), {"error": "E_REPLAY"})
        self.assertFalse(gate["checks"]["observations"])
        self.assertIsNone(gate["checks"]["state"])

    def test_no_custom_sources_or_ambiguous_case(self):
        for args in (("--trace", "outside"), ("--case", "../../bad"), ("--case", "careful",
                      "--case", "silent"), ("--suite", "any"), ("--paired",), ("--trajectory",)):
            self.cli("stateful", "--out", "outside", *args, code=2)
        self.assertFalse((self.root / "outside").exists())

    def test_default_repeat_and_drift(self):
        folder, _ = self.episode("careful", 0)
        self.cli("stateful", "--out", "another")
        out = folder.parent
        self.assertEqual((self.root / "another/manifest.json").read_bytes(),
                         (out / "manifest.json").read_bytes())
        self.cli("stateful", "--out", out, code=2)
        trace = folder / "trace.json"
        trace.write_bytes(trace.read_bytes() + b" ")
        self.cli("replay", out, code=2)
        info = load(out / "manifest.json")
        info["files_sha256"]["private/trace.json"] = deps.sha(trace.read_bytes())
        (out / "manifest.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n")
        self.cli("replay", out, code=2)

    def test_inconsistent_upstream_reports_are_errors(self):
        folder, _ = self.episode("careful", 0)
        spec, oracle, trace = [load(folder / name) for name in ("scenario.json", "oracle.json", "trace.json")]
        with patch.object(deps.Tools, "invoke") as invoke:
            tools = deps.Tools(self.root / "verified", stateful=True)
            result = load(folder / "contract-report.json")
            result["cases"][1]["id"] = "other"
            result["fingerprint"] = digest({k: v for k, v in result.items() if k != "fingerprint"})
            invoke.return_value = subprocess.CompletedProcess([], 0, json.dumps(result).encode())
            with self.assertRaises(ValueError):
                check_contract(tools, folder, trace)
            result = load(folder / "state-report.json")
            result["events"][2]["after"] = "0" * 64
            invoke.return_value = subprocess.CompletedProcess([], 0, json.dumps(result).encode())
            with self.assertRaises(ValueError):
                score(tools, folder, spec, oracle, trace)
