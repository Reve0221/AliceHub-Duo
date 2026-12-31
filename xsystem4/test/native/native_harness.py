"""Paths and link options shared by the native tests.

DEV_ROOT holds real game files and host builds that a few tests also check when they are there
($ALICEHUB_DEV_ROOT, by default the maintainers' directory). CI has none of it and runs without
access to /root, where merely testing for a file raises PermissionError.

Every new game flag or helper used to break the link of each harness that includes the file using it,
even when the tested code never reaches it. LINK_STUBS keeps those harnesses building:

* every `extern bool game_...` flag declared in xsystem4.h gets a weak `false` definition, which a
  harness overrides by defining the flag itself;
* other missing symbols are resolved lazily: only calling one fails, and the loader then names it
  ("symbol lookup error: ... undefined symbol: foo"), so a stub is needed only for what really runs.
"""
import atexit
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEV_ROOT = Path(os.environ.get("ALICEHUB_DEV_ROOT", "/root/Rance10_CN"))
if not os.access(DEV_ROOT, os.R_OK | os.X_OK):
    DEV_ROOT = Path(os.devnull, "no-dev-root")


def _write_game_flags() -> Path:
    header = (ROOT / "include/xsystem4.h").read_text(encoding="utf-8")
    flags = re.findall(r"^extern bool (game_\w+);", header, re.MULTILINE)
    assert flags, "no game flags found in xsystem4.h"
    directory = Path(tempfile.mkdtemp(prefix="native_harness_"))
    atexit.register(shutil.rmtree, directory, ignore_errors=True)
    path = directory / "game_flags.c"
    path.write_text(
        "#include <stdbool.h>\n"
        + "".join(f"extern bool {flag};\n__attribute__((weak)) bool {flag};\n" for flag in flags),
        encoding="utf-8",
    )
    return path


GAME_FLAGS_C = _write_game_flags()
LINK_STUBS = [str(GAME_FLAGS_C)]
if sys.platform.startswith("linux"):
    LINK_STUBS += ["-Wl,--unresolved-symbols=ignore-all", "-Wl,-z,lazy", "-rdynamic"]


def link_stubs(flags=()) -> list[str]:
    """LINK_STUBS, or just the game flags for a harness whose own flags drop unused functions.

    -rdynamic would keep those functions, and with them references that no longer have a target.
    """
    return [str(GAME_FLAGS_C)] if "-Wl,--gc-sections" in (flags or ()) else LINK_STUBS
