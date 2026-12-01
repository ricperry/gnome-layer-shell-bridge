"""Run matched scenarios against the baselines explicitly named in the ledger."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

from common import HERE, ROOT, digest, harness_hashes, write_json
from compare import compare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "stage", help="Frozen build/milestones/<stage>.zip and -demo-overlay"
    )
    parser.add_argument(
        "scenarios",
        nargs="+",
        choices=("passive", "pointer", "keyboard", "popup", "touch", "ime"),
    )
    parser.add_argument(
        "--ledger",
        type=Path,
        default=(
            ROOT / "build/milestones/performance-runs.json"
            if (ROOT / "build/milestones/performance-runs.json").is_file()
            else HERE / "evidence.json"
        ),
    )
    parser.add_argument("--gpu", choices=("software", "amd"), default="software")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="One short repeat; delivery smoke only, no budget qualification",
    )
    args = parser.parse_args()
    ledger = json.loads(args.ledger.read_text())
    package = ROOT / f"build/milestones/{args.stage}.zip"
    renderer = ROOT / f"build/milestones/{args.stage}-demo-overlay"
    failures = []
    for scenario in args.scenarios:
        command = [
            sys.executable,
            str(HERE / "measure.py"),
            "--package",
            str(package),
            "--label",
            args.stage + "-" + scenario,
            "--scenario",
            scenario,
            "--gpu",
            args.gpu,
        ]
        if scenario != "passive":
            command += ["--target", "overlay", "--renderer", str(renderer)]
        if args.smoke:
            # IME must complete full 8-key composition groups, so retain 8s there.
            command += [
                "--repeats",
                "1",
                "--seconds",
                "8" if scenario == "ime" else "2",
                "--cycles",
                "0",
            ]
        output = None
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as child:
            for line in child.stdout:
                print(scenario, line.rstrip(), flush=True)
                if line.startswith("Evidence: "):
                    output = Path(line.removeprefix("Evidence: ").strip())
            status = child.wait()
        if status or output is None:
            failures.append((scenario, "harness", status))
            continue
        provenance = {
            "package": str(package),
            "sha256": digest(package),
            "harness_sha256": harness_hashes(),
            "smoke_only": args.smoke,
        }
        if scenario != "passive":
            provenance.update(renderer=str(renderer), renderer_sha256=digest(renderer))
        write_json(output / "run-provenance.json", provenance)
        if args.smoke:
            continue
        baseline_key = (
            "amd_passive" if args.gpu == "amd" and scenario == "passive" else scenario
        )
        if args.gpu == "amd" and scenario != "passive":
            raise SystemExit(
                "Active AMD baselines have not been frozen; use --smoke or software"
            )
        baseline = ROOT / "build" / ledger["frozen_baselines"][baseline_key]
        if not baseline.is_dir():
            baseline = HERE / "budgets" / f"{baseline_key}.json"
        result = compare(
            baseline,
            output,
            "budgets.json" if scenario == "passive" else "active-budgets.json",
        )
        if result["excursions"]:
            failures.append((scenario, "budget", result["excursions"]))
    print("Milestone suite failures:", failures, flush=True)
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
