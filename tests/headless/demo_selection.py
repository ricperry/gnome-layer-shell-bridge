"""Select demo binaries for the same private GNOME acceptance suites.

Defaults retain the C renderer and Python controller. Set BRIDGE_QA_OVERLAY,
BRIDGE_QA_CONTROLLER and BRIDGE_QA_CONTROLLER_TITLE for the Rust example.
Commands are argv lists; paths are never interpreted by a shell.
"""
import os
from pathlib import Path
import sys


def overlay_binary(build):
    return os.environ.get("BRIDGE_QA_OVERLAY") or str(Path(build) / "demo-overlay")


def controller_command(root):
    executable = os.environ.get("BRIDGE_QA_CONTROLLER")
    return [executable] if executable else [sys.executable, str(Path(root) / "scripts/demo.py")]


def controller_title():
    return os.environ.get("BRIDGE_QA_CONTROLLER_TITLE") or "Layer-shell bridge demo"
