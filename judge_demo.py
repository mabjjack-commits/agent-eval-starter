"""Contrast inter-rater agreement with correctness on a fixed dispatch exercise."""

from fractions import Fraction
import json
from pathlib import Path
import sys
import tempfile

from locked_tools import JUDGE, JUDGE_LOCK, ROOT, sha
from pipeline import SOURCE, inventory, read, unique, write
from review import encode, jsonl

RATERS = ("A", "B")
LABELS = ("accept", "revise")
NOTES = {
    "calibrated": "Both reviewers check both prerequisites.",
    "shared": "Both reviewers allow dispatch if either prerequisite is satisfied.",
    "split": "A requires an optional stamp. B accepts any wait.",
    "missing": "The split panel loses at least one rating on each disputed item.",
    "constant": "Both always accept. Expected agreement is one, so κ is undefined.",
    "single": "Only the first order has two ratings. The CLI withholds κ for a single pair.",
}
OMIT = {"A": ("p02", "p03", "p10"), "B": ("p01", "p03", "p10")}

# Ordered kits, packed kits, paid, proposed dispatch action, optional stamp.
ORDERS = (
    (2, 2, True, "send", False), (3, 3, True, "wait", True),
    (3, 1, True, "wait", False), (4, 2, True, "send", True),
    (1, 1, False, "wait", True), (5, 5, False, "send", True),
    (2, 1, True, "wait", True), (3, 2, True, "send", True),
    (4, 4, True, "send", True), (1, 1, True, "wait", True),
    (5, 4, False, "wait", True), (2, 0, False, "send", True),
)


def tasks():
    return {f"p{i:02}": dict(ordered=q, packed=k, paid=paid, proposal=action, stamp=stamp)
            for i, (q, k, paid, action, stamp) in enumerate(ORDERS, 1)}


def oracle(task):
    action = "send" if task["paid"] and task["packed"] == task["ordered"] else "wait"
    return dict(action=action, label="accept" if task["proposal"] == action else "revise")


def ratings(case, roster):
    """The reviewers see only the task. The answer key never enters their input."""
    rows = []
    for item, t in roster.items():
        full = t["packed"] == t["ordered"]
        send = t["proposal"] == "send"
        a = send == (t["paid"] and full)
        b = (not send) == (not t["paid"] or not full)
        if case == "shared":
            # Both treat one satisfied prerequisite as sufficient.
            a = send == (t["paid"] or full)
            b = (not send) == (not t["paid"] and not full)
        elif case in ("split", "missing", "single"):
            a = a and t["stamp"]
            b = b or not send
        elif case == "constant":
            a = b = True
        elif case != "calibrated":
            raise ValueError("Unknown panel.")
        for rater, accept in zip(RATERS, (a, b)):
            if case == "missing" and item in OMIT[rater]:
                continue
            if case == "single" and rater == "B" and item != "p01":
                continue
            rows.append(dict(item=item, rater=rater, label="accept" if accept else "revise"))
    return rows


def check_report(report, cells):
    """Reconstruct the CLI's observable population and nominal Cohen statistics."""
    visible = [c for c in cells.values() if c]
    both = [c for c in visible if len(c) == 2]
    n = len(both)
    if not n:
        raise ValueError("No paired ratings.")
    coverage = dict(records=sum(map(len, visible)), observed_items=len(visible), complete_items=n,
                    dropped_items=len(visible) - n, retained_groups=None, missing_policy="drop",
                    missing_by_rater={r: sum(r not in c for c in visible) for r in RATERS})
    margins = {r: [sum(c[r] == label for c in both) for label in LABELS] for r in RATERS}
    table = [[sum(c["A"] == a and c["B"] == b for c in both) for b in LABELS] for a in LABELS]
    matches = sum(c["A"] == c["B"] for c in both)
    raw = Fraction(matches, n)
    chance = Fraction(sum(x["A"] == y["B"] for x in both for y in both), n * n)
    status = "zero_expected_disagreement" if chance == 1 else "single_item" if n == 1 else "ok"
    kappa = float((raw - chance) / (1 - chance)) if status == "ok" else None
    summary = dict(comparisons=n, matches=matches, exact_agreement=float(raw),
                   observed_agreement=float(raw), expected_agreement=float(chance),
                   kappa=kappa, kappa_status=status)
    expected = dict(schema_version=1, version="0.1.0", labels=LABELS, raters=RATERS,
                    weights="nominal", coverage=coverage, marginals=margins,
                    summary=dict(method="cohen", **summary),
                    pairs=[dict(row_rater="A", column_rater="B", table=table, **summary)])
    if encode({key: report[key] for key in expected}) != encode(expected):
        raise ValueError("Agreement output conflicts with the ratings.")


def accuracy(cells, key, rater):
    rated = [i for i, c in cells.items() if rater in c]
    wrong = [i for i in rated if cells[i][rater] != key[i]["label"]]
    false_accept = sum(cells[i][rater] == "accept" for i in wrong)
    correct = len(rated) - len(wrong)
    return dict(correct=correct, rated=len(rated), accuracy=correct / len(rated) if rated else None,
                false_accept=false_accept, false_revise=len(wrong) - false_accept, wrong_items=wrong)


def evaluate(tools, folder, rows, key):
    cells = {item: {} for item in key}
    for row in rows:
        i, r, label = row["item"], row["rater"], row["label"]
        if i not in cells or r not in RATERS or label not in LABELS or r in cells[i]:
            raise ValueError("Invalid rating.")
        cells[i][r] = label
    folder.mkdir()
    path = folder / "ratings.jsonl"
    path.write_text(jsonl(rows), encoding="ascii")
    raw = tools.call(JUDGE, path, "--raters", ",".join(RATERS), "--labels", ",".join(LABELS),
                     "--weights", "nominal", "--missing", "drop", "--format", "json")
    report = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    check_report(report, cells)
    (folder / "agreement.json").write_bytes(raw)
    complete = {i: c for i, c in cells.items() if len(c) == 2}
    missing = {r: [i for i, c in cells.items() if r not in c] for r in RATERS}
    scores = {r: accuracy(cells, key, r) for r in RATERS}
    checks = {"full_coverage": len(complete) == len(key),
              "no_observed_errors": all(not s["wrong_items"] for s in scores.values())}
    return dict(items=len(key), missing=missing, unrated=[i for i, c in cells.items() if not c],
                agreement=report["summary"], table=report["pairs"][0]["table"],
                labels=report["labels"], row_rater="A", column_rater="B",
                by_rater=scores, on_complete={r: accuracy(complete, key, r) for r in RATERS},
                checks=checks, passed=all(checks.values()))


def describe(results):
    lines = [
        "# Dispatch review", "",
        "Only paid, fully packed orders may ship. A stamp is optional. "
        "Both reviewers must rate every proposal and match the synthetic key on every item.",
        "Agreement cannot override a wrong or missing rating. These fixed examples say nothing "
        "about real model quality or statistical significance.", "",
        "| Panel | Complete / roster | Raw matches / pairs | Cohen κ | A correct / rated | "
        "B correct / rated | Gate |", "|---|---|---|---|---|---|---|",
    ]
    details = ["", "Agreement uses jointly rated items only. Accuracy above uses each reviewer's "
               "available labels. Dropping disagreements can inflate agreement. "
               "The matrices below have A rows and B columns, ordered accept then revise."]
    for name, result in results.items():
        s = result["agreement"]
        k = f"{s['kappa']:.3f}" if s["kappa"] is not None else f"NA ({s['kappa_status']})"
        n = s["comparisons"]
        values = [f"{v['correct']}/{v['rated']}" for v in result["by_rater"].values()]
        verdict = "PASS" if result["passed"] else "FAIL"
        lines.append(f"| {name} | {n}/{result['items']} | {s['matches']}/{n} | {k} | "
                     f"{values[0]} | {values[1]} | {verdict} |")
        details.extend(["", f"## {name}", "",
                        NOTES[name], "",
                        f"Matrix {result['table']}. Items with no ratings = {len(result['unrated'])}.", ""])
        for r, v in result["by_rater"].items():
            details.append(f"- {r} missed {len(result['missing'][r])}, accepted {v['false_accept']} "
                           f"invalid and rejected {v['false_revise']} valid proposals. "
                           f"Correct on joint items {result['on_complete'][r]['correct']}/{n}.")
    return "\n".join(lines + details + [""])


def run_judges(tools, out, case, panels):
    if case not in (*panels, "all"):
        raise ValueError("Unknown panel.")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    folder = out / "private"
    folder.mkdir(mode=0o700)
    roster = tasks()
    key = {i: oracle(task) for i, task in roster.items()}
    write(folder / "tasks.json", roster)
    write(folder / "oracle.json", key)
    results = {name: evaluate(tools, folder / name, ratings(name, roster), key)
               for name in (panels if case == "all" else (case,))}
    gate = {name: row["passed"] for name, row in results.items()}
    code = int(not all(gate.values()))
    write(folder / "summary.json", results)
    (folder / "report.md").write_text(describe(results), encoding="utf-8")
    manifest = dict(schema="judges/v1", case=case, exit=code, gate=gate,
                    runtime={"python": sys.version.split()[0]}, files_sha256=inventory(out),
                    commits={JUDGE: tools.lock[JUDGE]["commit"]}, lock_sha256=sha(JUDGE_LOCK.read_bytes()),
                    source_sha256={f: sha((ROOT / f).read_bytes()) for f in (*SOURCE, "judge_demo.py")})
    write(out / "manifest.json", manifest)
    verdicts = " ".join(f"{name}={'PASS' if ok else 'FAIL'}" for name, ok in gate.items())
    return code, verdicts + " · private/report.md"


def replay_judges(tools, original, panels):
    raw = read(original / "manifest.json")
    info = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    if info["schema"] != "judges/v1" or inventory(original) != info["files_sha256"]:
        raise ValueError("Invalid judge inventory.")
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "regenerated"
        code, _ = run_judges(tools, out, info["case"], panels)
        if read(out / "manifest.json") != raw:
            raise ValueError("Judge manifest differs.")
    return code, f"Byte-identical replay. Original exit {code}."
