# Verification record

This is a compact retained record of local implementation checks and matched performance measurements. The raw evidence remains under ignored `build/`; `tests/perf/evidence.json` retains the run ledger, `tests/perf/measurements.json` retains compact per-repeat values and `tests/perf/budgets/` retains byte-identical locked thresholds. `python3 tests/perf/report_data.py` regenerates this record and `build/milestones/performance-summary.json` from that evidence without changing measured results or frozen ceilings.

## Historical extension outcome

The historically verified frozen `req-007.zip` implements REQ-001 through REQ-008. Its passive software/Radeon and five active software scenarios pass the original locked ceilings. AMD animation passes all 36 checks; exact queue peak is 102440 bytes in each of four samples. The original typing CPU/RSS misses at earlier milestones remain recorded below. Final 200-cycle inventories and unchanged visible/idle windows show no recurring bridge work or steady resource growth in the tested workload.

| Requirement | Final evidence |
| --- | --- |
| REQ-001 idle/lifecycle | Static disabled and idle: zero paints on both renderers. Visible/idle helper: zero wait completions and I/O. 200 cycles: helper 4384/4384 KiB first/last medians; ten clean inventories. |
| REQ-002 pointer | Committed regions, device/client ownership, cursor pixels/hotspots/hide, single scroll delivery, drag, restart and late-resource checks pass. |
| REQ-003 outputs | Follow/explicit output, mixed 100/125/150% scale, bufferless viewport changes, reconnect and exact native glyph crops pass. |
| REQ-004 demo | Native GTK controller launches passive/mute/chat/IME/touch renderers independently; mute stays local and keeps game keyboard focus. |
| REQ-005 keyboard | Real locked SDL Wayland game, shortcut focus, host XKB/repeat/modifiers, layout changes, held-key cleanup and native window selection pass. Final typing delivers 64 matching downs/ups each repeat within the original cold CPU/RSS limits. |
| REQ-006 popups | Real xdg v3 menus, nested grabs, corners/reposition, authenticated press ownership, outside dismissal and parent/client cleanup pass. |
| REQ-007 touch / IME | Independent device routing, primed native touch suppression, contact lifecycle, real Anthy preedit/commit, candidate movement and selected-window/helper/disable cleanup pass. Eight Japanese commits per 64-key repeat. |
| REQ-008 pacing | Upstream unmodified wob 0.16, per-PID frame identity, exact all-record queue accounting, normal/slow consumer, native presentation observer and composed-pixel decoding pass the stated checks. |

## Public source handoff and native Rust coverage

The historical performance ZIP is `req-007.zip`, SHA-256 `1df0a7023d1c147bb917148443df30d0c6fa9f6cfa4339610d27f5433af8b464`. Those measurements use C/Python reference clients or unmodified wob. The public source package adds GPL text and third-party notices, so its ZIP SHA differs. The licensed package that passed all four fresh-source Rust GNOME suites has SHA-256 `5390b2ea59b01d6fa3c2558a02ec57ca40ae4f7c21f727bc338f24ed8cf40ce4` (retained as `build/milestones/public-evaluation.zip`). The corresponding runs are `gnome-verification-swm33dpd`, `output-verification-qa9ocpwy`, `chat-verification-_l4cbd2s` and `p7-verification-5lm7om_t`. Locally rebuilt ZIPs can differ in debug paths and timestamps. No Rust performance parity or new timing run is inferred from packaging or functional checks.

The native Rust pair passed nine unit tests and all four private GNOME functional suites: `gnome-verification-lotjlozb`, `output-verification-k4_xf4pr`, `chat-verification-fvp6bqnp`, `p7-verification-6o83kulr`. Mixed-output checks match the original native glyph reference exactly at 100%, 125% and 150%. Separate raw pixels match notification counters 1 and 20, mute and touch at 150%. Real Anthy, independent virtual touch and pointer-locked SDL chat are included. External native GTK controller checks also pass: all five modes, calibrated passive/touch pass-through, actual mute/touch state, missing-socket retry, independent registry/output selection, settings persistence with Python settings preserved, and child cleanup on close. Evidence ID: `lsb-controller-run-auqxkroq`.

Primary four-suite/controller-check renderer SHA-256: `456e4a5f515d1021688c8818a24a7904c3ebe0de4da66637dd67b0f3217593c8`. Controller SHA-256: `89dcc70cc66d3024609506f0cb3c8e11a70cab60358dde50b8fe4284aea8be5b`. These identities describe the tested binaries, not every architecture or future rebuild. The Rust results are retained separately from the historical performance rows below.

## Conditions and scope

Fedora 45, GNOME Shell 51.1, Ryzen 9 5900X, Radeon RX 6900 XT. Standard matched tests use llvmpipe in private headless GNOME; animation uses AMD renderD128.

Every GUI fixture uses its own HOME, runtime, D-Bus, Wayland display and virtual monitor; it never attaches to the personal desktop. Standard workloads use three 8-second repeats, 10 seconds of Shell warmup, a 1024×768 fullscreen GTK workload and authored virtual input. Passive scenes are disabled bridge, enabled idle, and stock wob updated every two seconds, each with static and continuously animated native content. The native animation advances an 80×80 rectangle by four pixels per frame. Active native references keep the bridge idle and compare against the same fullscreen background with native keyboard/GTK menu/touch/entry handlers. The original pointer reference has no toggle control; it measures pointer delivery over the background. These are matched workload costs, not visually identical full application benchmarks.

Pointer input moves every 16 ms and clicks every 30 ticks. Keyboard input sends four `a` and four Backspace pairs per second. Popup input opens centrally and dismisses outside once per second. Touch sends a six-event contact sequence every 400 ms. IME sends `kanji`, two conversion spaces and Return at eight key pairs per second; each full repeat verifies 64 keys and eight Japanese commits. Delivery counters reject loss, duplication and routing to the covered native window.

CPU is percent of one core from process-aggregate ticks. RSS is sampled resident memory, not retained JavaScript heap or allocator proof. Per-thread context switches retain sampled departed thread totals and are a lower-bound scheduler proxy, not IRQs. after-paint intervals describe compositor work, not physical presentation. AMD animation additionally records DRM engine counters and a cooperative native wp_presentation observer; these still do not establish physical scanout or performance on other GPUs. The encoded-pixel producer is deliberately unpaced and separate from wob timing. Screenshot age brackets only the compositor capture.

## Frozen baselines

Ceilings were fixed before candidate timing: maximum baseline plus the greater of its range or a floor (1 CPU point, 20 voluntary switches/s, 16384 KiB RSS; frame percentiles add at least 10%). Active budgets start from each native scene, add one measured incremental native-input CPU/switch allowance to Shell, and allow two helper wakes per injected event plus native noise; native RSS/frame and helper CPU limits retain their original tolerances. Candidates use those original files; repeating a failed run or changing a fixture does not raise them. Short smoke runs do not qualify. The baseline budget SHA-256 and every complete repeat are in the compact JSON.

| Workload | Frozen raw directory | Budget SHA-256 |
| --- | --- | --- |
| passive | `perf-baseline-corrected-qryr32tj` | `788dfd14c949ab96ccb4154597012bcffe503aa50083d5a786e64359947fadf9` |
| pointer | `perf-native-input-baseline-8vbqoz30` | `63d920b6bb3cec91fddf9b6f6f2a7f3d00ada8cbabb9d76045bcd0cbda3b48ee` |
| keyboard | `perf-native-keyboard-baseline-o5avq8e7` | `f2f3ae4b989a448060ff06a26060503cfd0108a88417f4be3ea7e9cc20fae699` |
| popup | `perf-native-popup-baseline-nradstdd` | `bff9fd8ee54ed619cb31e461d5009180b2246ec2e99c2aed4ed2ad1afdc1ea29` |
| touch | `perf-native-touch-baseline-yot0uc0b` | `b854dad4d5c1fe0f1988c57b2a76e903c23856dcac21ca765a93df4c59ea2272` |
| animation | `perf-animation-baseline` | `aca49da20f0d2ae8bf67df435e22488b901c98057442c5cf98b8948190aee340` |
| ime | `perf-native-ime-baseline-0sc6bl4q` | `474c609bd349993aedfe3233f257df2cf6240889daa60fd554c773305b782b68` |
| amd_passive | `perf-amd-native-baseline-gc35qxe8` | `e063ad834cd02e022b927566a52bcafcd930a80393a5297f4a2130e843f0f8a8` |

Baseline observations and frozen absolute ceilings (CPU %, RSS KiB, voluntary switches/s):

| Workload / scene | Observed Shell CPU / RSS ranges | Shell CPU / RSS / switches ceiling | Helper CPU / RSS / switches ceiling | p99 ceiling ms |
| --- | --- | --- | --- | --- |
| passive / disabled-passive | 0.125–0.25 / 246824–259452 | 1.25 / 275836 / 31.995 | — | — |
| passive / disabled-fullscreen | 1.624–1.874 / 259272–261888 | 2.874 / 278272 / 328.761 | — | 18.4074 |
| passive / idle-passive | 0–0.25 / 259252–261276 | 1.25 / 277660 / 33.495 | 1 / 19016 / 20 | — |
| passive / idle-fullscreen | 1.874–1.999 / 259280–261952 | 2.999 / 278336 / 332.371 | 1 / 19016 / 20 | 18.4162 |
| passive / wob-passive | 0.25–0.25 / 259316–260496 | 1.25 / 276880 / 35.244 | 1 / 19332 / 21.125 | — |
| passive / wob-fullscreen | 1.999–2.124 / 259328–259616 | 3.124 / 276000 / 331.872 | 1 / 19332 / 21.125 | 18.4789 |
| pointer / interactive-fullscreen | 2.999–3.498 / 247792–250212 | 6.372 / 266596 / 825.858 | 1 / 18852 / 153 | 18.4547 |
| keyboard / keyboard-fullscreen | 1.999–2.124 / 246772–247964 | 3.124 / 264348 / 402.686 | 1 / 19044 / 52 | 18.6285 |
| popup / popup-fullscreen | 2.624–2.999 / 250080–250808 | 4.623 / 267192 / 378.834 | 1 / 18912 / 32 | 19.4612 |
| touch / touch-fullscreen | 2.499–5.122 / 254632–255252 | 8.62 / 271636 / 615.401 | 1 / 19016 / 51 | 18.5339 |
| ime / ime-fullscreen | 3.249–4.498 / 258028–259024 | 7.246 / 275408 / 656.658 | 1 / 18912 / 52 | 20.0068 |
| amd_passive / disabled-passive | 0.125–0.5 / 246512–249264 | 1.5 / 265648 / 37.742 | — | — |
| amd_passive / disabled-fullscreen | 1.999–1.999 / 248824–251316 | 2.999 / 267700 / 329.131 | — | 18.5537 |
| amd_passive / idle-passive | 0–0 / 248800–249448 | 1 / 265832 / 31.245 | 1 / 19016 / 20 | — |
| amd_passive / idle-fullscreen | 1.999–2.249 / 248868–249460 | 3.249 / 265844 / 332.497 | 1 / 19016 / 20 | 18.4833 |
| amd_passive / wob-passive | 0.125–0.25 / 248892–249144 | 1.25 / 265528 / 35.244 | 1 / 19356 / 21.125 | — |
| amd_passive / wob-fullscreen | 2.124–2.374 / 248856–249256 | 3.374 / 265640 / 332.245 | 1 / 19356 / 21.125 | 18.5592 |

## Milestone results

Ranges below span all complete repeats/scenes of that workload. RSS is KiB; p99 is milliseconds for animated fullscreen scenes only (static wob updates intentionally paint every two seconds). “Pass” is against the unchanged comparison file, with delivery assertions checked by the workload runner. Historical failures remain visible.

| Stage / workload | Shell CPU % range | Shell peak RSS range | Helper CPU % range | Helper peak RSS range | p99 range | Frozen result / raw run |
| --- | --- | --- | --- | --- | --- | --- |
| req-002-004 / passive | 0–2.124 | 246560–252276 | 0–0 | 2840–3112 | 16.762–16.957 | pass; `perf-pointer-milestone-1y7_y5ow` |
| req-002-004 / pointer | 3.998–4.623 | 253128–254276 | 0–0.125 | 3012–3064 | 17.063–17.13 | pass; `perf-pointer-active-ese_hlaf` |
| req-003 / passive | 0–2.124 | 245488–251256 | 0–0 | 2736–3304 | 16.732–17.069 | pass; `perf-outputs-milestone-5726grdw` |
| req-003 / pointer | 4.248–4.623 | 253876–254784 | 0.125–0.125 | 3036–3088 | 17.063–17.135 | pass; `perf-outputs-active-94xj4v0i` |
| req-005 / passive | 0–2.249 | 247100–252536 | 0–0 | 2932–3584 | 16.717–16.821 | pass; `perf-req-005-passive-7ue8wf2k` |
| req-005 / pointer | 4.373–5.372 | 253720–254652 | 0–0.125 | 3280–3356 | 17.064–17.109 | pass; `perf-req-005-pointer-uoyl0usd` |
| req-005 / keyboard | 2.999–3.998 | 289840–296424 | 0.25–0.25 | 4016–4136 | 16.835–16.971 | **EXCEEDED**; `perf-req-005-keyboard-0ilr74_t` |
| req-006 / passive | 0–2.124 | 246972–252868 | 0–0 | 2944–3408 | 16.741–16.915 | pass; `perf-req-006-passive-zoss69iu` |
| req-006 / pointer | 4.123–4.748 | 253136–253772 | 0–0.125 | 3288–3596 | 17.045–17.073 | pass; `perf-req-006-pointer-ilp74ioi` |
| req-006 / keyboard | 2.874–3.623 | 290204–294036 | 0.25–0.375 | 4088–4260 | 16.825–16.99 | **EXCEEDED**; `perf-req-006-keyboard-nkpbcjik` |
| req-006 / popup | 2.749–3.123 | 252292–253024 | 0–0 | 3376–3448 | 17.241–17.292 | pass; `perf-req-006-popup-32gm2u7x` |
| req-008-r1 / passive | 0–2.249 | 246904–251932 | 0–0 | 2876–3532 | 16.707–16.853 | pass; `perf-req-008-r1-passive-1kmkubgg` |
| req-008-r1 / pointer | 4.248–4.622 | 251080–251936 | 0.125–0.125 | 3296–3380 | 17.087–17.094 | pass; `perf-req-008-r1-pointer-_czzn2y_` |
| req-008-r1 / keyboard | 2.624–3.373 | 247064–247488 | 0.125–0.125 | 3824–4164 | 16.836–17.028 | **EXCEEDED**; `perf-req-008-r1-keyboard-38nakrkw` |
| req-008-r1 / popup | 2.999–3.248 | 250712–251816 | 0–0 | 3412–3508 | 17.285–17.427 | pass; `perf-req-008-r1-popup-al2nyxe8` |
| req-007 / passive | 0–2.624 | 246548–252620 | 0–0 | 3876–4268 | 16.709–16.856 | pass; `perf-req-007-passive-hlneefl7` |
| req-007 / pointer | 4.248–4.873 | 249328–251028 | 0–0.125 | 4180–4284 | 17.095–17.156 | pass; `perf-req-007-pointer-qff29irn` |
| req-007 / keyboard | 2.749–3.123 | 247356–247988 | 0.125–0.125 | 4704–4840 | 16.844–16.893 | pass; `perf-req-007-keyboard-p8ens_bn` |
| req-007 / popup | 2.999–3.373 | 249776–251096 | 0–0 | 4148–4420 | 17.347–17.457 | pass; `perf-req-007-popup-acy3npzr` |
| req-007 / touch | 2.749–4.873 | 255560–256428 | 0–0 | 4080–4200 | 16.798–16.901 | pass; `perf-req-007-touch-8l9wq6rr` |
| req-007 / ime | 4.748–5.997 | 266640–268664 | 0.25–0.25 | 5036–5132 | 17.939–17.986 | pass; `perf-req-007-ime-wgcsmk8z` |
| req-007 / amd_passive | 0–2.499 | 247284–253380 | 0–0 | 3828–4288 | 16.73–16.897 | pass; `perf-req-007-amd_passive-qef2x2_5` |

Package provenance and functional checks:

| Stage | Package SHA-256 | Functional evidence and notes |
| --- | --- | --- |
| req-002-004 | `46ea5e33bd113eaeff4467f947c06757987c58828a41e66e94774d27f67e382f` | functional: `gnome-verification-81pmfwx2` |
| req-003 | `d6b37113968c4ed34a93cfbc0c9779cea4e6840c18fb35008aa648e282f66d0e` | functional: `output-verification-uds1gts0` |
| req-005 | `debb5d485f60548b92d73286762a7703d49cd1f5f29f4025d35bc112f6a7346c` | functional: `chat-verification-1qmgvfk7`; Original keyboard run exceeded frozen Shell CPU and RSS ceilings. All key deliveries, frame time, and the passive and pointer budgets passed. |
| req-006 | `c8d7b1f84fccd765e26944987c5c194ef5e784405177b3e8c314b52d52c2c951` | functional: `gnome-verification-2qzgoopg`; outputs: `output-verification-5agx89vs`; keyboard_functional: `chat-verification-1sm23l8p`; Passive frozen limits passed. Incomplete first pointer process (perf-req-006-pointer-m9_69nv2) was interrupted after its first sample; isolated session exited and that partial run is excluded. Pointer and menu limits passed. The previous full-image reader again exceeded the original typing CPU/RSS ceilings (3.623%, 294036 KiB). |
| req-008 | `eb33edce56f0580b384f80bf8e679799b5a73ee3cee474256109e2ab55dae686` | functional: `gnome-verification-y5iq65zz`; outputs: `output-verification-bj9ebt1d`; keyboard_functional: `chat-verification-_vvrwsy_`; Initial functional package passed Fedora wob 0.15.1 and locked SDL checks, failed upstream wob 0.16 frame callback due to StageView layout API. Superseded by req-008-r1. |
| req-008-r1 | `68064a8ae55c218f82d3d7d94cddb8542366a4256cff9cefca8a14d55c3a4a9d` | Only paint.js differs from req-008. Corrected layout property verified on hardware against unmodified upstream wob 0.16. All three pointer samples and exact toggle checks were written before the outer suite lost stdout; comparison recomputed from the complete results against the original locked ceilings. |
| req-007 | `1df0a7023d1c147bb917148443df30d0c6fa9f6cfa4339610d27f5433af8b464` | functional: `gnome-verification-e0dp__ac`; outputs: `output-verification-_fsk2oxr`; keyboard_functional: `chat-verification-21mbfub6`; ime_touch_functional: `p7-verification-868t0aq7`; glyph_validation: `scale-image-verification-m3xrnilg` |

## AMD animation and composed pixels

Each animation group has two 8-second repeats in normal and injected 50 ms reader-delay modes. Q records sample every actual image enqueue, S records sample every non-image enqueue, and T records identify complete transmissions. Upload ordinals map to transmitted images for one helper PID, including warmup; superseded frames and controls consume no upload ordinal. Final queue peaks use the exact Q+S union. Original image-only peaks remain explicitly scoped in raw diagnostics. A last enqueue snapshot can conservatively overstate drained control bytes; it is not an exact dequeue trace.

| Raw run / mode | Shell CPU % range | Queue peak bytes range | Submit→upload p95 ms | Latest upload at paint p95 age ms | DRM gfx busy ms / 8s | Frozen result |
| --- | --- | --- | --- | --- | --- | --- |
| `perf-animation-baseline` / normal | 5.375–6.125 | 102440–204880 | 0.544–0.611 | 12.016–14.124 | 46.58–46.786 | reference/diagnostic |
| `perf-animation-baseline` / slow | 3.25–3.75 | 3.30881e+07–3.30881e+07 | 5136.11–5145.19 | 5110.48–5121.95 | 41.94–43.255 | reference/diagnostic |
| `perf-animation-final` / normal | 5.75–6.125 | 102440–102440 | 0.356–0.439 | 16.528–16.545 | 46.185–46.671 | pass |
| `perf-animation-final` / slow | 3.375–3.75 | 102440–102440 | 99.78–99.857 | 132.887–132.896 | 40.809–41.087 | pass |
| `perf-animation-req008-exact` / normal | 6.625–6.75 | 102440–102480 | 0.446–0.467 | 16.535–16.544 | 44.954–45.34 | pass |
| `perf-animation-req008-exact` / slow | 3.75–4.625 | 102440–102440 | 99.909–99.993 | 132.96–132.965 | 37.893–39.008 | pass |
| `perf-animation-req008-layout-probe` / normal | 5.875–6.25 | 102440–102440 | 0.332–0.363 | 16.509–16.52 | 47.247–49.506 | pass |
| `perf-animation-req008-layout-probe` / slow | 3.375–3.875 | 102440–102440 | 99.74–99.809 | 132.903–132.907 | 41.007–42.386 | pass |

| Encoded-pixel raw run / mode | Decoded / latest capture bracket (last sample) | Age lower–upper ms (last sample) |
| --- | --- | --- |
| `frame-identity-final-49jc9h9s` / normal | 168 / 168–169 | 0.574–24.855 |
| `frame-identity-final-49jc9h9s` / slow | 156 / 165–166 | 155.434–174.898 |
| `frame-identity-original-bracketed-4jvoy4g8` / normal | 174 / 174–175 | 5.933–26.872 |
| `frame-identity-original-bracketed-4jvoy4g8` / slow | 52 / 164–165 | 1877.43–1896.67 |
| `frame-identity-portable-final-xm9rwn_8` / normal | 160 / 160–162 | 13.25–34.642 |
| `frame-identity-portable-final-xm9rwn_8` / slow | 149 / 158–159 | 150.588–169.869 |
| `frame-identity-req008-r1-tktdy5nt` / normal | 168 / 168–169 | 0.577–21.781 |
| `frame-identity-req008-r1-tktdy5nt` / slow | 155 / 164–165 | 152.31–171.948 |

Native label regression compares complete RGB glyph crops against the same Cairo SOURCE operator, font, weight, device scale and placement used by the demo. At 100%, 125% and 150%, the final screenshots match every crop pixel exactly; 449, 657 and 962 antialiased pixels respectively have maximum channel error zero. The reusable check runs in `tests/headless/check_outputs.py`; retained evidence is `scale-image-verification-m3xrnilg`.

## Lifecycle and direct waits

| Raw run | Cycles | Shell first / last five RSS medians KiB | Helper first / last five RSS medians KiB |
| --- | --- | --- | --- |
| `perf-amd-native-baseline-gc35qxe8` | 40 | 249384 / 251280 | 2676 / 2676 |
| `perf-baseline-corrected-qryr32tj` | 40 | 259400 / 259408 | 2680 / 2680 |
| `perf-final-waits-smoke-s3ca15n0` | 2 | 260410 / 260410 | 4266 / 4266 |
| `perf-outputs-milestone-5726grdw` | 40 | 248400 / 249520 | 3136 / 3136 |
| `perf-pointer-milestone-1y7_y5ow` | 40 | 249576 / 252168 | 2936 / 2936 |
| `perf-req-005-passive-7ue8wf2k` | 40 | 248936 / 251204 | 3460 / 3460 |
| `perf-req-006-passive-zoss69iu` | 40 | 249460 / 252928 | 3604 / 3604 |
| `perf-req-007-amd_passive-qef2x2_5` | 40 | 250652 / 251032 | 4172 / 4172 |
| `perf-req-007-passive-hlneefl7` | 40 | 250288 / 250644 | 4180 / 4180 |
| `perf-req-008-r1-passive-1kmkubgg` | 40 | 248820 / 249204 | 3280 / 3280 |
| `wakes-final-f9hfk2ln` | 200 | 260584 / 260592 | 4384 / 4384 |
| `wakes-original-complete-e5mknpbe` | 200 | 254376 / 258264 | 2704 / 2704 |

For the final 200-cycle run, helper RSS medians are 4384/4384 KiB (range 4284–4384); Shell medians are 260584/260592 KiB (range 260436–260708), with a separate post-measurement GC snapshot of 260424 KiB. Ten inventories show zero overlay actors, image/cursor/paint queues and listeners, input-writer queue/active bytes, owned touch contacts/passthrough/devices/recent maps/capture/filter, IM focus/idle, keyboard focus and buffered bytes. Two eight-second unchanged visible and idle windows have zero helper wait completions, zero helper I/O deltas, zero whole-stage paints and identical before/after images. Whole Shell ppoll completions in the visible windows are 16 and 4; they are not bridge wakeups. These observations show no steady growth in this workload, not a proof against every possible lifetime leak.

## Supplemental evidence and exclusions

These diagnostics supplement the matched budgets. They do not replace a baseline or erase a failed milestone. Direct wait instrumentation counts only main-thread nonzero poll/ppoll/epoll_wait completions (ready/timeout/error). Idle/visible runs use no periodic fixture source during measurement. Corrected mapped-visible runs verify exact bar and border pixels before and after each window; unsupported wob timeout runs are excluded. Lifecycle cycles retain object inventories every 20 connects, RSS medians and a separate post-measurement GC diagnostic. Actor/count stability and RSS answer different questions.

- **Typing history:** P5 and P6 full-image readers exceeded the original CPU/RSS ceilings. Buffered GBytes/reused textures reduced RSS but retained a first-sample CPU excursion; cropped damage plus the ordered nonblocking input writer brought final cold and warm typing under the original threshold. P8-r1 still missed that CPU limit and remains marked as such.
- **Fixture corrections:** The first IME counter counted unchanged GTK changed notifications during preedit; it was excluded before locking the transition-based native reference. The first mapped-visible fixture used a wob timeout above Fedora’s 10000 ms maximum; its visible rows are excluded. Corrected visible runs refresh before measurement and verify exact border/fill pixels at both ends. The interrupted original poll supplement and first P6 pointer sample are not complete comparison runs.
- **Animation correction:** Initial P8 used an unavailable StageView.get_layout API. Only paint.js changed for r1 to use the installed layout property; upstream wob 0.16 and the matched hardware checks then passed. Controls never consume frame ordinals. The supplemental all-record counters verify queue occupancy at every enqueue.
- **Build diagnostics:** The final clean-source build matches the frozen helper/demo ELF code and all packaged extension imports. Clean make check/check-demo and runtime-independent GCC undefined-behavior traps pass. The available GCC lacked its dynamic ASan runtime; this is retained as an unavailable additional diagnostic, not reported as an ASan pass.
- **Early P7:** An intermediate IME/candidate result was retained while touch routing and stacking were still being corrected; final acceptance uses the later packaged P7 checks.

Blocked-reader two-client diagnostic: 100 full-color commits per client, retire one, map its replacement and drain. Surviving identity/color and no-resurrection checks pass in every listed variant.

| Variant | Transmitted records / survivor images | Helper RSS before / blocked KiB |
| --- | --- | --- |
| pre_pacing | 201 / 100 | 3228 / 15736 |
| pacing | 4 / 1 | 3424 / 3612 |
| frozen_req_008 | 4 / 1 | 3600 / 3788 |

## Reproduce and interpret

See [tests/perf/README.md](tests/perf/README.md) for exact preparation, suite, wait, long-cycle and encoded-pixel commands and dependencies. The portable tools keep source/package identity, harness hashes and each new run directory. Runtime checks require the stated GNOME/toolchain environment and an isolated timing slot. Frozen packages are local architecture builds, not portable binary releases. Functional acceptance covers private GNOME 51.1 on the listed machine, not Discord integration, physical touch hardware, screen readers, human gameplay assessment or arbitrary desktop/client versions.

Retained software versions: wayland-client 1.26.0, wayland-server 1.26.0, sdl2 2.32.74, gtk4 4.24.2, pangocairo 1.58.2, xkbcommon 1.13.1, pixman-1 0.46.2, gio-2.0 2.90.1, shell 51.1, mutter 51.1, gjs 1.90.1, mesa 26.2.7, ibus 1.5.35, ibus_anthy 1.5.18.
