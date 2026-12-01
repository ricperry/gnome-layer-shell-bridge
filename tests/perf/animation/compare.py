"""Qualify four complete matched AMD animation samples against frozen ceilings."""

import hashlib
import json
from pathlib import Path
import sys

budget_file, sample_dir = map(Path, sys.argv[1:])
caps = json.loads(budget_file.read_text())["ceilings"]
rows = json.loads((sample_dir / "summary.json").read_text())
if len(rows) != 4 or {r["tag"] for r in rows} != {
    "0-normal",
    "1-normal",
    "0-slow",
    "1-slow",
}:
    raise SystemExit("Animation qualification needs two distinct repeats per mode")
if any(not 7.5 <= r["elapsed_s"] <= 9 for r in rows):
    raise SystemExit(
        "Short/long animation diagnostic is not an eight-second matched run"
    )
if any("exact Q+S" not in r.get("queue_peak_scope", "") for r in rows):
    raise SystemExit("Use the exact all-record Q+S analyzer before final qualification")
checks = []
bad = []
for row in rows:
    tag = row["tag"]
    mode = tag.split("-", 1)[1]
    metrics = {
        role + "_cpu_percent": row["roles"][role]["cpu_percent_one_core"]
        for role in ("shell", "helper", "wob")
    }
    metrics.update(
        gfx_engine_ms=row["shell_gpu_engine_ms"]["drm-engine-gfx"],
        output_p95_ms=row["native_presentation_intervals_ms"]["p95"],
        output_p99_ms=row["native_presentation_intervals_ms"]["p99"],
        queue_peak_bytes=row["queue_peak_bytes"],
        upload_p95_ms=row["helper_submit_to_upload_ms"]["p95"],
        paint_latest_age_p95_ms=row["paint_latest_frame_age_ms"]["p95"],
    )
    assert set(metrics) == set(caps[mode])
    assert all(value is not None for value in metrics.values()), (
        "Incomplete measured metric"
    )
    for key, limit in caps[mode].items():
        check = {"tag": tag, "metric": key, "value": metrics[key], "ceiling": limit}
        checks.append(check)
        if metrics[key] > limit:
            bad.append(check)
report = {
    "frozen_budget_sha256": hashlib.sha256(budget_file.read_bytes()).hexdigest(),
    "checks": checks,
    "excursions": bad,
}
(sample_dir / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
print(len(checks), "checks;", len(bad), "excursions", bad)
if bad:
    sys.exit(1)
