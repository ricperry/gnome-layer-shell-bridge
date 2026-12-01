"""Offline regression checks for evidence accounting; no compositor is launched."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from common import HERE, write_json
from compare import compare
from measure import budget_observations
from report_data import compact_run
from scenarios import native_commits, validate


def row(repeat=0):
    role = {
        "cpu_percent_one_core": 2,
        "voluntary_switches_per_s": 5,
        "rss_start_kib": 100,
        "rss_end_kib": 100,
        "rss_peak_kib": 100,
    }
    return {
        "repeat": repeat,
        "mode": "interactive",
        "animated_fullscreen": True,
        "shell": role,
        "helper": dict(role),
        "frame_count": 100,
        "p95_ms": 16,
        "p99_ms": 17,
    }


class EvidenceChecks(unittest.TestCase):
    def test_delivery_and_preedit_counter(self):
        log = "CHAT_KEY_DOWN 30\nCHAT_KEY_UP 30\nCHAT_KEY_DOWN 14\nCHAT_KEY_UP 14\n"
        self.assertEqual(
            validate("keyboard", {"keys": 2}, "", log)["overlay_key_down"], 2
        )
        with self.assertRaises(AssertionError):
            validate("keyboard", {"keys": 2}, "", log + "CHAT_KEY_UP 14\n")
        self.assertEqual(
            native_commits(
                "NATIVE_COMMIT \nNATIVE_COMMIT 漢字\nNATIVE_COMMIT 漢字\n"
                "NATIVE_COMMIT 漢字監事\n"
            ),
            (2, "漢字監事"),
        )
        with self.assertRaises(AssertionError):
            native_commits("NATIVE_COMMIT kanji\n")
        with self.assertRaises(AssertionError):
            native_commits("NATIVE_COMMIT 漢字\nNATIVE_COMMIT 監事\n")
        self.assertEqual(
            validate("ime", {"keys": 8}, "", "IME_COMMIT 漢字\n")["overlay_commits"], 1
        )

    def test_budget_freeze_and_comparison(self):
        rows = [row(i) for i in range(3)]
        frozen = budget_observations(rows)
        self.assertEqual(
            frozen["ceilings"]["interactive-fullscreen"]["shell"]["rss_peak_kib"], 16484
        )
        with tempfile.TemporaryDirectory() as tmp:
            base, run = Path(tmp) / "base", Path(tmp) / "run"
            base.mkdir()
            run.mkdir()
            write_json(base / "active-budgets.json", frozen)
            write_json(run / "metadata.json", {"seconds": 8, "repeats": 3})
            write_json(run / "results.json", rows)
            self.assertEqual(
                compare(base, run, "active-budgets.json")["excursions"], []
            )
            rows[2]["shell"]["cpu_percent_one_core"] = 4
            write_json(run / "results.json", rows)
            self.assertTrue(compare(base, run, "active-budgets.json")["excursions"])
            write_json(run / "metadata.json", {"seconds": 2, "repeats": 3})
            with self.assertRaises(ValueError):
                compare(base, run, "active-budgets.json")
            write_json(run / "metadata.json", {"seconds": 8, "repeats": 3})
            rows[2]["repeat"] = 1
            write_json(run / "results.json", rows)
            with self.assertRaises(ValueError):
                compare(base, run, "active-budgets.json")

    def test_compaction_retains_failures_and_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run"
            path.mkdir()
            write_json(path / "results.json", [row()])
            write_json(
                path / "comparison.json", {"excursions": [["scene", "cpu", 4, 3]]}
            )
            write_json(
                path / "cycles.json",
                [
                    {
                        "cycle": i,
                        "shell": {"rss_kib": 100 + i},
                        "helper": {"rss_kib": 50},
                        **({"inventory": {"touchFilter": False}} if i == 9 else {}),
                    }
                    for i in range(10)
                ],
            )
            result = compact_run(Path(tmp), "run")
            self.assertTrue(result["comparison"]["excursions"])
            self.assertEqual(
                result["cycles"]["rss_kib"]["helper"]["last_five_median"], 50
            )
            self.assertEqual(
                result["cycles"]["inventories"][0]["inventory"]["touchFilter"], False
            )
            self.assertEqual(len(result["files_sha256"]["results.json"]), 64)

    def test_animation_exact_queue_and_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            # Sequence 2 is coalesced, warmup consumes ordinals 1/2, controls
            # consume none. A separate helper PID must not affect this phase.
            (work / "shell.log").write_text(
                "P8Q 50 1 40 40 42\nP8T 55 1 0 42\n"
                "P8Q 60 2 40 40 42\nP8Q 90 3 40 40 42\nP8T 95 3 0 42\n"
                "P8Q 110 4 40 100 42\nP8T 120 4 0 42\n"
                "P8S 140 999 42 4 6 1\nP8S 150 9999 43 9 6 1\n"
            )
            (work / "observer.log").write_text("")
            sample = {"cpu_s": 0, "rss_kib": 100, "drm": {}}
            write_json(
                work / "results.json",
                [
                    {
                        "tag": "normal-0",
                        "helper_pid": 42,
                        "start_us": 100,
                        "end_us": 200,
                        "writes": [1],
                        "views": [],
                        "focus": [],
                        "samples": [
                            {
                                "time_us": n,
                                "shell": sample,
                                "helper": sample,
                                "wob": sample,
                            }
                            for n in (100, 200)
                        ],
                        "events": [["upload", 125, 3], ["paint", 130, 3, 1, None]],
                    }
                ],
            )
            subprocess.run(
                [sys.executable, str(HERE / "animation/analyze.py"), str(work)],
                check=True,
                capture_output=True,
            )
            result = json.loads((work / "summary.json").read_text())[0]
            self.assertEqual(result["mapped_uploads"], [[125, 3, 4]])
            self.assertEqual(result["queue_peak_bytes"], 999)
            self.assertEqual(result["control_enqueues"], 1)
            self.assertEqual(result["helper_submit_to_upload_ms"]["max"], 0.015)


if __name__ == "__main__":
    unittest.main()
