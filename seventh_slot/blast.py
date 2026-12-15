"""
The drop's blast: the aura bursting out of Samuel and hitting the world.

  The wave   rays go out from Samuel on a golden-angle spiral; when the blast front reaches
             each piece of scenery a ray landed on, the piece flashes in the class mod's
             colour, so the boom is seen tearing outward through the world, near things first.
  The shove  a blast of force out from Samuel, no damage: loose props, bodies and dropped
             loot are knocked away from him (in slow-mo, as the world is).

The lens slam that goes with it lives in warp.py (LENS_SLAM).
"""

from __future__ import annotations

import math
import sys
import time
from typing import Any

import unrealsdk
from mods_base import get_pc
from unrealsdk import logging
from unrealsdk.unreal import WeakPointer

from . import palette

ENABLED = False  # the scenery flashes came out as flat red slabs on the floor (video 2026-11-19)
# The wave.
RAYS = 60
RANGE = 6000.0  # how far the rays reach, in unreal units
SPEED = 4200.0  # how fast the front travels, unreal units per real second
ELEVATION = (-40.0, 28.0)  # degrees: rays fan from this far down to this far up
FLASH = 0.22  # real seconds each piece stays lit
FLASH_BRIGHTNESS = 6.0
# The shove.
SHOVE = True
SHOVE_RADIUS = 2500.0
SHOVE_STRENGTH = 900.0
SHOVE_CLASSES = ("KActor", "Pickup", "Gib", "Physics")

_pending: list[tuple[float, WeakPointer]] = []  # (when, scenery component), soonest first
_lit: list[tuple[float, WeakPointer, WeakPointer]] = []  # (until, owner, overlay)


def _paint() -> Any:
    return sys.modules["seventh_slot.paint"]


def _hit_component(pc: Any, start: tuple[float, float, float], end: tuple[float, float, float]) -> tuple[Any, float]:
    impact = pc.Pawn.Weapon.CalcWeaponFire(
        unrealsdk.make_struct("Vector", X=start[0], Y=start[1], Z=start[2]),
        unrealsdk.make_struct("Vector", X=end[0], Y=end[1], Z=end[2]),
        [], unrealsdk.make_struct("Vector"), True,
    )
    if isinstance(impact, tuple):
        impact = impact[0]
    if impact.HitActor is None:
        return None, 0.0
    spot = impact.HitLocation
    return impact.HitInfo.HitComponent, math.dist(start, (spot.X, spot.Y, spot.Z))


def _shove(pc: Any, origin: tuple[float, float, float]) -> int:
    """Knocks loose things away from Samuel. Returns how many were pushed."""
    where = unrealsdk.make_struct("Vector", X=origin[0], Y=origin[1], Z=origin[2])
    pushed = 0
    level = pc.Pawn.Outer
    for cls in SHOVE_CLASSES:
        try:
            actors = list(unrealsdk.find_all(cls, exact=False))
        except Exception:  # noqa: BLE001
            continue
        for actor in actors:
            try:
                if actor.Outer != level or actor.bDeleteMe:
                    continue
                at = actor.Location
                if math.dist(origin, (at.X, at.Y, at.Z)) > SHOVE_RADIUS:
                    continue
                part = actor.CollisionComponent
                if part is None:
                    continue
                part.AddRadialImpulse(where, SHOVE_RADIUS, SHOVE_STRENGTH, 1, True)
                pushed += 1
            except Exception:  # noqa: BLE001
                continue
    # The fallen: ragdolls get thrown too. The living are left alone.
    pawn = pc.WorldInfo.PawnList
    guard = 0
    while pawn is not None and guard < 500:
        guard += 1
        body, pawn = pawn, pawn.NextPawn
        try:
            if body.bIsDead and body.Mesh is not None:
                at = body.Location
                if math.dist(origin, (at.X, at.Y, at.Z)) <= SHOVE_RADIUS:
                    body.Mesh.AddRadialImpulse(where, SHOVE_RADIUS, SHOVE_STRENGTH, 1, True)
                    pushed += 1
        except Exception:  # noqa: BLE001
            continue
    return pushed


def start() -> None:
    """The drop: the blast goes out from Samuel."""
    clear()
    if not ENABLED:
        return
    pc = get_pc()
    if pc is None or pc.Pawn is None or pc.Pawn.Weapon is None:
        return
    at = pc.Pawn.Location
    eye = (at.X, at.Y, at.Z + pc.Pawn.BaseEyeHeight)
    now = time.perf_counter()
    seen: set[int] = set()
    golden = math.pi * (3 - math.sqrt(5))
    spin = pc.Rotation.Yaw * math.pi / 32768
    low, high = (math.radians(a) for a in ELEVATION)
    for k in range(RAYS):
        yaw = spin + k * golden
        rise = low + (high - low) * ((k * 0.6180339887) % 1.0)
        aim = (math.cos(rise) * math.cos(yaw), math.cos(rise) * math.sin(yaw), math.sin(rise))
        end = tuple(eye[i] + aim[i] * RANGE for i in range(3))
        try:
            part, distance = _hit_component(pc, eye, end)
        except Exception:  # noqa: BLE001
            continue
        if part is None or part.Class.Name != "StaticMeshComponent" or part.StaticMesh is None:
            continue
        address = part._get_address()
        if address in seen:
            continue
        seen.add(address)
        _pending.append((now + distance / SPEED, WeakPointer(part)))
    _pending.sort(key=lambda entry: entry[0])
    pushed = 0
    if SHOVE:
        try:
            pushed = _shove(pc, (at.X, at.Y, at.Z))
        except Exception:  # noqa: BLE001
            pushed = -1
    logging.info(f"[Fan the Hammer] blast: {len(_pending)} pieces in the wave, {pushed} things shoved")


def tick() -> None:
    """Every frame: lights pieces as the front reaches them, and puts them out after."""
    if not _pending and not _lit:
        return
    now = time.perf_counter()
    paint = _paint()
    while _pending and _pending[0][0] <= now:
        _when, pointer = _pending.pop(0)
        part = pointer()
        if part is None:
            continue
        try:
            material = paint._tint(palette.main(), FLASH_BRIGHTNESS)
            piece = paint._overlay(part, material) if material is not None else None
            if piece is not None:
                _lit.append((now + FLASH, piece.owner, piece.overlay))
        except Exception:  # noqa: BLE001
            continue
    for entry in [e for e in _lit if now >= e[0]]:
        _lit.remove(entry)
        _put_out(entry)


def _put_out(entry: tuple[float, WeakPointer, WeakPointer]) -> None:
    owner, overlay = entry[1](), entry[2]()
    if owner is not None and overlay is not None:
        try:
            owner.DetachComponent(overlay)
        except Exception:  # noqa: BLE001
            pass


def clear() -> None:
    """Puts out every lit piece and drops the rest of the wave."""
    _pending.clear()
    for entry in _lit:
        _put_out(entry)
    _lit.clear()
