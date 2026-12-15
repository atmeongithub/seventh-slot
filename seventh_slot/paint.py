"""
Glitches pieces of scenery while Fan the Hammer runs.

Where they go: the clones sit on a golden spiral round the main target. The scenery is
chosen on the same spiral shifted half a step, so each glitching piece falls in the gap
between two clones and the two patterns fill the picture together.

How it looks, in two layers:

1. In the world: a see-through copy of the piece laid over it. It flickers on and off,
   jumps sideways as if the picture has torn, and now and then flashes solid.
2. On the screen: hard bars of colour drawn over the piece after the black-and-white
   time effect has been applied, so they stay in full colour on top of it.

Only separate scenery objects can be used. The ground itself can't.
"""

from __future__ import annotations

import ctypes
import math
import random
import struct
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

import unrealsdk
from mods_base import ENGINE
from unrealsdk import logging
from unrealsdk.unreal import WeakPointer

from . import palette

Point = tuple[float, float, float]

GOLDEN_RATIO = (1.0 + math.sqrt(5.0)) / 2.0
GOLDEN_ANGLE = math.tau * (1.0 - 1.0 / GOLDEN_RATIO)

ENABLED = True
# The textured-tile glitch, as it was in the 14:56 clip of 2026-11-16 that the user asked to go back to.
# The scenery is found by casting rays out from Samuel's eye on a golden spiral.
RAYS = 144  # how many rays are cast
RAY_LENGTH = 60000.0  # how far each ray goes, in game units: 600 metres
RAY_REACH = 48.0  # degrees from the main target that the outermost ray points
TILES_MAX = (26, 44)  # the most pieces taken, with no Delirium and at full
TILE_BIGGEST = 6000.0  # (old) nothing bigger than this across its middle, in game units
TILE_LOOKS_MAX = 26.0  # nothing that looks bigger than this, in degrees across its half-width
TILE_LOOKS_BIG = 11.0  # a piece that looks bigger than this counts as a big one
# The foreground: pieces this close get places of their own and may look bigger.
FOREGROUND_RANGE = 1400.0  # game units from Samuel; about 14 metres
FOREGROUND_PIECES = (3, 5)  # how many, with no Delirium and at full
FOREGROUND_LOOKS_MAX = 40.0  # degrees across its half-width
FOREGROUND_RAYS = 55  # extra rays cast across the lower part of the view to find it
FOREGROUND_WIDTH = 42.0  # degrees either side of straight ahead
FOREGROUND_DROP = (7.0, 30.0)  # degrees below straight ahead, nearest and furthest down
FOREGROUND_SHARE = 0.146  # of the view, on top of the rest
# The mountains: real rocks and cliffs a long way off, found by a fan of rays along the skyline.
MOUNTAIN_RANGE = 9000.0  # game units from Samuel; anything further counts as distant
MOUNTAIN_PIECES = (3, 5)  # how many light, with no Delirium and at full: the biggest-looking first
MOUNTAIN_RAYS = 55
MOUNTAIN_RISE = (1.0, 24.0)  # degrees above level, lowest and highest
BIG_PIECES = (2, 4)  # how many big ones may light, with no Delirium and at full: the ones nearest the target
# How much of the view the lit pieces may cover between them, with no Delirium and at full.
# The second is the small part of a golden split, 38%; the first is the small part of that, 24%.
COVER_SHARE = (0.236, 0.382)
SCREEN_AREA = 90.0 * 56.0  # the view, in square degrees, near enough
TILE_COUNT = 8  # (old) how many pieces of scenery glitch
TILE_SIZE = (2.0, 16.0)  # how big a piece must look, in degrees across its half-width
TILE_IDEAL = 6.0  # pieces that look about this big are preferred
# The see-through look: adds light on top of the scenery's own texture.
MATERIALS = (
    "FX_CharacterAbilities.Smesh.Digistruct_Sides_Smesh",
    "FX_CREA_Constructor.Materials.Mat_Digistruct_Cylinder",
)
# The hard look it flashes to now and then: a solid glowing slab.
FLASH_MATERIAL = "FX_CharacterAbilities.Materials.Mat_DigistructCube_Face"
# Where a scenery component keeps its position, turn and size, as bytes into the object.
# Found by searching live objects; every overlay is checked against it before it's kept.
MATRIX_OFFSET = 0x90

COUNT = 5  # how many patches of scenery glitch, with no Delirium
REACH = 44.0  # degrees from the main target that the outermost point sits (as the clones')
INNER = 0.3  # the spiral starts this far out, as a share of its reach (as the clones')
MATCH_WITHIN = 16.0  # a piece must be this close to its spiral point, in degrees
RANGE = (250.0, 7000.0)  # how near and far a piece can be, in unreal units
APPARENT_SIZE = (3.0, 22.0)  # how big it must look, in degrees across its half-width
IDEAL_SIZE = 14.0  # pieces that look about this big are preferred: wall and floor sized
VIEW_HALF_ANGLE = 48.0

# The flicker. Times are real seconds, so it stays frantic while the game is slowed.
FLICKER_GAP = (0.03, 0.13)  # how long each state lasts
HIDDEN_CHANCE = 0.3  # how often a state is "gone"
FLASH_CHANCE = 0.3 # how often a state is the solid slab
TEAR_CHANCE = 0.3  # how often it jumps well out of place
JITTER = 0.03  # the usual jump, as a share of the piece's size
TEAR = 0.16  # a big jump

# The screen bars.
# Colour drawn onto the screen itself, over the top of everything. OFF for now at the
# user's request (2026-11-16): it was there to get round the screen filter, and that's gone.
DRAW_BARS = False
BARS = (2, 5)  # how many per piece per state
BAR_COLORS = ((255, 20, 35), (0, 245, 235), (255, 255, 255), (255, 20, 35))  # red twice: it's his colour
BAR_ALPHA = (110, 230)
BRACKET_COLOR = (255, 20, 35, 255)

# The colour wash laid over each glitching piece, on top of the black-and-white.
WASH_COLORS = ((255, 20, 35), (255, 20, 35), (0, 245, 235), (255, 0, 160))
BOX_SHARE = (0.3, 0.75)  # the most of the screen one piece's colour may cover: empty, full Delirium
WASH_ALPHA = 95  # out of 255
WASH_ALPHA_TEAR = 170
DRAW_PATTERN = True  # also draw the digistruct pattern itself, in colour, across each piece
PATTERN_MATERIAL = "FX_IO_Digistruct.Materials.Mat_DigistructPaneMaster"

# How Delirium grows it, from empty (0) to full (1).
COUNT_AT_FULL = 8  # pieces, up from COUNT
MAX_SIZE_AT_FULL = 42.0  # degrees across its half-width, up from APPARENT_SIZE's top
IDEAL_SIZE_AT_FULL = 22.0  # up from IDEAL_SIZE

NEIGHBOURS = 3  # how many touching pieces each tagged piece takes with it
NEIGHBOUR_REACH = 0.8  # how big a gap to a neighbour is allowed, as a share of the piece's size

DOMINANCE_PULL = 6.0 # how hard pieces wearing the scene's dominant surfaces are preferred
# The chain. Real seconds.
CHAIN_DELAY = 0.15  # before the first piece lights
START_DELAY = 0.0  # set by the skill: the build-up before the shutter, when nothing lights yet
CHAIN_TIME = 2.5  # from the first piece lighting to the last
# Coming on: a patch flickers for this long as the chain reaches it, then holds steady.
FLICKER_IN = 0.45
FLICKER_IN_GAP = (0.03, 0.07)  # how long each flicker state lasts
FLICKER_IN_ON = 0.55  # how often a flicker state is lit
# What a lit patch wears: a solid glow in the class mod's colour that fills the whole piece,
# so a patch reads as a chunk of the place and not as lines running over it.
SCENERY_FILL = True
SCENERY_BRIGHTNESS = 2.0
# The beam drawn across the screen from patch to patch as the chain lights them.
DRAW_BEAM = False  # off at the user's request (2026-11-16): nothing is drawn on the screen
BEAM_WIDTH = 3  # pixels
# The ground of the picture: golden squares whirling in to the main target.
SQUARES = 11  # how many squares the frame is cut into
COMPOSITION_MAX = 1.9  # the rectangle the squares are cut from is at most this many screens wide
SWAP_AT = 0.9  # at this much Delirium the lit and unlit squares swap: the glitch takes the big share
GROUND_SIZE = (1.5, 32.0)  # how big a piece must look to be used, in degrees across its half-width
SQUARE_QUOTA = 34  # pieces in the largest lit square; each smaller one gets fewer
MAX_PIECES = 80  # across the whole picture
BUILD_PER_FRAME = 8  # overlays made per frame, so the skill doesn't hitch as it starts
# The stamps: each lit square is stamped onto the world as a decal, thrown out from Samuel's eye.
STAMP_MATERIAL = "FX_Shared_MasterShaders.Materials.Decals.Decal_Parent_Unlit_Translucent"
STAMP_PICTURES = (  # the picture inside a stamp; the first the game has loaded is used
    "FX_Shared_Digistruct.Textures.Tex_Cube_Scanlines",
    "FX_Shared_Digistruct.Textures.GrainyScanLines",
)
STAMP_BRIGHTNESS = 6.0
STAMP_OPACITY = 1.0
STAMP_RANGE = 9000.0  # how far out to look for a surface, in game units
STAMP_DEPTH = 0.6  # how far through the scene a stamp reaches, as a share of its size
STAMP_MIN_PIXELS = 40.0  # squares smaller than this on screen aren't worth stamping
STAMP_LIFE = 14.0  # seconds before the game clears a stamp away by itself
ARC_STEPS = 6  # straight pieces per quarter turn of the spiral
LINK_TIME = 0.22  # how long the line from one piece to the next stays drawn
# The tear, on the last shots. Real seconds.
TEAR_TIME = 0.28
# Whether the glitch tears as soon as time is released. Off: it stays lit right through the
# mag dump and tears on the last shots.
TEAR_AT_RELEASE = False
RELEASE_HOLD = 0.4  # after the release, the frantic flicker lasts this long, then it tears
RELEASE_SPEED_UP = 0.4  # ... with each flicker state this much as long as before
TEAR_THROW = (0.4, 1.3)  # how far pieces are thrown, as a share of their size
TEAR_BARS = (6, 10)


@dataclass
class _Piece:
    owner: WeakPointer
    overlay: WeakPointer
    home: Point  # where the overlay belongs
    origin: Point  # the middle of the piece, in the world
    radius: float
    look: Any  # the see-through material
    shown: bool = False
    next_change: float = 0.0
    starts_at: float = 0.0  # when the chain reaches it
    settled: bool = False  # it has finished flickering on and is holding steady
    backing: bool = False  # this is the solid layer under a lit piece, not the lit layer itself
    group: int = 0  # a tagged piece and the neighbours it took with it share a group
    extent: Point = (50.0, 50.0, 50.0)  # half its size along each world axis
    # The colour wash: left, top, width, height as shares of its screen area, and a colour.
    wash: tuple[float, float, float, float, tuple[int, int, int]] = (0.0, 0.0, 1.0, 1.0, (255, 20, 35))
    bars: list[tuple[float, float, float, float, tuple[int, int, int], int]] = field(
        default_factory=list,
    )


_pieces: list[_Piece] = []
# Scenery chosen but not yet given its overlay: the piece, its square, when that square lights.
_pending: list[tuple[WeakPointer, int, float]] = []
# The golden spiral for the beam: points out in the world, each with when it's drawn.
_spiral: list[tuple[Point, float]] = []
_flash: Any = None
_tile: Any = None  # the digistruct pattern drawn on screen
_intensity = 0.0  # this use's Delirium, 0 to 1
_tear_until = 0.0  # while now is before this, everything is being torn apart
_torn = False  # the tear has happened; everything stays gone afterwards
_centre: Point = (0.0, 0.0, 0.0)  # the main target, which the tear throws things away from
_rect_works = True
last_report = ""


def _find_material(path: str) -> Any:
    for cls in ("Material", "MaterialInstanceConstant"):
        try:
            found = unrealsdk.find_object(cls, path)
        except Exception:  # noqa: BLE001
            found = None
        if found is not None:
            return found
    return None


def _material() -> Any:
    for path in MATERIALS:
        found = _find_material(path)
        if found is not None:
            return found
    return None


def _matrix(comp: Any) -> tuple[float, ...]:
    return struct.unpack_from("<16f", ctypes.string_at(comp._get_address() + MATRIX_OFFSET, 64))


def _overlay(comp: Any, material: Any) -> _Piece | None:
    """
    Lays a see-through copy of a piece of scenery exactly over it, wearing the material.

    The original is left alone, so its own texture stays visible underneath. The copy is put
    in the same place by reading where the original is, and then checked: if it didn't land
    exactly on top, it's taken away again.
    """
    m = _matrix(comp)
    if abs(m[15] - 1.0) > 1e-3 or not all(math.isfinite(v) for v in m):
        return None
    x_axis, y_axis, z_axis = m[0:3], m[4:7], m[8:11]
    sx, sy, sz = (math.sqrt(sum(c * c for c in axis)) for axis in (x_axis, y_axis, z_axis))
    if min(sx, sy, sz) < 0.01:
        return None
    forward = tuple(c / sx for c in x_axis)
    side = tuple(c / sy for c in y_axis)
    up = tuple(c / sz for c in z_axis)
    cross = (
        forward[1] * side[2] - forward[2] * side[1],
        forward[2] * side[0] - forward[0] * side[2],
        forward[0] * side[1] - forward[1] * side[0],
    )
    if sum(a * b for a, b in zip(cross, up, strict=True)) < 0.0:
        sy = -sy  # a mirrored piece
    yaw = math.atan2(forward[1], forward[0])
    pitch = math.atan2(forward[2], math.hypot(forward[0], forward[1]))
    right = (-math.sin(yaw), math.cos(yaw), 0.0)
    head = (-math.sin(pitch) * math.cos(yaw), -math.sin(pitch) * math.sin(yaw), math.cos(pitch))
    roll = math.atan2(
        sum(a * b for a, b in zip(up, right, strict=True)),
        sum(a * b for a, b in zip(up, head, strict=True)),
    )

    owner = comp.Owner
    new = unrealsdk.construct_object("StaticMeshComponent", owner)
    new.StaticMesh = comp.StaticMesh
    new.Translation = unrealsdk.make_struct("Vector", X=m[12], Y=m[13], Z=m[14])
    new.Rotation = unrealsdk.make_struct(
        "Rotator",
        Pitch=int(pitch * 32768.0 / math.pi) & 0xFFFF,
        Yaw=int(yaw * 32768.0 / math.pi) & 0xFFFF,
        Roll=int(roll * 32768.0 / math.pi) & 0xFFFF,
    )
    new.Scale3D = unrealsdk.make_struct("Vector", X=sx, Y=sy, Z=sz)
    # It's only there to be looked at: no shadow, nothing can bump into it or shoot it.
    for name in (
        "CastShadow", "bAcceptsLights", "CollideActors", "BlockActors",
        "BlockZeroExtent", "BlockNonZeroExtent", "BlockRigidBody",
    ):
        try:
            setattr(new, name, False)
        except Exception:  # noqa: BLE001
            pass
    owner.AttachComponent(new)
    placed = _matrix(new)
    exact = (
        max(abs(a - b) for a, b in zip(m[:12], placed[:12], strict=True)) < 0.02
        and max(abs(a - b) for a, b in zip(m[12:15], placed[12:15], strict=True)) < 1.0
    )
    if not exact:
        owner.DetachComponent(new)
        return None
    for i in range(new.GetNumElements()):
        new.SetMaterial(i, material)
    bounds = comp.Bounds
    return _Piece(
        owner=WeakPointer(owner),
        overlay=WeakPointer(new),
        home=(m[12], m[13], m[14]),
        origin=(bounds.Origin.X, bounds.Origin.Y, bounds.Origin.Z),
        radius=bounds.SphereRadius,
        look=WeakPointer(material),
        extent=(bounds.BoxExtent.X, bounds.BoxExtent.Y, bounds.BoxExtent.Z),
    )


def _whirling_squares(x: float, y: float, w: float, h: float, count: int) -> list[tuple]:
    """
    Cuts a golden rectangle into its whirling squares.

    Take a square off the left, and what's left is a smaller golden rectangle standing on
    end; take a square off the top of that, then the right, then the bottom, and round
    again. The squares spiral inward and close on one point, the eye.

    Returns, for each square: (left, top, side), then where the spiral's arc enters it,
    where it leaves, and the corner the arc swings round.
    """
    out: list[tuple] = []
    for k in range(count):
        cut = k % 4
        if cut == 0:  # from the left
            s = h
            out.append(((x, y, s), (x, y + s), (x + s, y), (x + s, y + s)))
            x, w = x + s, w - s
        elif cut == 1:  # from the top
            s = w
            out.append(((x, y, s), (x, y), (x + s, y + s), (x, y + s)))
            y, h = y + s, h - s
        elif cut == 2:  # from the right
            s = h
            out.append(((x + w - s, y, s), (x + w, y), (x + w - s, y + s), (x + w - s, y)))
            w = w - s
        else:  # from the bottom
            s = w
            out.append(((x, y + h - s, s), (x + s, y + h), (x, y + h - s), (x + s, y + h - s)))
            h = h - s
    return out


def _compose(screen_size: tuple[float, float], eye_at: tuple[float, float]) -> list[tuple]:
    """
    Lays the whirling squares over the screen so that their eye sits on the main target.

    The rectangle can be flipped left to right and top to bottom; whichever way round fits
    the screen best with the eye where it has to be is the one used.
    """
    width, height = screen_size
    # Where the eye falls in a rectangle that hasn't been flipped, as shares of its sides.
    unit = _whirling_squares(0.0, 0.0, GOLDEN_RATIO, 1.0, 16)
    last, _a, _b, _c = unit[-1]
    eye_x, eye_y = (last[0] + last[2] / 2.0) / GOLDEN_RATIO, last[1] + last[2] / 2.0

    best = None
    for flip_x in (False, True):
        for flip_y in (False, True):
            fx = 1.0 - eye_x if flip_x else eye_x
            fy = 1.0 - eye_y if flip_y else eye_y
            # How wide the rectangle must be to cover the whole screen from here.
            need = max(
                eye_at[0] / fx, (width - eye_at[0]) / (1.0 - fx),
                GOLDEN_RATIO * eye_at[1] / fy, GOLDEN_RATIO * (height - eye_at[1]) / (1.0 - fy),
            )
            if best is None or need < best[0]:
                best = (need, flip_x, flip_y, fx, fy)
    need, flip_x, flip_y, fx, fy = best
    long_side = min(need, width * COMPOSITION_MAX)
    short_side = long_side / GOLDEN_RATIO
    left, top = eye_at[0] - fx * long_side, eye_at[1] - fy * short_side

    def place(point: tuple[float, float]) -> tuple[float, float]:
        px = (long_side - point[0]) if flip_x else point[0]
        py = (short_side - point[1]) if flip_y else point[1]
        return (left + px, top + py)

    placed = []
    for (sx, sy, side), enter, leave, corner in _whirling_squares(0.0, 0.0, long_side, short_side, SQUARES):
        a, b = place((sx, sy)), place((sx + side, sy + side))
        box = (min(a[0], b[0]), min(a[1], b[1]), side)
        placed.append((box, place(enter), place(leave), place(corner)))
    return placed


@dataclass
class _Stamp:
    """One golden square of the ground, stamped onto the world."""

    location: Point  # where on the surface it's centred
    pitch: int  # which way it's projected, in the game's angle units
    yaw: int
    side: float  # how big it is, in game units
    depth: float  # how far through the scene it reaches
    starts_at: float  # when the chain reaches it
    square: int  # which of the whirling squares it is
    decal: WeakPointer | None = None
    failed: bool = False
    shown: bool = False
    settled: bool = False
    next_change: float = 0.0


_stamps: list[_Stamp] = []
_stamp_materials: dict[tuple[int, int, int], Any] = {}


def _stamp_material(color: tuple[int, int, int]) -> Any:
    """
    The material a stamp is made of, in one colour. One is made per colour and kept.

    It's the game's own plain decal, the kind used for marks on the ground, given a colour
    and a digistruct picture. Being a decal it lands on the terrain itself as well as on
    scenery, which nothing else here can do.
    """
    made = _stamp_materials.get(color)
    if made is not None:
        return made
    try:
        base = unrealsdk.find_object("DecalMaterial", STAMP_MATERIAL)
        home = unrealsdk.find_object("Package", "GD_Seventh")
    except Exception:  # noqa: BLE001
        return None
    name = f"Stamp_{color[0]}_{color[1]}_{color[2]}"
    try:
        made = unrealsdk.find_object("MaterialInstanceConstant", f"GD_Seventh.{name}")
    except Exception:  # noqa: BLE001
        made = unrealsdk.construct_object("MaterialInstanceConstant", home, name, KEEP_ALIVE)
        made.SetParent(base)
    made.SetVectorParameterValue("Color_Multiplier", unrealsdk.make_struct(
        "LinearColor",
        R=color[0] / 255.0 * STAMP_BRIGHTNESS, G=color[1] / 255.0 * STAMP_BRIGHTNESS,
        B=color[2] / 255.0 * STAMP_BRIGHTNESS, A=1.0,
    ))
    made.SetScalarParameterValue("Opacity", STAMP_OPACITY)
    for path in STAMP_PICTURES:
        try:
            made.SetTextureParameterValue("Decal_Diffuse", unrealsdk.find_object("Texture2D", path))
            break
        except Exception:  # noqa: BLE001
            continue
    _stamp_materials[color] = made
    return made


def begin(
    eye: Point,
    view: Point,
    target: Point,
    spin: float,
    ray: Callable[[Point, Point], tuple[Any, Point | None]] | None = None,
    intensity: float = 0.0,
    screen: Any = None,
) -> int:
    """
    Picks the scenery that glitches, by looking out from Samuel's eye.

    A fan of rays is cast from his point of view, laid out as a golden spiral round the main
    target and reaching to the edges of the screen. Whatever piece of scenery each ray lands
    on is, by definition, something he can see, so that piece is taken. That gives a good
    share of the visible scene, and nothing hidden.

    Args:
        eye: Where Samuel is looking from.
        view: The direction he's looking, unit length.
        target: Where the main target is.
        spin: This use's random turn of the spiral, shared with the clones' spiral.
        ray: Given two points, the piece of scenery a straight line between them first
             lands on (or None) and where.
        intensity: Delirium, 0 to 1. More of it takes more of the scene.
        screen: Unused here; kept so callers don't change.
    Returns:
        How many pieces were chosen.
    """
    global last_report, _centre, _tear_until  # noqa: PLW0603
    end()
    try:
        from . import settings  # noqa: PLC0415

        detail = settings.detail()
    except Exception:  # noqa: BLE001
        detail = 1.0
    if detail <= 0.0:
        return 0  # the player turned the glitch scenery off
    intensity *= detail
    if not ENABLED or ray is None:
        return 0
    try:
        _centre = target
        _tear_until = 0.0
        _sky_begin()
        towards = (target[0] - eye[0], target[1] - eye[1], target[2] - eye[2])
        length = math.sqrt(sum(c * c for c in towards)) or 1.0
        centre = (towards[0] / length, towards[1] / length, towards[2] / length)
        flat = math.hypot(centre[0], centre[1]) or 1.0
        across = (-centre[1] / flat, centre[0] / flat, 0.0)
        up = (
            centre[1] * across[2] - centre[2] * across[1],
            centre[2] * across[0] - centre[0] * across[2],
            centre[0] * across[1] - centre[1] * across[0],
        )
        if up[2] < 0.0:
            up = (-up[0], -up[1], -up[2])

        most = round(TILES_MAX[0] + (TILES_MAX[1] - TILES_MAX[0]) * max(0.0, min(1.0, intensity)))
        min_dot = math.cos(math.radians(VIEW_HALF_ANGLE))
        found: dict[int, tuple[int, Any]] = {}  # each piece, with the first ray that found it
        misses = {"sky": 0, "ground": 0, "other": 0, "off screen": 0}
        too_big = 0
        fan: list[tuple[int, Point]] = []
        for step in range(1, RAYS + 1):
            angle = spin + step * GOLDEN_ANGLE
            radius = math.radians(RAY_REACH) * math.sqrt(step / RAYS)
            sideways = math.tan(radius) * math.cos(angle)
            upward = math.tan(radius) * math.sin(angle) / GOLDEN_RATIO
            fan.append((step, (
                centre[0] + across[0] * sideways + up[0] * upward,
                centre[1] + across[1] * sideways + up[1] * upward,
                centre[2] + across[2] * sideways + up[2] * upward,
            )))
        # A second fan for the foreground: across the lower part of what Samuel sees, where
        # the spiral round the target hardly reaches. Laid out by golden steps as well.
        level_flat = math.hypot(view[0], view[1]) or 1.0
        right = (-view[1] / level_flat, view[0] / level_flat, 0.0)
        for k in range(1, FOREGROUND_RAYS + 1):
            sideways = math.tan(math.radians(FOREGROUND_WIDTH)) * (((k / GOLDEN_RATIO) % 1.0) * 2.0 - 1.0)
            low, high = FOREGROUND_DROP
            drop = math.tan(math.radians(low + (high - low) * ((k / GOLDEN_RATIO**2) % 1.0)))
            fan.append((RAYS + k, (
                view[0] + right[0] * sideways,
                view[1] + right[1] * sideways,
                view[2] - drop,
            )))
        # A third fan for the skyline: across the view and a little above level, where the
        # mountains stand.
        for k in range(1, MOUNTAIN_RAYS + 1):
            sideways = math.tan(math.radians(FOREGROUND_WIDTH)) * (((k / GOLDEN_RATIO) % 1.0) * 2.0 - 1.0)
            low, high = MOUNTAIN_RISE
            rise = math.tan(math.radians(low + (high - low) * ((k / GOLDEN_RATIO**2) % 1.0)))
            fan.append((RAYS + FOREGROUND_RAYS + k, (
                view[0] / level_flat + right[0] * sideways,
                view[1] / level_flat + right[1] * sideways,
                rise,
            )))
        for step, direction in fan:
            size = math.sqrt(sum(c * c for c in direction))
            direction = (direction[0] / size, direction[1] / size, direction[2] / size)
            if sum(d * v for d, v in zip(direction, view, strict=True)) < min_dot:
                misses["off screen"] += 1
                continue
            far = (
                eye[0] + direction[0] * RAY_LENGTH, eye[1] + direction[1] * RAY_LENGTH,
                eye[2] + direction[2] * RAY_LENGTH,
            )
            comp, _where = ray(eye, far)
            if comp is None:
                misses["sky"] += 1
                continue
            kind = comp.Class.Name
            if kind != "StaticMeshComponent":
                misses["ground" if "Terrain" in kind else "other"] += 1
                continue
            address = comp._get_address()
            if address not in found:
                try:
                    bounds = comp.Bounds
                    middle = bounds.Origin
                    away = math.dist(eye, (middle.X, middle.Y, middle.Z))
                    # Not the huge slabs: nothing Samuel is standing inside or right up
                    # against, and nothing that would fill a big part of the view by itself.
                    near = away < FOREGROUND_RANGE
                    # Never something Samuel is standing inside; near things may be closer.
                    if comp.StaticMesh is None or away < bounds.SphereRadius * (0.75 if near else 1.2):
                        too_big += 1
                        continue
                    looks = math.degrees(math.atan2(bounds.SphereRadius, away))
                    if looks > (FOREGROUND_LOOKS_MAX if near else TILE_LOOKS_MAX):
                        too_big += 1
                        continue
                except Exception:  # noqa: BLE001
                    continue
                found[address] = (step, comp, looks, near, away)

        # Keep the ones nearest the middle of the spiral if there are too many, then light
        # them from the outside in, so the glitch closes on the target and gathers pace.
        # Take them from the middle of the spiral outward, but stop adding once they would
        # cover more than their share of the picture. The share is the smaller part of a
        # golden split, a little more with Delirium, so the untouched world always has the
        # larger part.
        share = COVER_SHARE[0] + (COVER_SHARE[1] - COVER_SHARE[0]) * max(0.0, min(1.0, intensity))
        budget = share * SCREEN_AREA
        covered = 0.0
        chosen = []
        level = max(0.0, min(1.0, intensity))
        big_left = round(BIG_PIECES[0] + (BIG_PIECES[1] - BIG_PIECES[0]) * level)
        # The foreground gets its own places first, so the near part of the picture is
        # never left out: a few of the nearest pieces, with their own share of the view.
        fore_left = round(FOREGROUND_PIECES[0] + (FOREGROUND_PIECES[1] - FOREGROUND_PIECES[0]) * level)
        fore_budget = FOREGROUND_SHARE * SCREEN_AREA
        fore_covered = 0.0
        taken: set[int] = set()
        for step, comp, looks, near, _away in sorted(found.values(), key=lambda entry: entry[0]):
            area = math.pi * looks * looks * 0.5
            if not near or fore_left <= 0 or fore_covered + area > fore_budget:
                continue
            fore_left -= 1
            fore_covered += area
            taken.add(comp._get_address())
            chosen.append((step, comp))
        fore_count = len(chosen)
        # The mountains get places of their own too: the biggest-looking pieces a long way
        # off, which are the rocks and cliffs standing on the skyline. They light last.
        peak_left = round(MOUNTAIN_PIECES[0] + (MOUNTAIN_PIECES[1] - MOUNTAIN_PIECES[0]) * level)
        peak_count = 0
        for _step, comp, looks, _near, away in sorted(found.values(), key=lambda entry: -entry[2]):
            if peak_left <= 0:
                break
            if away < MOUNTAIN_RANGE or comp._get_address() in taken:
                continue
            peak_left -= 1
            peak_count += 1
            taken.add(comp._get_address())
            chosen.append((-away, comp))
        for step, comp, looks, _near, _away in sorted(found.values(), key=lambda entry: entry[0]):
            if comp._get_address() in taken:
                continue
            area = math.pi * looks * looks * 0.5  # about half of its bounding circle is really it
            if len(chosen) >= most or covered + area > budget:
                continue
            if looks > TILE_LOOKS_BIG:
                # Big pieces are welcome, but only a few, and those nearest the middle of
                # the spiral, which is where the eye is being led.
                if big_left <= 0:
                    continue
                big_left -= 1
            covered += area
            chosen.append((step, comp))
        covered += fore_covered
        # The far ground: a few of the horizon pieces most nearly straight ahead. They light
        # last of the scenery, so the glitch runs from Samuel's feet out to the horizon.
        far_count = 0
        if FAR:
            ahead = []
            for held in _far:
                piece = held()
                if piece is None or piece.HiddenGame:
                    continue
                middle = piece.Bounds.Origin
                delta = (middle.X - eye[0], middle.Y - eye[1], middle.Z - eye[2])
                size = math.sqrt(sum(c * c for c in delta)) or 1.0
                # Only how far round it is matters; these are too big for up and down to mean much.
                flat_delta = math.hypot(delta[0], delta[1]) or 1.0
                flat_view = math.hypot(view[0], view[1]) or 1.0
                facing = (delta[0] * view[0] + delta[1] * view[1]) / (flat_delta * flat_view)
                if size > piece.Bounds.SphereRadius * 0.5 and facing >= math.cos(math.radians(FAR_VIEW)):
                    ahead.append((-facing, piece))
            ahead.sort(key=lambda pair: pair[0])
            for n, (_facing, piece) in enumerate(ahead[:round(FAR_PIECES[0] + (FAR_PIECES[1] - FAR_PIECES[0]) * level)]):
                chosen.append((-1 - n, piece))
                far_count += 1
        chosen.sort(key=lambda pair: pair[0])
        chosen.reverse()
        weights = [GOLDEN_RATIO ** -(n * 0.25) for n in range(len(chosen))]
        scale = CHAIN_TIME / (sum(weights) or 1.0)
        started = time.perf_counter() + CHAIN_DELAY + START_DELAY
        for n, (_step, comp) in enumerate(chosen):
            _pending.append((WeakPointer(comp), n, started))
            started += weights[n] * scale
        # The moon and the station come on last of all, one after the other.
        started += SKY_HOLD_AFTER
        for piece in _sky:
            if piece.lights_at:
                piece.lights_at = started
                started += SKY_HOLD_GAP
        last_report = (
            f"{len(chosen)} pieces of scenery ({fore_count} in the foreground, {peak_count} mountains, "
            f"{far_count} backdrop of {len(_far)} known) taken from {len(fan)} rays "
            f"({len(found)} different pieces seen, {too_big} ray hits on pieces too big or too close; "
            f"about {covered / SCREEN_AREA:.0%} of the view; rays that found none: {misses})"
        )
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] scenery paint failed:\n" + traceback.format_exc())
    return len(_pending)


def _spawn_stamp(stamp: _Stamp) -> None:
    """Stamps one square onto the world."""
    stamp.failed = True  # unless it works
    material = _stamp_material(palette.main())
    if material is None:
        return
    manager = ENGINE.GetCurrentWorldInfo().MyDecalManager
    if manager is None:
        return
    decal = manager.SpawnDecal(
        material,
        unrealsdk.make_struct("Vector", X=stamp.location[0], Y=stamp.location[1], Z=stamp.location[2]),
        unrealsdk.make_struct("Rotator", Pitch=stamp.pitch, Yaw=stamp.yaw, Roll=0),
        stamp.side, stamp.side, stamp.depth,
        False, 0.0, None, True, False, "None", -1, -1, STAMP_LIFE,
    )
    if isinstance(decal, tuple):
        decal = decal[0]
    if decal is None:
        return
    stamp.decal = WeakPointer(decal)
    stamp.failed = False


def _update_stamps(now: float, tearing: bool, over: bool) -> None:
    """Brings each stamped square on as the chain reaches it, and takes them off at the end."""
    for stamp in _stamps:
        try:
            if stamp.failed or now < stamp.starts_at:
                continue
            if stamp.decal is None:
                if over or _tear_at:
                    stamp.failed = True  # too late to be worth stamping
                    continue
                _spawn_stamp(stamp)
                stamp.shown = True
                continue
            decal = stamp.decal()
            if decal is None:
                continue
            if over:
                if stamp.shown:
                    decal.SetHidden(True)
                    stamp.shown = False
                continue
            if tearing:
                if now >= stamp.next_change:
                    stamp.next_change = now + random.uniform(0.02, 0.05)
                    stamp.shown = random.random() < 0.5
                    decal.SetHidden(not stamp.shown)
                continue
            if stamp.settled:
                continue
            if now >= stamp.starts_at + FLICKER_IN:
                decal.SetHidden(False)
                stamp.shown = True
                stamp.settled = True
            elif now >= stamp.next_change:
                stamp.next_change = now + random.uniform(*FLICKER_IN_GAP)
                stamp.shown = random.random() < FLICKER_IN_ON
                decal.SetHidden(not stamp.shown)
        except Exception:  # noqa: BLE001
            stamp.failed = True


def _end_stamps() -> None:
    for stamp in _stamps:
        try:
            decal = stamp.decal() if stamp.decal is not None else None
            if decal is not None:
                decal.SetHidden(True)
        except Exception:  # noqa: BLE001
            pass
    _stamps.clear()


# What a lit piece wears: the game's animated digital-shield material, which has a moving
# pattern and takes colours. It's given the class mod's two colours, a digistruct picture
# for its moving layer, and turned up so it stands out.
DIGITAL = True
DIGITAL_MATERIAL = "FX_CHAR_Shared_Shield.Materials.MasterShaders.Mat_Digital_Shield_MS"
DIGITAL_PICTURES = (
    "FX_Shared_Digistruct.Textures.GrainyScanLines",
    "FX_Shared_Digistruct.Textures.Tex_Cube_Scanlines",
    "FX_CharacterAbilities.Textures.Digistruct_CubeSides",
)
DIGITAL_BRIGHTNESS = 5.0
DIGITAL_SPEED = (0.5, 1.4)  # how fast the pattern slides, sideways and down
DIGITAL_SCALE = 2.0  # how many times the pattern repeats; more is finer
DIGITAL_COVER = 1.0  # lower fills more of each piece; the material's own setting is 3
_digitals: dict[tuple, Any] = {}


def _digital(color: tuple[int, int, int], second: tuple[int, int, int]) -> Any:
    """The animated digistruct material in a pair of colours. One is made per pair and kept."""
    key = (color, second)
    made = _digitals.get(key)
    if made is not None:
        return made
    try:
        base = unrealsdk.find_object("Material", DIGITAL_MATERIAL)
        home = unrealsdk.find_object("Package", "GD_Seventh")
    except Exception:  # noqa: BLE001
        return None
    name = "Digital_" + "_".join(str(c) for c in (*color, *second))
    try:
        made = unrealsdk.find_object("MaterialInstanceConstant", f"GD_Seventh.{name}")
    except Exception:  # noqa: BLE001
        made = unrealsdk.construct_object("MaterialInstanceConstant", home, name, KEEP_ALIVE)
        made.SetParent(base)
    made.SetVectorParameterValue("p_GradientColor_01", _linear(color, DIGITAL_BRIGHTNESS))
    made.SetVectorParameterValue("p_GradientColor_02", _linear(second, DIGITAL_BRIGHTNESS))
    made.SetVectorParameterValue("p_InternalTexColor", _linear(color, DIGITAL_BRIGHTNESS))
    for setting, value in (
        ("InternalTexPanSpeedX", DIGITAL_SPEED[0]), ("InternalTexPanSpeedY", DIGITAL_SPEED[1]),
        ("p_InternalTexScaleX", DIGITAL_SCALE), ("p_InternalTexScaleY", DIGITAL_SCALE),
        ("p_MaskPower", DIGITAL_COVER), ("p_AlphaPower", 0.6), ("p_BaseTexMultiplier", 2.0),
    ):
        try:
            made.SetScalarParameterValue(setting, value)
        except Exception:  # noqa: BLE001
            pass
    for path in DIGITAL_PICTURES:
        try:
            made.SetTextureParameterValue("p_InternalTex", unrealsdk.find_object("Texture2D", path))
            break
        except Exception:  # noqa: BLE001
            continue
    _digitals[key] = made
    return made


# The sky and what hangs in it. Each is one piece with its own picture. While the skill
# runs, a piece's picture is swapped for the glitch material in short bursts, so it flickers.
SKY = True
# Each piece: the name of its shape as the game has it, how often one of its states is the
# glitch through the wind-up and mag dump, and how often during the tear.
SKY_PIECES = (
    ("Sky_Dome", 0.03, 0.2),  # the whole sky: rare, a single stutter now and then
)
# These don't flicker. They come on last, after all the scenery: one flick, then lit, and
# they hold until the tear. In the order they light.
SKY_HOLD = ("MoonBase02", "Moon")  # the Hyperion station, then the moon
SKY_HOLD_AFTER = 0.15  # seconds after the last piece of scenery lights
SKY_HOLD_GAP = 0.2  # seconds between one of them and the next
SKY_FLICK = 0.07  # how long the flick's on and its off each last
SKY_GAP = (0.04, 0.14)  # how long each state lasts, in real seconds


@dataclass
class _SkyPiece:
    on: float
    on_tear: float
    comp: WeakPointer
    real: list[WeakPointer]  # the pictures it normally wears
    glitched: bool = False
    next_change: float = 0.0
    lights_at: float = 0.0  # for the ones that hold: when it comes on; 0 for the flickering kind


_sky_found: dict[str, WeakPointer] = {}  # each piece, once found; kept between uses
_sky: list[_SkyPiece] = []  # the ones in play this use


def _find_sky() -> None:
    """Finds any sky pieces not already known. One look through the scenery per map."""
    names = [name for name, _on, _tear in SKY_PIECES] + list(SKY_HOLD)
    global _far_done  # noqa: PLW0603
    wanted = {name for name in names if name not in _sky_found or _sky_found[name]() is None}
    if not wanted and _far_done:
        return
    look_far = not _far_done
    _far_done = True
    for comp in unrealsdk.find_all("StaticMeshComponent", exact=True):
        try:
            mesh = comp.StaticMesh
            if mesh is None or comp.Owner is None:
                continue
            if mesh.Name in wanted:
                _sky_found[mesh.Name] = WeakPointer(comp)
                wanted.discard(mesh.Name)
            elif look_far and mesh.Name not in names and (
                mesh._path_name().startswith(FAR_PACKAGE) or comp.Bounds.SphereRadius > FAR_RADIUS
            ):
                # The far ground: the mountains and land out on the horizon.
                _far.append(WeakPointer(comp))
        except Exception:  # noqa: BLE001
            continue
    # Whatever is still wanted isn't in this map. Remember that, so it isn't looked for
    # again on every use; the note dies with the map like everything else.
    for name in wanted:
        _sky_found[name] = _SKY_ABSENT


class _Absent:
    """Stands in for a sky piece this map doesn't have."""

    def __call__(self) -> None:
        return None


_SKY_ABSENT: Any = _Absent()
# The far ground: the distant mountains and land round the horizon. They're too far away
# for a ray to land on, so they're found by what they are and kept between uses.
FAR = True
FAR_PACKAGE = "Prop_Skybox."  # where the game keeps its horizon scenery
FAR_RADIUS = 150000.0  # anything this big across is horizon scenery too, in game units
FAR_PIECES = (1, 2)  # how many light, with no Delirium and at full
FAR_VIEW = 75.0  # degrees from straight ahead that its middle may be
_far: list[WeakPointer] = []
_far_done = False
_sky_map = 0  # which map the notes above belong to


def _sky_begin() -> None:
    global _sky_map  # noqa: PLW0603
    _sky.clear()
    if not SKY:
        return
    try:
        world = ENGINE.GetCurrentWorldInfo()._get_address()
        if world != _sky_map:
            global _far_done  # noqa: PLW0603
            _sky_map = world
            _sky_found.clear()
            _far.clear()
            _far_done = False
        _find_sky()
        for name, on, on_tear in SKY_PIECES:
            held = _sky_found.get(name)
            comp = held() if held is not None else None
            if comp is None:
                continue
            real = [WeakPointer(comp.GetMaterial(i)) for i in range(comp.GetNumElements())]
            _sky.append(_SkyPiece(on=on, on_tear=on_tear, comp=held, real=real))
        for name in SKY_HOLD:
            held = _sky_found.get(name)
            comp = held() if held is not None else None
            if comp is None:
                continue
            real = [WeakPointer(comp.GetMaterial(i)) for i in range(comp.GetNumElements())]
            # When it lights is set once the scenery's chain has been worked out.
            _sky.append(_SkyPiece(on=1.0, on_tear=1.0, comp=held, real=real, lights_at=-1.0))
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] finding the sky failed:\n" + traceback.format_exc())


def _sky_wear(piece: _SkyPiece, glitched: bool) -> None:
    comp = piece.comp()
    if comp is None:
        return
    look = _digital(palette.main(), palette.second()) if glitched else None
    for i, real in enumerate(piece.real):
        comp.SetMaterial(i, look if look is not None else real())
    piece.glitched = glitched and look is not None


def _update_sky(now: float, tearing: bool) -> None:
    for piece in _sky:
        if piece.lights_at:
            # One flick, then on, and it holds.
            since = now - piece.lights_at
            want = piece.lights_at > 0.0 and (0.0 <= since < SKY_FLICK or since >= SKY_FLICK * 2.0)
            try:
                if want != piece.glitched:
                    _sky_wear(piece, want)
            except Exception:  # noqa: BLE001
                pass
            continue
        if now < piece.next_change:
            continue
        piece.next_change = now + random.uniform(*SKY_GAP)
        try:
            want = random.random() < (piece.on_tear if tearing else piece.on)
            if want != piece.glitched:
                _sky_wear(piece, want)
        except Exception:  # noqa: BLE001
            continue


def _sky_rest() -> None:
    """Puts every sky piece back in its real picture."""
    for piece in _sky:
        try:
            if piece.glitched:
                _sky_wear(piece, False)
        except Exception:  # noqa: BLE001
            pass


def _sky_end() -> None:
    _sky_rest()
    _sky.clear()


# The solid layer under each lit piece. Without it the moving pattern only adds light, so
# the piece's own texture shows through. This is the game's see-through world material,
# given a black picture and made nearly solid.
BACKING = True
BACKING_MATERIAL = "Common_Materials.Environment.Master_WorldTranslucent"
BACKING_PICTURE = "Common_Textures.Stub.StubBlack_Gray"
BACKING_SOLID = 0.92  # 1 hides the piece's own texture completely; lower lets some through
_backing_made: Any = None


def _backing() -> Any:
    """The solid black layer's material. Made once and kept."""
    global _backing_made  # noqa: PLW0603
    if _backing_made is not None:
        return _backing_made
    try:
        base = unrealsdk.find_object("Material", BACKING_MATERIAL)
        home = unrealsdk.find_object("Package", "GD_Seventh")
    except Exception:  # noqa: BLE001
        return None
    try:
        made = unrealsdk.find_object("MaterialInstanceConstant", "GD_Seventh.Backing")
    except Exception:  # noqa: BLE001
        made = unrealsdk.construct_object("MaterialInstanceConstant", home, "Backing", KEEP_ALIVE)
        made.SetParent(base)
    try:
        made.SetTextureParameterValue("p_Diffuse", unrealsdk.find_object("Texture2D", BACKING_PICTURE))
    except Exception:  # noqa: BLE001
        pass
    # How solid it is comes from a picture times a number: a plain white picture, so the
    # number alone decides.
    try:
        made.SetTextureParameterValue("p_Opacity", unrealsdk.find_object("Texture2D", "EngineResources.WhiteSquareTexture"))
    except Exception:  # noqa: BLE001
        pass
    black = unrealsdk.make_struct("LinearColor", R=0.0, G=0.0, B=0.0, A=1.0)
    for setting in ("p_DiffMod_DiffPow", "p_SpecColor_SpecPow"):
        try:
            made.SetVectorParameterValue(setting, black)
        except Exception:  # noqa: BLE001
            pass
    for setting, value in (("p_OpacityMod", BACKING_SOLID), ("p_GhostIntensity", 0.0), ("p_Use2DOpacity", 0.0)):
        try:
            made.SetScalarParameterValue(setting, value)
        except Exception:  # noqa: BLE001
            pass
    try:
        made.SetVectorParameterValue("p_EmissiveScale", unrealsdk.make_struct("LinearColor", R=0.0, G=0.0, B=0.0, A=1.0))
    except Exception:  # noqa: BLE001
        pass
    _backing_made = made
    return made


def _build_pending() -> None:
    """Makes a few of the queued overlays. Spread over frames so starting the skill doesn't hitch."""
    material = _digital(palette.main(), palette.second()) if DIGITAL else None
    if material is None:
        material = _tint(palette.main(), SCENERY_BRIGHTNESS)
    if material is None:
        _pending.clear()
        return
    built = 0
    while _pending and built < BUILD_PER_FRAME:
        held, group, starts_at = _pending.pop(0)
        built += 1
        try:
            comp = held()
            if comp is None:
                continue
            piece = _overlay(comp, material)
            if piece is None:
                continue
            piece.group = group
            piece.starts_at = starts_at
            piece.overlay().SetHidden(True)
            _pieces.append(piece)
            # The solid layer underneath, so the piece's own texture doesn't show through.
            under = _backing() if BACKING else None
            if under is not None:
                solid = _overlay(comp, under)
                if solid is not None:
                    solid.backing = True
                    solid.group = group
                    solid.starts_at = starts_at
                    solid.overlay().SetHidden(True)
                    _pieces.append(solid)
                    # Drawn first, with the moving pattern on top of it.
                    for layer, order in ((solid, 0), (piece, 1)):
                        try:
                            layer.overlay().SetTranslucentSortPriority(order)
                        except Exception:  # noqa: BLE001
                            try:
                                layer.overlay().TranslucencySortPriority = order
                            except Exception:  # noqa: BLE001
                                pass
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] overlay failed:\n" + traceback.format_exc())


def update() -> None:
    """
    Lights the scenery. Call every frame while the skill runs.

    Each piece stays dark until the chain reaches it, flickers and twitches for a moment
    as it comes on, then holds steady and stays lit. The tear at the release ends it.
    """
    global _torn  # noqa: PLW0603
    now = time.perf_counter()
    if _tear_at and not _tear_until and now >= _tear_at:
        tear()
    over = bool(_tear_until) and now >= _tear_until
    if over:
        _sky_rest()
    else:
        _update_sky(now, bool(_tear_until))
    if _tear_until:
        if now < _tear_until:
            _update_tear()
            return
        if not _torn:
            # The tear is over: everything snaps out of existence.
            _torn = True
            for piece in _pieces:
                piece.shown = False
                try:
                    piece.overlay().SetHidden(True)
                except Exception:  # noqa: BLE001
                    pass
        return
    if _pending and not _tear_at:
        _build_pending()
    for piece in _pieces:
        if piece.settled or now < piece.starts_at:
            continue
        try:
            overlay = piece.overlay()
            if overlay is None:
                continue
            if now >= piece.starts_at + FLICKER_IN:
                # Lit, back in its proper place, and it stays lit.
                overlay.SetTranslation(unrealsdk.make_struct(
                    "Vector", X=piece.home[0], Y=piece.home[1], Z=piece.home[2],
                ))
                overlay.SetHidden(False)
                piece.shown = True
                piece.settled = True
                continue
            if piece.backing or now < piece.next_change:
                continue  # the solid layer waits, and arrives when the piece locks in
            # Coming on: it flickers, and jumps a little out of place each time.
            piece.next_change = now + random.uniform(*FLICKER_IN_GAP)
            piece.shown = random.random() < FLICKER_IN_ON
            overlay.SetHidden(not piece.shown)
            if piece.shown:
                reach = piece.radius * JITTER * 2.0
                turn = random.uniform(0.0, math.tau)
                overlay.SetTranslation(unrealsdk.make_struct(
                    "Vector",
                    X=piece.home[0] + math.cos(turn) * reach,
                    Y=piece.home[1] + math.sin(turn) * reach,
                    Z=piece.home[2],
                ))
        except Exception:  # noqa: BLE001
            continue


def draw_beam(canvas: Any, project: Any) -> None:
    """
    Draws the beam: the golden spiral itself, sweeping in through the squares to the target.

    It draws itself in step with the squares lighting, and stays until the release. It's
    the one thing drawn on the screen; everything else is in the world.
    """
    if not DRAW_BEAM or not _spiral or _tear_until:
        return
    now = time.perf_counter()
    main = unrealsdk.make_struct(
        "Color", R=palette.main()[0], G=palette.main()[1], B=palette.main()[2], A=255,
    )
    half = BEAM_WIDTH // 2
    before: tuple[float, float] | None = None
    for point, shows_at in _spiral:
        if now < shows_at:
            break
        here = project(point)
        if before is not None and here is not None:
            length = math.hypot(here[0] - before[0], here[1] - before[1])
            if 0.5 < length < 4000.0:
                nx, ny = -(here[1] - before[1]) / length, (here[0] - before[0]) / length
                for k in range(-half, half + 1):
                    canvas.Draw2DLine(
                        before[0] + nx * k, before[1] + ny * k, here[0] + nx * k, here[1] + ny * k, main,
                    )
        before = here


def release() -> None:
    """Call when time is let go. The glitching turns frantic, then tears and is gone."""
    global _tear_at  # noqa: PLW0603
    if not TEAR_AT_RELEASE:
        return
    if (_pieces or _stamps) and not _tear_until:
        now = time.perf_counter()
        for piece in _pieces:
            piece.starts_at = min(piece.starts_at, now)
            piece.next_change = 0.0
        _tear_at = now + RELEASE_HOLD


_tear_at = 0.0  # when the tear is due after a release; 0 if none is


def tear(strength: float = 1.0) -> None:
    from . import blackbox  # noqa: PLC0415

    blackbox.note(f"glitch scenery tear {strength}")
    """
    Tears every piece apart at once. Call on the last shots.

    Args:
        strength: 1 is the normal tear; more lasts longer and throws further.
    """
    global _tear_until, _tear_strength, _torn  # noqa: PLW0603
    if not (_pieces or _stamps) or _tear_until:
        return
    _torn = False
    _tear_strength = strength
    _tear_until = time.perf_counter() + TEAR_TIME * strength


_tear_strength = 1.0


def _update_tear() -> None:
    """One frame of the tear: every piece solid, thrown outward, somewhere new each frame."""
    for piece in _pieces:
        try:
            overlay = piece.overlay()
            if overlay is None:
                continue
            if piece.backing:
                # The solid layer drops away, so what tears is the pattern alone.
                if piece.shown:
                    overlay.SetHidden(True)
                    piece.shown = False
                continue
            piece.shown = True
            overlay.SetHidden(False)
            # Thrown away from the main target, as if the shots blew the picture outward.
            away = (
                piece.origin[0] - _centre[0],
                piece.origin[1] - _centre[1],
                piece.origin[2] - _centre[2],
            )
            length = math.sqrt(sum(c * c for c in away)) or 1.0
            throw = piece.radius * random.uniform(*TEAR_THROW) * _tear_strength
            wobble = piece.radius * 0.2
            overlay.SetTranslation(unrealsdk.make_struct(
                "Vector",
                X=piece.home[0] + away[0] / length * throw + random.uniform(-wobble, wobble),
                Y=piece.home[1] + away[1] / length * throw + random.uniform(-wobble, wobble),
                Z=piece.home[2] + away[2] / length * throw * 0.5 + random.uniform(-wobble, wobble),
            ))
            look = piece.look()
            if look is not None:
                for i in range(overlay.GetNumElements()):
                    overlay.SetMaterial(i, look)
            piece.wash = (
                random.uniform(-0.3, 0.3), random.uniform(-0.3, 0.3), 1.0, 1.0,
                random.choice(palette.washes()),
            )
            piece.bars = [
                (
                    random.uniform(-1.2, 1.2),
                    random.uniform(0.03, 0.22),
                    random.uniform(-1.0, 1.0),
                    random.uniform(0.6, 2.2),
                    random.choice(palette.bars()),
                    random.randint(170, 255),
                )
                for _bar in range(random.randint(*TEAR_BARS))
            ]
        except Exception:  # noqa: BLE001
            continue


def _screen_box(piece: _Piece, project: Any) -> tuple[float, float, float, float] | None:
    """The rectangle on screen that a piece fills: left, top, width, height."""
    xs: list[float] = []
    ys: list[float] = []
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            for sz in (-1.0, 1.0):
                spot = project((
                    piece.origin[0] + sx * piece.extent[0],
                    piece.origin[1] + sy * piece.extent[1],
                    piece.origin[2] + sz * piece.extent[2],
                ))
                if spot is not None:
                    xs.append(spot[0])
                    ys.append(spot[1])
    if len(xs) < 4:
        return None
    width, height = project.size
    left, right = max(0.0, min(xs)), min(width, max(xs))
    top, bottom = max(0.0, min(ys)), min(height, max(ys))
    if right - left < 8.0 or bottom - top < 8.0:
        return None
    return left, top, right - left, bottom - top


# Filled boxes drawn the game's own way have never shown up on screen from here, though
# single lines always have. So colour is laid down as lines: packed solid for a bar, spaced
# out like scanlines for a wash. The solid box is still tried underneath, in case it works.
SCAN_SPACING = 5.0  # pixels between a wash's scanlines
SCAN_THICKNESS = 2  # pixels each scanline is thick
SCAN_MAX_LINES = 70  # per wash; taller washes space their lines wider to stay under it
BAR_MAX_LINES = 14


def _line_color(color: tuple[int, int, int]) -> Any:
    return unrealsdk.make_struct("Color", R=color[0], G=color[1], B=color[2], A=255)


def _fill(canvas: Any, left: float, top: float, width: float, height: float,
          color: tuple[int, int, int], alpha: int) -> None:
    """A solid block of colour, made of lines packed together."""
    try:
        canvas.SetPos(left, top)
        canvas.SetDrawColor(color[0], color[1], color[2], alpha)
        canvas.DrawRect(width, height)
    except Exception:  # noqa: BLE001
        pass
    rows = max(1, min(BAR_MAX_LINES, int(height)))
    step = height / rows
    line = _line_color(color)
    for row in range(rows):
        y = top + row * step
        canvas.Draw2DLine(left, y, left + width, y, line)


def _scan(canvas: Any, left: float, top: float, width: float, height: float,
          color: tuple[int, int, int]) -> None:
    """A wash of colour made of scanlines, so what's behind still shows between them."""
    spacing = max(SCAN_SPACING, height * SCAN_THICKNESS / SCAN_MAX_LINES)
    line = _line_color(color)
    # The lines crawl downward, so the wash is never still.
    y = top + (time.perf_counter() * 40.0) % spacing
    bottom = top + height
    while y < bottom:
        for thick in range(SCAN_THICKNESS):
            canvas.Draw2DLine(left, y + thick, left + width, y + thick, line)
        y += spacing


def draw(canvas: Any, project: Any) -> None:
    """
    Draws the screen layer: one clean block of colour over each glitching patch.

    This is drawn after the screen filter, so it keeps its full colour on top of it and is
    the one thing on screen that does. Each patch gets a single golden rectangle (its width
    is the golden ratio times its height), washed with scanlines, with one hard bar across
    it at the golden cut. No outlines, no brackets, no lines between patches.

    Args:
        canvas: What to draw on.
        project: Given a point in the world, where it is on screen, or None if it's behind.
    """
    if not DRAW_BARS or not _pieces:
        return
    # Make sure the whole screen can be drawn on.
    try:
        canvas.OrgX, canvas.OrgY = 0.0, 0.0
        canvas.ClipX, canvas.ClipY = float(canvas.SizeX), float(canvas.SizeY)
    except Exception:  # noqa: BLE001
        pass
    screen_width, screen_height = project.size
    tearing = bool(_tear_until) and not _torn
    share = BOX_SHARE[0] + (BOX_SHARE[1] - BOX_SHARE[0]) * _intensity

    # Gather each patch: the pieces of it that are showing.
    patches: dict[int, list[_Piece]] = {}
    for piece in _pieces:
        if piece.shown:
            patches.setdefault(piece.group, []).append(piece)

    for pieces in patches.values():
        try:
            boxes = [box for box in (_screen_box(piece, project) for piece in pieces) if box]
            if not boxes:
                continue
            # The patch's middle, and how much of the screen it covers.
            left = min(b[0] for b in boxes)
            top = min(b[1] for b in boxes)
            right = max(b[0] + b[2] for b in boxes)
            bottom = max(b[1] + b[3] for b in boxes)
            middle_x, middle_y = (left + right) / 2.0, (top + bottom) / 2.0
            area = min((right - left) * (bottom - top), screen_width * screen_height * share * share)
            # A golden rectangle of that area, lying the way the patch lies.
            long_side = math.sqrt(area * GOLDEN_RATIO)
            short_side = long_side / GOLDEN_RATIO
            if (right - left) >= (bottom - top):
                width, height = long_side, short_side
            else:
                width, height = short_side, long_side
            lead = pieces[0]
            shove_x, shove_y = lead.wash[0], lead.wash[1]
            color = lead.wash[4]
            # On a flick it sits a little out of place; in the tear, well out of place.
            reach = 0.35 if tearing else 0.08
            box_left = middle_x - width / 2.0 + (shove_x - 0.25) * width * reach * 2.0
            box_top = middle_y - height / 2.0 + (shove_y - 0.25) * height * reach * 2.0
            box_left = max(0.0, min(screen_width - width, box_left))
            box_top = max(0.0, min(screen_height - height, box_top))

            _scan(canvas, box_left, box_top, width, height, color)
            # One hard bar across it at the golden cut, from the top or from the bottom.
            cut = 1.0 / GOLDEN_RATIO if shove_x < 0.25 else 1.0 - 1.0 / GOLDEN_RATIO
            bar_height = max(4.0, height / GOLDEN_RATIO**5)
            bar_color = palette.second() if lead.bars and lead.bars[0][5] > 200 else color
            _fill(
                canvas, box_left, box_top + height * cut - bar_height / 2.0,
                width, bar_height, bar_color, 255,
            )
        except Exception:  # noqa: BLE001
            continue


def end() -> None:
    from . import blackbox  # noqa: PLC0415

    blackbox.note(f"glitch scenery ending ({len(_pieces)} pieces)")
    """Takes every overlay away again."""
    # Held by weak pointers: if the map changed, the game has thrown these objects away,
    # and touching them would crash it.
    for piece in _pieces:
        try:
            owner, overlay = piece.owner(), piece.overlay()
            if owner is None or overlay is None:
                continue
            owner.DetachComponent(overlay)
        except Exception:  # noqa: BLE001
            pass
    _end_stamps()
    _sky_end()
    _pieces.clear()
    _pending.clear()
    _spiral.clear()
    global _tear_until, _torn, _tear_at  # noqa: PLW0603
    _tear_until = 0.0
    _tear_at = 0.0
    _torn = False


# ==================================================================================================
# The same look on the clones themselves


CLONE_OVERLAYS = True
CLONE_SETTLED_FLICKER = 0.3  # once a clone has arrived, how often a state still shows it
CLONE_BOX = (55.0, 55.0, 95.0)  # half the size of a clone, for the colour drawn over it
CLONE_WASH_ALPHA = 60
# The glitch skin: the clone's own skin with every colour region flooded with the palette
# colour and set glowing. How bright each part is, as a multiple of the plain colour.
SKIN_HIGHLIGHT = 6.0
SKIN_MIDTONE = 3.5
SKIN_SHADOW = 1.2
SKIN_GLOW = 20.0
SKIN_SECOND_CHANCE = 0.3  # how often a flick uses the palette's second colour instead
# A digistruct picture laid over the skin as a pattern, if the game has one of these loaded.
SKIN_PATTERNS = (
    "FX_CharacterAbilities.Textures.Digistruct_CubeSides",
    "FX_Shared_Digistruct.Textures.Tex_Cube_Scanlines",
    "FX_Shared_Digistruct.Textures.GrainyScanLines",
)
SKIN_PATTERN_REPEAT = 5.0
KEEP_ALIVE = 0x4000
# The full cover: a glowing shell over the whole body, in the palette colour. This is the
# material of the shield round Axton's turret, which is one of the few see-through ones the
# game can draw on an animated body, and it takes a colour.
COVER_MATERIAL = "FX_WEP_SoldierTurret.Materials.Mat_Scorpio_Shield"
COVER_BRIGHTNESS = 7.0
# The hologram: the skin the game uses for Zer0's decoy. Some flicks swap the whole body to it.
HOLO_MATERIAL = "MainGameRefs.Materials.Mat_DeceptionOverride"
HOLO_CHANCE = 0.35

SKIN_REGIONS = tuple(
    f"p_{region}Color{tone}" for region in "ABC" for tone in ("Hilight", "Midtone", "Shadow")
)


@dataclass
class _CloneLook:
    clone: WeakPointer
    # Each part of the body: the component, its normal skin, and its glitch skin.
    parts: list[tuple[WeakPointer, WeakPointer, Any]]
    shells: list[WeakPointer] = field(default_factory=list)  # the glowing copies over it
    cover: Any = None  # the shells' material, tinted each flick
    shown: bool = False
    next_change: float = 0.0
    bars: list[tuple[float, float, float, float, tuple[int, int, int], int]] = field(
        default_factory=list,
    )
    wash: tuple[int, int, int] = (255, 20, 35)
    ghost: tuple[float, float] | None = None  # where this flick's extra figure is thrown, if any


_clone_looks: dict[int, _CloneLook] = {}
_pattern: Any = None
_pattern_looked = False


def _skin_pattern() -> Any:
    global _pattern, _pattern_looked  # noqa: PLW0603
    if not _pattern_looked:
        _pattern_looked = True
        for path in SKIN_PATTERNS:
            try:
                _pattern = unrealsdk.find_object("Texture2D", path)
                break
            except Exception:  # noqa: BLE001
                continue
        if _pattern is None:
            # Any digistruct picture will do.
            for texture in unrealsdk.find_all("Texture2D", exact=True):
                if "FX_IO_Digistruct.Textures" in texture._path_name():
                    _pattern = texture
                    break
    return _pattern


def _linear(color: tuple[int, int, int], scale: float) -> Any:
    return unrealsdk.make_struct(
        "LinearColor",
        R=color[0] / 255.0 * scale, G=color[1] / 255.0 * scale, B=color[2] / 255.0 * scale, A=1.0,
    )


def _dress(skin: Any, color: tuple[int, int, int], second: tuple[int, int, int]) -> None:
    """Floods a glitch skin with a colour: every region, glowing, with the pattern on top."""
    for name in SKIN_REGIONS:
        scale = SKIN_HIGHLIGHT if "Hilight" in name else SKIN_MIDTONE if "Midtone" in name else SKIN_SHADOW
        skin.SetVectorParameterValue(name, _linear(color, scale))
    skin.SetScalarParameterValue("p_EnablePowerEmissive", 1.0)
    skin.SetVectorParameterValue("p_PowerEmissiveColor", _linear(color, SKIN_GLOW))
    skin.SetVectorParameterValue("p_EmissiveColor", _linear(color, SKIN_GLOW / 2.0))
    pattern = _skin_pattern()
    if pattern is not None:
        skin.SetTextureParameterValue("p_Pattern", pattern)
        skin.SetScalarParameterValue("p_PatternIntensity", 1.0)
        skin.SetVectorParameterValue("p_PatternColor", _linear(second, SKIN_HIGHLIGHT))
        skin.SetVectorParameterValue("p_PatternChannelScale", unrealsdk.make_struct(
            "LinearColor", R=1.0, G=1.0, B=1.0, A=1.0,
        ))
        skin.SetVectorParameterValue("p_PatternScalePosition", unrealsdk.make_struct(
            "LinearColor", R=SKIN_PATTERN_REPEAT, G=SKIN_PATTERN_REPEAT, B=0.0, A=0.0,
        ))


def _clone_look(clone: Any) -> _CloneLook | None:
    """The glitch skins for a clone, made the first time they're needed and kept."""
    address = clone._get_address()
    look = _clone_looks.get(address)
    if look is not None and look.clone() is not None:
        return look
    parts: list[tuple[WeakPointer, WeakPointer, Any]] = []
    for comp in (clone.Mesh, getattr(clone, "HeadMesh", None)):
        if comp is None or comp.SkeletalMesh is None:
            continue
        try:
            normal = comp.GetMaterial(0)
            if normal is None:
                continue
            # A copy of its own skin, so the shape, the ink lines and the texture stay; only
            # the colours on top are changed.
            parts.append((WeakPointer(comp), WeakPointer(normal), WeakPointer(_new_skin(clone, normal))))
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] clone glitch skin failed:\n" + traceback.format_exc())
    if not parts:
        return None
    look = _CloneLook(clone=WeakPointer(clone), parts=parts)
    # The shells: a copy of the body and of the head, laid exactly over them and moving
    # with them, wearing the glowing cover.
    try:
        cover = _tint(palette.main(), COVER_BRIGHTNESS)
        if cover is not None:
            body = clone.Mesh
            for source in (body, getattr(clone, "HeadMesh", None)):
                if source is None or source.SkeletalMesh is None:
                    continue
                look.shells.append(WeakPointer(_shell(clone, source, body, cover)))
            # Park each glitch skin in a spare slot on the first shell. The game then counts
            # it as in use for as long as the clone exists, and won't clear it away between
            # flicks. Nothing is drawn from a spare slot.
            keeper = look.shells[0]() if look.shells else None
            if keeper is not None:
                for index, (_comp, _normal, held_skin) in enumerate(look.parts):
                    skin = held_skin()
                    if skin is not None:
                        keeper.SetMaterial(8 + index, skin)
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] clone shell failed:\n" + traceback.format_exc())
    _clone_looks[address] = look
    return look


def _new_skin(clone: Any, normal: Any) -> Any:
    """
    A copy of a clone's own skin, to be flooded with colour.

    It belongs to the clone and is not pinned in memory: pinning anything that points into
    the level would stop the game clearing the level out when the map changes. So the game
    may throw it away while it isn't being worn, and it's made again when next needed.
    """
    skin = unrealsdk.construct_object("MaterialInstanceConstant", clone)
    skin.SetParent(normal)
    return skin


_tints: dict[tuple[int, int, int, int], Any] = {}


def _tint(color: tuple[int, int, int], brightness: float) -> Any:
    """
    The glowing cover material in one colour. One is made per colour and kept for good.

    These are safe to keep: they belong to the mod's own package and point only at a
    material from the game's files, never at anything in the level.
    """
    key = (color[0], color[1], color[2], int(brightness * 10))
    made = _tints.get(key)
    if made is not None:
        return made
    base = _find_material(COVER_MATERIAL)
    if base is None:
        return None
    try:
        home = unrealsdk.find_object("Package", "GD_Seventh")
    except Exception:  # noqa: BLE001
        return None
    name = f"Tint_{color[0]}_{color[1]}_{color[2]}_{key[3]}"
    try:
        made = unrealsdk.find_object("MaterialInstanceConstant", f"GD_Seventh.{name}")
    except Exception:  # noqa: BLE001
        made = unrealsdk.construct_object("MaterialInstanceConstant", home, name, KEEP_ALIVE)
        made.SetParent(base)
    made.SetVectorParameterValue("p_color", _linear(color, brightness))
    try:
        made.SetScalarParameterValue("On", 1.0)
    except Exception:  # noqa: BLE001
        pass
    _tints[key] = made
    return made


def _shell(clone: Any, source: Any, body: Any, material: Any) -> Any:
    """A copy of one of a clone's meshes that sits exactly over it and moves as it does."""
    new = unrealsdk.construct_object("SkeletalMeshComponent", clone)
    new.SkeletalMesh = source.SkeletalMesh
    # It doesn't animate by itself: it copies the pose of the real body every frame, which
    # is how the game keeps a character's separate head attached too.
    new.ParentAnimComponent = body
    new.Translation = source.Translation
    new.Rotation = source.Rotation
    new.Scale = source.Scale
    new.Scale3D = source.Scale3D
    for name in ("CastShadow", "bAcceptsLights", "CollideActors", "BlockActors",
                 "BlockZeroExtent", "BlockNonZeroExtent", "BlockRigidBody"):
        try:
            setattr(new, name, False)
        except Exception:  # noqa: BLE001
            pass
    clone.AttachComponent(new)
    try:
        new.SetParentAnimComponent(body)
    except Exception:  # noqa: BLE001
        pass
    for i in range(new.GetNumElements()):
        new.SetMaterial(i, material)
    new.SetHidden(True)
    return new


def _wear(look: _CloneLook, glitching: bool) -> None:
    """Puts a clone in its glitch skin, or back in its normal one."""
    color, second = palette.main(), palette.second()
    if random.random() < SKIN_SECOND_CHANCE:
        color, second = second, color
    holo = _find_material(HOLO_MATERIAL) if (glitching and random.random() < HOLO_CHANCE) else None
    for index, (held_comp, held_normal, held_skin) in enumerate(look.parts):
        comp, normal = held_comp(), held_normal()
        if comp is None or normal is None:
            continue
        if not glitching:
            comp.SetMaterial(0, normal)
        elif holo is not None:
            comp.SetMaterial(0, holo)
        else:
            skin = held_skin()
            # The game may have thrown the old one away and put something else in its place
            # in memory, so check it is still this clone's skin before trusting it.
            try:
                if skin is not None and (
                    skin.Class.Name != "MaterialInstanceConstant" or skin.Outer is not look.clone()
                ):
                    skin = None
            except Exception:  # noqa: BLE001
                skin = None
            if skin is None:
                # The game cleared the old one away while it wasn't being worn.
                clone = look.clone()
                if clone is None:
                    continue
                skin = _new_skin(clone, normal)
                look.parts[index] = (held_comp, held_normal, WeakPointer(skin))
            _dress(skin, color, second)
            comp.SetMaterial(0, skin)
    # The glowing shell over the lot, in the same colour.
    cover = _tint(color, COVER_BRIGHTNESS) if glitching else None
    for held in look.shells:
        shell = held()
        if shell is None:
            continue
        if cover is not None:
            for i in range(shell.GetNumElements()):
                shell.SetMaterial(i, cover)
        shell.SetHidden(not glitching)


def update_clones(clones: list[Any], is_busy: Callable[[Any], bool]) -> None:
    """
    Flicks each clone between its normal skin and its glitch skin. Call every frame.

    Args:
        clones: The clones that are out.
        is_busy: Whether a clone is glitching in or out right now. Then it flicks at its
                 most frantic; once a clone has settled it only flicks now and then.
    """
    if not CLONE_OVERLAYS:
        return
    now = time.perf_counter()
    tearing = bool(_tear_until) and not _torn
    for clone in clones:
        try:
            look = _clone_look(clone)
            if look is None or now < look.next_change:
                continue
            look.next_change = now + random.uniform(*FLICKER_GAP)
            if clone.bHidden:
                chance = 0.0
            elif tearing or is_busy(clone):
                chance = 0.5
            else:
                chance = CLONE_SETTLED_FLICKER
            showing = random.random() < chance
            if showing or look.shown:
                _wear(look, showing)
            look.shown = showing
            look.ghost = None
            if showing and random.random() < GHOST_CHANCE:
                turn = random.uniform(0.0, math.tau)
                far = random.uniform(*GHOST_REACH)
                look.ghost = (math.cos(turn) * far, math.sin(turn) * far / GOLDEN_RATIO)
            look.bars = []
            if showing:
                look.wash = random.choice(palette.washes())
                look.bars = [
                    (
                        random.uniform(-0.9, 0.9), random.uniform(0.02, 0.1),
                        random.uniform(-0.6, 0.6), random.uniform(0.7, 1.8),
                        random.choice(palette.bars()), random.randint(*BAR_ALPHA),
                    )
                    for _bar in range(random.randint(1, 3))
                ]
        except Exception:  # noqa: BLE001
            continue


# The figure: each clone drawn on the screen itself as lines along its bones, in full
# colour. The screen filter can't touch it, so it shows on top of a whiteout.
FIGURE = True
FIGURE_MAX_LINES = 2  # lines side by side per limb; more is thicker and slower
# Each limb: the two bones it runs between, and how thick it is in game units.
FIGURE_LIMBS = (
    ("Hips", "Spine2", 26.0), ("Spine2", "Neck", 30.0), ("Neck", "Head", 16.0),
    ("Neck", "L_Upperarm", 12.0), ("L_Upperarm", "L_Forearm", 11.0), ("L_Forearm", "L_Hand", 9.0),
    ("Neck", "R_Upperarm", 12.0), ("R_Upperarm", "R_Forearm", 11.0), ("R_Forearm", "R_Hand", 9.0),
    ("Hips", "L_Thigh", 14.0), ("L_Thigh", "L_Shin", 14.0), ("L_Shin", "L_Foot", 11.0),
    ("Hips", "R_Thigh", 14.0), ("R_Thigh", "R_Shin", 14.0), ("R_Shin", "R_Foot", 11.0),
)
FIGURE_BONES = tuple(sorted({bone for a, b, _width in FIGURE_LIMBS for bone in (a, b)}))
FIGURE_HEAD = 20.0  # the head is a block this many game units across
# How much stronger the colour drawn on screen is made. Raised for the whiteout.
boost = 1.0


def _draw_figure(canvas: Any, project: Any, clone: Any, color: tuple[int, int, int]) -> bool:
    """Draws one clone as a figure of thick lines along its bones. False if it couldn't."""
    body = clone.Mesh
    if body is None:
        return False
    spots: dict[str, tuple[float, float]] = {}
    for bone in FIGURE_BONES:
        where = body.GetBoneLocation(bone, 0)
        spot = project((where.X, where.Y, where.Z))
        if spot is None:
            return False
        spots[bone] = spot
    # How many pixels one game unit covers at the clone's distance, from its own height.
    hips, head = spots["Hips"], spots["Head"]
    here = body.GetBoneLocation("Hips", 0)
    there = body.GetBoneLocation("Head", 0)
    span = math.dist((here.X, here.Y, here.Z), (there.X, there.Y, there.Z)) or 1.0
    per_unit = math.dist(hips, head) / span
    if per_unit <= 0.0:
        return False
    line = unrealsdk.make_struct("Color", R=color[0], G=color[1], B=color[2], A=255)
    for start, finish, thick in FIGURE_LIMBS:
        ax, ay = spots[start]
        bx, by = spots[finish]
        length = math.hypot(bx - ax, by - ay)
        if length < 0.5:
            continue
        # Lines laid side by side across the limb make it thick.
        nx, ny = -(by - ay) / length, (bx - ax) / length
        pixels = thick * per_unit
        count = max(1, min(FIGURE_MAX_LINES, int(pixels)))
        for k in range(count):
            off = (k - (count - 1) / 2.0) * (pixels / count)
            canvas.Draw2DLine(ax + nx * off, ay + ny * off, bx + nx * off, by + ny * off, line)
    size = max(3.0, FIGURE_HEAD * per_unit)
    _fill(canvas, head[0] - size / 2.0, head[1] - size / 2.0, size, size, color, 255)
    return True


FIGURE_SPLIT = 4.0  # pixels the two colours of a figure are pulled apart by on a flick
GHOST_CHANCE = 0.35  # how often a flick also throws a figure where nobody is standing
GHOST_REACH = (140.0, 420.0)  # how far from its clone, in pixels


def _shifted(spot: Any, dx: float, dy: float) -> Any:
    return None if spot is None else (spot[0] + dx, spot[1] + dy)


def draw_clones(canvas: Any, project: Any, always: bool = False) -> None:
    """Draws full colour over each clone that's in its glitch skin, on top of the grey."""
    if not CLONE_OVERLAYS or not (DRAW_BARS or FIGURE):
        return
    for look in _clone_looks.values():
        if not (look.shown or always):
            continue
        try:
            clone = look.clone()
            if clone is None or clone.bHidden:
                continue
            if FIGURE:
                # Its figure, in the flick's colour, or the main colour between flicks.
                try:
                    if look.shown:
                        # On a flick the figure splits in two colours, pulled apart sideways,
                        # and now and then a third appears where no clone is standing.
                        pull = FIGURE_SPLIT
                        _draw_figure(canvas, lambda p: _shifted(project(p), -pull, 0.0), clone, palette.main())
                        _draw_figure(canvas, lambda p: _shifted(project(p), pull, 1.0), clone, palette.second())
                        if look.ghost is not None:
                            gx, gy = look.ghost
                            _draw_figure(canvas, lambda p: _shifted(project(p), gx, gy), clone, palette.third())
                    else:
                        _draw_figure(canvas, project, clone, palette.main())
                except Exception:  # noqa: BLE001
                    pass
                # The figure is the whole of it: no box or bars over a clone as well.
                continue
            if not look.shown:
                continue
            here = clone.Location
            size = clone.DrawScale3D.Z / 1.08 if clone.DrawScale3D.Z > 0.01 else 1.0
            xs: list[float] = []
            ys: list[float] = []
            for sx in (-1.0, 1.0):
                for sy in (-1.0, 1.0):
                    for sz in (-1.0, 1.0):
                        spot = project((
                            here.X + sx * CLONE_BOX[0] * size,
                            here.Y + sy * CLONE_BOX[1] * size,
                            here.Z + sz * CLONE_BOX[2] * size,
                        ))
                        if spot is not None:
                            xs.append(spot[0])
                            ys.append(spot[1])
            if len(xs) < 4:
                continue
            left, top = min(xs), min(ys)
            width, height = max(xs) - left, max(ys) - top
            if width < 4.0 or height < 4.0:
                continue
            if not FIGURE:
                _fill(canvas, left, top, width, height, look.wash, CLONE_WASH_ALPHA)
            for where, thick, shove, wide, color, alpha in look.bars:
                bar_width = width * wide
                bar_height = max(2.0, height * thick)
                _fill(
                    canvas,
                    left + width / 2.0 - bar_width / 2.0 + shove * width / 2.0,
                    top + height / 2.0 + where * height / 2.0 - bar_height / 2.0,
                    bar_width, bar_height, color, alpha,
                )
        except Exception:  # noqa: BLE001
            continue


def hide_clones() -> None:
    """Puts every clone back in its normal skin. The glitch skins are kept for next time."""
    for look in _clone_looks.values():
        try:
            if look.shown:
                _wear(look, False)
        except Exception:  # noqa: BLE001
            pass
        look.shown = False
        look.bars = []


# ==================================================================================================
# The crack: a fracture in Samuel's vision


CRACK = False  # off at the user's request (2026-11-16)
CRACK_JAG = 16.0  # pixels the crack wanders off its line
CRACK_SPLIT = 3.0  # pixels its colours are pulled apart
CRACK_DROP = 0.12  # how often a branch blinks out for a frame


@dataclass
class _Crack:
    turn: float  # the direction of the main fracture across the screen
    jag: list[float]  # how far each joint wanders, as shares of CRACK_JAG
    strays: list[tuple[float, float, float]]  # free branches: where along, which way, how long


_crack: _Crack | None = None


def crack_begin() -> None:
    """Breaks the picture afresh for this use of the skill."""
    global _crack  # noqa: PLW0603
    if not CRACK:
        _crack = None
        return
    # The fracture runs at a golden-angle step from level, a different step each use.
    turn = random.randint(0, 4) * GOLDEN_ANGLE + random.uniform(-0.15, 0.15)
    _crack = _Crack(
        turn=turn,
        jag=[random.uniform(-1.0, 1.0) for _ in range(64)],
        strays=[
            (side * (1.0 / GOLDEN_RATIO) ** (n + 1), random.choice((-1.0, 1.0)), (1.0 / GOLDEN_RATIO) ** (n + 2))
            for n in range(3) for side in (-1.0, 1.0)
        ],
    )


def crack_end() -> None:
    global _crack  # noqa: PLW0603
    _crack = None


def _jagged(start: tuple[float, float], finish: tuple[float, float], joints: int,
            jag: list[float], seed: int, amount: float) -> list[tuple[float, float]]:
    """A broken line between two points: straight overall, wandering at each joint."""
    dx, dy = finish[0] - start[0], finish[1] - start[1]
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    points = [start]
    for joint in range(1, joints):
        along = joint / joints
        off = jag[(seed + joint * 7) % len(jag)] * amount
        points.append((start[0] + dx * along + nx * off, start[1] + dy * along + ny * off))
    points.append(finish)
    return points


def _draw_broken(canvas: Any, points: list[tuple[float, float]], shown: float, weight: int) -> None:
    """Draws part of a broken line, in three colours pulled slightly apart."""
    upto = max(0.0, min(1.0, shown)) * (len(points) - 1)
    for color, dx, dy in (
        (palette.main(), -CRACK_SPLIT, 0.0), (palette.second(), CRACK_SPLIT, 1.0), ((255, 255, 255), 0.0, 0.0),
    ):
        line = unrealsdk.make_struct("Color", R=color[0], G=color[1], B=color[2], A=255)
        for index in range(len(points) - 1):
            if index >= upto:
                break
            a, b = points[index], points[index + 1]
            if upto - index < 1.0:
                part = upto - index
                b = (a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part)
            for thick in range(weight if dx == 0.0 else 1):
                canvas.Draw2DLine(a[0] + dx, a[1] + dy + thick, b[0] + dx, b[1] + dy + thick, line)


def draw_crack(canvas: Any, size: tuple[float, float], target: tuple[float, float] | None,
               figures: list[tuple[float, float]], progress: float) -> None:
    """
    Draws the crack in Samuel's vision.

    One main fracture runs right across the screen through the main target, which sits at
    the golden section of its length. It grows out from the target as the wind-up goes on.
    From it, a branch reaches to every clone, so the break and the clones are one thing.
    Each branch throws a smaller one at its own golden section, turned by the golden angle
    and shorter by the golden ratio, and a few strays wander off on their own.

    Args:
        canvas: What to draw on.
        size: The screen's width and height.
        target: Where the main target is on screen, or None if it can't be seen.
        figures: Where each clone is on screen.
        progress: How far the break has spread, from 0 to 1.
    """
    crack = _crack
    if crack is None or target is None or progress <= 0.0:
        return
    reach = math.hypot(size[0], size[1]) * 1.15
    ux, uy = math.cos(crack.turn), math.sin(crack.turn)
    short, long = reach / GOLDEN_RATIO**2, reach / GOLDEN_RATIO
    # The two arms of the main fracture, growing out from the target.
    arms = (
        _jagged(target, (target[0] - ux * short, target[1] - uy * short), 9, crack.jag, 0, CRACK_JAG),
        _jagged(target, (target[0] + ux * long, target[1] + uy * long), 14, crack.jag, 20, CRACK_JAG),
    )
    spread = min(1.0, progress * 2.0)
    for arm in arms:
        _draw_broken(canvas, arm, spread, 3)
    joints = arms[0] + arms[1]
    later = max(0.0, (progress - 0.25) / 0.75)
    # A branch to every clone, from the nearest point on the fracture.
    for number, figure in enumerate(figures):
        if random.random() < CRACK_DROP:
            continue
        root = min(joints, key=lambda joint: (joint[0] - figure[0]) ** 2 + (joint[1] - figure[1]) ** 2)
        branch = _jagged(root, figure, 6, crack.jag, 31 + number * 5, CRACK_JAG * 0.7)
        _draw_broken(canvas, branch, later, 2)
        # Its own smaller branch, from its golden section, turned by the golden angle.
        fork = branch[max(1, round(len(branch) / GOLDEN_RATIO)) - 1]
        heading = math.atan2(figure[1] - root[1], figure[0] - root[0]) + GOLDEN_ANGLE * (1 if number % 2 else -1)
        span = math.dist(root, figure) / GOLDEN_RATIO
        twig = _jagged(fork, (fork[0] + math.cos(heading) * span, fork[1] + math.sin(heading) * span),
                       4, crack.jag, 47 + number * 3, CRACK_JAG * 0.5)
        _draw_broken(canvas, twig, max(0.0, (later - 0.3) / 0.7), 1)
    # The strays: free branches off the main fracture, each shorter by the golden ratio.
    for number, (along, side, share) in enumerate(crack.strays):
        if random.random() < CRACK_DROP:
            continue
        distance = (long if along > 0 else short) * abs(along)
        sign = 1.0 if along > 0 else -1.0
        root = (target[0] + ux * distance * sign, target[1] + uy * distance * sign)
        heading = crack.turn + GOLDEN_ANGLE * side
        span = reach * share * 0.6
        stray = _jagged(root, (root[0] + math.cos(heading) * span, root[1] + math.sin(heading) * span),
                        5, crack.jag, 11 + number * 9, CRACK_JAG * 0.6)
        _draw_broken(canvas, stray, max(0.0, (later - 0.15 * number / 6.0) * 1.3), 1)
