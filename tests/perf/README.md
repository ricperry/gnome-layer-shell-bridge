# Reproducible local measurements

The fixtures own a temporary HOME, D-Bus bus, runtime directory, Wayland display and headless GNOME 51 profile. They never inspect or connect to the personal desktop. Run one GUI/performance fixture at a time on an otherwise quiet machine. Private profiles isolate configuration, not CPU/GPU contention.

These retained performance experiments use the C/Python reference clients and unmodified wob. The new Rust pair has separate functional coverage; these numbers do not establish Rust performance parity.

The retained results are in [VERIFICATION.md](../../VERIFICATION.md). `evidence.json` records provenance, `measurements.json` keeps compact per-repeat numbers and comparisons, and `budgets/*.json` are byte-identical copies of the original frozen ceilings. Detailed logs, screenshots, samples and copied instrumented source stay under ignored `build/`. These retained snapshots remain useful without those local artifacts.

## Dependencies and offline checks

Use the build/runtime dependencies in the root README: GNOME Shell/Mutter 51, GJS, D-Bus, `gnome-extensions`, Python 3, PyGObject, GTK 4, pycairo and Pillow. The active IME scene additionally needs IBus and Anthy. The wait interceptor needs a C compiler and libdl. Animation preparation needs `objcopy` (binutils), pkg-config, wayland-scanner and Wayland development libraries; its protocol XML is included. Animation hardware qualification used Mesa on the RX 6900 XT with amdgpu DRM counters; software mode is available separately.

```sh
make check-perf
# Equivalent standalone offline evidence-accounting checks:
python3 tests/perf/check.py
```

After building/freezing the candidate below, run `python3 tests/clean_verify.py local --sanitize` for the independent clean-source/package check. Add `--rust` to also build/test the native Rust example in the clean copy. An explicit current-package check can instead use `--package build/layer-shell-bridge@local.zip --renderer build/demo-overlay` after building both. Exact positional pre-license milestones are recognized only by their recorded package and renderer hashes; they retain historical checking without claiming bundled licenses or Rust coverage. Every new/public candidate requires the GPL text and upstream notices. It rebuilds a copied source tree, checks all packaged extension sources/imports and helper/demo ELF code identity, runs the helper wire suite and optionally GCC undefined-behavior traps. It starts no GNOME compositor and preserves evidence in a new build directory.

These checks exercise lost/duplicate delivery detection, IME preedit counting, repeat completeness, frozen-budget excursions, retained lifecycle evidence and animation queue/ordinal accounting. They launch no compositor. `make check-gnome`, `make check-chat` and `make check-p7` perform the separate functional GUI checks. Mixed-output acceptance includes an exact native Cairo glyph reference at 100%, 125% and 150% scale.

## Freeze a candidate, then compare

Build and copy a package and its matching renderer to a new milestone name. Do this before timing, and keep the copies unchanged:

```sh
make package build/demo-overlay
mkdir -p build/milestones
cp build/layer-shell-bridge@local.zip build/milestones/local.zip
cp build/demo-overlay build/milestones/local-demo-overlay
python3 tests/perf/suite.py local passive pointer keyboard popup touch ime
```

The suite uses explicit baseline names from `build/milestones/performance-runs.json`, falling back to retained `evidence.json` and `budgets/*.json` when raw baselines are absent. Every new result retains package, renderer and harness-tree hashes. It rejects incomplete repeats and returns failure on any frozen-budget excursion. It does not modify the ledger or frozen ceilings. Label short smoke runs separately:

```sh
python3 tests/perf/suite.py local passive pointer keyboard popup touch ime --smoke
# Matched Radeon passive reference is separate from software:
python3 tests/perf/suite.py local passive --gpu amd
```

Smoke uses one two-second repeat per scene, except IME retains eight seconds to complete eight-key words. It validates delivery only and cannot qualify performance. There are no frozen active Radeon budgets; use software for matched active comparisons.

Run a single scene or authored native reference directly:

```sh
python3 tests/perf/measure.py --package build/milestones/local.zip --label pointer \
  --scenario pointer --target overlay --renderer build/milestones/local-demo-overlay
python3 tests/perf/measure.py --package build/milestones/local.zip --label native-keyboard \
  --scenario keyboard --target native
python3 tests/perf/compare.py tests/perf/budgets/keyboard.json build/perf-RESULT active-budgets.json
```

`--scenario passive` preserves the previous public `measure.py --package ... --label ...` behavior: disabled/idle/wob, static plus fullscreen animation, three eight-second repeats and 40 connect/show/exit cycles. All modes use stock `tests/headless/wob.ini`; supply `--wob PATH` when needed. Active scenarios use one shared native fullscreen animation and one small driver; no duplicated private-session runners are needed. The original pointer native reference intentionally has no toggle UI. Keyboard, popup, touch and IME references add their native handlers. The overlay renderer uses `--mute`, `--chat`, `--touch` or `--chat --ime` as appropriate.

Baseline policy: the original absolute ceilings are retained even when a candidate fails. Formula-based baseline observations use max + max(spread, floor): one CPU point, 20 voluntary switches/s, 16384 KiB RSS, or at least 10% for frame percentiles. Active locked ceilings additionally account for measured incremental native input work and two helper wakes per virtual input event; the exact allowances/method are in each frozen JSON. `--freeze-baseline` is explicit, requires three eight-second repeats, and writes only inside its new directory. Passive output is `budgets.json`; active native output is `native-observations.json`, which does not silently recreate the historical allowance policy or replace `active-budgets.json`. Candidate runs never emit substitute budgets. A new baseline would require a separately justified experiment.

## Direct waits and long lifecycle

```sh
python3 tests/perf/measure.py --package build/milestones/local.zip --label waits \
  --scenario waits --repeats 2 --seconds 8 --cycles 200
```

`waits` runs static disabled, idle, unchanged mapped-visible and periodically updated wob scenes. `--modes idle visible` limits that set. The unchanged bar is refreshed before the window and verified by exact border/fill pixels at both ends; no writes refresh it during the eight-second measurement. Fedora wob supports a maximum timeout of 10000 ms. A rejected larger timeout does not establish visible-overlay evidence.

The test-only `waits.c` shared library is compiled into the new result directory and supplied via LD_PRELOAD only to the private Shell/helper process tree. Its nine counters are `poll`, `ppoll`, `epoll_wait`, each ready/timeout/error. Only the process main thread and nonzero-timeout calls count. It is not an IRQ counter and does not intercept every possible kernel waiting API. Results also retain helper `/proc/io` read/write/operation deltas. No recurring probe timer runs during passive/wait measurements; commands use a file monitor.

Cycles connect/show/exit wob with 150 ms mapped and 150 ms after exit. Inventories every 20 cycles retain actor/cursor/button/grab/capture state, InputWriter queue/active bytes, paint requests/listener, keyboard state, touch contacts/devices/recent/passthrough/capture/filter, text focus/idle and buffered stream bytes. RSS records remain separate from object counts. Explicit diagnostic GC runs only after all timed phases/cycles and writes `after-gc.json`; no production GC behavior changes.

## Animation and exact queue accounting

```sh
python3 tests/perf/animation/prepare.py --package build/milestones/local.zip \
  --source . --output build/animation-local-tools
python3 tests/perf/animation/run.py --tools build/animation-local-tools \
  --output build/animation-local --wob /absolute/path/to/upstream/wob
python3 tests/perf/animation/analyze.py build/animation-local
python3 tests/perf/animation/compare.py tests/perf/budgets/animation.json build/animation-local
```

Use a fresh preparation output. `--source` defaults to this checkout and must match the selected frozen package. Preparation first compiles its uninstrumented copied source, compares package/source JS, metadata and schema XML byte-for-byte, then compares helper ELF after strip-all/build-ID removal. A mismatch stops before instrumentation; use the matching source/toolchain/build flags, not an override. The source copy and manifest retain provenance. The package helper never changes. Runtime uses [upstream unmodified wob 0.16](https://github.com/francma/wob/tree/4d8439c15a437a2b6deecddd84cf7798c30533c4), built separately using its upstream instructions; the recorded Fedora 0.15.1 passive client differs, so keep those workload versions distinct. `--software` is a separate diagnostic, not Radeon acceptance.

Animation has two eight-second repeats in normal and injected 50 ms pixel-read-delay modes. Wob input changes at 60 Hz; a cooperative native fullscreen observer requests frame callbacks and wp_presentation feedback with 1×1 damage. Q logs every actual image enqueue/replacement, T logs complete image transmission, and S logs every non-image enqueue with total retained bytes/records. The analyzer unions Q+S inside the exact phase/helper PID for queue peak. It maps upload ordinals to transmitted image sequences including warmup: superseded images and controls consume no upload ordinal. It rejects duplicated/reversed/unknown image mappings. The final queue snapshot is conservative for drained controls because there is no control-dequeue trace.

The scene-specific queue ceiling is 311416 bytes. A 400×64 image is 102440 bytes including header; one partly written plus one latest unsent image and bounded metadata give at most 205128 bytes/seven records in this scene. This is distinct from the generic production cap of three maximum image sizes and 1024 records. CPU, DRM engine time, native output p95/p99 and source freshness limits are frozen in `budgets/animation.json`. Shell after-paint and Cogl values are scheduling evidence; the native observer is cooperative virtual-output presentation evidence, not physical scanout.

## Encoded composed pixels

```sh
python3 tests/perf/animation/pixels.py --tools build/animation-local-tools --label local
```

This reuses the private session and prepared animation build. A deliberately unpaced producer submits 200×80 inverse 12-bit bands at 60 Hz without frame callbacks. Five screenshots per normal/50 ms delayed-read mode decode the actual composed sequence. The private probe brackets only the compositor Screenshot operation, excluding command dispatch and file copy. `decoded.json` records latest submitted sequence before/after capture and lower/upper age bounds. It is a separate freshness diagnostic; do not confuse its unpaced backlog with wob's frame-callback-paced animation.

## Regenerate the retained report

```sh
python3 tests/perf/report_data.py
```

With the retained raw bundle present, this writes `build/milestones/performance-summary.json`, the compact durable per-repeat `measurements.json`, exact budget copies, ledger snapshot and `VERIFICATION.md`. It refuses missing raw baselines instead of replacing the durable report with empty tables. Historical failures, partial/excluded runs, source/package hashes and supplemental diagnostics remain distinct. Raw results and frozen ceilings are never rewritten. The exporter omits incidental clean-build temporary directory names, while retaining measured values and hashes of the original raw files. No GUI is launched by the compactor.
