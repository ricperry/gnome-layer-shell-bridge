"""Readable verification tables rendered from the retained evidence ledger."""

WORKLOADS = (
    "passive",
    "pointer",
    "keyboard",
    "popup",
    "touch",
    "ime",
    "amd_passive",
    "animation",
)


def ranges(values):
    values = [v for v in values if v is not None]
    return [round(min(values), 3), round(max(values), 3)] if values else None


def fmt(value):
    if value is None:
        return "—"
    if isinstance(value, list):
        return "–".join(f"{v:g}" for v in value)
    return f"{value:g}" if isinstance(value, (float, int)) else str(value)


def markdown(data):
    ledger, runs = data["ledger"], data["runs"]
    lines = [
        "# Verification record",
        "",
        "This is a compact retained record of local implementation checks and matched performance measurements. "
        "The raw evidence remains under ignored `build/`; `tests/perf/evidence.json` retains the run ledger, "
        "`tests/perf/measurements.json` retains compact per-repeat values and `tests/perf/budgets/` retains byte-identical locked thresholds. "
        "`python3 tests/perf/report_data.py` regenerates this record and `build/milestones/performance-summary.json` "
        "from that evidence without changing measured results or frozen ceilings.",
        "",
        "## Historical extension outcome",
        "",
        "The historically verified frozen `req-007.zip` implements REQ-001 through REQ-008. Its passive software/Radeon "
        "and five active software scenarios pass the original locked ceilings. AMD animation passes all "
        "36 checks; exact queue peak is 102440 bytes in each of four samples. The original typing CPU/RSS "
        "misses at earlier milestones remain recorded below. Final 200-cycle inventories and unchanged "
        "visible/idle windows show no recurring bridge work or steady resource growth in the tested workload.",
        "",
        "| Requirement | Final evidence |",
        "| --- | --- |",
        "| REQ-001 idle/lifecycle | Static disabled and idle: zero paints on both renderers. Visible/idle helper: zero wait completions and I/O. 200 cycles: helper 4384/4384 KiB first/last medians; ten clean inventories. |",
        "| REQ-002 pointer | Committed regions, device/client ownership, cursor pixels/hotspots/hide, single scroll delivery, drag, restart and late-resource checks pass. |",
        "| REQ-003 outputs | Follow/explicit output, mixed 100/125/150% scale, bufferless viewport changes, reconnect and exact native glyph crops pass. |",
        "| REQ-004 demo | Native GTK controller launches passive/mute/chat/IME/touch renderers independently; mute stays local and keeps game keyboard focus. |",
        "| REQ-005 keyboard | Real locked SDL Wayland game, shortcut focus, host XKB/repeat/modifiers, layout changes, held-key cleanup and native window selection pass. Final typing delivers 64 matching downs/ups each repeat within the original cold CPU/RSS limits. |",
        "| REQ-006 popups | Real xdg v3 menus, nested grabs, corners/reposition, authenticated press ownership, outside dismissal and parent/client cleanup pass. |",
        "| REQ-007 touch / IME | Independent device routing, primed native touch suppression, contact lifecycle, real Anthy preedit/commit, candidate movement and selected-window/helper/disable cleanup pass. Eight Japanese commits per 64-key repeat. |",
        "| REQ-008 pacing | Upstream unmodified wob 0.16, per-PID frame identity, exact all-record queue accounting, normal/slow consumer, native presentation observer and composed-pixel decoding pass the stated checks. |",
        "",
        "## Public source handoff and native Rust coverage",
        "",
        "The historical performance ZIP is `req-007.zip`, SHA-256 "
        "`1df0a7023d1c147bb917148443df30d0c6fa9f6cfa4339610d27f5433af8b464`. "
        "Those measurements use C/Python reference clients or unmodified wob. "
        "The public source package adds GPL text and third-party notices, so its ZIP SHA differs. "
        "The licensed package that passed all four fresh-source Rust GNOME suites has SHA-256 `5390b2ea59b01d6fa3c2558a02ec57ca40ae4f7c21f727bc338f24ed8cf40ce4` (retained as `build/milestones/public-evaluation.zip`). The corresponding runs are `gnome-verification-swm33dpd`, `output-verification-qa9ocpwy`, `chat-verification-_l4cbd2s` and `p7-verification-5lm7om_t`. Locally rebuilt ZIPs can differ in debug paths and timestamps. No Rust performance parity or new timing run is inferred from packaging or functional checks.",
        "",
        "The native Rust pair passed nine unit tests and all four private GNOME functional suites: "
        "`gnome-verification-lotjlozb`, `output-verification-k4_xf4pr`, "
        "`chat-verification-fvp6bqnp`, `p7-verification-6o83kulr`. "
        "Mixed-output checks match the original native glyph reference exactly at 100%, 125% and 150%. "
        "Separate raw pixels match notification counters 1 and 20, mute and touch at 150%. "
        "Real Anthy, independent virtual touch and pointer-locked SDL chat are included. "
        "External native GTK controller checks also pass: all five modes, calibrated passive/touch pass-through, actual mute/touch state, missing-socket retry, independent registry/output selection, settings persistence with Python settings preserved, and child cleanup on close. Evidence ID: `lsb-controller-run-auqxkroq`.",
        "",
        "Primary four-suite/controller-check renderer SHA-256: `456e4a5f515d1021688c8818a24a7904c3ebe0de4da66637dd67b0f3217593c8`. "
        "Controller SHA-256: `89dcc70cc66d3024609506f0cb3c8e11a70cab60358dde50b8fe4284aea8be5b`. "
        "These identities describe the tested binaries, not every architecture or future rebuild. "
        "The Rust results are retained separately from the historical performance rows below.",
        "",
        "## Conditions and scope",
        "",
        ledger["host"],
        "",
        "Every GUI fixture uses its own HOME, runtime, D-Bus, Wayland display and virtual monitor; "
        "it never attaches to the personal desktop. Standard workloads use three 8-second repeats, "
        "10 seconds of Shell warmup, a 1024×768 fullscreen GTK workload and authored virtual input. "
        "Passive scenes are disabled bridge, enabled idle, and stock wob updated every two seconds, "
        "each with static and continuously animated native content. The native animation advances "
        "an 80×80 rectangle by four pixels per frame. Active native references keep the bridge idle "
        "and compare against the same fullscreen background with native keyboard/GTK menu/touch/entry handlers. "
        "The original pointer reference has no toggle control; it measures pointer delivery over the background. "
        "These are matched workload costs, not visually identical full application benchmarks.",
        "",
        "Pointer input moves every 16 ms and clicks every 30 ticks. Keyboard input sends four `a` and "
        "four Backspace pairs per second. Popup input opens centrally and dismisses outside once per second. "
        "Touch sends a six-event contact sequence every 400 ms. IME sends `kanji`, two conversion spaces and "
        "Return at eight key pairs per second; each full repeat verifies 64 keys and eight Japanese commits. "
        "Delivery counters reject loss, duplication and routing to the covered native window.",
        "",
        "CPU is percent of one core from process-aggregate ticks. RSS is sampled resident memory, "
        "not retained JavaScript heap or allocator proof. Per-thread context switches retain sampled departed "
        "thread totals and are a lower-bound scheduler proxy, not IRQs. after-paint intervals describe "
        "compositor work, not physical presentation. AMD animation additionally records DRM engine counters "
        "and a cooperative native wp_presentation observer; these still do not establish physical scanout "
        "or performance on other GPUs. The encoded-pixel producer is deliberately unpaced and separate "
        "from wob timing. Screenshot age brackets only the compositor capture.",
        "",
        "## Frozen baselines",
        "",
        "Ceilings were fixed before candidate timing: maximum baseline plus the greater of its range "
        "or a floor (1 CPU point, 20 voluntary switches/s, 16384 KiB RSS; frame percentiles add at least 10%). "
        "Active budgets start from each native scene, add one measured incremental native-input CPU/switch allowance to Shell, "
        "and allow two helper wakes per injected event plus native noise; native RSS/frame and helper CPU limits retain their original tolerances. "
        "Candidates use those original files; repeating a failed run or changing a fixture does not raise them. "
        "Short smoke runs do not qualify. The baseline budget SHA-256 and every complete repeat are in the compact JSON.",
        "",
        "| Workload | Frozen raw directory | Budget SHA-256 |",
        "| --- | --- | --- |",
    ]
    for key, name in ledger["frozen_baselines"].items():
        baseline = data["frozen_ceilings"].get(key, {})
        lines.append(
            f"| {key} | `{name}` | `{baseline.get('sha256', 'see animation evidence')}` |"
        )
    lines += [
        "",
        "Baseline observations and frozen absolute ceilings (CPU %, RSS KiB, voluntary switches/s):",
        "",
        "| Workload / scene | Observed Shell CPU / RSS ranges | Shell CPU / RSS / switches ceiling | Helper CPU / RSS / switches ceiling | p99 ceiling ms |",
        "| --- | --- | --- | --- | --- |",
    ]
    for key, base in data["frozen_ceilings"].items():
        if key == "animation":
            continue
        for scene, caps in base["budget"]["ceilings"].items():
            rows = runs.get(base["run"], {}).get("scenes", {}).get(scene, [])
            observed = " / ".join(
                fmt(ranges([r["shell"].get(metric) for r in rows]))
                for metric in ("cpu_percent_one_core", "rss_peak_kib")
            )
            limits = []
            for role in ("shell", "helper"):
                limits.append(
                    " / ".join(
                        fmt(round(caps[role][metric], 3))
                        for metric in (
                            "cpu_percent_one_core",
                            "rss_peak_kib",
                            "voluntary_switches_per_s",
                        )
                    )
                    if role in caps
                    else "—"
                )
            lines.append(
                f"| {key} / {scene} | {observed} | "
                + " | ".join(limits)
                + f" | {fmt(caps.get('p99_ms'))} |"
            )
    lines += [
        "",
        "## Milestone results",
        "",
        "Ranges below span all complete repeats/scenes of that workload. RSS is KiB; "
        "p99 is milliseconds for animated fullscreen scenes only (static wob updates intentionally paint every two seconds). “Pass” is against the unchanged comparison file, with delivery assertions "
        "checked by the workload runner. Historical failures remain visible.",
        "",
        "| Stage / workload | Shell CPU % range | Shell peak RSS range | Helper CPU % range | Helper peak RSS range | p99 range | Frozen result / raw run |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for stage, info in ledger["milestones"].items():
        for key in WORKLOADS:
            if key not in info:
                continue
            name = info[key]
            run = runs.get(name, {})
            rows = [r for values in run.get("scenes", {}).values() for r in values]
            if not rows:
                continue
            cells = []
            for role, metric in (
                ("shell", "cpu_percent_one_core"),
                ("shell", "rss_peak_kib"),
                ("helper", "cpu_percent_one_core"),
                ("helper", "rss_peak_kib"),
            ):
                cells.append(fmt(ranges([r.get(role, {}).get(metric) for r in rows])))
            animated_rows = [
                r
                for scene, values in run.get("scenes", {}).items()
                if scene.endswith("-fullscreen")
                for r in values
            ]
            cells.append(fmt(ranges([r.get("p99_ms") for r in animated_rows])))
            comparison = run.get("comparison")
            status = (
                "pass"
                if comparison is not None and not comparison["excursions"]
                else ("**EXCEEDED**" if comparison else "not compared")
            )
            lines.append(
                f"| {stage} / {key} | " + " | ".join(cells) + f" | {status}; `{name}` |"
            )
    lines += [
        "",
        "Package provenance and functional checks:",
        "",
        "| Stage | Package SHA-256 | Functional evidence and notes |",
        "| --- | --- | --- |",
    ]
    for stage, info in ledger["milestones"].items():
        links = [
            f"{key}: `{value}`"
            for key, value in info.items()
            if key
            in (
                "functional",
                "outputs",
                "keyboard_functional",
                "ime_touch_functional",
                "glyph_validation",
            )
        ]
        notes = info.get("notes", "")
        lines.append(
            f"| {stage} | `{info.get('package_sha256', '')}` | "
            + "; ".join(links + ([notes] if notes else []))
            + " |"
        )
    lines += [
        "",
        "## AMD animation and composed pixels",
        "",
        "Each animation group has two 8-second repeats in normal and injected 50 ms reader-delay modes. "
        "Q records sample every actual image enqueue, S records sample every non-image enqueue, "
        "and T records identify complete transmissions. Upload ordinals map to transmitted images "
        "for one helper PID, including warmup; superseded frames and controls consume no upload ordinal. "
        "Final queue peaks use the exact Q+S union. Original image-only peaks remain explicitly scoped in raw diagnostics. "
        "A last enqueue snapshot can conservatively overstate drained control bytes; it is not an exact dequeue trace.",
        "",
        "| Raw run / mode | Shell CPU % range | Queue peak bytes range | Submit→upload p95 ms | Latest upload at paint p95 age ms | DRM gfx busy ms / 8s | Frozen result |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, run in runs.items():
        summary = run.get("summary")
        if not isinstance(summary, list) or not summary or "roles" not in summary[0]:
            continue
        for mode in ("normal", "slow"):
            rows = [r for r in summary if r["tag"].endswith("-" + mode)]
            if not rows:
                continue
            cells = [
                fmt(
                    ranges([r["roles"]["shell"]["cpu_percent_one_core"] for r in rows])
                ),
                fmt(ranges([r["queue_peak_bytes"] for r in rows])),
                fmt(ranges([r["helper_submit_to_upload_ms"]["p95"] for r in rows])),
                fmt(ranges([r["paint_latest_frame_age_ms"]["p95"] for r in rows])),
                fmt(
                    ranges(
                        [r["shell_gpu_engine_ms"].get("drm-engine-gfx") for r in rows]
                    )
                ),
            ]
            comparison = run.get("comparison")
            status = (
                ("pass" if not comparison["excursions"] else "**EXCEEDED**")
                if comparison
                else "reference/diagnostic"
            )
            lines.append(
                f"| `{name}` / {mode} | " + " | ".join(cells) + f" | {status} |"
            )
    lines += [
        "",
        "| Encoded-pixel raw run / mode | Decoded / latest capture bracket (last sample) | Age lower–upper ms (last sample) |",
        "| --- | --- | --- |",
    ]
    for name, run in runs.items():
        if name == ledger.get("supplemental", {}).get("initial_composed_pixels"):
            continue  # Initial unbracketed ages remain in JSON, not the capture table.
        for row in run.get("decoded", []):
            sample = row["samples"][-1]
            lines.append(
                f"| `{name}` / {row['mode']} | {sample['seq']} / {sample['latest_before']}–{sample['latest_after']} | "
                f"{sample['age_lower_ms']:g}–{sample['age_upper_ms']:g} |"
            )
    lines += [
        "",
        "Native label regression compares complete RGB glyph crops against the same Cairo "
        "SOURCE operator, font, weight, device scale and placement used by the demo. "
        "At 100%, 125% and 150%, the final screenshots match every crop pixel exactly; "
        "449, 657 and 962 antialiased pixels respectively have maximum channel error zero. "
        "The reusable check runs in `tests/headless/check_outputs.py`; retained evidence is "
        "`scale-image-verification-m3xrnilg`.",
        "",
        "## Lifecycle and direct waits",
        "",
        "| Raw run | Cycles | Shell first / last five RSS medians KiB | Helper first / last five RSS medians KiB |",
        "| --- | --- | --- | --- |",
    ]
    for name, run in runs.items():
        cycle = run.get("cycles")
        if not cycle or not cycle["count"]:
            continue
        cells = [
            " / ".join(
                fmt(values[key]) for key in ("first_five_median", "last_five_median")
            )
            for values in (cycle["rss_kib"]["shell"], cycle["rss_kib"]["helper"])
        ]
        lines.append(f"| `{name}` | {cycle['count']} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "For the final 200-cycle run, helper RSS medians are 4384/4384 KiB "
        "(range 4284–4384); Shell medians are 260584/260592 KiB "
        "(range 260436–260708), with a separate post-measurement GC snapshot of 260424 KiB. "
        "Ten inventories show zero overlay actors, image/cursor/paint queues and listeners, "
        "input-writer queue/active bytes, owned touch contacts/passthrough/devices/recent maps/capture/filter, "
        "IM focus/idle, keyboard focus and buffered bytes. Two eight-second unchanged visible and idle "
        "windows have zero helper wait completions, zero helper I/O deltas, zero whole-stage paints and "
        "identical before/after images. Whole Shell ppoll completions in the visible windows are 16 and 4; "
        "they are not bridge wakeups. These observations show no steady growth in this workload, "
        "not a proof against every possible lifetime leak.",
    ]
    lines += [
        "",
        "## Supplemental evidence and exclusions",
        "",
        "These diagnostics supplement the matched budgets. They do not replace a baseline or erase "
        "a failed milestone. Direct wait instrumentation counts only main-thread nonzero "
        "poll/ppoll/epoll_wait completions (ready/timeout/error). Idle/visible runs use no periodic "
        "fixture source during measurement. Corrected mapped-visible runs verify exact bar and border "
        "pixels before and after each window; unsupported wob timeout runs are excluded. "
        "Lifecycle cycles retain object inventories every 20 connects, RSS medians and a separate "
        "post-measurement GC diagnostic. Actor/count stability and RSS answer different questions.",
        "",
    ]

    lines += [
        "- **Typing history:** P5 and P6 full-image readers exceeded the original CPU/RSS ceilings. Buffered GBytes/reused textures reduced RSS but retained a first-sample CPU excursion; cropped damage plus the ordered nonblocking input writer brought final cold and warm typing under the original threshold. P8-r1 still missed that CPU limit and remains marked as such.",
        "- **Fixture corrections:** The first IME counter counted unchanged GTK changed notifications during preedit; it was excluded before locking the transition-based native reference. The first mapped-visible fixture used a wob timeout above Fedora’s 10000 ms maximum; its visible rows are excluded. Corrected visible runs refresh before measurement and verify exact border/fill pixels at both ends. The interrupted original poll supplement and first P6 pointer sample are not complete comparison runs.",
        "- **Animation correction:** Initial P8 used an unavailable StageView.get_layout API. Only paint.js changed for r1 to use the installed layout property; upstream wob 0.16 and the matched hardware checks then passed. Controls never consume frame ordinals. The supplemental all-record counters verify queue occupancy at every enqueue.",
        "- **Build diagnostics:** The final clean-source build matches the frozen helper/demo ELF code and all packaged extension imports. Clean make check/check-demo and runtime-independent GCC undefined-behavior traps pass. The available GCC lacked its dynamic ASan runtime; this is retained as an unavailable additional diagnostic, not reported as an ASan pass.",
        "- **Early P7:** An intermediate IME/candidate result was retained while touch routing and stacking were still being corrected; final acceptance uses the later packaged P7 checks.",
        "",
        "Blocked-reader two-client diagnostic: 100 full-color commits per client, retire one, map its replacement and drain. Surviving identity/color and no-resurrection checks pass in every listed variant.",
        "",
        "| Variant | Transmitted records / survivor images | Helper RSS before / blocked KiB |",
        "| --- | --- | --- |",
    ]
    for key, row in (
        ledger.get("supplemental", {}).get("blocked_two_clients", {}).items()
    ):
        if isinstance(row, dict):
            lines.append(
                f"| {key} | {row['transmitted']} / {row['surviving_client_images']} | "
                f"{row['rss_before_kib']} / {row['rss_blocked_kib']} |"
            )
    lines += [
        "",
        "## Reproduce and interpret",
        "",
        "See [tests/perf/README.md](tests/perf/README.md) for exact preparation, suite, wait, "
        "long-cycle and encoded-pixel commands and dependencies. The portable tools keep source/package "
        "identity, harness hashes and each new run directory. Runtime checks require the stated "
        "GNOME/toolchain environment and an isolated timing slot. Frozen packages are local architecture "
        "builds, not portable binary releases. Functional acceptance covers private GNOME 51.1 on the "
        "listed machine, not Discord integration, physical touch hardware, screen readers, human "
        "gameplay assessment or arbitrary desktop/client versions.",
        "",
        "Retained software versions: "
        + ", ".join(f"{k} {v}" for k, v in ledger.get("software_versions", {}).items())
        + ".",
        "",
    ]
    return "\n".join(lines)
