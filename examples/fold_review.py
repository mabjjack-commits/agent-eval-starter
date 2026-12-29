"""Replay two precomputed three-fold designs. All six synthetic tickets are fixed."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from locked_tools import DependencyError, SPLIT, Tools

# Two prompts per ticket. The second question travels with the first.
# The first three tickets originate from one duplicate-charge support script.
TICKETS = {
    "a": ("p", "I was charged twice", "billing", "Print my receipt", "receipts"),
    "b": ("p", "I WAS CHARGED TWICE", "billing", "Update my card", "cards"),
    "c": ("p", "I was  charged twice", "returns", "When will a refund arrive?", "refunds"),
    "d": ("x", "Resend my access code", "access", "Reset my PIN", "access"),
    "e": ("y", "Move the pickup date", "pickup", "Which counter is open?", "pickup"),
    "f": ("z", "My parcel is torn", "damage", "Where can I send photos?", "damage"),
}
# GroupKFold(3), scikit-learn 1.10.0. Each string names the test tickets.
BY_TICKET = ("cf", "be", "ad")
BY_SCRIPT = ("abc", "df", "e")


def fold_rows(held_out, reviewed):
    for ticket, (_, prompt, label, followup, other) in TICKETS.items():
        if reviewed and ticket == "c":
            label = "billing"  # The fictional routing manual settles this one case.
        for i, (text, answer) in enumerate(((prompt, label), (followup, other))):
            yield dict(id=ticket + str(i), group=ticket, text=text, label=answer,
                       split="test" if ticket in held_out else "train")


def review(tools, path, title, folds, reviewed, expected):
    if sorted("".join(folds)) != sorted(TICKETS):
        raise ValueError("Each ticket must appear in one test fold.")
    expected_pass = not expected
    results = []
    for held_out in folds:
        if folds == BY_SCRIPT:
            for script in {ticket[0] for ticket in TICKETS.values()}:
                if len({k in held_out for k, v in TICKETS.items() if v[0] == script}) > 1:
                    raise ValueError("A script crossed the split.")
        rows = list(fold_rows(held_out, reviewed))
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        proc = tools.invoke(SPLIT, "audit", path, "--json")
        if proc.returncode not in (0, 1):
            raise ValueError("Fold audit did not complete.")
        report = json.loads(proc.stdout)
        counts = report["counts"]
        if (counts != expected or report["findings"] != sum(expected.values())
                or report["passed"] is not expected_pass
                or proc.returncode != int(bool(expected))):
            raise ValueError("Unexpected split findings for " + held_out)
        results.append(proc.returncode)
        print(f"{title:12} test={held_out:3} rows={report['splits']['test']} "
              f"exit={proc.returncode} findings={counts}")

    # This extra check applies only to opening prompts for a shared script.
    # It uses the complete corpus once, regardless of fold assignment.
    labels = {}
    for row in fold_rows("", reviewed):
        if row["id"].endswith("0"):
            script = TICKETS[row["group"]][0]
            labels.setdefault(script, set()).add(row["label"])
    conflicts = sorted(k for k, values in labels.items() if len(values) > 1)
    if conflicts != ([] if reviewed else ["p"]):
        raise ValueError("Unexpected corpus label check.")
    print(f"{title:12} blocked folds={sum(results)}/3, "
          f"scripts needing label review={conflicts}")


def main():
    if len(sys.argv) != 1:
        raise ValueError("This example takes no arguments.")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "fold.jsonl"
        tools = Tools(Path(directory) / "verified")
        review(tools, path, "ticket", BY_TICKET, False,
               {"normalized": 1, "label_conflict": 1})
        review(tools, path, "script", BY_SCRIPT, False, {})
        review(tools, path, "reviewed", BY_SCRIPT, True, {})
    print("Expected controls reproduced. No model was evaluated.")


if __name__ == "__main__":
    try:
        main()
    except DependencyError as exc:
        print(exc, file=sys.stderr)
        sys.exit(3)
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"Example failed: {exc}", file=sys.stderr)
        sys.exit(2)
