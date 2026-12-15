"""
Samuel's action skill icon.

The game's action skill icons are tiny Flash movies showing one picture each; Samuel's was
borrowed from Axton, the turret. This loads our own picture from assets/SJ_Icons.upk (made
by tools/build_icon_package.py), makes a copy of Axton's icon movie that shows it instead,
and gives that to Samuel. Axton's own icon is left alone.

The HUD reads the icon when it's built, on a map load, so a change shows from the next one.
"""

from __future__ import annotations

import os
import struct
import traceback
import zlib
from typing import Any

import unrealsdk
from unrealsdk import logging

KEEP_ALIVE = 0x4000
PACKAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "SJ_Icons.upk")
PACKAGE = "SJ_Icons"
TEXTURE = "AA-Samuel_I1"
MOVIE = "AA-Samuel"
TEMPLATE = "UI_HUD_AAIcons.AA-Commando"
OLD_IMAGE = b"AA-Commando_I1.tga"
NEW_IMAGE = TEXTURE.encode() + b".tga"
# The animated icon: its frames, and the movie that plays them (both made by
# tools/build_icon_package.py). If either is missing, the still icon is used.
ANIMATED = True
FRAMES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "SJ_IconFrames.upk")
FRAMES_PACKAGE = "SJ_IconFrames"
FRAME = "AA-Samuel_F{:02d}"
ANIMATED_MOVIE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "AA-Samuel.gfx")
ANIMATED_MOVIE = "AA-SamuelAnimated"
# The in-use icon: faster and wilder, shown while the skill is running.
ACTIVE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "SJ_IconActive.upk")
ACTIVE_PACKAGE = "SJ_IconActive"
ACTIVE_FRAME = "AA-SamuelActive_F{:02d}"
ACTIVE_MOVIE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "AA-SamuelActive.gfx")
ACTIVE_MOVIE = "AA-SamuelActive"

_done = False
_failed = False


def _find(cls: str, path: str) -> Any:
    try:
        return unrealsdk.find_object(cls, path)
    except Exception:  # noqa: BLE001
        return None


def _retarget(raw: bytes) -> bytes:
    """Axton's icon movie, changed to ask for our picture instead of the turret."""
    signature, version = raw[:3], raw[3]
    body = bytearray(zlib.decompress(raw[8:]) if signature == b"CFX" else raw[8:])
    # Skip the movie header to the first tag.
    bits = body[0] >> 3
    pos = (5 + 4 * bits + 7) // 8 + 4
    while pos < len(body):
        code_len = struct.unpack_from("<H", body, pos)[0]
        code, length = code_len >> 6, code_len & 0x3F
        head = 2
        if length == 0x3F:
            length = struct.unpack_from("<I", body, pos + 2)[0]
            head = 6
        start = pos + head
        if code == 1009:  # the picture it shows, by file name
            tag = bytes(body[start:start + length])
            at = tag.find(bytes([len(OLD_IMAGE)]) + OLD_IMAGE)
            if at < 0:
                raise ValueError("couldn't find the picture's name in the icon movie")
            new_tag = tag[:at] + bytes([len(NEW_IMAGE)]) + NEW_IMAGE + tag[at + 1 + len(OLD_IMAGE):]
            if len(new_tag) >= 0x3F:
                header = struct.pack("<HI", (code << 6) | 0x3F, len(new_tag))
            else:
                header = struct.pack("<H", (code << 6) | len(new_tag))
            body[pos:start + length] = header + new_tag
            break
        if code == 0:
            raise ValueError("the icon movie has no picture tag")
        pos = start + length
    total = len(body) + 8
    return signature + bytes([version]) + struct.pack("<I", total) + (
        zlib.compress(bytes(body)) if signature == b"CFX" else bytes(body)
    )


def _animated(template: Any, frames_file: str, package_name: str, frame: str,
              movie_file: str, movie_name: str) -> Any:
    """An animated icon movie and its frames, made once. None if its files aren't there."""
    if not (ANIMATED and os.path.exists(frames_file) and os.path.exists(movie_file)):
        return None
    movie = _find("SwfMovie", f"{package_name}.{movie_name}")
    if movie is not None:
        return movie
    if _find("Texture2D", f"{package_name}.{frame.format(0)}") is None:
        package = unrealsdk.load_package(frames_file)
        package.ObjectFlags |= KEEP_ALIVE
    frames = []
    while True:
        texture = _find("Texture2D", f"{package_name}.{frame.format(len(frames))}")
        if texture is None:
            break
        texture.ObjectFlags |= KEEP_ALIVE
        frames.append(texture)
    if not frames:
        return None
    package = _find("Package", package_name)
    movie = unrealsdk.construct_object("SwfMovie", package, movie_name, KEEP_ALIVE, template)
    with open(movie_file, "rb") as file:
        movie.RawData = list(file.read())
    # In the same order as the pictures are named in the movie.
    movie.References = frames
    logging.info(f"[Seventh Slot] animated icon {movie_name}: {len(frames)} frames")
    return movie


_ready: Any = None  # the icon while the skill is ready
_active: Any = None  # the icon while it's in use
_name_id: Any = None
_showing_active = False


# The other states, each made by tools/build_icon_package.py as assets/SJ_Icon<Name>.upk
# holding AA-Samuel<Name>_F00.. and the movie assets/AA-Samuel<Name>.gfx.
#   recharge  dim, its colour filling back up over the cooldown (plays once)
#   chain1-3  ready again mid-chain, the iris going redder each link (loops)
#   impact    the marked target died: a flash and a red shockwave (plays once)
EXTRA_STATES = {"recharge": "RechargePlain", "chain1": "Chain1", "chain2": "Chain2", "chain3": "Chain3", "impact": "Impact"}
_movies: dict[str, Any] = {}
_state = "ready"


def state() -> str:
    """Which icon the HUD is showing."""
    return _state


def set_state(name: str, again: bool = False) -> None:
    """
    Shows one of the icons on the HUD, straight away. Unknown or missing ones fall back to
    the ready icon. With `again`, a one-shot icon already showing is started over.
    """
    global _state  # noqa: PLW0603
    if (name == _state and not again) or _name_id is None or _ready is None:
        return
    movie = _active if name == "active" else _movies.get(name)
    _state = name
    try:
        _name_id.GFxActionSkillPortrait = movie or _ready
        from mods_base import get_pc

        pc = get_pc()
        hud = pc.myHUD.HUDMovie if pc is not None and pc.myHUD is not None else None
        if hud is not None:
            hud.UpdateActionSkillPortrait()
    except Exception:  # noqa: BLE001
        logging.error("[Seventh Slot] switching the icon failed:\n" + traceback.format_exc())


def set_active(on: bool) -> None:
    """Switches between the ready icon and the in-use one."""
    set_state("active" if on else "ready")


def apply(name_id: Any) -> bool:
    """Gives Samuel his own icon. Safe to call often: it only does the work once."""
    global _done, _failed  # noqa: PLW0603
    if _done or _failed or name_id is None:
        return _done
    template = _find("SwfMovie", TEMPLATE)
    if template is None:
        return False  # Axton's icon isn't loaded yet; try again later
    try:
        texture = _find("Texture2D", f"{PACKAGE}.{TEXTURE}")
        if texture is None:
            if not os.path.exists(PACKAGE_FILE):
                _failed = True
                return False
            package = unrealsdk.load_package(PACKAGE_FILE)
            package.ObjectFlags |= KEEP_ALIVE
            texture = _find("Texture2D", f"{PACKAGE}.{TEXTURE}")
            if texture is None:
                raise ValueError(f"{PACKAGE}.{TEXTURE} wasn't in the package")
        texture.ObjectFlags |= KEEP_ALIVE
        movie = _find("SwfMovie", f"{PACKAGE}.{MOVIE}")
        if movie is None:
            package = _find("Package", PACKAGE)
            movie = unrealsdk.construct_object("SwfMovie", package, MOVIE, KEEP_ALIVE, template)
            movie.RawData = list(_retarget(bytes(template.RawData)))
            movie.References = [texture]
        global _ready, _active, _name_id  # noqa: PLW0603
        try:
            animated = _animated(template, FRAMES_FILE, FRAMES_PACKAGE, FRAME, ANIMATED_MOVIE_FILE, ANIMATED_MOVIE)
            _active = _animated(template, ACTIVE_FILE, ACTIVE_PACKAGE, ACTIVE_FRAME, ACTIVE_MOVIE_FILE, ACTIVE_MOVIE)
            here = os.path.dirname(os.path.abspath(__file__))
            for key, name in EXTRA_STATES.items():
                try:
                    _movies[key] = _animated(
                        template, os.path.join(here, "assets", f"SJ_Icon{name}.upk"), f"SJ_Icon{name}",
                        f"AA-Samuel{name}_F{{:02d}}", os.path.join(here, "assets", f"AA-Samuel{name}.gfx"),
                        f"AA-Samuel{name}",
                    )
                except Exception:  # noqa: BLE001
                    logging.error(f"[Seventh Slot] icon state {key} failed:\n" + traceback.format_exc())
            # The half cooldown: the recharge pictures in a faster movie.
            recharge = _movies.get("recharge")
            half_file = os.path.join(here, "assets", "AA-SamuelRechargeHalf.gfx")
            if recharge is not None and os.path.exists(half_file):
                half = _find("SwfMovie", f"{recharge.Outer.Name}.AA-SamuelRechargeHalf")
                if half is None:
                    half = unrealsdk.construct_object(
                        "SwfMovie", recharge.Outer, "AA-SamuelRechargeHalf", KEEP_ALIVE, template,
                    )
                    with open(half_file, "rb") as file:
                        half.RawData = list(file.read())
                    half.References = list(recharge.References)
                _movies["recharge_half"] = half
        except Exception:  # noqa: BLE001
            animated = None
            logging.error("[Seventh Slot] animated icon failed, using the still one:\n" + traceback.format_exc())
        chosen = animated or movie
        _ready, _name_id = chosen, name_id
        name_id.GFxActionSkillPortrait = chosen
        _done = True
        logging.info(f"[Seventh Slot] action skill icon set to {chosen._path_name()}")
    except Exception:  # noqa: BLE001
        _failed = True
        logging.error("[Seventh Slot] action skill icon failed:\n" + traceback.format_exc())
    return _done
