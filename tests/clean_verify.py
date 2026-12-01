"""Check a clean copy of final source without touching retained evidence or active desktop."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("stage", nargs="?", help="Frozen build/milestones/STAGE pair")
parser.add_argument("--package", type=Path, help="Explicit current package ZIP")
parser.add_argument("--renderer", type=Path, help="Matching C reference renderer")
parser.add_argument(
    "--rust", action="store_true", help="Also build/test native Rust in the clean copy"
)
parser.add_argument("--sanitize", action="store_true")
parser.add_argument("--source", type=Path, default=root)
opts = parser.parse_args()
stage = root / "build/milestones"
if opts.package:
    pkg = opts.package.resolve()
    demo = (opts.renderer or root / "build/demo-overlay").resolve()
elif opts.stage:
    pkg = stage / (opts.stage + ".zip")
    demo = stage / (opts.stage + "-demo-overlay")
else:
    parser.error("Provide STAGE or --package ZIP [--renderer C_RENDERER]")
if not pkg.is_file() or not demo.is_file():
    parser.error("Build/freeze the package and matching C reference renderer first")
# Only exact pre-license archives in the retained ledger get a historical
# exception. Explicit --package input and unknown/new stage hashes stay strict.
pre_license_stages = {
    "req-002-004",
    "req-003",
    "req-005",
    "req-006",
    "req-008",
    "req-008-r1",
    "req-007",
}
record = {}
ledger_file = root / "tests/perf/evidence.json"
if not opts.package and opts.stage in pre_license_stages and ledger_file.is_file():
    record = (
        json.loads(ledger_file.read_text()).get("milestones", {}).get(opts.stage, {})
    )
historical = bool(
    record
    and record.get("package_sha256") == hashlib.sha256(pkg.read_bytes()).hexdigest()
    and record.get("renderer_sha256") == hashlib.sha256(demo.read_bytes()).hexdigest()
)
if historical and opts.rust:
    parser.error(
        "Historical pre-license archives predate Rust; use a new --package candidate for --rust"
    )
(root / "build").mkdir(exist_ok=True)
evidence = Path(tempfile.mkdtemp(prefix="build-verification-", dir=root / "build"))
work = Path(tempfile.mkdtemp(prefix="lsb-clean-build-", dir="/tmp"))
print("evidence", evidence, "clean copy", work, flush=True)
for name in (
    "Makefile",
    "README.md",
    "INTEGRATION.md",
    "TRANSPORT.md",
    "REQUIREMENTS.md",
    "LICENSE",
    "COPYING.NOTICE",
    "THIRD_PARTY_NOTICES",
):
    source_file = opts.source / name
    if not source_file.exists() and historical and name != "Makefile":
        continue
    shutil.copy2(source_file, work / name)
for name in ("src", "protocols", "extension", "scripts", "tests", "examples"):
    source_dir = opts.source / name
    if name == "examples" and not source_dir.exists() and historical:
        continue
    shutil.copytree(
        source_dir,
        work / name,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "target"),
    )


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def run(tag, argv, env=None):
    with (evidence / (tag + ".log")).open("w") as log:
        r = subprocess.run(
            argv, cwd=work, stdout=log, stderr=subprocess.STDOUT, env=env
        )
    if r.returncode:
        print((evidence / (tag + ".log")).read_text()[-3500:], flush=True)
        raise SystemExit(f"{tag} exited {r.returncode}")


def input_binaries():
    with zipfile.ZipFile(pkg) as z:
        (work / "frozen-helper").write_bytes(z.read("bridge-helper"))
    return [
        (work / "frozen-helper", work / "build/bridge-helper"),
        (demo, work / "build/demo-overlay"),
    ]


def compare_code(archives):
    pairs = []
    for i, (old, new) in enumerate(archives):
        for j, path in enumerate((old, new)):
            subprocess.run(
                [
                    "objcopy",
                    "--strip-debug",
                    "--remove-section=.note.gnu.build-id",
                    path,
                    work / f"normalized-{i}-{j}",
                ],
                check=True,
            )
        sig = [digest(work / f"normalized-{i}-{j}") for j in range(2)]
        assert sig[0] == sig[1], (i, sig)
        pairs.append(sig[0])
    return pairs


with zipfile.ZipFile(pkg) as z:
    assert z.testzip() is None
    if not historical:
        for name in ("LICENSE", "COPYING.NOTICE", "THIRD_PARTY_NOTICES"):
            assert z.read(name) == (work / name).read_bytes(), name
        license_text = z.read("LICENSE").decode()
        assert (
            "Version 3, 29 June 2007" in license_text
            and "END OF TERMS AND CONDITIONS" in license_text
        )
        assert "GPL-3.0-or-later" in z.read("COPYING.NOTICE").decode()
        notices = z.read("THIRD_PARTY_NOTICES").decode()
        for xml in (work / "protocols").glob("*.xml"):
            source = xml.read_text()
            block = source[
                source.index("<copyright>") + len("<copyright>") : source.index(
                    "</copyright>"
                )
            ]
            assert block in notices, xml.name
    members = set(z.namelist())
    files = {
        q.relative_to(work / "extension").as_posix()
        for q in (work / "extension").rglob("*")
        if q.is_file()
    }
    assert files <= members, files - members
    for name in files:
        assert z.read(name) == (work / "extension" / name).read_bytes(), name
        if name.endswith(".js"):
            source = z.read(name).decode()
            for imp in re.findall(r"""(?:from|import)\s*['"]\./([^'"]+)['"]""", source):
                assert imp in members, (name, imp)
    assert z.getinfo("bridge-helper").external_attr >> 16 & 0o111
args = ["make", "-j4", "all", "build/demo-overlay", "package"]
run("build", args)
pairs = compare_code(input_binaries())
run("check", ["make", "check", "check-demo"])
if opts.rust:
    run("rust-check", ["make", "check-rust-demo"])
if opts.sanitize:
    flags = "-O1 -g -fno-omit-frame-pointer -fsanitize=undefined -fsanitize-undefined-trap-on-error -std=c11 -Wall -Wextra -Werror -Wno-unused-parameter"
    run(
        "sanitizer-build",
        ["make", "-B", "-j4", "all", "build/demo-overlay", "CFLAGS=" + flags],
    )
    run(
        "sanitizer-check",
        ["make", "check", "check-demo", "CFLAGS=" + flags],
        env=os.environ.copy(),
    )
result = {
    "stage": opts.stage,
    "package_sha256": digest(pkg),
    "renderer_sha256": digest(demo),
    "clean_source_directory": str(work),
    "normalized_elf_sha256": pairs,
    "all_extension_sources_match_zip": True,
    "packaged_license_and_protocol_notices": not historical,
    "historical_pre_license_archive": historical,
    "rust_clean_build_and_units": opts.rust,
    "relative_imports_in_zip": True,
    "clean_build": True,
    "wire_checks": True,
    "undefined_behavior_traps": opts.sanitize,
}
(evidence / "results.json").write_text(json.dumps(result, indent=2) + "\n")
print("verified", result, flush=True)
