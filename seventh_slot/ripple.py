"""
The drop's ripple: a see-through ring of distortion that bursts from the middle of the
screen and sweeps out past the edges, bending the world behind it.

It's one of the game's own distortion-ring materials on a flat sheet held just in front of
the camera, grown from small to past the edges of the view and then hidden. No particles
(a cut-down particle system spawned at runtime crashed the game on 2026-11-19). The game
won't destroy these sheets (Destroy returns False), so the same two are kept and reused,
hidden between drops; they go with the level on a map change.
"""

from __future__ import annotations

import math
import time
from typing import Any

import unrealsdk
from mods_base import get_pc
from unrealsdk import logging
from unrealsdk.unreal import WeakPointer

ENABLED = False  # the sheets: they draw as a pale wash, not a warp (video 2026-11-19)

# The particle route: the game's own explosion effects, unmodified, with every layer except
# the distortion switched off while ours plays (switched back on after, so the game's own
# explosions stay normal). For testing, each use of the skill plays the next one in the list.
WARP = False  # paused while we agree on the look (2026-11-19)
WARP_EFFECTS = (
    "FX_WEP_Explosions.Particles.ShieldNova.Part_ShieldNova_Shock_Large",
    "FX_WEP_Explosions.Particles.Slag.Part_WEP_SlagExplosionLarge",
    "FX_Fast_Travel.Particles.Fast_Travel_ActorLock",
    "FX_WEP_SoldierTurret.Particles.Part_Scorpio_Rocket_Impact",
    "FX_CHAR_Siren.Particles.Part_BulletRicochet",
)
WARP_TEST_CYCLE = False  # each use plays the next; False always plays WARP_PICK
WARP_PICK = 0
WARP_DISTANCE = 220.0
WARP_HOLD = 15.0  # real seconds the other layers stay off (the slow-mo stretches the effect)
_warp_next = 0
_warp_off: list[tuple[Any, bool]] = []
_warp_until = 0.0
MESH = "FX_Shared_Mesh.Meshes.Planes.Mesh_FlatPlane"
# The distortion materials, stacked: each gets its own sheet (both faces). Testing which
# of them shows at all on a mesh; trim to the one that works.
MATERIALS = (
    "FX_WEP_Explosions.Materials.Mat_CrabPortalDistortionMesh",
    "FX_CHAR_Shared_Shield.Materials.MasterShaders.Mat_Shield_Distortion_MS",
    "FX_CHAR_Shared_Shield.Materials.Mat_Distortion_Ring",
    "FX_Shared_Explosions.Materials.Mat_Distortion_Ring_Trans",
    "FX_CREA_Skag.Materials.Mat_Distortion_Multiring_Trans",
)
# The sheet might only draw from one side, so both faces are put up: whichever the game
# draws shows. Set to (-1,) or (1,) once it's known which one it is.
FACES = (-1, 1)
LIFE = 1.2  # real seconds from the burst to gone
DISTANCE = 100.0  # how far in front of the eye, in unreal units
SCALE = (0.6, 9.0)  # the sheet's size at the start and the end
GROW_CURVE = 0.6  # under 1: bursts out fast, then slows
PIVOT = 25.1  # the sheet's centre sits this far along its own X from its pivot, at scale 1

_sheets: list[tuple[WeakPointer, int]] = []  # the ones showing, with their face
_pool: dict[tuple[int, int], WeakPointer] = {}  # (material, face) -> the sheet kept for it
_born = 0.0


def _view(pc: Any) -> tuple[tuple[float, float, float], Any]:
    pawn = pc.Pawn
    at = pawn.Location
    return (at.X, at.Y, at.Z + pawn.BaseEyeHeight), pc.Rotation


def _place(sheet: Any, pc: Any, face: int, scale: float) -> None:
    eye, rot = _view(pc)
    yaw, pitch = rot.Yaw * math.pi / 32768, rot.Pitch * math.pi / 32768
    ahead = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
    # The sheet lies flat in its own X and Y; tipped a quarter turn it faces the eye.
    tipped = pitch + face * math.pi / 2
    across = (math.cos(tipped) * math.cos(yaw), math.cos(tipped) * math.sin(yaw), math.sin(tipped))
    centre = [eye[i] + ahead[i] * DISTANCE - across[i] * PIVOT * scale for i in range(3)]
    # The game won't move these actors (SetLocation returns False), so the mesh piece is
    # moved instead, in world space.
    part = sheet.StaticMeshComponent
    if not part.AbsoluteTranslation:
        part.AbsoluteTranslation = True
        part.AbsoluteRotation = True
        part.AbsoluteScale = True
    part.SetTranslation(unrealsdk.make_struct("Vector", X=centre[0], Y=centre[1], Z=centre[2]))
    part.SetRotation(unrealsdk.make_struct(
        "Rotator", Pitch=int(tipped * 32768 / math.pi) & 0xFFFF, Yaw=rot.Yaw & 0xFFFF, Roll=0,
    ))
    part.SetScale(scale)


def clear() -> None:
    """Hides any ripple on screen."""
    for pointer, _face in _sheets:
        sheet = pointer()
        if sheet is not None:
            try:
                sheet.SetHidden(True)
                sheet.StaticMeshComponent.SetHidden(True)
            except Exception:  # noqa: BLE001
                pass
    _sheets.clear()


def _sheet_for(pc: Any, key: tuple[int, int], kind: Any, mesh: Any, where: Any, rot: Any) -> Any:
    """The kept sheet for a material and face, made the first time on each map."""
    pointer = _pool.get(key)
    sheet = pointer() if pointer is not None else None
    if sheet is not None and not sheet.bDeleteMe:
        return sheet
    sheet = pc.Spawn(kind, pc, "SJRipple", where, rot, None, True)
    if sheet is None:
        return None
    from .crit import no_collision  # noqa: PLC0415

    no_collision(sheet)  # SetCollision alone is refused: the sheet would stay solid
    part = sheet.StaticMeshComponent
    part.SetStaticMesh(mesh, True)
    part.CastShadow = False
    _pool[key] = WeakPointer(sheet)
    return sheet


def _is_warp(emitter: Any) -> bool:
    lod = emitter.LODLevels[0] if emitter.LODLevels else None
    req = lod.RequiredModule if lod is not None else None
    name = req.Material._path_name() if req is not None and req.Material is not None else ""
    return ("istort" in name or "efract" in name) and "NoDistortion" not in name


def _warp_restore() -> None:
    for lod, was in _warp_off:
        try:
            lod.bEnabled = was
        except Exception:  # noqa: BLE001
            pass
    _warp_off.clear()


WAVE_RAYS = 34  # rays cast out from Samuel; each place one hits gets a burst of warp
WAVE_RANGE = 4500.0  # how far the rays reach
WAVE_SPEED = 3200.0  # how fast the wave front travels, unreal units per real second
WAVE_ELEVATION = (-38.0, 12.0)  # degrees: the rays fan from this far down to this far up
WAVE_SIZE = (1.4, 1.0 / 1100.0)  # a burst's size: base, plus this much per unit of distance
# The full-screen route: the game's own drunk warp, a square card hung right in front of the
# eye and scaled up until its edges are off screen, so the whole picture bends.
SCREEN_WARP = False  # the drunk warp: it makes drunk bubbles, not a boom
SCREEN_WARP_EFFECT = "fx_shared_items.Particles.Part_Drunk"
SCREEN_WARP_DISTANCE = 40.0
SCREEN_WARP_SCALE = 12.0
# Testing: each use takes the next size, starting from the one that showed as a square.
SCREEN_WARP_TEST_SCALES = (1.0, 2.0, 4.0, 8.0)
_screen_test = 0
SCREEN_WARP_TIME = 2.0  # real seconds it stays
_screen: Any = None  # WeakPointer to the component
_screen_until = 0.0
# The nova route: a nova shield's distortion bubble, a sphere of warped space that grows out
# from Samuel through the world, every other layer of the nova switched off. Testing: each
# use takes the next in the list.
NOVA = False  # the bubble did not show on the drop (2026-11-19)
NOVAS = (
    ("FX_CHAR_Shared_Shield.Particles.Novas.Part_Corrosive_Nova_Shield_Explosion", "CorrosiveNova"),
    ("FX_CHAR_Shared_Shield.Particles.Novas.Part_Shock_Nova_Shield_Explosion", "ShockNovaBlue"),
)
NOVA_SCALE = 2.5
NOVA_REAL_TIME = True  # the bubble grows at real speed through the slow-mo
_nova_next = 0
_nova: Any = None
_nova_until = 0.0
_wave: list[tuple[float, Any, Any, float]] = []  # (when, where, facing, size), soonest first
_wave_system: Any = None


def _surface_facing(normal: tuple[float, float, float]) -> Any:
    """A rotation looking out of a surface along its normal."""
    yaw = math.atan2(normal[1], normal[0])
    pitch = math.atan2(normal[2], math.hypot(normal[0], normal[1]))
    return unrealsdk.make_struct(
        "Rotator", Pitch=int(pitch * 32768 / math.pi) & 0xFFFF, Yaw=int(yaw * 32768 / math.pi) & 0xFFFF, Roll=0,
    )


def warp() -> None:
    """
    The drop, the particle way: a wave of warp rolling out from Samuel through the world.
    Rays go out on a golden-angle spiral; wherever one lands on terrain, a wall or a prop, a
    burst of one of the game's own distortion effects (warp layer only) goes off, timed by its
    distance, so near things bend first and the front rolls outward.
    """
    global _warp_next, _warp_until, _wave_system  # noqa: PLW0603
    import sys

    _warp_restore()
    _wave.clear()
    pc = get_pc()
    if pc is None or pc.Pawn is None:
        return
    index = _warp_next % len(WARP_EFFECTS) if WARP_TEST_CYCLE else WARP_PICK
    _warp_next += 1
    try:
        system = unrealsdk.find_object("ParticleSystem", WARP_EFFECTS[index])
    except Exception:  # noqa: BLE001
        logging.info(f"[Fan the Hammer] warp {index + 1} isn't loaded on this map")
        return
    for emitter in system.Emitters:
        if emitter is None or not emitter.LODLevels or _is_warp(emitter):
            continue
        for lod in emitter.LODLevels:
            if lod is not None:
                _warp_off.append((lod, bool(lod.bEnabled)))
                lod.bEnabled = False
    _wave_system = system

    trace = sys.modules["seventh_slot.fan_the_hammer"]._trace_surface
    eye, rot = _view(pc)
    base = pc.Pawn.Location
    now = time.perf_counter()
    # One right at Samuel: the source.
    _wave.append((now, unrealsdk.make_struct("Vector", X=base.X, Y=base.Y, Z=base.Z),
                  _surface_facing((0.0, 0.0, 1.0)), WAVE_SIZE[0] * 1.6))
    golden = math.pi * (3 - math.sqrt(5))
    spin = rot.Yaw * math.pi / 32768
    low, high = (math.radians(a) for a in WAVE_ELEVATION)
    for k in range(WAVE_RAYS):
        yaw = spin + k * golden
        rise = low + (high - low) * ((k * 0.6180339887) % 1.0)
        aim = (math.cos(rise) * math.cos(yaw), math.cos(rise) * math.sin(yaw), math.sin(rise))
        end = tuple(eye[i] + aim[i] * WAVE_RANGE for i in range(3))
        try:
            hit, where, normal = trace(pc, eye, end)
        except Exception:  # noqa: BLE001
            continue
        if hit is None or "Pawn" in hit:
            continue
        distance = math.dist(eye, where)
        _wave.append((
            now + distance / WAVE_SPEED,
            unrealsdk.make_struct("Vector", X=where[0], Y=where[1], Z=where[2]),
            _surface_facing(normal),
            WAVE_SIZE[0] + distance * WAVE_SIZE[1],
        ))
    _wave.sort(key=lambda entry: entry[0])
    _warp_until = (_wave[-1][0] if _wave else now) + WARP_HOLD
    logging.info(f"[Fan the Hammer] warp test {index + 1}: {WARP_EFFECTS[index].split('.')[-1]}, {len(_wave)} bursts")
    try:
        pc.ClientMessage(f"warp {index + 1}", "", False)
    except Exception:  # noqa: BLE001
        pass


def _screen_spot(pc: Any) -> tuple[Any, Any]:
    eye, rot = _view(pc)
    yaw, pitch = rot.Yaw * math.pi / 32768, rot.Pitch * math.pi / 32768
    d = SCREEN_WARP_DISTANCE
    spot = unrealsdk.make_struct(
        "Vector", X=eye[0] + math.cos(pitch) * math.cos(yaw) * d,
        Y=eye[1] + math.cos(pitch) * math.sin(yaw) * d, Z=eye[2] + math.sin(pitch) * d,
    )
    face = unrealsdk.make_struct("Rotator", Pitch=(-rot.Pitch) & 0xFFFF, Yaw=(rot.Yaw + 32768) & 0xFFFF, Roll=0)
    return spot, face


def screen_warp() -> None:
    """The drop: the whole picture bends."""
    global _screen, _screen_until  # noqa: PLW0603
    screen_stop()
    pc = get_pc()
    if pc is None or pc.Pawn is None:
        return
    try:
        system = unrealsdk.find_object("ParticleSystem", SCREEN_WARP_EFFECT)
    except Exception:  # noqa: BLE001
        logging.info("[Fan the Hammer] the screen warp isn't loaded on this map")
        return
    spot, face = _screen_spot(pc)
    part = pc.WorldInfo.MyEmitterPool.SpawnEmitter(system, spot, face)
    if part is None:
        return
    part.AbsoluteTranslation = True
    part.AbsoluteRotation = True
    part.AbsoluteScale = True
    global _screen_test  # noqa: PLW0603
    scale = SCREEN_WARP_SCALE
    if SCREEN_WARP_TEST_SCALES:
        scale = SCREEN_WARP_TEST_SCALES[_screen_test % len(SCREEN_WARP_TEST_SCALES)]
        _screen_test += 1
        try:
            pc.ClientMessage(f"warp size {scale:g}", "", False)
        except Exception:  # noqa: BLE001
            pass
        logging.info(f"[Fan the Hammer] screen warp at size {scale:g}")
    part.SetScale(scale)
    _real_time(part)
    _screen = WeakPointer(part)
    _screen_until = time.perf_counter() + SCREEN_WARP_TIME


def screen_stop() -> None:
    global _screen  # noqa: PLW0603
    part = _screen() if _screen is not None else None
    if part is not None:
        try:
            part.DeactivateSystem()
            if part.Owner is not None:
                part.Owner.CustomTimeDilation = 1.0  # the pool reuses these
        except Exception:  # noqa: BLE001
            pass
    _screen = None


def _screen_tick() -> None:
    """Keeps the screen warp on the eye, and ends it on time."""
    part = _screen() if _screen is not None else None
    if part is None:
        return
    if time.perf_counter() >= _screen_until:
        screen_stop()
        return
    pc = get_pc()
    if pc is None or pc.Pawn is None:
        screen_stop()
        return
    spot, face = _screen_spot(pc)
    part.SetTranslation(spot)
    part.SetRotation(face)
    _real_time(part)


def _real_time(part: Any) -> None:
    """Runs an effect at real speed whatever the slow-mo is doing to the rest of the game."""
    try:
        owner = part.Owner
        if owner is not None:
            speed = max(0.0005, float(owner.WorldInfo.TimeDilation))
            owner.CustomTimeDilation = 1.0 / speed
    except Exception:  # noqa: BLE001
        pass


def nova() -> None:
    """The drop: a bubble of warped space bursts out of Samuel."""
    global _nova_next, _nova, _nova_until, _warp_until  # noqa: PLW0603
    _warp_restore()
    pc = get_pc()
    if pc is None or pc.Pawn is None:
        return
    path, keep = NOVAS[_nova_next % len(NOVAS)]
    number = _nova_next % len(NOVAS) + 1
    _nova_next += 1
    try:
        system = unrealsdk.find_object("ParticleSystem", path)
    except Exception:  # noqa: BLE001
        logging.info(f"[Fan the Hammer] nova {number} isn't loaded on this map")
        return
    for emitter in system.Emitters:
        if emitter is None or not emitter.LODLevels or str(emitter.EmitterName) == keep:
            continue
        for lod in emitter.LODLevels:
            if lod is not None:
                _warp_off.append((lod, bool(lod.bEnabled)))
                lod.bEnabled = False
    at = pc.Pawn.Location
    part = pc.WorldInfo.MyEmitterPool.SpawnEmitter(
        system, unrealsdk.make_struct("Vector", X=at.X, Y=at.Y, Z=at.Z),
        unrealsdk.make_struct("Rotator", Pitch=0, Yaw=0, Roll=0),
    )
    if part is not None:
        part.SetScale(NOVA_SCALE)
        if NOVA_REAL_TIME:
            _real_time(part)
        _nova = WeakPointer(part)
    _nova_until = time.perf_counter() + 4.0
    _warp_until = _nova_until + 1.0
    logging.info(f"[Fan the Hammer] nova test {number}: {keep}")
    try:
        pc.ClientMessage(f"nova {number}", "", False)
    except Exception:  # noqa: BLE001
        pass


def _nova_tick() -> None:
    global _nova  # noqa: PLW0603
    part = _nova() if _nova is not None else None
    if part is None:
        return
    if time.perf_counter() >= _nova_until:
        try:
            if part.Owner is not None:
                part.Owner.CustomTimeDilation = 1.0
        except Exception:  # noqa: BLE001
            pass
        _nova = None
        return
    if NOVA_REAL_TIME:
        _real_time(part)


def _wave_tick() -> None:
    """Sets off the wave's bursts as the front reaches them."""
    if not _wave or _wave_system is None:
        return
    pc = get_pc()
    if pc is None:
        _wave.clear()
        return
    now = time.perf_counter()
    while _wave and _wave[0][0] <= now:
        _when, where, facing, size = _wave.pop(0)
        try:
            part = pc.WorldInfo.MyEmitterPool.SpawnEmitter(_wave_system, where, facing)
            if part is not None:
                part.SetScale(size)
        except Exception:  # noqa: BLE001
            pass


def start() -> None:
    """The drop: a ripple bursts from the middle of the screen."""
    global _born  # noqa: PLW0603
    if NOVA:
        try:
            nova()
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] nova failed")
    if SCREEN_WARP:
        try:
            screen_warp()
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] screen warp failed")
    if WARP:
        try:
            warp()
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] warp failed")
    clear()
    if not ENABLED:
        return
    pc = get_pc()
    if pc is None or pc.Pawn is None:
        return
    try:
        mesh = unrealsdk.find_object("StaticMesh", MESH)
        materials = []
        for name in MATERIALS:
            try:
                materials.append(unrealsdk.find_object("Material", name))
            except Exception:  # noqa: BLE001
                pass
        kind = unrealsdk.find_class("DynamicSMActor_Spawnable")
    except Exception:  # noqa: BLE001
        return  # not loaded on this map
    eye, rot = _view(pc)
    where = unrealsdk.make_struct("Vector", X=eye[0], Y=eye[1], Z=eye[2])
    for (m, material), face in ((pair, face) for pair in enumerate(materials) for face in FACES):
        try:
            sheet = _sheet_for(pc, (m, face), kind, mesh, where, rot)
            if sheet is None:
                continue
            sheet.StaticMeshComponent.SetMaterial(0, material)
            _place(sheet, pc, face, SCALE[0])
            sheet.SetHidden(False)
            sheet.StaticMeshComponent.SetHidden(False)
            _sheets.append((WeakPointer(sheet), face))
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] ripple sheet failed")
    _born = time.perf_counter()


def tick() -> None:
    """Every frame: keeps the ripple in front of the eye, growing, and removes it when done."""
    _screen_tick()
    _nova_tick()
    _wave_tick()
    if _warp_off and not _wave and time.perf_counter() >= _warp_until:
        _warp_restore()
    if not _sheets:
        return
    age = time.perf_counter() - _born
    pc = get_pc()
    if age >= LIFE or pc is None or pc.Pawn is None:
        clear()
        return
    scale = SCALE[0] + (SCALE[1] - SCALE[0]) * (age / LIFE) ** GROW_CURVE
    for pointer, face in _sheets:
        sheet = pointer()
        if sheet is not None:
            try:
                _place(sheet, pc, face, scale)
            except Exception:  # noqa: BLE001
                pass
