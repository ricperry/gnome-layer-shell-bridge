#!/usr/bin/env python3
"""Measure a frozen package in an owned headless GNOME session. See README.md."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from common import (
    HERE,
    ROOT,
    Session,
    digest,
    harness_hashes,
    io_counts,
    quantile,
    stats,
    stop,
    summarize,
    wait_for,
    write_json,
)
from scenarios import MODES, RENDERER_FLAGS, SCENARIOS, validate


def budget_observations(records):
    """Baseline-only formula. Observations never replace a frozen budget file."""
    result = {
        "method": "max observed baseline + max(range across repeats, stated floor)",
        "ceilings": {},
    }
    for mode, animated in sorted(
        {(r["mode"], r["animated_fullscreen"]) for r in records}
    ):
        subset = [
            r
            for r in records
            if (r["mode"], r["animated_fullscreen"]) == (mode, animated)
        ]
        ceiling = {}
        for role in ("shell", "helper"):
            if role not in subset[0]:
                continue
            ceiling[role] = {}
            for metric, floor in (
                ("cpu_percent_one_core", 1),
                ("voluntary_switches_per_s", 20),
                ("rss_peak_kib", 16384),
            ):
                values = [r[role][metric] for r in subset]
                ceiling[role][metric] = max(values) + max(
                    max(values) - min(values), floor
                )
        if animated:
            for metric in ("p95_ms", "p99_ms"):
                values = [r[metric] for r in subset if r[metric] is not None]
                if not values:
                    raise RuntimeError("Animated workload produced no paint intervals")
                ceiling[metric] = max(values) + max(
                    max(values) - min(values), max(values) * 0.1
                )
        result["ceilings"][mode + ("-fullscreen" if animated else "-passive")] = ceiling
    return result


def capture_visible(session, tag):
    from PIL import Image

    frame = session.screenshot(tag)
    with Image.open(frame) as image:
        assert image.getpixel((400, 384))[:3] == (83, 235, 176), (
            "wob bar absent",
            frame,
        )
        assert image.getpixel((313, 353))[:3] == (230, 248, 255), (
            "wob border absent",
            frame,
        )


def sample(session, args, helper, wob, mode):
    observed = {"shell": session.shell.pid, **({"helper": helper} if helper else {})}
    before = (
        {role: session.wait_counts(pid) for role, pid in observed.items()}
        if args.direct_waits
        else {}
    )
    io_before = io_counts(helper) if args.direct_waits and helper else {}
    samples, start, next_update = [], time.monotonic(), 0
    while True:
        now = time.monotonic()
        if mode == "wob" and now >= next_update:
            wob.stdin.write(f"{25 if int(now - start) % 2 else 65}\n".encode())
            wob.stdin.flush()
            next_update = now + 2
        samples.append(
            {"time": now, **{role: stats(pid) for role, pid in observed.items()}}
        )
        if now - start >= args.seconds:
            break
        time.sleep(min(1, args.seconds - (now - start)))
    extra = {}
    if args.direct_waits:
        after = {role: session.wait_counts(pid) for role, pid in observed.items()}
        extra["wait_completions"] = {
            role: [b - a for a, b in zip(before[role], after[role])]
            for role in observed
        }
        io_after = io_counts(helper) if helper else {}
        extra["helper_io_delta"] = {
            key: value - io_before[key] for key, value in io_after.items()
        }
    return samples, extra


def cycles(session, args):
    if not args.cycles:
        return
    helper = session.enable()
    rows = []
    for cycle in range(args.cycles):
        wob = session.wob(f"cycle-{cycle}", 65)
        time.sleep(0.15)
        stop(wob)
        time.sleep(0.15)
        row = {
            "cycle": cycle,
            "shell": stats(session.shell.pid),
            "helper": stats(helper),
        }
        if cycle % 20 == 19 or cycle + 1 == args.cycles:
            session.command("inventory")
            row["inventory"] = json.loads((session.work / "inventory.json").read_text())
        rows.append(row)
        write_json(session.output / "cycles.json", rows)
    # Deliberate GC is diagnostic only, after every timed phase and connect cycle.
    session.command("collect")
    time.sleep(0.5)
    write_json(
        session.output / "after-gc.json",
        {
            "after_gc": stats(session.shell.pid),
            "inventory": json.loads((session.work / "inventory.json").read_text()),
        },
    )
    session.disable()


def run(args, output):
    records = []
    active = args.scenario not in ("passive", "waits")
    modes = [MODES.get(args.scenario, args.scenario)] if active else args.modes
    paints = (
        (True,) if active else ((False,) if args.scenario == "waits" else (False, True))
    )
    with Session(args, output) as session:
        for repeat in range(args.repeats):
            for mode in modes:
                helper = session.enable() if mode != "disabled" else None
                wob = (
                    session.wob(f"{mode}-{repeat}")
                    if mode in ("wob", "visible")
                    else None
                )
                renderer = None
                renderer_log = output / f"button-{repeat}.log"
                if active and args.target == "overlay":
                    renderer = session.launch(
                        f"button-{repeat}",
                        str(args.renderer.resolve()),
                        "--display",
                        session.socket.name,
                        *RENDERER_FLAGS[args.scenario],
                    )
                    if args.scenario in ("keyboard", "ime"):
                        wait_for(
                            lambda: all(
                                s in renderer_log.read_text()
                                for s in (
                                    "CHAT_READY",
                                    "CHAT_REPEAT_INFO",
                                    "CHAT_KEYMAP",
                                )
                            ),
                            "Chat keyboard not ready",
                        )
                for animated in paints:
                    tag = f"{repeat}-{mode}-" + (
                        "fullscreen" if animated else "passive"
                    )
                    (session.work / "underlay-ready").unlink(missing_ok=True)
                    underlay = session.launch(
                        tag,
                        sys.executable,
                        str(HERE / "underlay.py"),
                        environment={
                            **session.env,
                            "BRIDGE_PERF_ANIMATE": "1" if animated else "0",
                        },
                    )
                    wait_for(
                        lambda: (session.work / "underlay-ready").exists(),
                        "Underlay failed",
                    )
                    time.sleep(1)
                    if mode == "visible":
                        assert wob.poll() is None, (
                            output / f"{mode}-{repeat}.log"
                        ).read_text()
                        # Fedora wob timeout <=10s. Refresh only before measurement.
                        wob.stdin.write(b"61\n")
                        wob.stdin.flush()
                        time.sleep(0.25)
                        capture_visible(session, tag + "-before")
                        time.sleep(0.1)
                    elif repeat == 0:
                        session.screenshot(tag)
                    if args.scenario in ("pointer", "popup"):
                        session.command("aim")
                    if renderer and args.scenario in ("keyboard", "ime"):
                        session.command("open-chat")
                        wait_for(
                            lambda: "CHAT_FOCUS_IN" in renderer_log.read_text(),
                            "Chat focus failed",
                        )
                    if active:
                        time.sleep(0.15)
                    session.command("start")
                    samples, extra = sample(session, args, helper, wob, mode)
                    session.command("stop")
                    if mode == "visible":
                        capture_visible(session, tag + "-after")
                    frames = json.loads((session.work / "frames.json").read_text())
                    intervals = [(b - a) / 1000 for a, b in zip(frames, frames[1:])]
                    result = {
                        "repeat": repeat,
                        "mode": mode,
                        "animated_fullscreen": animated,
                        "samples": samples,
                        "shell": summarize(samples, "shell"),
                        "frame_count": len(frames),
                        "paint_intervals_ms": intervals,
                        "p95_ms": quantile(intervals, 0.95),
                        "p99_ms": quantile(intervals, 0.99),
                        **extra,
                    }
                    if helper:
                        result["helper"] = summarize(samples, "helper")
                    if active:
                        time.sleep(0.15)
                        driver = json.loads((session.work / "input.json").read_text())
                        result.update(
                            validate(
                                args.scenario,
                                driver,
                                (output / f"{tag}.log").read_text(),
                                renderer_log.read_text() if renderer else None,
                            )
                        )
                    records.append(result)
                    write_json(output / "results.json", records)
                    print(
                        tag,
                        json.dumps(
                            {
                                key: result[key]
                                for key in ("shell", "frame_count", "p95_ms", "p99_ms")
                            }
                        ),
                        flush=True,
                    )
                    stop(underlay)
                if renderer:
                    stop(renderer)
                if wob:
                    stop(wob)
                if helper:
                    session.disable()
        cycles(session, args)
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--scenario", choices=SCENARIOS, default="passive")
    parser.add_argument("--target", choices=("native", "overlay"), default="overlay")
    parser.add_argument("--renderer", type=Path, default=ROOT / "build/demo-overlay")
    parser.add_argument("--gpu", choices=("software", "amd"), default="software")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=8)
    parser.add_argument(
        "--cycles", type=int, help="Default 40 for passive, zero for active/waits"
    )
    parser.add_argument("--wob", default=shutil.which("wob"))
    parser.add_argument(
        "--modes", nargs="+", choices=("disabled", "idle", "visible", "wob")
    )
    parser.add_argument("--direct-waits", action="store_true")
    parser.add_argument(
        "--freeze-baseline",
        action="store_true",
        help="Write new budget observations in this new run only; never rebaseline a candidate",
    )
    args = parser.parse_args()
    if args.repeats < 1 or args.seconds <= 0 or not args.wob:
        parser.error("Need positive repeats/duration and wob")
    if args.scenario == "waits":
        args.direct_waits = True
    if args.freeze_baseline and (args.repeats != 3 or args.seconds != 8):
        parser.error("Qualifying baseline uses three 8-second repeats")
    if (
        args.freeze_baseline
        and args.scenario not in ("passive", "waits")
        and args.target != "native"
    ):
        parser.error(
            "Active observations require --target native; candidates use frozen budgets"
        )
    args.cycles = (
        args.cycles
        if args.cycles is not None
        else (40 if args.scenario == "passive" else 0)
    )
    if args.cycles < 0:
        parser.error("cycles must be nonnegative")
    args.modes = args.modes or (
        ["disabled", "idle", "visible", "wob"]
        if args.scenario == "waits"
        else ["disabled", "idle", "wob"]
    )
    (ROOT / "build").mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix=f"perf-{args.label}-", dir=ROOT / "build"))
    print(f"Evidence: {output}", flush=True)
    metadata = {
        "label": args.label,
        "scenario": args.scenario,
        "package": str(args.package.resolve()),
        "sha256": digest(args.package),
        "harness_sha256": harness_hashes(),
        "shell": subprocess.check_output(
            ["gnome-shell", "--version"], text=True
        ).strip(),
        "renderer": args.gpu + "; private 1024x768 virtual GNOME",
        "repeats": args.repeats,
        "seconds": args.seconds,
        "cycles": args.cycles,
        "target": args.target,
        "qualifying_duration": args.repeats == 3 and args.seconds == 8,
        "direct_waits": args.direct_waits,
        "limits": [
            "after-paint cadence is not physical presentation",
            "sampled per-thread switches are a lower-bound scheduler proxy, not hardware IRQs",
            "direct waits count main-thread nonzero poll/ppoll/epoll_wait completions only",
            "software evidence does not qualify AMD hardware; authored native fixtures differ in visuals",
        ],
    }
    if args.scenario in RENDERER_FLAGS and args.target == "overlay":
        metadata.update(
            renderer_path=str(args.renderer.resolve()),
            renderer_sha256=digest(args.renderer),
        )
    write_json(output / "metadata.json", metadata)
    records = run(args, output)
    if args.freeze_baseline:
        filename = (
            "budgets.json" if args.scenario == "passive" else "native-observations.json"
        )
        write_json(output / filename, budget_observations(records))
    print(f"Complete: {output}", flush=True)


if __name__ == "__main__":
    main()
