"""Small workload definitions and delivery assertions, independent of sampling."""

import re

SCENARIOS = ("passive", "pointer", "keyboard", "popup", "touch", "ime", "waits")
MODES = {"pointer": "interactive"}  # Historic JSON name used by the locked budget.
RENDERER_FLAGS = {
    "pointer": ["--mute"],
    "popup": ["--mute"],
    "touch": ["--touch"],
    "keyboard": ["--chat"],
    "ime": ["--chat", "--ime"],
}


def native_commits(log):
    """Gtk.Entry emits unchanged changed notifications while preedit changes."""
    committed, count = "", 0
    for line in log.splitlines():
        if not line.startswith("NATIVE_COMMIT "):
            continue
        value = line.removeprefix("NATIVE_COMMIT ")
        if value == committed:
            continue
        assert value.startswith(committed), (committed, value)
        addition = value[len(committed) :]
        assert addition and all(ord(c) > 0x2FFF for c in addition), addition
        committed, count = value, count + 1
    return count, committed


def validate(scenario, driver, native, overlay=None):
    """Fail the run on lost, duplicated or misrouted workload events."""
    result = {"driver": driver}
    if scenario == "pointer" and overlay is not None:
        count = sum(line.startswith("MUTE ") for line in overlay.splitlines())
        assert count == driver["clicks"], (count, driver)
        result["overlay_toggles"] = count
    elif scenario == "keyboard":
        count = sum(line.startswith("KEY ") for line in native.splitlines())
        assert count == (0 if overlay is not None else driver["keys"]), (count, driver)
        result["native_keys"] = count
        if overlay is not None:
            for state in ("DOWN", "UP"):
                count = len(re.findall(rf"^CHAT_KEY_{state} (?:30|14)$", overlay, re.M))
                assert count == driver["keys"], (state, count, driver)
                result["overlay_key_" + state.lower()] = count
    elif scenario == "popup":
        for marker, counter in (("OPEN", "opens"), ("DONE", "dismissals")):
            count = native.count("NATIVE_POPUP_" + marker)
            assert count == (0 if overlay is not None else driver[counter]), (
                marker,
                count,
                driver,
            )
            result["native_" + counter] = count
            if overlay is not None:
                count = sum(
                    line.startswith("POPUP_" + marker) for line in overlay.splitlines()
                )
                assert count == driver[counter], (marker, count, driver)
                result["overlay_" + counter] = count
    elif scenario == "touch":
        count = native.count("TOUCH TAP")
        assert count == (0 if overlay is not None else driver["taps"]), (count, driver)
        result["native_taps"] = count
        if overlay is not None:
            count = sum(line.startswith("MUTE ") for line in overlay.splitlines())
            assert count == driver["taps"], (count, driver)
            result["overlay_taps"] = count
    elif scenario == "ime":
        count, text = native_commits(native)
        expected = driver["keys"] // 8
        assert count == (0 if overlay is not None else expected), (count, driver)
        result.update(native_commits=count, native_text=text)
        if overlay is not None:
            commits = [
                line.removeprefix("IME_COMMIT ")
                for line in overlay.splitlines()
                if line.startswith("IME_COMMIT ")
            ]
            assert len(commits) == expected, (commits, expected)
            assert all(word in ("監事", "漢字") for word in commits), commits
            result.update(overlay_commits=len(commits), overlay_text="".join(commits))
    return result
