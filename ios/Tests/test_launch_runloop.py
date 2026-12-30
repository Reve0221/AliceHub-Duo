"""Regression check ensuring iOS engine launch never runs inside DispatchQueue.main."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
GAME_LIBRARY = ROOT / "ios/App/GameLibrary.swift"


class LaunchRunLoopChecks(unittest.TestCase):
    def test_engine_launch_uses_runloop_timer_not_gcd_main_queue(self):
        source = GAME_LIBRARY.read_text(encoding="utf-8")
        marker = "SaveSyncSession.begin(game: saveName"
        start = source.index(marker)
        end = source.index("xsystem4_main(", start)
        snippet = source[start:end]

        self.assertNotRegex(
            snippet,
            r"DispatchQueue\.main\.async(?:After)?\s*\(",
            "Blocking engine entry must not run inside DispatchQueue.main; "
            "it deadlocks GCD's serial main queue while SDL pumps CFRunLoop.",
        )
        uses_runloop_timer = bool(
            re.search(r"Timer\.scheduledTimer\s*\(", snippet)
            or (
                re.search(r"\bTimer\s*\(\s*timeInterval:", snippet)
                and re.search(r"RunLoop\.main\.add\(", source[end:end + 2500])
            )
        )
        self.assertTrue(
            uses_runloop_timer,
            "Expected iOS engine launch to schedule via Timer on RunLoop.main.",
        )


if __name__ == "__main__":
    unittest.main()
