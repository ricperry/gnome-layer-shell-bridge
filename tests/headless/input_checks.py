"""Pointer acceptance in the same isolated, packaged GNOME session."""
import json
import re
from pathlib import Path
import subprocess
import sys
import time
from demo_selection import overlay_binary


def check_input(*, launch, stop, command, wait_for, capture, run_command,
                socket, env, events, results, baseline, build, uuid):
    def log(name):
        return (results / f"{name}.log").read_text()

    def shot(name):
        command("shot:" + name)
        # capture() also verifies native keyboard focus and fullscreen state.
        return capture(name, already_captured=True)

    def native_count():
        return sum(line.startswith("click ") for line in events.read_text().splitlines())

    def click(x, y):
        command(f"move:{x}:{y}")
        command("click")

    native = native_count()
    mute = launch("mute", overlay_binary(build), "--display", socket.name, "--mute")
    wait_for(lambda: "READY" in log("mute"), "mute demo startup")
    click(512, 384)
    wait_for(lambda: "MUTE 1" in log("mute"), "mute button did not toggle")
    assert log("mute").count("MUTE 1") == 1 and native_count() == native
    shot("mute")
    # A key still goes to the native fullscreen client while hovering the button.
    keys = events.read_text().count("key j")
    command("input")
    wait_for(lambda: events.read_text().count("key j") == keys + 1, "mute took native keyboard focus")
    wait_for(lambda: "MUTE 0" in log("mute"), "second mute click")
    command("scroll")
    wait_for(lambda: "SCROLL" in log("mute"), "scroll did not reach overlay")
    time.sleep(.1)
    assert log("mute").count("SCROLL 0 10.00") == 1, "one wheel tick forwarded twice"
    command("smooth-scroll")
    wait_for(lambda: log("mute").count("SCROLL") == 2, "smooth/finger scroll was lost")
    command("move:512:384")
    command("secondary")
    wait_for(lambda: "POPUP_OPEN" in log("mute"), "right-click menu did not map")
    time.sleep(.15)
    shot("popup-center")
    click(540, 405)
    wait_for(lambda: "POPUP_DONE" in log("mute") and log("mute").count("MUTE 1") == 2,
             "menu selection did not toggle exactly once")
    assert native_count() == native
    command("move:512:384"); command("secondary")
    wait_for(lambda: log("mute").count("POPUP_OPEN") == 2, "menu did not reopen")
    click(100, 100)
    wait_for(lambda: log("mute").count("POPUP_DONE") == 2, "outside click did not dismiss")
    assert native_count() == native, "dismissal leaked its outside click"
    click(100, 100)
    wait_for(lambda: native_count() == native + 1, "menu left a pointer capture")
    native += 1
    stop(mute)
    time.sleep(.15)
    for edge in ("top-left", "top-right", "bottom-left", "bottom-right"):
        name = "popup-" + edge
        parent = launch(name, overlay_binary(build), "--display", socket.name, "--mute", "--edge", edge)
        wait_for(lambda: "READY" in log(name), "corner menu parent")
        left = 0 if "left" in edge else 824
        top = 0 if "top" in edge else 688
        command(f"move:{left + 100}:{top + 40}"); command("secondary")
        wait_for(lambda: "POPUP_OPEN" in log(name), "corner popup: " + edge)
        time.sleep(.15)
        image = shot(name)
        x, y, w, h = map(int, re.findall(r"POPUP_CONFIGURE (-?\d+) (-?\d+) (\d+) (\d+)", log(name))[-1])
        x += left; y += top
        assert x >= 0 and y >= 0 and x + w <= 1024 and y + h <= 768
        assert all(abs(a - b) <= 1 for a, b in zip(image.getpixel((x + w - 8, y + h - 8)),
                   (19, 25, 38))), "menu was not rendered inside the output"
        click(x + 20, y + 24)
        wait_for(lambda: "MUTE 1" in log(name) and "POPUP_DONE" in log(name), "corner menu selection")
        assert log(name).count("MUTE 1") == 1
        command(f"move:{left + 100}:{top + 40}"); command("secondary")
        wait_for(lambda: log(name).count("POPUP_OPEN") == 2, "reopen before parent exit")
        stop(parent)
        time.sleep(.15)
        click(300, 300)
        wait_for(lambda: native_count() == native + 1, "parent exit retained a menu grab")
        native += 1

    fixture = Path(__file__).resolve().parents[1] / "wayland_client.py"
    clients = {}

    def start(name):
        client = launch(name, sys.executable, str(fixture), standard_input=subprocess.PIPE,
                        environment={**env, "WAYLAND_DISPLAY": socket.name})
        wait_for(lambda: '"ready": true' in log(name), f"{name} startup")
        clients[name] = client
        time.sleep(.15)
        return client

    def control(name, value):
        client = clients[name]
        count = log(name).count(json.dumps({"done": value}))
        client.stdin.write((value + "\n").encode())
        client.stdin.flush()
        wait_for(lambda: log(name).count(json.dumps({"done": value})) > count, f"{name} {value}")
        time.sleep(.1)

    def pointer(name, opcode):
        return [row for line in log(name).splitlines() if line.startswith("{")
                if (row := json.loads(line)).get("opcode") == opcode]

    keyboard_menu = start("popup-keyboard")
    control("popup-keyboard", "keyboard")
    wait_for(lambda: '"kind": "wl_keyboard"' in log("popup-keyboard"), "menu keyboard host map")
    time.sleep(.2)
    command("key-down:Shift_L")
    command("move:512:384"); command("secondary"); control("popup-keyboard", "menu")
    command("late-popup-ready")
    command("key-tap:a"); command("key-up:Shift_L")
    keyboard_rows = [json.loads(line) for line in log("popup-keyboard").splitlines()
                     if line.startswith('{') and json.loads(line).get("kind") == "wl_keyboard"]
    press = next(i for i,row in enumerate(keyboard_rows) if row["event"] == 3 and row["args"][-2:] == [30,1])
    modifiers = [row for row in keyboard_rows[:press] if row["event"] == 4]
    assert modifiers and modifiers[-1]["args"][1] & 1, "asynchronous popup lost held Shift before first key"
    command("keyboard-state")
    state = json.loads((Path(env["BRIDGE_QA_DIR"]) / "keyboard-state.json").read_text())
    assert state["modal"] == 1 and state["stage"], "on-demand menu did not receive keyboard focus"
    command("move:650:430"); command("secondary"); control("popup-keyboard", "nested")
    command("keyboard-state")
    nested_state = json.loads((Path(env["BRIDGE_QA_DIR"]) / "keyboard-state.json").read_text())
    assert nested_state["modal"] == 1 and nested_state["stage"] != state["stage"], "nested popup did not own focus"
    keys = events.read_text().count("key j")
    command("key")
    time.sleep(.15)
    assert events.read_text().count("key j") == keys, "popup keyboard input reached the game"
    command("key-tap:Escape")
    wait_for(lambda: '"kind": "popup"' in log("popup-keyboard") and '"event": 1' in log("popup-keyboard"), "Escape popup dismissal")
    command("keyboard-state")
    state = json.loads((Path(env["BRIDGE_QA_DIR"]) / "keyboard-state.json").read_text())
    assert state["modal"] == 0 and state["stage"] == 0, state
    control("popup-keyboard", "close-menu")
    stop(keyboard_menu)
    time.sleep(.15)

    first = start("input-first")
    click(512, 384)
    wait_for(lambda: len(pointer("input-first", 3)) == 2, "initial overlay click")
    assert native_count() == native
    # One logical pixel outside the committed region reaches the game once.
    click(427, 384)
    wait_for(lambda: native_count() == native + 1, "one-pixel-outside pass-through")
    native += 1
    assert len(pointer("input-first", 3)) == 2

    control("input-first", "pending-empty")
    click(512, 384)
    wait_for(lambda: len(pointer("input-first", 3)) == 4, "pending region applied too early")
    control("input-first", "commit")
    click(512, 384)
    wait_for(lambda: native_count() == native + 1, "empty region did not pass through")
    native += 1
    assert len(pointer("input-first", 3)) == 4
    control("input-first", "null")
    click(413, 345)
    wait_for(lambda: len(pointer("input-first", 3)) == 6, "null region failed to restore full surface")
    control("input-first", "hole")
    click(512, 384)
    wait_for(lambda: native_count() == native + 1, "subtracted region hole did not pass through")
    native += 1
    click(501, 384)
    wait_for(lambda: len(pointer("input-first", 3)) == 8, "region beside hole not interactive")

    control("input-first", "normal")
    command("move:501:384")
    command("press")
    wait_for(lambda: len(pointer("input-first", 3)) == 9, "drag press")
    keys = events.read_text().count("key j")
    command("key")
    wait_for(lambda: events.read_text().count("key j") == keys + 1, "pointer grab took keyboard input")
    control("input-first", "empty")
    command("move:427:384")
    command("release")
    wait_for(lambda: len(pointer("input-first", 3)) == 10, "drag-out lost release")
    assert pointer("input-first", 3)[-1]["args"][-1] == 0
    assert native_count() == native
    control("input-first", "normal")
    shot("interactive-region")

    second = start("input-second")
    click(512, 384)
    wait_for(lambda: len(pointer("input-second", 3)) == 2, "top client ownership")
    assert len(pointer("input-first", 3)) == 10
    control("input-second", "second")
    click(512, 384)
    wait_for(lambda: len(pointer("input-second", 3)) == 4, "second surface ownership")
    entered = pointer("input-second", 0)
    assert len({row["args"][1] for row in entered}) == 2, "surface identity lost"
    stop(second)
    time.sleep(.15)
    click(512, 384)
    wait_for(lambda: len(pointer("input-first", 3)) == 12, "revealed client ownership")

    # Client death mid-press clears targets; the native app stays usable.
    command("press")
    wait_for(lambda: len(pointer("input-first", 3)) == 13, "press before client death")
    stop(first)
    command("release")
    click(512, 384)
    wait_for(lambda: native_count() == native + 1, "client death left a grab")
    native += 1

    # Extension/helper restart invalidates all old targets while a button is down.
    third = start("input-before-restart")
    command("move:512:384")
    command("press")
    wait_for(lambda: len(pointer("input-before-restart", 3)) == 1, "press before restart")
    run_command("gnome-extensions", "disable", uuid)
    wait_for(lambda: not socket.exists(), "restart cleanup")
    command("release")
    run_command("gnome-extensions", "enable", uuid)
    wait_for(socket.is_socket, "helper restart")
    fourth = start("input-after-restart")
    click(512, 384)
    wait_for(lambda: len(pointer("input-after-restart", 3)) == 2, "replacement client input")
    assert [row["args"][-1] for row in pointer("input-after-restart", 3)] == [1, 0]
    stop(fourth)
    stop(third)
    time.sleep(.15)
    shot("interactive-cleanup")
    start("input-shell-exit")
    command("move:512:384")
    command("press")
    wait_for(lambda: len(pointer("input-shell-exit", 3)) == 1, "press before Shell exit")
