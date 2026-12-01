"""Decode composed 12-bit frame identities with compositor-capture time brackets."""

import argparse
from argparse import Namespace
import json
from pathlib import Path
import sys
import tempfile
import time
import zipfile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import ROOT, Session, digest, harness_hashes, stop, wait_for, write_json  # noqa: E402


def decode(path):
    with Image.open(path) as raw:
        image = raw.convert("RGB")
        assert image.size == (1024, 768)
        values = []
        for bit in range(12):
            x = 412 + 4 + 16 * bit + 8
            top, bottom = image.getpixel((x, 364))[0], image.getpixel((x, 404))[0]
            assert top in range(8, 27) or top in range(225, 249), (top, bottom)
            assert abs(top - bottom) > 180, (top, bottom)
            values.append(int(top > 128) << bit)
    return sum(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tools", type=Path, required=True, help="Matching animation/prepare.py output"
    )
    parser.add_argument("--label", default="candidate")
    parser.add_argument("--software", action="store_true")
    args = parser.parse_args()
    out = Path(
        tempfile.mkdtemp(prefix=f"frame-identity-{args.label}-", dir=ROOT / "build")
    )
    # Session owns installation and isolation. The zip exists only in this new
    # evidence directory; the frozen package and production sources stay intact.
    package = out / "instrumented.zip"
    with zipfile.ZipFile(package, "w") as archive:
        for file in (args.tools / "extension").rglob("*"):
            if file.is_file():
                name = str(file.relative_to(args.tools / "extension"))
                archive.write(
                    args.tools / "bridge-helper" if name == "bridge-helper" else file,
                    name,
                )
    config = Namespace(
        package=package,
        scenario="passive",
        gpu="software" if args.software else "amd",
        direct_waits=False,
    )
    write_json(
        out / "provenance.json",
        {
            "tools_manifest": json.loads((args.tools / "manifest.json").read_text()),
            "instrumented_package_sha256": digest(package),
            "harness_sha256": harness_hashes(),
            "sampling": "Five captures per normal/50ms delay; bracket excludes command dispatch and file copy",
            "producer": "200x80 inverse 12-bit bands, 60 Hz without frame callbacks",
        },
    )
    rows = []
    print("Evidence:", out, flush=True)
    with Session(config, out) as session:
        session.launch("observer", str((args.tools / "observer").resolve()))
        wait_for(
            lambda: '"kind":"ready"' in (out / "observer.log").read_text(),
            "Native observer not ready",
        )
        time.sleep(1)
        for mode, delay in (("normal", 0), ("slow", 50)):
            session.enable()
            session.command(f"delay:{delay}")
            client = session.launch(
                "bits-" + mode,
                sys.executable,
                str(Path(__file__).with_name("client.py")),
                "240",
                environment={**session.env, "WAYLAND_DISPLAY": session.socket.name},
            )

            def submissions():
                return [
                    json.loads(line)
                    for line in (out / f"bits-{mode}.log").read_text().splitlines()
                    if line.startswith("{") and line.endswith("}")
                ]

            wait_for(lambda: len(submissions()) >= 10, "Encoded producer failed")
            samples = []
            for index in range(5):
                time.sleep(0.45)
                frame = session.screenshot(f"{mode}-{index}")
                begin, end = json.loads(
                    (session.work / "capture-window.json").read_text()
                )
                seq = decode(frame)
                sent = submissions()
                record = next(r for r in sent if r["seq"] == seq)
                samples.append(
                    {
                        "seq": seq,
                        "latest_before": max(
                            r["seq"] for r in sent if r["sent_us"] <= begin
                        ),
                        "latest_after": max(
                            r["seq"] for r in sent if r["sent_us"] <= end
                        ),
                        "age_lower_ms": max(0, (begin - record["sent_us"]) / 1000),
                        "age_upper_ms": (end - record["sent_us"]) / 1000,
                        "capture_start_us": begin,
                        "capture_end_us": end,
                    }
                )
            rows.append({"mode": mode, "samples": samples})
            write_json(out / "decoded.json", rows)
            stop(client)
            session.disable()
    print("Complete:", out, flush=True)


if __name__ == "__main__":
    main()
