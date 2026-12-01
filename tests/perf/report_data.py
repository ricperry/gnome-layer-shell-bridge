"""Compact retained evidence without changing raw results or frozen budgets."""

import argparse
import json
from pathlib import Path
import statistics
import shutil

from common import ROOT, digest, write_json
from report_markdown import markdown

METRICS = (
    "cpu_percent_one_core",
    "voluntary_switches_per_s",
    "rss_start_kib",
    "rss_end_kib",
    "rss_peak_kib",
)


def read(path):
    return json.loads(path.read_text())


def compact_run(build, name):
    path = build / name
    result = {"raw_run_directory": name, "files_sha256": {}}
    for filename in (
        "metadata.json",
        "run-provenance.json",
        "comparison.json",
        "results.json",
        "summary.json",
        "decoded.json",
        "cycles.json",
        "after-gc.json",
    ):
        file = path / filename
        if file.is_file():
            result["files_sha256"][filename] = digest(file)
    if (path / "metadata.json").is_file():
        metadata = read(path / "metadata.json")
        result["metadata"] = metadata
    if (path / "comparison.json").is_file():
        result["comparison"] = read(path / "comparison.json")
    file = path / "results.json"
    if file.is_file():
        rows = read(file)
        if (
            isinstance(rows, list)
            and rows
            and isinstance(rows[0], dict)
            and "mode" in rows[0]
            and "shell" in rows[0]
        ):
            scenes = result["scenes"] = {}
            for row in rows:
                tag = row["mode"] + (
                    "-fullscreen" if row["animated_fullscreen"] else "-passive"
                )
                item = {
                    k: row[k]
                    for k in (
                        "repeat",
                        "frame_count",
                        "p95_ms",
                        "p99_ms",
                        "driver",
                        "wait_completions",
                        "helper_io_delta",
                    )
                    if k in row
                }
                for key, value in row.items():
                    if key.startswith(("native_", "overlay_")):
                        item[key] = value
                for role in ("shell", "helper"):
                    if role in row:
                        item[role] = {k: row[role].get(k) for k in METRICS}
                scenes.setdefault(tag, []).append(item)
        elif file.stat().st_size <= 24000:
            result["functional_results"] = (
                {k: v for k, v in rows.items() if k != "clean_source_directory"}
                if isinstance(rows, dict)
                else rows
            )
    for filename in ("summary.json", "decoded.json", "after-gc.json"):
        file = path / filename
        if file.is_file():
            data = read(file)
            if filename == "summary.json" and isinstance(data, list):
                # The mapped image identities remain in raw evidence; distributions
                # and exact queue samples suffice for the compact reference.
                data = [
                    {
                        k: v
                        for k, v in row.items()
                        if k not in ("mapped_uploads", "source_sequences_transmitted")
                    }
                    for row in data
                ]
            result[filename.removesuffix(".json")] = data
    if (path / "cycles.json").is_file():
        rows = read(path / "cycles.json")
        result["cycles"] = {"count": len(rows), "rss_kib": {}}
        for role in ("shell", "helper"):
            values = [r[role]["rss_kib"] for r in rows if role in r]
            if values:
                result["cycles"]["rss_kib"][role] = {
                    "first_five_median": statistics.median(values[:5]),
                    "last_five_median": statistics.median(values[-5:]),
                    "min": min(values),
                    "max": max(values),
                }
        result["cycles"]["inventories"] = [r for r in rows if "inventory" in r]
    return result


def references(value, build):
    if isinstance(value, str):
        if (build / value).is_dir():
            yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from references(item, build)
    elif isinstance(value, list):
        for item in value:
            yield from references(item, build)


def compact(ledger, build):
    runs, baselines = {}, {}
    for name in sorted(set(references(ledger, build))):
        runs[name] = compact_run(build, name)
    excluded_wait = ledger.get("supplemental", {}).get(
        "original_direct_waits_and_200_cycles"
    )
    if excluded_wait in runs:
        runs[excluded_wait]["excluded_scenes"] = {
            "visible-passive": "Unsupported wob timeout; use corrected before/after pixel-verified original visible run."
        }
    initial_pixels = ledger.get("supplemental", {}).get("initial_composed_pixels")
    if initial_pixels in runs:
        runs[initial_pixels]["exclusion_note"] = (
            "Initial timestamp bracket included dispatch/copy; only corrected capture brackets support age comparison."
        )
    for key, name in ledger["frozen_baselines"].items():
        path = build / name
        filename = (
            "candidate-budgets.json"
            if key == "animation"
            else "budgets.json"
            if key in ("passive", "amd_passive")
            else "active-budgets.json"
        )
        file = path / filename
        if file.is_file():
            baselines[key] = {
                "run": name,
                "sha256": digest(file),
                "file": filename,
                "budget": read(file),
            }
    return {
        "ledger": ledger,
        "frozen_ceilings": baselines,
        "runs": runs,
        "policy": "Raw evidence and historical excursions retained; no candidate-derived budget replacement.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ledger", type=Path, default=ROOT / "build/milestones/performance-runs.json"
    )
    parser.add_argument("--build", type=Path, default=ROOT / "build")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "build/milestones/performance-summary.json",
    )
    parser.add_argument("--markdown", type=Path, default=ROOT / "VERIFICATION.md")
    parser.add_argument(
        "--snapshot", type=Path, default=ROOT / "tests/perf/evidence.json"
    )
    args = parser.parse_args()
    ledger = read(args.ledger)
    for key, name in ledger["frozen_baselines"].items():
        path = args.build / name
        filename = (
            "candidate-budgets.json"
            if key == "animation"
            else (
                "budgets.json"
                if key in ("passive", "amd_passive")
                else "active-budgets.json"
            )
        )
        if not (path / filename).is_file():
            parser.error(
                f"Raw baseline unavailable: {path / filename}; use retained VERIFICATION.md and tests/perf/measurements.json"
            )
    data = compact(ledger, args.build)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.output, data)
    write_json(args.snapshot, ledger)
    budgets = ROOT / "tests/perf/budgets"
    budgets.mkdir(exist_ok=True)
    for key, baseline in data["frozen_ceilings"].items():
        shutil.copyfile(
            args.build / baseline["run"] / baseline["file"], budgets / f"{key}.json"
        )
    durable = {
        "columns": [
            "repeat",
            "paint_count",
            "p95_ms",
            "p99_ms",
            "shell_cpu_percent",
            "shell_switches_per_s",
            "shell_rss_start_kib",
            "shell_rss_end_kib",
            "shell_rss_peak_kib",
            "helper_cpu_percent",
            "helper_switches_per_s",
            "helper_rss_start_kib",
            "helper_rss_end_kib",
            "helper_rss_peak_kib",
        ],
        "frozen_budget_sha256": {
            k: v["sha256"] for k, v in data["frozen_ceilings"].items()
        },
        "runs": {},
    }
    for name, run in data["runs"].items():
        item = {"files_sha256": run["files_sha256"]}
        metadata = run.get("metadata", {})
        package_sha = metadata.get("sha256") or metadata.get(
            "candidate_manifest", {}
        ).get("package_sha256")
        if package_sha:
            item["package_sha256"] = package_sha
        if "renderer_sha256" in metadata:
            item["renderer_sha256"] = metadata["renderer_sha256"]
        for key in ("repeats", "seconds", "qualifying_duration"):
            if key in metadata:
                item[key] = metadata[key]

        if "comparison" in run:
            item["comparison"] = run["comparison"]
        if "scenes" in run:
            item["scenes"] = {}
            for scene, rows in run["scenes"].items():
                item["scenes"][scene] = [
                    [
                        r["repeat"],
                        r["frame_count"],
                        r["p95_ms"],
                        r["p99_ms"],
                        *[
                            r.get(role, {}).get(metric)
                            for role in ("shell", "helper")
                            for metric in METRICS
                        ],
                    ]
                    for r in rows
                ]
                details = [
                    {
                        k: v
                        for k, v in r.items()
                        if k in ("driver", "wait_completions", "helper_io_delta")
                        or k.startswith(("native_", "overlay_"))
                    }
                    for r in rows
                ]
                if any(details):
                    item.setdefault("delivery_and_waits", {})[scene] = details
        for key in (
            "summary",
            "decoded",
            "cycles",
            "after-gc",
            "functional_results",
            "excluded_scenes",
            "exclusion_note",
        ):
            if key in run:
                item[key] = run[key]
        durable["runs"][name] = item
    # One compact JSON line per run rather than an oversized duplicate trace.
    content = json.dumps(
        {k: v for k, v in durable.items() if k != "runs"}, ensure_ascii=False
    )[:-1]
    content += (
        ', "runs": {\n'
        + ",\n".join(
            json.dumps(name) + ": " + json.dumps(item, ensure_ascii=False)
            for name, item in durable["runs"].items()
        )
        + "\n}}\n"
    )
    (ROOT / "tests/perf/measurements.json").write_text(content)
    args.markdown.write_text(markdown(data))
    print(args.output, len(data["runs"]), "retained run directories")


if __name__ == "__main__":
    main()
