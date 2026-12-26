"""Generated fixed-prefix tasks. The resampling unit is a complete scenario."""

import json
import math
import random

from locked_tools import PAIRED
from review import encode, jsonl

FAMILIES = ("Counter", "Delayed pickup", "Time change", "Other ticket", "Missing fact")
BOOT_SEED = 1729
REPEATS = 2000


def generate(seed, groups):
    """Three questions per block. Adding blocks leaves earlier ones unchanged."""
    events = []
    for index in range(groups):
        family = FAMILIES[index % len(FAMILIES)]
        rng = random.Random((seed << 8) + index)
        ticket = f"t{seed}-{index + 1}"
        other = ticket + "-other"
        locker, decoy = [f"R-{n}" for n in rng.sample(range(100, 999), 2)]
        hour, minute = rng.randrange(14, 19), rng.choice(("05", "25", "45"))
        first, later = f"{hour}:{minute}", f"{hour + 1}:{minute}"

        def message(name, text, session=ticket, role="assistant"):
            mid = ticket + "-" + name
            events.append(dict(id=mid, text=text, session=session, role=role))
            return mid

        def ask(n, question, answer, *required, avoid=()):
            events.append(dict(probe=f"{ticket}-q{n}", session=ticket, question=question,
                               answers=[answer], required=list(required), avoid=list(avoid)))

        def detour():
            for n in range(rng.randint(1, 3)):
                message(f"gap{n}", f"Counted {rng.randrange(2, 15)} spare reflectors.", role="user")

        if family == "Time change":
            old = message("time", "Collection time = " + first)
            ask(1, "What collection time was booked?", first, old)
            changed = message("revision", "Collection time = " + later)
            ask(2, "Confirm my revised collection time.", later, changed, avoid=[old])
            detour()
            ask(3, "Which collection time belongs on the receipt?", later, changed, avoid=[old])
        elif family == "Missing fact":
            message("note", "The repair is complete. Please wait for an assignment.")
            ask(1, "Which pickup locker is assigned, or NONE?", "NONE")
            message("decoy", "Collection time = " + later, session=other)
            ask(2, "What collection time do I have, or NONE?", "NONE")
            slot = message("locker", "Pickup locker = " + locker)
            ask(3, "Give pickup locker then collection time, NONE if absent.", locker + " NONE", slot)
        else:
            slot = message("locker", "Pickup locker = " + locker)
            ask(1, "Give my pickup locker.", locker, slot)
            if family == "Delayed pickup":
                detour()
            if family == "Other ticket":
                message("decoy", "Pickup locker = " + decoy, session=other)
            ask(2, "Remind me of my pickup locker.", locker, slot)
            when = message("time", "Collection time = " + first)
            if family == "Other ticket":
                message("foreign", "Collection time = " + later, session=other)
                detour()
            ask(3, "Print pickup locker and collection time in order.", locker + " " + first,
                slot, when)
    return events


def project(requests, run):
    """Refuse partial or ambiguous data. Unknown is never converted to failure."""
    _, observations, report = run
    results = report["results"]
    if not requests or len(requests) != len(observations) or len(results) != len(requests):
        raise ValueError("Incomplete pair coverage.")
    rows, seen = [], set()
    for req, obs, score in zip(requests, observations, results):
        probe, group = req["probe"], req["session"]
        status = score["answer"]["status"]
        if (not isinstance(group, str) or not group.strip()
                or not isinstance(probe, str) or not probe.strip() or probe in seen
                or obs["probe"] != probe or score["probe"] != probe
                or obs["request_id"] != req["request_id"] or status not in ("pass", "fail")):
            raise ValueError("Unmatched request, duplicate ID or unknown answer.")
        seen.add(probe)
        rows.append(dict(id=probe, group=group, metric="answer", unit="pass",
                         value=int(status == "pass")))
    return rows


def compare(tools, folder, requests, runs, groups, seed):
    """Use the upstream grouped CLI, then check table, units and interval policy."""
    if requests["recent"] != requests[runs[1][0]] or runs[0][2]["suite"] != runs[1][2]["suite"]:
        raise ValueError("Inputs differ between policies.")
    families = {f"t{seed}-{i + 1}": FAMILIES[i % len(FAMILIES)] for i in range(groups)}
    expected_ids = {(group, f"{group}-q{n}") for group in families for n in range(1, 4)}
    paths, rows = [], []
    for policy, run in zip(("baseline", "candidate"), runs):
        values = project(requests["recent"], run)
        if {(v["group"], v["id"]) for v in values} != expected_ids:
            raise ValueError("A scenario must have exactly three paired answers.")
        path = folder / f"pairs-{policy}.jsonl"
        path.write_text(jsonl(values), encoding="ascii")
        paths.append(path)
        rows.append(values)
    report = json.loads(tools.call(PAIRED, *paths, "--kind", "binary", "--missing", "error",
                                   "--format", "json", "--repeats", str(REPEATS),
                                   "--seed", str(BOOT_SEED), "--direction", "higher",
                                   "--max-regression", "0", allowed=(0, 1)))
    total = 3 * groups
    expected = {"matched": total, "baseline_only": 0, "candidate_only": 0, "missing_policy": "error"}
    table = dict.fromkeys(("fail_fail", "fail_pass", "pass_fail", "pass_pass"), 0)
    by_family = {name: {"pairs": 0, "baseline": 0, "candidate": 0} for name in FAMILIES}
    for a, b in zip(*rows):
        table[("fail", "pass")[a["value"]] + "_" + ("fail", "pass")[b["value"]]] += 1
        family = by_family[families[a["group"]]]
        family["pairs"] += 1
        family["baseline"] += a["value"]
        family["candidate"] += b["value"]
    delta = (table["fail_pass"] - table["pass_fail"]) / total
    gate = {"rule": "min_delta", "threshold": "0", "passed": table["fail_pass"] >= table["pass_fail"]}
    policy = report["regression_policy"]
    if (report["tool_version"] != "0.2.0" or policy["direction"] != "higher"
            or policy["max_regression"] != "0" or report["gates"] != [gate]
            or report["schema_version"] != 1 or report["kind"] != "binary"
            or report["metric"] != "answer" or report["unit"] != "pass"
            or report["coverage"] != expected or report["independence_unit"] != "group"
            or report["independent_units"] != groups or report["mcnemar"] is not None
            or report["table"] != table or report["delta"] != delta
            or report["baseline_mean"] != (table["pass_pass"] + table["pass_fail"]) / total
            or report["candidate_mean"] != (table["pass_pass"] + table["fail_pass"]) / total):
        raise ValueError("Unexpected paired result.")
    boot = report["bootstrap"]
    interval = None
    if groups >= 10:
        if (not boot or boot["method"] != "percentile" or boot["confidence"] != 0.95
                or boot["seed"] != BOOT_SEED or boot["repeats"] != REPEATS
                or not all(type(boot[k]) in (float, int) and math.isfinite(boot[k])
                           for k in ("low", "high"))
                or not -1 <= boot["low"] <= boot["high"] <= 1):
            raise ValueError("Unexpected bootstrap result.")
        interval = [boot["low"], boot["high"]]
    elif boot is not None:
        raise ValueError("Insufficient blocks for an interval.")
    (folder / "paired.json").write_text(encode(report), encoding="ascii")
    summary = {"metric": "answer", "direction": "candidate minus recent", "pairs": total,
               "groups": groups, "observed_gate": gate, "table": table, "delta": delta, "family_counts": by_family,
               "interval_95": interval, "resampling_unit": "whole scenario", "bootstrap_seed": BOOT_SEED,
               "replicates": REPEATS if interval else 0, "scope": "descriptive synthetic exercise",
               "unit": "pass fraction", "pair_by": "same probe and request",
               "caution": ("Interval withheld below 10 scenarios." if interval is None else
                           "Collapsed interval. No evidence of certainty." if interval[0] == interval[1]
                           else "Fewer than 30 scenarios. Coverage may be poor.")}
    (folder / "paired-summary.json").write_text(encode(summary), encoding="ascii")
    return summary
