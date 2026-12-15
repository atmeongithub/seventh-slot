"""
The giant CRITICAL!: the game's own red crit text (FX_CHAR_Damage_Matrix's Mat_Critical
material) blown up and put into the scene itself, part of the painting, at the height of a
chain.

It's stacked sheets of that material, a little behind one another so the word has depth like
a block of text, standing in the world above the main target, facing where Samuel looked when
it landed. It glitches in, holds through the slow-mo and the shooting, and is hidden after.

The game won't move or destroy spawned actors here, so a few sheets are kept and reused,
moved by their mesh piece in world space, and hidden between uses (see ripple.py).
"""

from __future__ import annotations

import math
import random
import sys
import time
from typing import Any

import unrealsdk
from mods_base import get_pc
from unrealsdk import logging
from unrealsdk.unreal import WeakPointer

ENABLED = True
EVERY_USE = False  # True for testing: on every use. False: only from link FROM_LINK of a chain
FROM_LINK = 4  # the 4th link and on: where the jump sound is at its most strained
# The card the word is drawn on: a 256 x 128 plane standing in its own X (long) and Z (tall),
# facing along Y, with its pivot at a corner. Its white vertex colour is what makes the
# text white: the text material multiplies by it (the engine cube has none and came out black).
MESH = "Common_Meshes.BasePlane_256x128"
MESH_SIZE = 256.0
MATERIAL = "FX_CHAR_Damage_Matrix.Materials.DamageNumbers.Mat_Critical_Eng"
# The crit text only goes red through the damage numbers' particle tint, which a mesh can't
# have, so the word is drawn with the game's additive glow material instead (a copy of
# Mat_Radial_Shockwave, child of Mat_FX_Unlit_Add_MS), fed the crit texture and tinted.
GLOW_PARENT = "FX_ENV_Animations.Materials.Mat_Radial_Shockwave"
TEXTURE = "FX_CHAR_Damage_Matrix.Textures.DamageNumbers.Tex_Crit_1"
RED = (6.0, 0.25, 0.08)  # the tint, as light: well over 1 so it glows
# The solid version (in use): our own block-letter textures (tools/make_crit_texture.py) on
# the game's masked scenery material, so the word is an opaque matte red cut-out lit by the
# world like anything else built there. Built from whichever of these is loaded.
SOLID = True
SOLID_FILE = __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "assets", "SJ_Crit.upk")
SOLID_PARENTS = (
    "Prop_Details.Mati_TreasureMap",
    "Prop_Walkways.Mati_CatwalkGrate",
    "Prop_Fences.Materials.Mati_ChainLinkBarbPole",
    "Prop_Fences.Materials.Mati_ChainLinkFence",
    "GD_Anemone_Plot_Mission020.Materials.Mati_SkagBush_Glow",
    "Common_Materials.Environment.Master_WorldMasked",
)
LETTER_BAND = (0.326, 0.674)  # where the letters sit in the texture, bottom to top, as shares of its height
THICK = 0.618  # how deep the letters are, as a share of their height
# Where it stands in the picture.
EDGE = 0.13  # how far in from the side of the frame
FRAME_Y = 0.382  # the upper golden-ratio line
LETTER_SCREEN = 0.3  # how tall the letters stand, as a share of the view
FAR = (6000.0, 30000.0)  # how far off it stands, nearest and furthest
FAR_TIMES = 2.6  # ... aiming for this many times the target's distance
TURN = 35.0  # degrees it's turned from facing Samuel toward the target
VISIBLE = 0.6  # at least this much of the word has to be in plain sight
VIS_GRID = (7, 3)  # rays over the letters to judge it
VIS_TRIES = 14  # spots tried before taking the best one found
PIVOT = 0.0  # the cube's pivot is its centre
LAYERS = 32  # sheets stacked for depth: solid block letters
LAYER_GAP = 14.0  # unreal units between them
SIZE = 14.0  # scale of each sheet (the sheet is about 52 units across at 1)
WIDE = 2.2  # stretched this much wider than tall, as the word is
# Where it goes in the picture: one of the golden-ratio points of the view (0.382 / 0.618 of
# the way across and down), the one that balances the main target: on the far side of the
# frame from it, and up rather than down. It stands at the target's distance, sized to fill
# SCREEN_SHARE of the view's width, so near or far it reads the same in the picture.
PHI_POINTS = ((0.382, 0.382), (0.618, 0.382), (0.382, 0.618), (0.618, 0.618))  # (across, down)
SCREEN_SHARE = 0.382
DEPTH_RANGE = (700.0, 9000.0)  # it never stands nearer or further than this
DEPTH_DEFAULT = 2500.0  # with no target
# The tunnel to the target.
TUNNEL_CORNERS = ((1.0, 0.62), (-1.0, 0.62), (1.0, -0.38), (-1.0, -0.38))  # (sideways, up) towards the wall
TUNNEL_SHARE = 0.9  # how long the word is, as a share of the way to the target
TUNNEL_PLACE = 1.0  # where along the tunnel its middle sits, as a share of the way: out by the target
TUNNEL_NEAR = 1500.0  # its nearest end is never closer to Samuel than this: it's background, not in his face
TUNNEL_SPREAD = 0.3  # how far out from the line of sight the wall is, per unit along
TUNNEL_LENGTH = (3000.0, 14000.0)
LAYER_DEPTH = 12.0  # unreal units between the stacked layers, so they read as one solid block
TILT = 9.0  # degrees it leans, so it doesn't sit flat to the screen
LIFE = 7.0  # real seconds it stays
GLITCH_IN = 0.45  # real seconds of flicker as it lands

_pool: list[WeakPointer] = []
_shown: list[WeakPointer] = []
_born = 0.0


_red: Any = None


def _red_material() -> Any:
    """The crit text in glowing red, made once and kept in the mod's own package."""
    global _red  # noqa: PLW0603
    if _red is not None:
        return _red
    try:
        parent = unrealsdk.find_object("MaterialInterface", GLOW_PARENT)
        texture = unrealsdk.find_object("Texture2D", TEXTURE)
        home = unrealsdk.find_object("Package", "GD_Seventh")
    except Exception:  # noqa: BLE001
        return None
    try:
        made = unrealsdk.find_object("MaterialInstanceConstant", "GD_Seventh.SJ_CritRed")
    except Exception:  # noqa: BLE001
        made = unrealsdk.construct_object("MaterialInstanceConstant", home, "SJ_CritRed", 0x4000)
    made.SetParent(parent)
    made.SetTextureParameterValue("Emissive_GP", texture)
    made.SetTextureParameterValue("Opc_GP", texture)
    made.SetVectorParameterValue("p_color", unrealsdk.make_struct("LinearColor", R=RED[0], G=RED[1], B=RED[2], A=1.0))
    _red = made
    return made


_solid: Any = None


def _solid_material() -> Any:
    """The word as a solid matte red cut-out, made once."""
    global _solid  # noqa: PLW0603
    if _solid is not None:
        return _solid
    try:
        try:
            unrealsdk.find_object("Texture2D", "SJ_Crit.SJ_CritDiffuse")
        except Exception:  # noqa: BLE001
            unrealsdk.load_package(SOLID_FILE).ObjectFlags |= 0x4000
        diffuse = unrealsdk.find_object("Texture2D", "SJ_Crit.SJ_CritDiffuse")
        mask = unrealsdk.find_object("Texture2D", "SJ_Crit.SJ_CritMask")
        diffuse.ObjectFlags |= 0x4000
        mask.ObjectFlags |= 0x4000
        home = unrealsdk.find_object("Package", "GD_Seventh")
    except Exception:  # noqa: BLE001
        return None
    parent = None
    for name in SOLID_PARENTS:
        try:
            parent = unrealsdk.find_object("MaterialInterface", name)
            break
        except Exception:  # noqa: BLE001
            continue
    if parent is None:
        return None
    try:
        made = unrealsdk.find_object("MaterialInstanceConstant", "GD_Seventh.SJ_CritSolid")
    except Exception:  # noqa: BLE001
        made = unrealsdk.construct_object("MaterialInstanceConstant", home, "SJ_CritSolid", 0x4000)
    made.SetParent(parent)
    made.SetTextureParameterValue("p_Diffuse", diffuse)
    made.SetTextureParameterValue("p_Masked", mask)
    logging.info(f"[Fan the Hammer] solid CRITICAL! built on {parent._path_name()}")
    _solid = made
    return made


def _fth() -> Any:
    return sys.modules["seventh_slot.fan_the_hammer"]


def no_collision(sheet: Any) -> None:
    """
    Makes a sheet something you can only look at. SetCollision is refused on these actors, so
    without this a hidden sheet stays solid where it last stood: shots and the clone placement
    traces hit an invisible wall (2026-12-02).
    """
    try:
        sheet.SetCollision(False, False, False)
    except Exception:  # noqa: BLE001
        pass
    for target, names in (
        (sheet, ("bCollideActors", "bBlockActors", "bCollideWorld", "bProjTarget")),
        (sheet.StaticMeshComponent, ("CollideActors", "BlockActors", "BlockZeroExtent", "BlockNonZeroExtent", "BlockRigidBody")),
    ):
        if target is None:
            continue
        for name in names:
            try:
                setattr(target, name, False)
            except Exception:  # noqa: BLE001
                pass
    try:
        sheet.StaticMeshComponent.SetActorCollision(False, False, False)
    except Exception:  # noqa: BLE001
        pass


def _sheet(pc: Any, k: int, kind: Any, mesh: Any, material: Any) -> Any:
    sheet = _pool[k]() if k < len(_pool) else None
    if sheet is not None and not sheet.bDeleteMe:
        no_collision(sheet)
        return sheet
    at = pc.Pawn.Location
    sheet = pc.Spawn(kind, pc, "SJCrit", at, pc.Rotation, None, True)
    if sheet is None:
        return None
    no_collision(sheet)
    part = sheet.StaticMeshComponent
    part.SetStaticMesh(mesh, True)
    part.SetMaterial(0, material)
    part.CastShadow = False
    part.AbsoluteTranslation = True
    part.AbsoluteRotation = True
    part.AbsoluteScale = True
    pointer = WeakPointer(sheet)
    if k < len(_pool):
        _pool[k] = pointer
    else:
        _pool.append(pointer)
    return sheet


def _norm(v: tuple[float, float, float]) -> tuple[float, float, float]:
    size = math.sqrt(sum(c * c for c in v)) or 1.0
    return (v[0] / size, v[1] / size, v[2] / size)


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _show(sheet: Any, on: bool) -> None:
    sheet.SetHidden(not on)
    sheet.StaticMeshComponent.SetHidden(not on)


def start() -> None:
    """The drop: the word slams into the scene (if this use qualifies)."""
    global _born  # noqa: PLW0603
    clear()
    if not ENABLED:
        return
    fth = _fth()
    if not EVERY_USE and fth._chain + 1 < FROM_LINK:
        return
    pc = get_pc()
    if pc is None or pc.Pawn is None:
        return
    try:
        mesh = unrealsdk.find_object("StaticMesh", MESH)
        material = (_solid_material() if SOLID else None) or _red_material() or unrealsdk.find_object("MaterialInterface", MATERIAL)
        kind = unrealsdk.find_class("DynamicSMActor_Spawnable")
    except Exception:  # noqa: BLE001
        logging.info("[Fan the Hammer] the crit text isn't loaded on this map")
        return
    # The tunnel: the main target is the vanishing point, with perspective lines running
    # from it out past the edges of the screen. The word lies flat on one wall of that
    # tunnel, its length running along the lines toward the target, so it's big near
    # Samuel and shrinks away into the distance, leading the eye in. Which wall: towards the
    # golden-ratio corner of the view on the far side from the target, favouring up.
    at = pc.Pawn.Location
    eye = (at.X, at.Y, at.Z + pc.Pawn.BaseEyeHeight)
    rot = pc.Rotation
    yaw, pitch = rot.Yaw * math.pi / 32768, rot.Pitch * math.pi / 32768
    ahead = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
    target = fth._targets[0] if fth._targets else None
    if target is not None:
        tl = target.Location
        goal = (tl.X, tl.Y, tl.Z)
    else:
        goal = tuple(eye[i] + ahead[i] * DEPTH_DEFAULT for i in range(3))
    span = math.dist(eye, goal)
    if span < 300.0:
        return
    # A monument in the background: far off, out at the edge of the frame on the side away
    # from the target, on the upper golden-ratio line, giant enough to stand about
    # LETTER_SCREEN of the view tall. Upright, facing Samuel but turned toward the target so it
    # leans along the perspective lines, and planted on the ground if there's ground under it.
    right = (-math.sin(yaw), math.cos(yaw), 0.0)
    up = (-math.sin(pitch) * math.cos(yaw), -math.sin(pitch) * math.sin(yaw), math.cos(pitch))
    try:
        fov = float(pc.GetFOVAngle())
    except Exception:  # noqa: BLE001
        fov = 90.0
    half_w = math.tan(math.radians(fov) / 2)
    half_h = half_w * 9.0 / 16.0
    target_x = 0.5
    to_goal = tuple(goal[i] - eye[i] for i in range(3))
    ahead_goal = sum(to_goal[i] * ahead[i] for i in range(3))
    if ahead_goal > 1.0:
        target_x = 0.5 + 0.5 * sum(to_goal[i] * right[i] for i in range(3)) / (ahead_goal * half_w)
    preferred = -1.0 if target_x > 0.5 else 1.0  # the far side of the frame from the target

    def place(sign: float, screen_y: float, depth_scale: float) -> tuple:
        """One candidate spot: (centre, along, out, size, letters_high, reach, share visible)."""
        screen_x = 0.5 + sign * (0.5 - EDGE)
        sx, sy = (screen_x - 0.5) * 2 * half_w, (0.5 - screen_y) * 2 * half_h
        aim = _norm(tuple(ahead[i] + right[i] * sx + up[i] * sy for i in range(3)))
        depth = max(FAR[0], min(FAR[1], span * FAR_TIMES)) * depth_scale
        reach = depth
        try:
            hit, where, _normal = fth._trace_surface(pc, eye, tuple(eye[i] + aim[i] * depth for i in range(3)))
            if hit is not None and "Pawn" not in hit:
                reach = max(FAR[0] * 0.5, math.dist(eye, where))
        except Exception:  # noqa: BLE001
            pass
        point = tuple(eye[i] + aim[i] * reach for i in range(3))
        letters_high = 2 * reach * half_h * LETTER_SCREEN
        size = letters_high / (MESH_SIZE / 2 * (LETTER_BAND[1] - LETTER_BAND[0]))
        back_to_eye = math.atan2(eye[1] - point[1], eye[0] - point[0])
        toward_goal = math.atan2(goal[1] - point[1], goal[0] - point[0])
        turn = (toward_goal - back_to_eye + math.pi) % (2 * math.pi) - math.pi
        face_yaw = back_to_eye + max(-math.radians(TURN), min(math.radians(TURN), turn))
        face = (math.cos(face_yaw), math.sin(face_yaw), 0.0)
        along = (-face[1], face[0], 0.0)
        if sum(along[i] * right[i] for i in range(3)) < 0:
            along = tuple(-c for c in along)
        out = tuple(-c for c in face)
        base = point[2] - letters_high / 2
        try:
            hit, where, _normal = fth._trace_surface(
                pc, (point[0], point[1], point[2] + 200.0), (point[0], point[1], point[2] - letters_high * 1.5),
            )
            if hit is not None:
                base = where[2]
        except Exception:  # noqa: BLE001
            pass
        centre = (point[0], point[1], base)
        # How much of the word Samuel can actually see: rays to a grid over the letters.
        word_long = MESH_SIZE * size * 0.82  # the letters' run across the card
        seen = total = 0
        for gx in range(VIS_GRID[0]):
            for gy in range(VIS_GRID[1]):
                u = (gx + 0.5) / VIS_GRID[0] - 0.5
                v = (gy + 0.5) / VIS_GRID[1]
                spot = tuple(centre[i] + along[i] * u * word_long for i in range(3))
                spot = (spot[0], spot[1], spot[2] + v * letters_high)
                total += 1
                try:
                    hit, where, _normal = fth._trace_surface(pc, eye, spot)
                    if hit is None or math.dist(eye, where) >= math.dist(eye, spot) - letters_high * 0.15:
                        seen += 1
                except Exception:  # noqa: BLE001
                    seen += 1
        return centre, along, out, size, letters_high, reach, seen / max(1, total), sign

    tries = [(preferred, FRAME_Y, 1.0)]
    for sign in (preferred, -preferred):
        for screen_y in (FRAME_Y, 0.25, 0.5):
            for depth_scale in (1.0, 0.618, 1.618, 0.382):
                if (sign, screen_y, depth_scale) not in tries:
                    tries.append((sign, screen_y, depth_scale))
    best = None
    for k, args in enumerate(tries):
        if k >= VIS_TRIES:
            break
        candidate = place(*args)
        if best is None or candidate[6] > best[6]:
            best = candidate
        if candidate[6] >= VISIBLE:
            break
    centre, along, out, size, letters_high, reach, visible, sign = best
    length = MESH_SIZE * size
    tall = (0.0, 0.0, 1.0)
    facing = fth._rotation_from_axes(along, tall)
    scale = unrealsdk.make_struct("Vector", X=size, Y=1.0, Z=size)
    gap = letters_high * THICK / LAYERS  # golden-ratio thick, spread over the layers
    middle = reach
    for k in range(LAYERS):
        sheet = _sheet(pc, k, kind, mesh, material)
        if sheet is None:
            continue
        # The plane hangs from its bottom corner: back half its length, feet on the ground,
        # then stacked outward for depth.
        spot = [centre[i] - along[i] * 128.0 * size + out[i] * gap * k for i in range(3)]
        spot[2] -= MESH_SIZE / 2 * size * LETTER_BAND[0]  # the letters' feet, not the card's, on the ground
        part = sheet.StaticMeshComponent
        part.SetMaterial(0, material)
        part.SetTranslation(unrealsdk.make_struct("Vector", X=spot[0], Y=spot[1], Z=spot[2]))
        part.SetRotation(facing)
        # One-sided text: every other layer is flipped through its thickness, which flips which
        # side draws, so the block shows from whichever side it's seen.
        part.SetScale3D(unrealsdk.make_struct("Vector", X=scale.X, Y=-1.0 if (k % 2 and not SOLID) else 1.0, Z=scale.Z))
        _show(sheet, False)
        _shown.append(WeakPointer(sheet))
    logging.info(f"[Fan the Hammer] CRITICAL! {length / 100:.0f} m long, {middle / 100:.0f} m out, {'right' if sign > 0 else 'left'} edge, {visible:.0%} visible")
    _born = time.perf_counter()


def tick() -> None:
    """Every frame: glitches it in, then holds it, then hides it."""
    if not _shown:
        return
    age = time.perf_counter() - _born
    if age >= LIFE:
        clear()
        return
    for k, pointer in enumerate(_shown):
        sheet = pointer()
        if sheet is None:
            continue
        if age < GLITCH_IN:
            # Flickering in, the front layers first.
            on = random.random() < (age / GLITCH_IN) * (1.2 - 0.12 * k)
        else:
            on = True
        try:
            _show(sheet, on)
        except Exception:  # noqa: BLE001
            pass


def clear() -> None:
    for pointer in _shown:
        sheet = pointer()
        if sheet is not None:
            try:
                _show(sheet, False)
            except Exception:  # noqa: BLE001
                pass
    _shown.clear()
