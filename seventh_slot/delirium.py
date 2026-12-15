"""
Delirium: how far reality has slipped. The Jealousy tree's own stack.

It's a level from 0 to 1, never shown to the player: they feel it in how strange things get, and it
rests higher as Samuel levels up (see floor()). The number of clones is fixed
(all his skills allow); Presence colours everything else. It never restricts where they may
appear: the good spots are always possible. What it adds is the impossible on top, which the
skill asks this module about:

- how many clones,
- whether a kill leaves an echo (a new clone where the enemy died),
- whether a clone arrives the wrong size,
- whether there's a finisher.

It rises each time the skill is used and each time a target dies during it, holds for a few
seconds, and then drains away. A long fight ends in chaos; a quick skirmish stays small.

Nothing here touches the game. It's bookkeeping, kept apart so the numbers are easy to find.
"""

from __future__ import annotations

import random
import time

MAX_CLONES = 13  # the most clones a use of the skill can bring, at 100% (Fibonacci; 21 stuttered)
# Hidden, and tied to his level: the floor it drains back to (and starts at) climbs from FLOOR_LOW at
# level 1 to FLOOR_HIGH at TOP_LEVEL. Fights still push it above that for a while.
FLOOR_LOW = 0.146  # phi^-4: early on he's mostly alone
FLOOR_HIGH = 0.618  # phi^-1: at the top, about 8 of 13 clones come even on a quiet use
TOP_LEVEL = 72  # BL2's level cap with both level packs
LEVEL_CHECK = 1.0  # seconds between looks at his level

GAIN_PER_USE = 0.12
GAIN_PER_KILL = 0.08
HOLD = 8.0  # seconds after the last gain before it starts to drain
DRAIN = 0.015  # how much it loses per second once it's draining (was 0.03)

MAX_ECHOES = 4  # per use of the skill

# Wrong sizes: at 100%, this share of clones arrive giant or tiny.
ODD_SIZE_SHARE = 0.3
GIANT = (1.6, 2.3)
TINY = (0.5, 0.7)

FINISHER_AT = 0.99

_level: float | None = None  # None until first read: it starts at the floor
_last_gain = time.monotonic()
_last_checked = time.monotonic()
_floor = FLOOR_LOW
_floor_checked = 0.0


def floor() -> float:
    """Where Presence rests: higher the higher Samuel's character level."""
    global _floor, _floor_checked  # noqa: PLW0603
    now = time.monotonic()
    if now - _floor_checked >= LEVEL_CHECK:
        _floor_checked = now
        try:
            from mods_base import get_pc  # noqa: PLC0415

            exp = int(get_pc().PlayerReplicationInfo.ExpLevel)
            share = max(0.0, min(1.0, (exp - 1) / (TOP_LEVEL - 1)))
            _floor = FLOOR_LOW + (FLOOR_HIGH - FLOOR_LOW) * share
        except Exception:  # noqa: BLE001
            pass  # menus, loading: keep the last one
    return _floor


def level() -> float:
    """The current level, from 0 to 1, after any draining that's due."""
    global _level, _last_checked  # noqa: PLW0603
    now = time.monotonic()
    rest = floor()
    if _level is None:
        _level = rest
    draining_since = max(_last_checked, _last_gain + HOLD)
    if now > draining_since:
        _level = _level - DRAIN * (now - draining_since)
    _level = max(rest, _level)  # also lifts it straight away on a level up
    _last_checked = now
    return _level


def add(amount: float) -> None:
    """Raises it, and restarts the hold before it drains."""
    global _level, _last_gain  # noqa: PLW0603
    _level = min(1.0, level() + amount)
    _last_gain = time.monotonic()


def ceiling() -> int:
    """The most clones Samuel can have, from his Jealousy points (all 13 if he's not on his tree)."""
    from . import skills
    return min(MAX_CLONES, skills.grade("Second Self") + skills.grade("Multitudes") + 3 * skills.grade("All of Me"))


def phantom() -> bool:
    """No points in Second Self: the one clone is only a hallucination, a figure that never fires."""
    return ceiling() == 0


def clone_count() -> int:
    """How many clones a use of the skill brings: a fixed number, all his skills allow (Presence doesn't change it)."""
    return max(1, ceiling())  # with no points it's the one hallucination


ECHO_STEP = 0.12  # Echoes: chance per point that a kill leaves a clone behind


def echo_chance() -> float:
    """How likely a kill is to leave an echo, from 0 to 1: 12% per point in Echoes."""
    from . import skills
    return max(0.0, min(1.0, ECHO_STEP * skills.grade("Echoes")))


def odd_size() -> float:
    """The size a new clone should be, as a multiple of normal. Usually 1."""
    if random.random() >= ODD_SIZE_SHARE * level():
        return 1.0
    return random.uniform(*GIANT) if random.random() < 0.6 else random.uniform(*TINY)


def finisher() -> bool:
    """Whether the clones should all fire one last shot together."""
    return level() >= FINISHER_AT
