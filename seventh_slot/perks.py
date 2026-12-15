"""
The skills that need code rather than a game stat, wired to the game's own events.

  Phantom Rounds     6.18% a point that a shot costs no ammo (doubled with Jakobs)
  Deja Vu            4% a point that a shot fires twice
  Out of Phase       3% a point that an enemy's hit passes straight through Samuel
  Calculated         Reverie's shots always crit; each crit in a row hits about 10% harder
  Golden Mean        Reverie's crits deal phi squared times as much
  Last Rites         crits on enemies below 38.2% health deal 12% a point more
  Entangled          during Reverie, damage to one target reaches the others at 6% a point
  Ricochet Geometry  crits have 6.18% a point to ricochet into another enemy
  Superposition      while the clones linger, each copies Samuel's shots at 10% a point

"Reverie's shots" means damage Samuel deals while Reverie is shooting (the dump and the
linger after it): his own, his clones' and their moves', which are all his.

Extra damage (Golden Mean, Last Rites, Entangled) is dealt as a second hit straight after the
first, from Samuel, so kills and kill skills count as his.
"""

from __future__ import annotations

import math
import random
import traceback
from typing import Any

import unrealsdk
from mods_base import get_pc
from unrealsdk import logging
from unrealsdk.hooks import Block, Type, add_hook, prevent_hooking_direct_calls, remove_hook
from unrealsdk.unreal import WeakPointer

from . import skills

HOOK_ID = "seventh_slot_perks"
PHI = (1 + 5 ** 0.5) / 2

PHANTOM_STEP = 0.0618
DEJA_VU_STEP = 0.04
OUT_OF_PHASE_STEP = 0.03
CALCULATED_STEP = PHI ** 0.2  # each crit in a row: about 10% more than the last
CALCULATED_MAX_STREAK = 21  # (Fibonacci) where the climb stops: about 7.5x
GOLDEN_MEAN = PHI ** 2
LAST_RITES_HEALTH = 0.382
LAST_RITES_STEP = 0.12
ENTANGLED_STEP = 0.06
RICOCHET_STEP = 0.0618
RICOCHET_RANGE = 2500.0  # how far a ricochet looks for its next enemy
SUPERPOSITION_STEP = 0.10

ENEMY_DAMAGE = "WillowGame.WillowAIPawn:TakeDamage"
PLAYER_DAMAGE = "WillowGame.WillowPlayerPawn:TakeDamage"
FIRE = "WillowGame.WillowWeapon:FireAmmunition"
CONSUME = "WillowGame.WillowWeapon:ConsumeAmmo"

_streak = 0  # Calculated: crits in a row this use
_inside_bonus = False  # dealing extra damage now: it doesn't set off more
_inside_fire = False  # firing an extra shot now (Deja Vu, Superposition): no more from it
_stats: dict[str, int] = {}


def _count(key: str) -> None:
    _stats[key] = _stats.get(key, 0) + 1


def stats() -> dict[str, int]:
    return dict(sorted(_stats.items()))


def _fth() -> Any:
    from . import fan_the_hammer  # noqa: PLC0415
    return fan_the_hammer


def _samuel(pc: Any = None) -> Any:
    """Samuel's controller, if Samuel is who's being played."""
    pc = pc or get_pc()
    if pc is None:
        return None
    try:
        return pc if _fth()._is_samuel(pc) else None
    except Exception:  # noqa: BLE001
        return None


def _same(a: Any, b: Any) -> bool:
    try:
        return a is not None and b is not None and a._get_address() == b._get_address()
    except Exception:  # noqa: BLE001
        return False


def is_jakobs(weapon: Any) -> bool:
    try:
        return "jakobs" in str(weapon.DefinitionData.ManufacturerDefinition).lower()
    except Exception:  # noqa: BLE001
        return False


def reverie_shooting() -> bool:
    """Whether Reverie is in its dump or the linger after it."""
    try:
        fth = _fth()
        return fth._is_running() and fth._stage in ("dump", "linger")
    except Exception:  # noqa: BLE001
        return False


def begin_use() -> None:
    """A new use of Reverie: Calculated's streak starts over."""
    global _streak  # noqa: PLW0603
    _streak = 0


def streak_bonus() -> float:
    """Calculated: how much harder the next Reverie shot hits, from the crits in a row so far."""
    if not skills.has("Calculated"):
        return 1.0
    return CALCULATED_STEP ** min(_streak, CALCULATED_MAX_STREAK)


# ---- ammo: Phantom Rounds -------------------------------------------------------------------

def _on_consume(obj: Any, _args: Any, _ret: Any, _func: Any) -> Any:
    points = skills.grade("Phantom Rounds")
    if not points:
        return None
    try:
        pc = _samuel()
        if pc is None or pc.Pawn is None or not _same(obj, pc.Pawn.Weapon):
            return None
        chance = PHANTOM_STEP * points * (2.0 if is_jakobs(obj) else 1.0)
        if random.random() < chance:
            _count("phantom rounds")
            return Block
    except Exception:  # noqa: BLE001
        return None
    return None


# ---- shots: Deja Vu and Superposition --------------------------------------------------------

def _extra_shot(weapon: Any) -> None:
    """Fires the gun once more for free: its ammo is put back afterwards."""
    global _inside_fire  # noqa: PLW0603
    fth = _fth()
    snapshot = fth._ammo_snapshot(weapon)
    _inside_fire = True
    try:
        weapon.FireAmmunition()
    finally:
        _inside_fire = False
        fth._ammo_restore(weapon, snapshot)


def _nearest_to_crosshair(pc: Any) -> Any:
    fth = _fth()
    try:
        found = fth.find_targets(pc)
    except Exception:  # noqa: BLE001
        return None
    return found[0] if found else None


def _on_fire(obj: Any, _args: Any, _ret: Any, _func: Any) -> None:
    global _inside_fire  # noqa: PLW0603
    if _inside_fire:
        return
    try:
        fth = _fth()
        if fth._shot_target is not None:
            return  # one of Reverie's own shots
        pc = _samuel()
        if pc is None or pc.Pawn is None or not _same(obj, pc.Pawn.Weapon):
            return
        points = skills.grade("Deja Vu")
        if points and random.random() < DEJA_VU_STEP * points:
            _count("deja vu")
            _extra_shot(obj)
        # Superposition: while the clones linger, they copy his shots.
        copy = skills.grade("Superposition")
        if copy and fth._is_running() and fth._stage == "linger" and fth._clones:
            target = _nearest_to_crosshair(pc)
            if target is None:
                return
            for index, clone in enumerate(list(fth._clones)):
                address = clone._get_address()
                if (
                    address == fth._phantom
                    or address not in fth._lingerers  # only the echoes it kept, not the ones leaving
                    or clone.bHidden
                    or random.random() >= SUPERPOSITION_STEP * copy
                ):
                    continue
                _inside_fire = True
                try:
                    fth._fire(pc, index, target)
                finally:
                    _inside_fire = False
                _count("superposition copies")
    except Exception:  # noqa: BLE001
        logging.error("[Seventh Slot] perks: shot hook failed:\n" + traceback.format_exc())


# ---- Samuel being hit: Out of Phase ----------------------------------------------------------

def _on_player_damage(obj: Any, args: Any, _ret: Any, _func: Any) -> Any:
    points = skills.grade("Out of Phase")
    if not points:
        return None
    try:
        pc = _samuel()
        if pc is None or not _same(obj, pc.Pawn):
            return None
        if args.InstigatedBy is None or _same(args.InstigatedBy, pc):
            return None  # his own damage is someone else's business
        if random.random() < OUT_OF_PHASE_STEP * points:
            _count("out of phase")
            return Block
    except Exception:  # noqa: BLE001
        return None
    return None


# ---- enemies being hit: crits and extra damage -----------------------------------------------

_pawn_cls: Any = None
_bonus_named: set = set()  # (reason, target) already named in the blackbox this session


def _pawn_class() -> Any:
    global _pawn_cls  # noqa: PLW0603
    if _pawn_cls is None:
        _pawn_cls = unrealsdk.find_class("WillowPawn")
    return _pawn_cls


def _is_turret(target: Any) -> bool:
    """Uranus's turrets: they count as pawns, but a second hit hangs the game inside them."""
    c = target.Class
    while c is not None:
        if c.Name == "DeployableTurretActor":
            return True
        c = c.SuperField
    return False


def _bonus(target: Any, amount: float, args: Any, reason: str) -> None:
    """A second hit on an enemy, from Samuel, just after the first (see tick)."""
    if amount <= 0.0 or target is None:
        return
    try:
        if target.bIsDead or target.bDeleteMe:
            return
        # No second hit for turrets (Uranus's DeployableTurretActors) or anything that isn't a
        # pawn: a turret froze the game for good inside its own TakeDamage when handed one
        # (caught 2026-12-13, Entangled spilling onto a turret, three times).
        if not target.Class._inherits(_pawn_class()) or _is_turret(target):
            _count(f"{reason} skipped (turret or not a pawn)")
            return
    except Exception:  # noqa: BLE001
        return
    try:
        key = (reason, target._get_address())
        if key not in _bonus_named:
            _bonus_named.add(key)
            from . import blackbox  # noqa: PLC0415

            blackbox.note(f"bonus hit ({reason}) -> {target.Class.Name} {target.Name}")
    except Exception:  # noqa: BLE001
        pass
    # Not here: this runs inside the game's damage handling for the first hit, and a second
    # TakeDamage from in there hung the game for good now and then (2026-12-13: on Uranus's
    # turrets three times, then on an ordinary enemy). Queued, and dealt on the next frame.
    try:
        loc = args.HitLocation
        _queued.append((
            WeakPointer(target), float(amount), WeakPointer(args.InstigatedBy),
            (loc.X, loc.Y, loc.Z), args.DamageType, reason,
        ))
        if len(_queued) > BONUS_QUEUE_MOST:
            del _queued[: len(_queued) - BONUS_QUEUE_MOST]
    except Exception:  # noqa: BLE001
        _count(f"{reason} refused")


BONUS_QUEUE_MOST = 64  # bonus hits waiting at most; the oldest go first if it overflows
BONUS_PER_FRAME = 24  # most bonus hits dealt in one frame
_queued: list[tuple] = []


def tick() -> None:
    """Deals the bonus hits queued since last frame, outside any damage handling."""
    global _inside_bonus  # noqa: PLW0603
    if not _queued:
        return
    batch = _queued[:BONUS_PER_FRAME]
    del _queued[:BONUS_PER_FRAME]
    for target_ptr, amount, by_ptr, where, damage_type, reason in batch:
        target = target_ptr()
        if target is None:
            continue
        try:
            if target.bIsDead or target.bDeleteMe:
                continue
        except Exception:  # noqa: BLE001
            continue
        _inside_bonus = True
        try:
            target.TakeDamage(
                amount, by_ptr(), unrealsdk.make_struct("Vector", X=where[0], Y=where[1], Z=where[2]),
                unrealsdk.make_struct("Vector"), damage_type, unrealsdk.make_struct("TraceHitInfo"), None, None,
            )
            _count(f"{reason} hits")
        except Exception:  # noqa: BLE001
            _count(f"{reason} refused")
            if _stats[f"{reason} refused"] == 1:  # once, not every hit
                logging.error(f"[Seventh Slot] perks: {reason} damage failed:\n" + traceback.format_exc())
        finally:
            _inside_bonus = False


def _from_samuel(pc: Any, args: Any) -> bool:
    by = args.InstigatedBy
    return by is not None and _same(by, pc)


def _on_enemy_damage_pre(obj: Any, args: Any, _ret: Any, _func: Any) -> None:
    """Calculated: Reverie's shots always crit."""
    if _inside_bonus or not skills.has("Calculated") or not reverie_shooting():
        return
    try:
        pc = _samuel()
        if pc is None or not _from_samuel(pc, args) or args.Pipeline is None:
            return
        args.Pipeline.SetAlwaysCrit(True)
    except Exception:  # noqa: BLE001
        pass


def _on_enemy_damage_post(obj: Any, args: Any, _ret: Any, _func: Any) -> None:
    global _streak  # noqa: PLW0603
    if _inside_bonus:
        return
    pipeline = args.Pipeline
    try:
        if pipeline is not None and skills.has("Calculated"):
            pipeline.SetAlwaysCrit(False)
    except Exception:  # noqa: BLE001
        pass
    try:
        pc = _samuel()
        if pc is None or not _from_samuel(pc, args) or pipeline is None:
            return
        summary = pipeline.DamageSummary
        dealt = float(summary.FinalDamage)
        crit = bool(summary.bWasCrit)
        shooting = reverie_shooting()
        if shooting:
            if crit:
                _streak += 1
            elif skills.has("Calculated"):
                _streak = 0
        if dealt <= 0.0:
            return
        extra = 0.0
        if crit and shooting and skills.has("Golden Mean"):
            extra += dealt * (GOLDEN_MEAN - 1.0)
        rites = skills.grade("Last Rites")
        if crit and rites:
            try:
                health = float(obj.GetHealth())
                top = float(obj.GetMaxHealth())
            except Exception:  # noqa: BLE001
                health, top = 1.0, 1.0
            if top > 0.0 and health / top < LAST_RITES_HEALTH:
                extra += dealt * LAST_RITES_STEP * rites
        if extra > 0.0:
            _bonus(obj, extra, args, "crit bonus")
        tangle = skills.grade("Entangled")
        if tangle and shooting:
            fth = _fth()
            for other in list(fth._targets):
                if _same(other, obj) or not fth._is_valid_target(pc, other):
                    continue
                _bonus(other, dealt * ENTANGLED_STEP * tangle, args, "entangled")
        bounce = skills.grade("Ricochet Geometry")
        if crit and bounce and random.random() < RICOCHET_STEP * bounce:
            _ricochet(pc, obj, args)
    except Exception:  # noqa: BLE001
        logging.error("[Seventh Slot] perks: damage hook failed:\n" + traceback.format_exc())


def _ricochet(pc: Any, hit: Any, args: Any) -> None:
    """A crit carries on from where it hit into the nearest other enemy Samuel can see."""
    fth = _fth()
    loc = args.HitLocation
    here = (loc.X, loc.Y, loc.Z)
    best, best_dist = None, RICOCHET_RANGE
    pawn = fth.ENGINE.GetCurrentWorldInfo().PawnList
    guard = 0
    while pawn is not None and guard < 500:
        guard += 1
        candidate, pawn = pawn, pawn.NextPawn
        if "Player" in candidate.Class.Name or _same(candidate, hit) or not fth._is_valid_target(pc, candidate):
            continue
        head = fth._head_location(candidate)
        dist = math.dist(here, head)
        if dist < best_dist:
            best, best_dist = candidate, dist
    if best is None:
        return
    global _inside_fire  # noqa: PLW0603
    _inside_fire = True
    try:
        fth._fire(pc, None, best, start=here, boost=reverie_shooting())
        _count("ricochets")
    finally:
        _inside_fire = False


HOOKS = (
    (CONSUME, Type.PRE, _on_consume),
    (FIRE, Type.POST, _on_fire),
    (PLAYER_DAMAGE, Type.PRE, _on_player_damage),
    (ENEMY_DAMAGE, Type.PRE, _on_enemy_damage_pre),
    (ENEMY_DAMAGE, Type.POST, _on_enemy_damage_post),
)


def enable() -> None:
    disable()
    for name, kind, fn in HOOKS:
        add_hook(name, kind, HOOK_ID, fn)


def disable() -> None:
    _queued.clear()
    for name, kind, _fn in HOOKS:
        try:
            remove_hook(name, kind, HOOK_ID)
        except Exception:  # noqa: BLE001
            pass
