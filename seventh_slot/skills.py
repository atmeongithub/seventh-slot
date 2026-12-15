"""
How many points Samuel has in each of his skills, read from his live skill tree.

Everything that depends on a skill asks here. Reading the live tree walks every slot, so the
answers are kept for a moment and refreshed a few times a second.

If Samuel isn't on his own tree (it failed to build, or something else replaced it), every
skill counts as maxed, so the mod behaves as it did before the tree was wired up, and a
warning is logged once.
"""

from __future__ import annotations

import time

from unrealsdk import logging

REFRESH = 0.25  # seconds an answer is trusted

# The most points each skill takes, from the tree's own list.
MAX: dict[str, int] = {}


def _load_max() -> None:
    if MAX:
        return
    from . import tree  # noqa: PLC0415

    for _src, _title, tiers in tree.TREES:
        for tier in tiers:
            for name, ranks, *_rest in tier:
                MAX[name] = ranks


_grades: dict[str, int] = {}
_read_at = -1.0
_on_tree = True
_warned = False
# Set by the tests to force grades without spending points: name -> points.
override: dict[str, int] = {}


def _refresh() -> None:
    global _read_at, _on_tree, _warned  # noqa: PLW0603
    now = time.monotonic()
    if now - _read_at < REFRESH:
        return
    _read_at = now
    _load_max()
    from mods_base import get_pc  # noqa: PLC0415

    from . import tree  # noqa: PLC0415

    pc = get_pc()
    tree_live = pc.PlayerSkillTree if pc is not None else None
    try:
        if tree_live is None or tree_live.Branches[0].Definition.Name != "Branch_Reverie":
            raise LookupError
        found = {}
        manager = pc.GetSkillManager()
        for slot in tree_live.Skills:
            if slot.Definition is None:
                continue
            points = int(slot.Grade)
            # Class mods add points on top: the live skill's grade has them, the tree's doesn't.
            # Only the bonus over the live skill's own base counts: a skill the class mod had to
            # switch on (no points spent) is woken at the mod's points, and the game then adds
            # the mod's points again on top, so its grade would show them twice.
            try:
                live = manager.GetActiveSkillForInstigatorByDefinition(pc, slot.Definition)
                if live is not None:
                    bonus = int(live.Grade) - int(live.GradeBaseValue)
                    points = max(points, points + bonus)
            except Exception:  # noqa: BLE001
                pass
            found[tree.internal(str(slot.Definition.SkillName))] = points
    except Exception:  # noqa: BLE001
        _on_tree = False
        if not _warned:
            _warned = True
            logging.warning("[Seventh Slot] not on Samuel's skill tree: every skill counts as maxed")
        return
    _on_tree = True
    _grades.clear()
    _grades.update(found)


def grade(name: str) -> int:
    """Points in a skill, class mod points included (0 if none). Maxed if he's not on his tree."""
    if name in override:
        return override[name]
    _refresh()
    if not _on_tree:
        return MAX.get(name, 1)
    return _grades.get(name, 0)


def share(name: str) -> float:
    """Points in a skill as a share of its most, 0 to 1."""
    _load_max()
    top = MAX.get(name, 1)
    return max(0.0, min(1.0, grade(name) / top)) if top else 0.0


def has(name: str) -> bool:
    return grade(name) > 0


def on_tree() -> bool:
    _refresh()
    return _on_tree


def forget() -> None:
    """Re-reads the tree on the next question (after points are spent, say)."""
    global _read_at  # noqa: PLW0603
    _read_at = -1.0


def report() -> str:
    """Every skill and its points, for the log."""
    _load_max()
    return ", ".join(f"{name} {grade(name)}/{top}" for name, top in MAX.items())
