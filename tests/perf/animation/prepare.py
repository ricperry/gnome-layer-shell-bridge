"""Build an instrumented copy of the candidate; never alter production sources."""

import argparse
import hashlib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--package", type=Path, default=ROOT / "build/layer-shell-bridge@local.zip"
)
parser.add_argument("--output", type=Path, default=ROOT / "build/perf-animation-tools")
parser.add_argument(
    "--source",
    type=Path,
    default=ROOT,
    help="Matching unmodified source tree (checked against --package)",
)
args = parser.parse_args()
source = args.source.resolve()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=True)
tree = out / "source"
if tree.exists():
    raise SystemExit(
        "Choose a new --output directory; source evidence is never overwritten"
    )
tree.mkdir()
for name in ("src", "protocols"):
    shutil.copytree(source / name, tree / name)
shutil.copy2(source / "Makefile", tree / "Makefile")

# The C instrumentation and packaged JS must describe one candidate. Compare
# loadable code, ignoring debug paths and the linker build-id, before patching.
subprocess.run(["make", "-s", "-C", str(tree), "all"], check=True)
with zipfile.ZipFile(args.package) as package:
    package.extractall(out / "extension")
    for name in package.namelist():
        if name.endswith((".js", ".xml", "metadata.json")):
            path = source / "extension" / name
            if not path.is_file() or path.read_bytes() != package.read(name):
                raise SystemExit(f"Package/source mismatch: extension/{name}")
for label, binary in (
    ("source", tree / "build/bridge-helper"),
    ("package", out / "extension/bridge-helper"),
):
    subprocess.run(
        [
            "objcopy",
            "--strip-all",
            "--remove-section=.note.gnu.build-id",
            str(binary),
            str(out / f"{label}-checked.elf"),
        ],
        check=True,
    )
if (out / "source-checked.elf").read_bytes() != (
    out / "package-checked.elf"
).read_bytes():
    raise SystemExit(
        "Package/helper mismatch: use --source matching the frozen package and its build flags"
    )


def replace_once(text, old, new, count=1):
    if count != 1 or text.count(old) != 1:
        raise SystemExit(f"Instrumentation anchor changed: {old[:80]!r}")
    return text.replace(old, new, 1)


private = tree / "src/bridge-private.h"
text = replace_once(
    private.read_text(),
    "  unsigned queued_records;",
    "  unsigned queued_records;\n  uint64_t p8_sequence;",
)
text = replace_once(
    text,
    "  size_t length, offset;",
    "  size_t length, offset;\n  uint64_t p8_sequence;",
)
private.write_text(text)
helper = tree / "src/bridge-helper.c"
text = helper.read_text()
text = replace_once(
    text,
    "static int stdout_ready(",
    """static uint64_t p8_time(void) {
  struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
  return (uint64_t)t.tv_sec * 1000000 + t.tv_nsec / 1000;
}
static int stdout_ready(""",
    1,
)
text = replace_once(
    text,
    "      s->queued_bytes -= f->length;",
    """      s->queued_bytes -= f->length;
      if (f->p8_sequence) fprintf(stderr, "P8T %llu %llu %zu %d\\n",
        (unsigned long long)p8_time(), (unsigned long long)f->p8_sequence,
        s->queued_bytes, getpid());""",
    1,
)
text = replace_once(
    text,
    "  put32(h + 32, length);",
    """  put32(h + 32, length);
  bool p8_image = h[36] == LSB_IMAGE || h[36] == LSB_PATCH;
  uint64_t p8_seq = p8_image ? ++server->p8_sequence : 0;""",
    1,
)
text = replace_once(
    text,
    "  server->queued_bytes += f->length;",
    """  server->queued_bytes += f->length;
  f->p8_sequence = p8_seq;
  if (p8_seq) fprintf(stderr, "P8Q %llu %llu %zu %zu %d\\n",
    (unsigned long long)p8_time(), (unsigned long long)p8_seq,
    f->length, server->queued_bytes, getpid());
  else fprintf(stderr, "P8S %llu %zu %d %u %u %u\\n",
    (unsigned long long)p8_time(), server->queued_bytes, getpid(),
    server->queued_records, (unsigned)h[36], id);""",
    1,
)
helper.write_text(text)
subprocess.run(["make", "-s", "-C", str(tree), "all"], check=True)
shutil.copy2(tree / "build/bridge-helper", out / "bridge-helper")

extension = out / "extension/extension.js"
text = replace_once(
    extension.read_text(),
    "        this._actors = new Map();",
    "        this._actors = new Map();\n        this._p8Seq = 0;",
    1,
)
text = replace_once(
    text,
    "            const flags = view.getUint32(36, true);",
    """            const flags = view.getUint32(36, true);
            const p8Image = flags === Record.IMAGE || flags === Record.PATCH;
            const p8Seq = p8Image ? ++this._p8Seq : 0;
            if (p8Image) {
                globalThis.p8Events?.push(['header', GLib.get_monotonic_time(), p8Seq, flags, length]);
                if (globalThis.p8DelayMs)
                    await new Promise(resolve => GLib.timeout_add(GLib.PRIORITY_DEFAULT,
                        globalThis.p8DelayMs, () => {resolve(); return GLib.SOURCE_REMOVE;}));
            }""",
    1,
)
for anchor in (
    "                content.invalidate();\n                continue;\n            }\n            if (flags === Record.POPUP_GRAB)",
    "            if (flags === Record.CURSOR_IMAGE) {",
):
    if anchor not in text:
        raise SystemExit("Instrumentation anchor changed: review the candidate source")
text = replace_once(
    text,
    "                content.invalidate();\n                continue;\n            }\n            if (flags === Record.POPUP_GRAB)",
    """                content.invalidate();
                globalThis.p8Events?.push(['upload', GLib.get_monotonic_time(), p8Seq]);
                globalThis.p8LatestUploaded = p8Seq;
                continue;
            }
            if (flags === Record.POPUP_GRAB)""",
    1,
)
text = replace_once(
    text,
    "            if (flags === Record.CURSOR_IMAGE) {",
    """            if (p8Image) {
                globalThis.p8Events?.push(['upload', GLib.get_monotonic_time(), p8Seq]);
                globalThis.p8LatestUploaded = p8Seq;
            }
            if (flags === Record.CURSOR_IMAGE) {""",
    1,
)
extension.write_text(text)


def flags(*args):
    return shlex.split(subprocess.check_output(["pkg-config", *args], text=True))


for name, xml in [
    ("xdg", source / "protocols/xdg-shell.xml"),
    ("presentation", source / "protocols/presentation-time.xml"),
]:
    subprocess.run(
        ["wayland-scanner", "client-header", str(xml), str(out / (name + "-client.h"))],
        check=True,
    )
    subprocess.run(
        [
            "wayland-scanner",
            "private-code",
            str(xml),
            str(out / (name + "-protocol.c")),
        ],
        check=True,
    )
subprocess.run(
    [
        "cc",
        "-O2",
        "-g",
        "-I" + str(out),
        str(HERE / "observer.c"),
        str(out / "xdg-protocol.c"),
        str(out / "presentation-protocol.c"),
        *flags("--cflags", "--libs", "wayland-client"),
        "-o",
        str(out / "observer"),
    ],
    check=True,
)
manifest = {
    "package": str(args.package.resolve()),
    "package_sha256": hashlib.sha256(args.package.read_bytes()).hexdigest(),
    "source": str(source),
    "matching_helper_sha256": hashlib.sha256(
        (out / "source-checked.elf").read_bytes()
    ).hexdigest(),
    "matching_policy": "source/package JS, metadata and schema XML byte equality; helper ELF equality after strip-all and build-id removal, before instrumentation",
    "helper_changes": "image Q and complete-transmission T counters; non-image enqueue S counters include exact total retained bytes/records; original scheduling retained",
    "extension_changes": "pixel-record-only upload ordinals; optional async p8DelayMs before pixel reads",
    "identity": "Match each Shell upload ordinal to the corresponding transmitted source sequence for the same helper PID, including pre-window warmup images. Never count metadata/control records.",
}
(out / "manifest.json").write_text(json.dumps(manifest, indent=2))
print(out)
