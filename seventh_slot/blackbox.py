"""
The black box: a short running log of what the mod is doing, written straight to disk line by
line, so that after a crash we can see the last things it did.

The SDK's own log is wiped when the game starts again, and the game's log only reaches disk
every 8 KB, so neither survives a crash well. This one is kept in logs/blackbox.log; on each
launch the last session's is kept as logs/blackbox.prev.log. It never grows past MAX_LINES (it
starts over, keeping the newest half). Nothing here touches the game.
"""

from __future__ import annotations

import os
import time

ENABLED = True
MAX_LINES = 4000
FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
PATH = os.path.join(FOLDER, "blackbox.log")
PREV = os.path.join(FOLDER, "blackbox.prev.log")

_lines = 0
_started = False
_last: dict[str, float] = {}


def _start() -> None:
    global _started  # noqa: PLW0603
    _started = True
    try:
        os.makedirs(FOLDER, exist_ok=True)
        if os.path.exists(PATH):
            os.replace(PATH, PREV)
        with open(PATH, "w", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} session start\n")
    except OSError:
        pass


def note(event: str, every: float = 0.0) -> None:
    """Writes one line. With `every`, the same event is written at most once per that many seconds."""
    global _lines  # noqa: PLW0603
    if not ENABLED:
        return
    if not _started:
        _start()
    if every:
        now = time.monotonic()
        if now - _last.get(event, -1e9) < every:
            return
        _last[event] = now
    try:
        if _lines >= MAX_LINES:
            with open(PATH, encoding="utf-8") as f:
                keep = f.readlines()[-MAX_LINES // 2:]
            with open(PATH, "w", encoding="utf-8") as f:
                f.writelines(keep)
            _lines = len(keep)
        with open(PATH, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} {event}\n")
            f.flush()
        _lines += 1
    except OSError:
        pass


# ---- hang watch -----------------------------------------------------------------------------
# While Reverie runs, if a frame doesn't come back within HANG_AFTER seconds, Python writes where
# it was stuck to logs/hang_trace.log (added 2026-12-13 for the Uranus turret freeze).
HANG_AFTER = 4.0
_hang_file = None


def hang_arm() -> None:
    global _hang_file  # noqa: PLW0603
    if not ENABLED:
        return
    try:
        import faulthandler  # noqa: PLC0415

        if _hang_file is None:
            _hang_file = open(os.path.join(FOLDER, "hang_trace.log"), "a", encoding="utf-8")  # noqa: SIM115
            _hang_file.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} session ===\n")
            _hang_file.flush()
        faulthandler.dump_traceback_later(HANG_AFTER, repeat=False, file=_hang_file, exit=False)
    except Exception:  # noqa: BLE001
        pass


def hang_disarm() -> None:
    try:
        import faulthandler  # noqa: PLC0415

        faulthandler.cancel_dump_traceback_later()
    except Exception:  # noqa: BLE001
        pass
