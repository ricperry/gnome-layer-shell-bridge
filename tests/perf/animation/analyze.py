import json
import math
import sys
import collections
from pathlib import Path

work = Path(
    sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parents[1])
)
records = json.loads((work / "results.json").read_text())
queue = []
transmit = []
control = []
for line in (work / "shell.log").read_text().splitlines():
    if line.startswith("P8Q "):
        queue.append(list(map(int, line.split()[1:])))
    elif line.startswith("P8T "):
        transmit.append(list(map(int, line.split()[1:])))
    elif line.startswith("P8S "):
        control.append(list(map(int, line.split()[1:])))
observer = [
    json.loads(line)
    for line in (work / "observer.log").read_text().splitlines()
    if line.startswith("{")
]


def percentile(v, q):
    return sorted(v)[max(0, math.ceil(len(v) * q) - 1)] if v else None


def distribution(v):
    return {
        "count": len(v),
        "p50": percentile(v, 0.5),
        "p95": percentile(v, 0.95),
        "p99": percentile(v, 0.99),
        "max": max(v) if v else None,
    }


summary = []
for r in records:
    a, b = r["samples"][0], r["samples"][-1]
    elapsed = (b["time_us"] - a["time_us"]) / 1e6
    first = r["start_us"]
    last = r["end_us"]
    pid = r.get("helper_pid")
    all_q = [x for x in queue if len(x) < 5 or x[4] == pid]
    all_t = [x for x in transmit if len(x) < 4 or x[3] == pid]
    if pid is None:
        raise AssertionError("A helper PID is required to map ordinals across restarts")
    assert len({x[1] for x in all_q}) == len(all_q), "duplicate source submissions"
    assert len({x[1] for x in all_t}) == len(all_t), "duplicate complete transmissions"
    assert all(x[0] <= y[0] for x, y in zip(all_t, all_t[1:])), (
        "wire completion order reversed"
    )
    # Include warmup. A coalesced source sequence has no T record and therefore
    # consumes no Shell pixel-upload ordinal. Control records consume neither.
    qbyseq = {x[1]: x for x in all_q}
    source_for_ordinal = {i + 1: t[1] for i, t in enumerate(all_t)}
    assert all(t[1] in qbyseq for t in all_t), "transmission has no source submission"
    q = [x for x in all_q if first - 500000 <= x[0] <= last]
    qs = [x for x in q if first <= x[0] <= last]
    ts = [x for x in all_t if first <= x[0] <= last]
    ss = [x for x in control if x[2] == pid and first <= x[0] <= last]
    enqueue_states = [(x[0], x[3]) for x in qs] + [(x[0], x[1]) for x in ss]
    assert enqueue_states, "no enqueue-state samples in phase"
    queue_states = (
        [(x[0], x[3]) for x in qs]
        + [(x[0], x[2]) for x in ts]
        + [(x[0], x[1]) for x in ss]
    )
    uploads = [x for x in r["events"] if x[0] == "upload" and first <= x[1] <= last]
    paints = [x for x in r["events"] if x[0] == "paint" and first <= x[1] <= last]
    represented = {x[2] for x in paints}
    assert all(x[2] in source_for_ordinal for x in uploads), (
        "upload has no complete transmission"
    )
    assert all(not x[2] or x[2] in source_for_ordinal for x in paints), (
        "paint ordinal unmapped"
    )
    assert all(x[2] < y[2] for x, y in zip(uploads, uploads[1:])), (
        "upload order duplicated/reversed"
    )
    mapped_uploads = [[x[1], x[2], source_for_ordinal[x[2]]] for x in uploads]
    upload_lag = [
        (time - qbyseq[seq][0]) / 1000 for time, ordinal, seq in mapped_uploads
    ]
    paint_age = [
        (x[1] - qbyseq[source_for_ordinal[x[2]]][0]) / 1000 for x in paints if x[2]
    ]
    assert all(value >= 0 for value in upload_lag + paint_age), (
        "negative source age: bad clock/identity mapping"
    )
    presented = [
        x
        for x in observer
        if x["kind"] == "presented" and first <= x["presentation_ns"] / 1000 <= last
    ]
    intervals = [
        (y["presentation_ns"] - x["presentation_ns"]) / 1e6
        for x, y in zip(presented, presented[1:])
    ]
    drm = {}
    for client, props in b["shell"]["drm"].items():
        for k, v in props.items():
            if not k.startswith("drm-engine-"):
                continue
            old = a["shell"]["drm"].get(client, {}).get(k, "0 ns")
            drm[k] = drm.get(k, 0) + (int(v.split()[0]) - int(old.split()[0])) / 1e6
    result = {
        "tag": r["tag"],
        "elapsed_s": elapsed,
        "writes": len(r["writes"]),
        "helper_queued_images": len(qs),
        "helper_transmitted_complete": len(ts),
        "mapped_uploads": mapped_uploads,
        "source_sequences_transmitted": [x[1] for x in ts],
        "shell_uploads": len(uploads),
        "view_paints": len(paints),
        "uploads_represented_at_after_paint": sum(x[2] in represented for x in uploads),
        "queue_peak_bytes": max(value for _, value in enqueue_states),
        "queue_peak_scope": "exact Q+S enqueue samples in per-PID phase window",
        "control_enqueues": len(ss),
        "control_record_kinds": dict(collections.Counter(x[4] for x in ss)),
        "queue_records_observed_at_control_enqueue": max((x[3] for x in ss), default=0),
        "queue_end_bytes": max(queue_states)[1],
        "helper_submit_to_upload_ms": distribution(upload_lag),
        "paint_latest_frame_age_ms": distribution(paint_age),
        "native_presented": len(presented),
        "native_presentation_intervals_ms": distribution(intervals),
        "native_flags": dict(collections.Counter(x["flags"] for x in presented)),
        "native_output_sequence_first_last": [
            presented[0]["output_sequence"],
            presented[-1]["output_sequence"],
        ]
        if presented
        else [],
        "cogl_complete_events": sum(x[0] == "complete" for x in r["events"]),
        "after_paint_cogl_presentation_values": sorted(
            set(x[4] for x in paints), key=lambda x: -1 if x is None else x
        ),
        "shell_gpu_engine_ms": drm,
        "shell_gpu_gfx_percent_elapsed": drm.get("drm-engine-gfx", 0)
        / (elapsed * 1000)
        * 100,
        "roles": {
            role: {
                "cpu_percent_one_core": (b[role]["cpu_s"] - a[role]["cpu_s"])
                / elapsed
                * 100,
                "rss_start_kib": a[role]["rss_kib"],
                "rss_end_kib": b[role]["rss_kib"],
                "rss_peak_kib": max(x[role]["rss_kib"] for x in r["samples"]),
            }
            for role in ("shell", "helper", "wob")
        },
        "views": r["views"],
        "focus": r["focus"],
    }
    summary.append(result)
(work / "summary.json").write_text(json.dumps(summary, indent=2))
print(
    json.dumps(
        [
            {
                k: v
                for k, v in row.items()
                if k not in ("mapped_uploads", "source_sequences_transmitted")
            }
            for row in summary
        ],
        indent=2,
    )
)
