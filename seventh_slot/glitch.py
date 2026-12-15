"""
How a clone glitches into reality, and back out of it.

The idea: digistructing is how this world brings things into being, and Samuel's clones are that
process going wrong. A clone doesn't fade in. It fails to arrive a few times first: it flickers,
it's in slightly the wrong place, it's the wrong shape, it's frozen mid-breath, it half
materialises and is dragged back. Then it snaps into place and is simply there.

Each clone rolls its own mix of those, so six arriving together don't look copy-pasted.

Everything here is done with things confirmed to work on these bodies in the live game:
showing and hiding, writing a position, writing a scale, the body's own clock, and the
digistruct and glow settings built into the player's skin.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Any

import unrealsdk
from unrealsdk.unreal import UObject

type Point = tuple[float, float, float]

# ==================================================================================================
# Tunables

# An arrival has two halves. First the chaos: it fails to arrive, as described above. Then it
# snaps into place and holds still while the digistruct pattern resolves across its body. The
# second half is the one moment the pattern can actually be read, so it's kept clean.
CHAOS_TIME = (0.3, 0.5)  # seconds of chaos; each clone picks its own within this
RESOLVE_TIME = 0.45  # seconds the pattern takes to resolve once it has locked in
DEPART_TIME = 0.3  # seconds a departure takes

# How materialised the body is at each stage, from 0 (nothing but pattern) to 1 (solid).
CHAOS_MATERIALISED = (0.3, 0.7)  # it jumps about inside this range during the chaos
LOCK_MATERIALISED = 0.25  # where it starts from when it locks in, before resolving to 1

REROLL_GAP = (0.03, 0.075)  # seconds between changes while it's unstable: this is the stutter
STUTTER_DISTANCE = (30.0, 140.0)  # how far out of place it can appear, by how stuttery it is
STRETCH_TALL = 1.1  # how much taller than normal it can be pulled, at most
STRETCH_THIN = 0.55  # how much narrower than normal it can be squeezed, at most
FREEZE_CHANCE = 0.45  # how often, while unstable, its body is frozen rather than lurching
LURCH_SPEED = (1.5, 4.0)  # how fast its body moves when it isn't frozen, as a multiple of normal

# The player skin's own settings. The two ends of the amount are the game's own: its effect for
# a player digistructing away switches the pattern on and runs the amount from 5 down to 1.
PARAM_DIGISTRUCT_ON = "p_DigistructToggle"
PARAM_DIGISTRUCT_AMOUNT = "p_DigiStructEnable"
PARAM_DIGISTRUCT_TINTED = "p_ColorStructEnable"
PARAM_DIGISTRUCT_COLOR = "p_DigiStructColor"
PARAM_GLOW_ON = "p_EnablePowerEmissive"
PARAM_GLOW_COLOR = "p_PowerEmissiveColor"
DIGISTRUCT_SOLID = 5.0
DIGISTRUCT_GONE = 1.0

# Blood red. These run well past 1.0 on purpose: the game's own blue is (1.2, 6, 18), and the
# brightness is what makes it glow.
TINT = (18.0, 0.5, 0.3, 1.0)
GLOW = (9.0, 0.3, 0.2, 1.0)
LOCK_FLASH = 0.07  # seconds the body flares when it snaps into place

HALF_HEIGHT = 81.0  # a player body's centre is this far above its feet

# ==================================================================================================
# State


@dataclass
class _Glitch:
    clone: UObject
    spot: Point
    started: float
    duration: float
    leaving: bool = False
    # Which way is "up" for this body: straight up normally, or out from the wall or ceiling
    # it's standing on.
    up: Point = (0.0, 0.0, 1.0)
    # How far through an arrival (0 to 1) the chaos ends and it locks into place.
    lock_point: float = 0.5
    materialised: float = 0.5

    # How much of each ingredient this particular clone gets, 0 to 1.
    stutter: float = field(default_factory=random.random)
    strobe: float = field(default_factory=random.random)
    stretch: float = field(default_factory=random.random)

    # What it looks like right now, re-rolled every few hundredths of a second.
    next_roll: float = 0.0
    visible: bool = False
    offset: Point = (0.0, 0.0, 0.0)
    tall: float = 1.0
    thin: float = 1.0
    clock: float = 1.0
    glowing: bool = False
    locked: bool = False


_active: dict[int, _Glitch] = {}
# Clones that aren't normal size: how many times normal, keyed by address.
_sizes: dict[int, float] = {}
# Which way was "up" for each body the last time it arrived, so its departure matches.
_ups: dict[int, Point] = {}
# Each body's normal scale, looked up the first time it's touched (it isn't exactly 1).
_normal_scales: dict[int, Point] = {}
_failures: dict[str, int] = {}


def _fail(what: str) -> None:
    _failures[what] = _failures.get(what, 0) + 1


def failures() -> dict[str, int]:
    """What the game refused to do since this was last asked. For the log."""
    seen = dict(_failures)
    _failures.clear()
    return seen


def _vec(point: Point) -> Any:
    return unrealsdk.make_struct("Vector", X=point[0], Y=point[1], Z=point[2])


# ==================================================================================================
# The body's skin


def _materials(clone: UObject) -> list[UObject]:
    found = []
    for component in (clone.Mesh, clone.HeadMesh):
        if component is None:
            continue
        found.extend(material for material in component.Materials if material is not None)
    return found


def _set_scalar(clone: UObject, name: str, value: float) -> None:
    for material in _materials(clone):
        try:
            material.SetScalarParameterValue(name, value)
        except Exception:  # noqa: BLE001
            _fail(f"skin setting {name}")


def _set_color(clone: UObject, name: str, color: tuple[float, float, float, float]) -> None:
    struct = unrealsdk.make_struct("LinearColor", R=color[0], G=color[1], B=color[2], A=color[3])
    for material in _materials(clone):
        try:
            material.SetVectorParameterValue(name, struct)
        except Exception:  # noqa: BLE001
            _fail(f"skin setting {name}")


def _set_materialised(clone: UObject, amount: float) -> None:
    """How far into existence the body is: 0 is all digistruct pattern, 1 is solid."""
    amount = max(0.0, min(1.0, amount))
    _set_scalar(clone, PARAM_DIGISTRUCT_ON, 0.0 if amount >= 1.0 else 1.0)
    _set_scalar(
        clone,
        PARAM_DIGISTRUCT_AMOUNT,
        DIGISTRUCT_GONE + (DIGISTRUCT_SOLID - DIGISTRUCT_GONE) * amount,
    )


def _set_glow(clone: UObject, on: bool) -> None:
    _set_scalar(clone, PARAM_GLOW_ON, 1.0 if on else 0.0)


# ==================================================================================================
# Applying a look


def _normal_scale(clone: UObject) -> Point:
    address = clone._get_address()
    known = _normal_scales.get(address)
    if known is None:
        # Taken from the template the body was made from, not from the body itself, so a
        # clone that was left mid-stretch by an earlier run still gets the right answer.
        scale = clone.ObjectArchetype.DrawScale3D
        known = (scale.X, scale.Y, scale.Z)
        _normal_scales[address] = known
    size = _sizes.get(address, 1.0)
    return (known[0] * size, known[1] * size, known[2] * size)


def set_size(clone: UObject, size: float) -> None:
    """
    Makes a clone a giant or a miniature. 1 is normal size.

    This becomes the size it settles at: the glitch stretches and squashes around it.
    """
    address = clone._get_address()
    if size == 1.0:
        _sizes.pop(address, None)
    else:
        _sizes[address] = size


def relocate(clone: UObject, spot: Point, up: Point = (0.0, 0.0, 1.0)) -> None:
    """
    A clone has been moved (swapped places with Samuel): its glitch, if one is running, now
    plays out at the new spot, standing the new way up, instead of dragging it back.
    """
    address = clone._get_address()
    _ups[address] = up
    glitch = _active.get(address)
    if glitch is not None:
        glitch.spot = spot
        glitch.up = up


def is_arriving(clone: UObject) -> bool:
    """Whether a clone is still glitching in, and so shouldn't be doing anything yet."""
    glitch = _active.get(clone._get_address())
    return glitch is not None and not glitch.leaving


def _apply(glitch: _Glitch) -> None:
    clone = glitch.clone
    normal = _normal_scale(clone)
    try:
        clone.SetHidden(not glitch.visible)
    except Exception:  # noqa: BLE001
        _fail("show/hide")
    try:
        # Stretching happens about the body's middle, so move it along its own "up" to keep
        # its feet planted on whatever it's standing on.
        lift = HALF_HEIGHT * (glitch.tall - 1.0)
        clone.Location = _vec(
            (
                glitch.spot[0] + glitch.offset[0] + glitch.up[0] * lift,
                glitch.spot[1] + glitch.offset[1] + glitch.up[1] * lift,
                glitch.spot[2] + glitch.offset[2] + glitch.up[2] * lift,
            ),
        )
        clone.DrawScale3D = _vec(
            (normal[0] * glitch.thin, normal[1] * glitch.thin, normal[2] * glitch.tall),
        )
        clone.ForceUpdateComponents(False, False)
    except Exception:  # noqa: BLE001
        _fail("move/scale")


# ==================================================================================================
# The recipes


def _reroll_arrival(glitch: _Glitch, unstable: float) -> None:
    """Picks a new wrong way for an arriving clone to look. `unstable` runs from 1 down to 0."""
    # Flicker: mostly gone at first, mostly there by the end. Strobe-heavy clones cut out more.
    glitch.visible = random.random() > unstable * (0.35 + 0.5 * glitch.strobe)

    # Out of place: snapped to a different nearby spot each time, closing in on the real one.
    reach = STUTTER_DISTANCE[0] + (STUTTER_DISTANCE[1] - STUTTER_DISTANCE[0]) * glitch.stutter
    reach *= unstable * random.uniform(0.3, 1.0)
    around = random.uniform(0.0, math.tau)
    glitch.offset = (
        math.cos(around) * reach,
        math.sin(around) * reach,
        random.uniform(-12.0, 12.0) * unstable,
    )

    # The wrong shape: pulled tall and thin, sometimes squashed.
    pull = unstable * glitch.stretch
    glitch.tall = 1.0 + pull * random.uniform(-0.25, STRETCH_TALL)
    glitch.thin = 1.0 - pull * random.uniform(0.0, STRETCH_THIN) if glitch.tall > 1.0 else 1.0

    # Its body either frozen solid or lurching forward at speed.
    if random.random() < FREEZE_CHANCE * unstable:
        glitch.clock = 0.03
    else:
        glitch.clock = 1.0 + (random.uniform(*LURCH_SPEED) - 1.0) * unstable

    glitch.glowing = random.random() < 0.5 * unstable

    # How much of it is there jumps about too: this is the pattern crawling over the body, and
    # the "rewind" of it getting somewhere and being dragged back.
    glitch.materialised = random.uniform(*CHAOS_MATERIALISED)


def _step_arrival(glitch: _Glitch, now: float) -> bool:
    """Moves an arrival along. Returns True once it's finished."""
    progress = (now - glitch.started) / glitch.duration
    if progress >= 1.0:
        return True

    if progress < glitch.lock_point:
        unstable = (1.0 - progress / glitch.lock_point) ** 0.8
        if now >= glitch.next_roll:
            _reroll_arrival(glitch, unstable)
            glitch.next_roll = now + random.uniform(*REROLL_GAP)
    else:
        if not glitch.locked:
            # The snap: exactly in place, with a flare.
            glitch.locked = True
            glitch.offset = (0.0, 0.0, 0.0)
            glitch.clock = 1.0
        since_lock = (progress - glitch.lock_point) * glitch.duration
        resolve = (progress - glitch.lock_point) / (1.0 - glitch.lock_point)
        # It lands slightly squat and springs back to its proper shape, quickly, so that it's
        # standing still for most of the resolve.
        spring = max(0.0, 1.0 - resolve / 0.3)
        glitch.tall = 1.0 - 0.09 * spring
        glitch.thin = 1.0 + 0.07 * spring
        glitch.glowing = since_lock < LOCK_FLASH
        glitch.visible = True
        # The pattern resolves across the body: fast at first, easing out as it finishes.
        eased = 1.0 - (1.0 - resolve) ** 2
        glitch.materialised = LOCK_MATERIALISED + (1.0 - LOCK_MATERIALISED) * eased

    _set_materialised(glitch.clone, min(glitch.materialised, 0.98))
    _set_glow(glitch.clone, glitch.glowing)
    _apply(glitch)
    return False


def _step_departure(glitch: _Glitch, now: float) -> bool:
    """Moves a departure along: it collapses to a thin vertical line and cuts out."""
    progress = (now - glitch.started) / glitch.duration
    if progress >= 1.0:
        return True

    if now >= glitch.next_roll:
        glitch.visible = random.random() > progress * (0.5 + 0.4 * glitch.strobe)
        glitch.glowing = random.random() < 0.6
        glitch.next_roll = now + random.uniform(*REROLL_GAP)
    glitch.tall = 1.0 + 1.4 * progress * progress
    glitch.thin = max(0.05, 1.0 - 0.95 * progress)
    glitch.clock = 0.03

    _set_materialised(glitch.clone, 1.0 - progress)
    _set_glow(glitch.clone, glitch.glowing)
    _apply(glitch)
    return False


# ==================================================================================================
# What the skill calls


def prepare(clone: UObject) -> None:
    """Gets a hidden clone ready to arrive: tinted, and not yet materialised at all."""
    _set_scalar(clone, PARAM_DIGISTRUCT_TINTED, 1.0)
    _set_color(clone, PARAM_DIGISTRUCT_COLOR, TINT)
    _set_color(clone, PARAM_GLOW_COLOR, GLOW)
    _set_glow(clone, False)
    _set_materialised(clone, 0.0)


def begin_arrival(clone: UObject, spot: Point, up: Point = (0.0, 0.0, 1.0)) -> None:
    """
    Starts a clone glitching in at a spot. It should be hidden and already placed there.

    Args:
        clone: The clone.
        spot: Where its centre belongs.
        up: Which way is up for it, for a clone standing on a wall or ceiling.
    """
    chaos = random.uniform(*CHAOS_TIME)
    address = clone._get_address()
    _ups[address] = up
    _active[address] = _Glitch(
        clone=clone,
        spot=spot,
        started=time.monotonic(),
        duration=chaos + RESOLVE_TIME,
        up=up,
        lock_point=chaos / (chaos + RESOLVE_TIME),
    )


def begin_departure(clone: UObject) -> None:
    """Starts a clone glitching out from wherever it's standing."""
    address = clone._get_address()
    current = _active.get(address)
    location = clone.Location
    spot = current.spot if current is not None else (location.X, location.Y, location.Z)
    _active[address] = _Glitch(
        clone=clone,
        spot=spot,
        started=time.monotonic(),
        duration=DEPART_TIME,
        leaving=True,
        visible=True,
        up=_ups.get(address, (0.0, 0.0, 1.0)),
    )


def settle(clone: UObject, visible: bool = True) -> None:
    """Puts a clone straight into its normal, solid, properly-shaped state."""
    address = clone._get_address()
    _echo_hidden.discard(address)
    glitch = _active.pop(address, None)
    spot = glitch.spot if glitch is not None else None
    normal = _normal_scale(clone)
    try:
        if spot is not None:
            clone.Location = _vec(spot)
        clone.DrawScale3D = _vec(normal)
        clone.ForceUpdateComponents(False, False)
        clone.SetHidden(not visible)
    except Exception:  # noqa: BLE001
        _fail("settle")
    _set_materialised(clone, 1.0)
    _set_glow(clone, False)


def update() -> None:
    """Moves every glitching clone along by one frame. Call once a frame."""
    now = time.monotonic()
    for address, glitch in list(_active.items()):
        try:
            if glitch.leaving:
                done = _step_departure(glitch, now)
            else:
                done = _step_arrival(glitch, now)
        except Exception:  # noqa: BLE001
            _fail("glitch step")
            done = True
        if done:
            # An arrival ends solid and visible; a departure ends gone.
            settle(glitch.clone, visible=not glitch.leaving)
            _active.pop(address, None)


# A lingering clone (Superposition) is an echo, not a body: half pattern, thinning as its time
# runs out, and cutting out now and then near the end.
ECHO_START = 0.7  # how materialised it is when the linger begins
ECHO_END = 0.3  # ... and just before it glitches out
ECHO_FLICKER_FROM = 0.6  # how far through the linger the flicker starts
ECHO_FLICKER = 0.25  # at most this share of frames hidden, by the very end


def echo(clone: UObject, fade: float) -> None:
    """
    Shows a lingering clone as an echo. `fade` runs from 0 (the linger just began) to 1 (about
    to glitch out). Leaves alone any clone still glitching in or out.
    """
    if clone._get_address() in _active:
        return
    fade = max(0.0, min(1.0, fade))
    _set_materialised(clone, ECHO_START + (ECHO_END - ECHO_START) * fade)
    flicker = max(0.0, (fade - ECHO_FLICKER_FROM) / (1.0 - ECHO_FLICKER_FROM)) * ECHO_FLICKER
    # Only ever shows again what the flicker itself hid: a clone hidden for any other reason
    # (out of the camera after a jump) stays hidden.
    address = clone._get_address()
    try:
        if random.random() < flicker:
            if not clone.bHidden:
                clone.SetHidden(True)
                _echo_hidden.add(address)
        elif address in _echo_hidden:
            _echo_hidden.discard(address)
            clone.SetHidden(False)
    except Exception:  # noqa: BLE001
        _fail("show/hide")


_echo_hidden: set[int] = set()


def settle_arrivals() -> None:
    """Finishes any arrival still in progress at once. Departures are left to play out."""
    for glitch in list(_active.values()):
        if not glitch.leaving:
            settle(glitch.clone)


def is_leaving(clone: UObject) -> bool:
    glitch = _active.get(clone._get_address())
    return glitch is not None and glitch.leaving


def clock(clone: UObject) -> float:
    """How fast a clone's own body should be running right now, as a multiple of normal."""
    glitch = _active.get(clone._get_address())
    return glitch.clock if glitch is not None else 1.0
