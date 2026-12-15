"""
Jakobs revolvers drop the way a gunslinger wants them: iron sights, a Jakobs barrel and a Jakobs
grip.

A pistol part's bonus only counts when the part's maker matches the gun's (each part's stats
are scaled by Weapon_Is_<Maker>), so on a Jakobs revolver the Jakobs barrel (+15% damage, 20%
less recoil, 15% less spread) and Jakobs grip (faster reload, less recoil, +1 round) are the
only ones that do anything much. The sight is iron sights (no sight part) for the feel, though
the Jakobs scope would tighten zoomed shots by half.

Done by rewriting the Jakobs pistols' part lists, so it changes new drops only: guns already
found keep their parts. Uniques and legendaries with a barrel of their own (the Maggie, the
Unforgiven, the Judge, the Law, Rex) keep it. Every change is remembered and undone on disable.
"""

from __future__ import annotations

from typing import Any

import unrealsdk
from unrealsdk import logging

ENABLED = True
SIGHT = "GD_Weap_Pistol.Sight.Pistol_Sight_None"  # iron sights
BARREL = "GD_Weap_Pistol.Barrel.Pistol_Barrel_Jakobs"
GRIP = "GD_Weap_Pistol.Grip.Pistol_Grip_Jakobs"

# (part list, slot) -> the parts it held before, in order
_saved: dict[tuple[str, str], list[Any]] = {}


def _is_jakobs_pistol(collection: Any) -> bool:
    path = collection._path_name()
    return "Pistol" in path and "Jakobs" in path


def _set_slot(collection: Any, slot: str, part: Any, only_if_generic: bool = False) -> int:
    data = getattr(collection, slot)
    weighted = data.WeightedParts
    if len(weighted) == 0:
        return 0
    names = [str(w.Part.Name) if w.Part is not None else "" for w in weighted]
    if only_if_generic and len(names) < 3:
        return 0  # a barrel of its own (a unique or legendary): leave it
    key = (collection._path_name(), slot)
    if key not in _saved:
        _saved[key] = [w.Part for w in weighted]
    changed = 0
    for w in weighted:
        if w.Part is None or w.Part._path_name() != part._path_name():
            w.Part = part
            changed += 1
    return changed


def apply() -> int:
    """Rewrites every loaded Jakobs pistol part list. Safe to call again: returns parts changed."""
    if not ENABLED:
        return 0
    try:
        sight = unrealsdk.find_object("WeaponPartDefinition", SIGHT)
        barrel = unrealsdk.find_object("WeaponPartDefinition", BARREL)
        grip = unrealsdk.find_object("WeaponPartDefinition", GRIP)
    except ValueError:
        return 0
    changed = 0
    for collection in unrealsdk.find_all("WeaponPartListCollectionDefinition", exact=False):
        try:
            if not _is_jakobs_pistol(collection):
                continue
            changed += _set_slot(collection, "SightPartData", sight)
            changed += _set_slot(collection, "BarrelPartData", barrel, only_if_generic=True)
            changed += _set_slot(collection, "GripPartData", grip)
        except Exception:  # noqa: BLE001
            continue
    if changed:
        logging.info(f"[Seventh Slot] revolvers: {changed} Jakobs pistol part choices set to iron sights, Jakobs barrel and grip")
    return changed


def restore() -> None:
    for (path, slot), parts in _saved.items():
        try:
            collection = unrealsdk.find_object("WeaponPartListCollectionDefinition", path)
            weighted = getattr(collection, slot).WeightedParts
            for w, part in zip(weighted, parts, strict=False):
                w.Part = part
        except Exception:  # noqa: BLE001
            continue
    _saved.clear()
