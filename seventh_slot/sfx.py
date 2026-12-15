"""
Fan the Hammer's sound.

The game's own sound system can only play sounds that shipped with it, so this plays a
sound file straight through Windows instead. That works from inside the game, but it skips
the game's volume settings, so it has its own (settings.VOLUME), and the whole sequence is a
single file, timed to the skill, that starts on the button press. The files are made by
tools/make_fth_sound.py, one per class mod palette.
"""

from __future__ import annotations

import os
import traceback

from unrealsdk import logging

try:
    import winsound
except ImportError:  # not on Windows
    winsound = None  # type: ignore[assignment]

ENABLED = True
# One sound for every palette: the game's fast travel close, pitched down, slowed and
# given sub hits (see tools/extract_ak.py). None goes back to the per-palette files.
CHAIN_SOUND = "drop_mix.wav"  # a chained link skips the intro: just the drop
SOUND = "sequence.wav"  # the intro, then the drop (tools/make_intro.py, tools/make_drop.py)
# Variations on it, each with one of the singularity charge-ups over the start (made by
# tools/make_fth_mixes.py). One is picked at random each use, never the same twice running.
MIXES = None  # random variations: off (2026-11-19)
_last_mix = ""


def _pick() -> str | None:
    """A random variation, or None if there are none."""
    import glob
    import random

    global _last_mix  # noqa: PLW0603
    choices = sorted(glob.glob(os.path.join(FOLDER, MIXES))) if MIXES else []
    if not choices:
        return None
    pool = [c for c in choices if c != _last_mix] or choices
    _last_mix = random.choice(pool)
    return _last_mix
FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sounds")
FALLBACK = "blood"  # used when a palette has no file of its own


def _volume() -> int:
    """The player's Reverie volume, as MCI wants it (0 to 1000)."""
    try:
        from . import settings  # noqa: PLC0415

        return round(settings.volume() * 1000)
    except Exception:  # noqa: BLE001
        return 1000


_open: dict[str, str] = {}  # alias -> file it has open


def _play_mci(alias: str, path: str) -> bool:
    """Plays a file through MCI at the player's volume. False if MCI couldn't."""
    try:
        if _open.get(alias) != path:
            _mci(f"close {alias}")
            # mpegvideo, not waveaudio: only it can set its own volume (without touching the game's).
            if _mci(f'open "{path}" type mpegvideo alias {alias}') != 0:
                _open.pop(alias, None)
                return False
            _open[alias] = path
        _mci(f"setaudio {alias} volume to {_volume()}")
        return _mci(f"play {alias} from 0") == 0
    except Exception:  # noqa: BLE001
        return False


def play(palette_name: str, skip_intro: bool = False) -> None:
    """Starts the sequence for a palette. Returns at once; the sound plays on by itself."""
    if not ENABLED or _volume() <= 0:
        return
    path = _pick() or os.path.join(FOLDER, SOUND or f"fth_{palette_name}.wav")
    if skip_intro and CHAIN_SOUND and os.path.exists(os.path.join(FOLDER, CHAIN_SOUND)):
        path = os.path.join(FOLDER, CHAIN_SOUND)  # a chained link: straight to the drop
    if not os.path.exists(path):
        path = os.path.join(FOLDER, f"fth_{FALLBACK}.wav")
    if not os.path.exists(path):
        return
    stop()
    if _play_mci("sj_seq", path):
        return
    if winsound is None:
        return
    try:  # the old way: full volume, but at least it plays
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] sound failed:\n" + traceback.format_exc())


def stop() -> None:
    """Stops whatever is playing."""
    try:
        _mci("stop sj_seq")
    except Exception:  # noqa: BLE001
        pass
    if winsound is None:
        return
    try:
        winsound.PlaySound(None, 0)
    except Exception:  # noqa: BLE001
        pass


# The jump: the hologram hum and a broken fast travel hit, mixed (sounds/jump.wav). Played
# through Windows' older media interface, which can sound alongside the skill's own sound.
JUMP_SOUND = "holo_hum_sub.wav"  # the hologram hum with a quick warping sub under it
# Deeper in a chain the jump sounds more strained (tools/make_jump_strain.py): link 1 clean,
# up to link 4 and on breaking.
JUMP_STRAIN = "jump_strain_{}.wav"
JUMP_STRAIN_TOP = 4


def _mci(command: str) -> int:
    import ctypes

    return ctypes.windll.winmm.mciSendStringW(command, None, 0, None)


def play_jump(link: int = 1) -> None:
    """Plays the jump sound over whatever else is playing."""
    if not ENABLED or not JUMP_SOUND:
        return
    path = os.path.join(FOLDER, JUMP_SOUND)
    if JUMP_STRAIN:
        strained = os.path.join(FOLDER, JUMP_STRAIN.format(max(1, min(JUMP_STRAIN_TOP, link))))
        if os.path.exists(strained):
            path = strained
    if not os.path.exists(path):
        return
    if _volume() <= 0:
        return
    if not _play_mci("sj_jump", path):
        logging.warning("[Fan the Hammer] the jump sound couldn't play")
