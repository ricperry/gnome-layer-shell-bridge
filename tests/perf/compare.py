"""Compare complete matched repeats to an existing immutable budget file."""

import argparse
import json
from pathlib import Path

from common import digest, write_json


def compare(baseline, run, budgetfile):
    frozen = baseline if baseline.is_file() else baseline / budgetfile
    budget = json.loads(frozen.read_text())["ceilings"]
    results = json.loads((run / "results.json").read_text())
    metadata_file = run / "metadata.json"
    if metadata_file.is_file():
        metadata = json.loads(metadata_file.read_text())
        if metadata.get("seconds") != 8 or metadata.get("repeats") != 3:
            raise ValueError(
                "A smoke run cannot qualify against the frozen 3 x 8s budget"
            )
    checks, violations = {}, []
    for name, limits in budget.items():
        mode, paint = name.rsplit("-", 1)
        rows = [
            r
            for r in results
            if r["mode"] == mode and r["animated_fullscreen"] == (paint == "fullscreen")
        ]
        if len(rows) != 3 or {r["repeat"] for r in rows} != {0, 1, 2}:
            raise ValueError(
                f"{name}: expected three distinct repeats; got {len(rows)}"
            )
        checks[name] = {}
        for role, metric_limits in limits.items():
            metrics = (
                metric_limits.items()
                if isinstance(metric_limits, dict)
                else ((role, metric_limits),)
            )
            for metric, ceiling in metrics:
                values = [
                    r[role][metric] if isinstance(metric_limits, dict) else r[metric]
                    for r in rows
                ]
                if any(v is None for v in values):
                    raise ValueError(f"{name}: missing {role}.{metric}")
                key = f"{role}.{metric}" if isinstance(metric_limits, dict) else metric
                checks[name][key] = {
                    "min": min(values),
                    "max": max(values),
                    "ceiling": ceiling,
                }
                if max(values) > ceiling:
                    violations.append(
                        (name, key, round(max(values), 3), round(ceiling, 3))
                    )
        checks[name]["paints"] = [r["frame_count"] for r in rows]
    result = {
        "frozen_budget_path": str(frozen.resolve()),
        "frozen_budget_sha256": digest(frozen),
        "checks": checks,
        "excursions": violations,
    }
    write_json(run / "comparison.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("run", type=Path)
    parser.add_argument("budgetfile", nargs="?", default="budgets.json")
    args = parser.parse_args()
    result = compare(args.baseline, args.run, args.budgetfile)
    print("Budget excursions:", result["excursions"])
    raise SystemExit(bool(result["excursions"]))


if __name__ == "__main__":
    main()
