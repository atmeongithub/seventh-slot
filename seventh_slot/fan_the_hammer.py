"""
Fan the Hammer - Samuel's action skill. PROTOTYPE.

On activation, Samuel fires one shot at the head of each of the nearest few enemies in view, in
rapid succession, with whatever gun he's holding. The camera stays where the player left it: the
shots themselves are redirected at the targets, hip-fire style.

Clones of Samuel appear beside him and fire their own shots at the same targets. Every shot,
his or a clone's, is a real shot from his gun, so crits, on-hit effects and other skills behave
as normal; a clone's shot simply starts from where the clone is standing. Clone shots, and any
shot fired after the gun runs dry, are phantom rounds that cost no ammo.

Prototype shortcuts, to be replaced once he has a real skill definition:
- it runs off the action skill key directly, with no level requirement,
- the cooldown is a plain timer here rather than the game's cooldown bar,
- target and clone counts are constants rather than driven by skills and Madness,
- clones are unarmed bodies: no gun in hand and no firing animation yet.
"""

from __future__ import annotations

import math
import random
import time
import traceback
from typing import Any

import unrealsdk
from mods_base import ENGINE, get_pc
from unrealsdk import logging
from unrealsdk.hooks import Block, Type, add_hook, prevent_hooking_direct_calls, remove_hook
from unrealsdk.unreal import UObject, WeakPointer

from . import blackbox, classmods, delirium, glitch, icon, keys, paint, palette, power, reverie, sfx, shake, skills, slot, warp

PAINT_CHAIN_TIME = paint.CHAIN_TIME

HOOK_ID = "seventh_slot_fth"

type Point = tuple[float, float, float]

# Tunables.
MAX_TARGETS = 4
MAX_RANGE = 6000.0  # unreal units (100 to a metre): any enemy in view this close counts
# Further out, an enemy only counts if it's in the crosshair, up to this far, by gun.
FAR_RANGE = {
    "pistol": 20000.0,
    "shotgun": 20000.0,
    "smg": 20000.0,
    "rifle": 25000.0,
    "rocket": 25000.0,
    "sniper": 40000.0,
    "other": 20000.0,
}
CROSSHAIR_ANGLE = 4.0  # degrees from the crosshair a far enemy may be
MIN_VIEW_DOT = 0.5  # enemies must be within 60 degrees of the crosshair
COOLDOWN = 10.0  # seconds, counted from when the skill finishes. The design says 18.
QUICK_DRAW_STEP = 0.0618  # Quick Draw: the cooldown shrinks by this share per point
BORROWED_TIME_STEP = 0.382  # Borrowed Time: seconds back per kill during Reverie, per point


def _cooldown() -> float:
    """Reverie's cooldown, after Quick Draw."""
    return COOLDOWN * (1.0 - QUICK_DRAW_STEP * skills.grade("Quick Draw"))

# The sequence, in real-world seconds (not slowed game time):
#   wind-up   time slows, targets get marked, clones arrive one by one
#   dump      time snaps back and everyone empties their gun
#   linger    clones stand a moment, then go
# The build-up: half a second between the button and the impact. The sound winds up, time
# starts to drag, and then the shutter lands on the bang and the wind-up proper begins.
BUILDUP_TIME = 2.48  # matches sounds/intro.wav: the drop lands on the shutter
BASE_BUILDUP_TIME = BUILDUP_TIME
BUILDUP_SLOW = 0.7  # how much time has dragged by the end of it (0.3 speed at the shutter)
BUILDUP_SLOW_CURVE = 1.4  # over 1: it starts gently and drags harder towards the end
WINDUP_TIME = 3.1
BASE_WINDUP_TIME = WINDUP_TIME
# The chain: if the mag dump after a jump gets a kill, the skill is ready again at once. For
# testing it's always on; the plan is for it to be a skill tree capstone.
CHAIN = True
CHAIN_SKIP_INTRO = True  # chained links skip the build-up and go straight to the drop
CHAIN_WINDOW = 5.0  # seconds after the marked kill to start the next link, or the chain breaks
CHAIN_WINDOW_SHRINK = 0.786  # each further link's window is this share of the last's ...
CHAIN_WINDOW_FLOOR = 2.0  # ... but never shorter than this (5, 3.9, 3.1, 2.4, then 2 s)
CHAIN_RING = True  # a thin ring round the crosshair that drains as the window runs out
CHAIN_RING_RADIUS = 0.04  # its size, as a share of the screen's height
CHAIN_LAPSE_COOLDOWN = 0.5  # ... and then the skill cools down for this share of COOLDOWN
CHAIN_SHORTEN = 0.786  # (the square root of 1/golden ratio) each link's timing is this share of the last's
CHAIN_FLOOR = 0.38  # ... but never below this share of normal
CHAIN_FULL = 4  # links to reach the reddest shutter and the hardest strain
CHAIN_STRAIN = 0.45  # how hard the slow-down judders at its worst
CHAIN_ACCURACY = 0.15  # clone accuracy added per link
CHAIN_CLONES = 1  # extra clones per link
_chain = 0  # links so far
_chain_granted = False  # this use has already earned the next link
# Clones from a use that was cut short by the next link, glitching out on their own, each
# with the time its departure is over.
_leaving: list[tuple[UObject, float]] = []
_chain_kill = False  # this use's jump has been followed by a kill
_chain_until = 0.0  # the next link must start before this
# Game speed through the wind-up, as (fraction of the wind-up, speed) points joined by straight
# lines. 1.0 is normal speed. It eases down, drifts slower, then is pulled right back just before
# the release, like a slingshot being drawn.
# The last tenth, about 0.3 of a second, is held at a thousandth of normal speed: stopped,
# as near as makes no difference.
WINDUP_SPEED_CURVE = (
    # The drop is a jump: the build-up eases down to 0.3, then the slow-mo starts far slower.
    (0.0, 0.08), (0.42, 0.05), (0.67, 0.025), (0.82, 0.012), (0.90, 0.001), (1.0, 0.001),
)
# The release: the dump starts faster than normal and settles back.
RELEASE_SPEED = 1.35
RELEASE_SETTLE = 0.45  # seconds for the release speed to settle back to normal
# Clones arrive one after another, spread evenly between these two points in the wind-up
# (as fractions of it), however many there are.
# An arrival takes up to a second, so the last one has to start well before the release.
FIRST_ARRIVAL = 0.06
LAST_ARRIVAL = 0.4
SHOT_GAP = 0.07  # seconds between Samuel's own shots

# Clones are gunmen, not turrets.
CLONE_FIRE_ARC = 35.0  # degrees either side of the way a clone was put down facing
CLONE_TURN_RATE = 220.0  # degrees per second a clone can swing its aim
CLONE_AIM_TOLERANCE = 5.0  # how close to on-target, in degrees, before it may fire
CLONE_SHOT_GAP = 0.16  # seconds between one clone's shots
CLONE_GIVE_UP = 0.7  # seconds a clone waits with nothing to shoot before it stops
DUMP_TIMEOUT = 6.0  # the dump never lasts longer than this
SIGHT_MEMORY = 0.25  # seconds a line-of-sight answer is trusted before asking again

# The two things skills will raise, each from a weak start up to 1.0, where a clone is as good
# as Samuel himself. They're fixed numbers until the skill trees exist.
CLONE_ACCURACY = 0.4  # 1.0 is every shot dead on the head, as Samuel's own are
BASE_CLONE_ACCURACY = CLONE_ACCURACY
CLONE_MAG_SHARE = 0.5  # the share of a full cylinder each clone gets to fire
CLONE_WORST_SPREAD = 7.0  # degrees a shot can stray at 0 accuracy; shrinks to nothing at 1.0

# How clones glitch in and out of the world lives in glitch.py.
MAX_SHOTS_EACH = 12  # cap on a "full cylinder", for guns with huge magazines
# The clones' share is worked out from a smaller cylinder than Samuel's own. At 12 their volley
# ran about 3 s with Compulsion maxed (19 rounds each); 8 took a second off (13); 6 takes another
# half second (10 rounds, about 1.6 s). A six-shooter's count is what it always was.
CLONE_CYLINDER = 6

# The lock-on marker drawn over each target: it closes in during the wind-up.
MARKER_START_SIZE = 34.0  # pixels
MARKER_END_SIZE = 9.0
MARKER_COLOR = (255, 70, 30, 255)

CLONE_COUNT = 6  # for testing; the design builds from 1 up to about 8 through the skill tree
CLONE_LINGER = 1.0  # seconds clones stay after the last shot, including glitching out
SUPERPOSITION_LINGER = 0.5  # Superposition: extra seconds per point (6 s at 10 with the Dreamer)


_lingerers: set[int] = set()  # the clones Superposition keeps on through the linger


def _linger() -> float:
    return CLONE_LINGER + SUPERPOSITION_LINGER * skills.grade("Superposition")
# Where clones stand, relative to Samuel: (forward, right, up) in unreal units.
CLONE_OFFSETS: tuple[Point, ...] = (
    (120.0, 260.0, 10.0),
    (120.0, -260.0, 10.0),
    (-80.0, 420.0, 10.0),
    (-80.0, -420.0, 10.0),
    (-260.0, 220.0, 10.0),
    (-260.0, -220.0, 10.0),
    (-400.0, 400.0, 10.0),
    (-400.0, -400.0, 10.0),
)
# The pistol's "posse" formation: clones stand between Samuel and the enemies.
POSSE_DEPTH = 0.4  # how far towards the enemies, as a fraction of the distance to them
POSSE_MIN_DEPTH = 280.0  # unreal units from Samuel
POSSE_MAX_DEPTH = 1100.0
POSSE_CLOSEST = 120.0  # never nearer to Samuel than this
POSSE_KEEP_CLEAR = 250.0  # never nearer to the enemies than this
POSSE_MIN_SPACING = 150.0  # sideways gap between clones
POSSE_MAX_SPACING = 380.0
# What to try when a spot can't be seen, in order: (sideways scale, depth scale, extra height).
POSSE_FALLBACKS = (
    (1.0, 1.0, 0.0),
    (0.6, 1.0, 0.0),
    (1.0, 0.7, 0.0),
    (1.0, 1.0, 150.0),
    (0.3, 0.6, 0.0),
    (0.6, 0.7, 150.0),
    (0.3, 0.45, 90.0),
    (0.15, 0.3, 0.0),
)
CLONE_HOVER = 12.0  # how far off the ground clones float
CLONE_MIN_SEPARATION = 280.0  # clones never stand closer together than this

# The golden ratio, and the angle that divides a full turn by it. Used wherever a proportion
# has to be chosen and nothing else decides it.
GOLDEN_RATIO = (1.0 + math.sqrt(5.0)) / 2.0  # about 1.618
GOLDEN_ANGLE = math.tau * (1.0 - 1.0 / GOLDEN_RATIO)  # about 137.5 degrees

# The golden spiral clones are placed on, drawn on Samuel's view round the main target.
SPIRAL_REACH = 44.0 # degrees from the main target that the outermost point sits
SPIRAL_POINTS_PER_CLONE = 3  # points on the spiral for every clone, so there are spares
SPIRAL_SPOTS_PER_CLONE = 4  # how many usable points one clone will try before giving up on it
SPIRAL_TRIES = 10  # how many points are looked at to find one that lands on floor
SPIRAL_RANGE = 4500.0  # how far out a point is projected, in unreal units
FLOOR_FACING = 0.7  # a surface has to face upward at least this much to count as floor
# Spiral points that land on a wall or ceiling become impossible stances: a clone standing
# straight out from the wall, or hanging upside down. At most this share of the group.
MAX_STANCE_SHARE = 0.5
# Spiral points that land on open sky become clones hanging upside down, high in the air
# behind the main target. Each one hangs the golden ratio higher than the last.
SKY_BASE_HEIGHT = 550.0  # how far above the main target the first one hangs, in unreal units
SKY_MAX_DISTANCE = 7500.0  # never further from Samuel than this
SKY_MAX_LIFT = 1800.0  # the most one is lifted off its line to reach its height
SKY_STEPS = 4  # heights in the golden staircase before it starts again from the bottom
# Painting the sky: clones spread over the whole upper screen, not just round the target.
SKY_PAINT_CHANCE = 0.5  # how often a clone tries the open sky first (only works outdoors)
SKY_PAINT_HALF_WIDTH = 40.0  # degrees either side of the middle of the screen
SKY_PAINT_HEIGHTS = (3.0, 24.0)  # degrees above the middle of the screen, lowest and highest
SKY_PAINT_TRIES = 5
# Far-off clones would be specks, so those in the sky are scaled up with distance: normal size
# at SKY_SIZE_DISTANCE, growing to at most SKY_MAX_SIZE times that.
SKY_SIZE_DISTANCE = 1400.0
SKY_MAX_SIZE = 3.5

# Switches for the experimental pieces, so any one can be turned off without touching the rest.
ENABLE_DELIRIUM = True  # clone count comes from Delirium; off, it's always CLONE_COUNT
ENABLE_ECHOES = True  # a kill can leave a new clone where the enemy died
ENABLE_ODD_SIZES = True  # the odd clone arrives giant or tiny
ENABLE_FINISHER = True  # at full Delirium, every clone fires one last shot together
ENABLE_GUN_FORMATIONS = True  # shotguns put their clones behind the enemy
SHOW_DELIRIUM = False  # draw the Delirium percentage on screen (dev only: Presence is hidden from players)
LOG_FACING = False  # write what each clone was really facing to the log, to chase the facing bug

# The shotgun's formation: clones stand this far behind their enemy, give or take this many
# degrees either side of directly behind.
BEHIND_ENEMY_RANGE = (170.0, 300.0)
BEHIND_ENEMY_ARC = 40.0
# Crit seekers: with any gun, how often a clone's first choice is right behind the enemy it
# was given, with a clear line to the back of its head. Shotguns always try it.
ENABLE_CRIT_SEEKERS = True
CRIT_SEEKER_STEP = 0.12  # Crit Seekers: chance per point a clone lands behind its enemy
CRIT_SEEKERS_PER_ENEMY = 1  # except with a shotgun, no more than this many behind one enemy
# Giants only on the outer ring of the picture.
GIANT_MIN_DISTANCE = 900.0  # unreal units from any enemy
GIANT_MIN_ANGLE = 16.0  # degrees off to the side of the main target, as Samuel sees it
SPIRAL_INNER = 0.3  # the spiral starts this far out, as a share of its reach: a clear ring
CRIT_SEEKER_TRIES = 5
CRIT_SEEKER_ACCURACY = 1.0  # their shots are this accurate, whatever CLONE_ACCURACY says

# The main target is the enemy nearest the crosshair when the skill is used.
PRIMARY_FOCUS = 1.0 / GOLDEN_RATIO  # the share of clones that face it first: about 62%
PRIMARY_OPENING_SHOTS = 2  # Samuel's own first shots go into it before he spreads out
PRIMARY_MARKER_SCALE = 1.35  # its lock-on marker is this much bigger

# Lively placement: each clone picks its own spot at random, so no two uses look the same.
NEAR_ENEMY_CHANCE = 0.15 # how often a clone's first choice is around an enemy
NEAR_ENEMY_RANGE = (180.0, 750.0)  # how far from that enemy, in unreal units
NEAR_ENEMY_ARC = 180.0  # degrees either side of its Samuel-facing side: 180 is all the way round
SCATTER_DEPTH = (0.25, 1.4)  # otherwise: how far towards the enemies; over 1 is beyond them
SCATTER_WIDTH = 950.0  # ... and up to this far to either side
# The third kind of spot: anywhere in Samuel's view, whatever the enemies are doing. This is
# what fills the frame.
FIELD_HALF_ANGLE = 42.0  # degrees either side of where he's looking
FIELD_DEPTH = (350.0, 3200.0)  # how far away, in unreal units
MIN_FROM_SAMUEL = 220.0
MIN_FROM_ENEMY = 150.0
# Seen from Samuel's eyes, no two clones may be closer together than this many degrees. This is
# what stops them stacking up in one part of the picture.
MIN_VIEW_SEPARATION = 9.0
FIRING_LANE_CLEARANCE = 120.0  # clones keep this far out of the path of Samuel's own shots
CROSSHAIR_LANE_LENGTH = 2500.0  # ... and this far along where his crosshair is pointing

# Standing on the ground. Each spot's height starts as a guess; the real ground is then looked
# for this far above and below it.
GROUND_SEARCH_UP = 130.0
GROUND_SEARCH_DOWN = 450.0
AIRBORNE_HEIGHT = 120.0  # an enemy this far off the ground counts as in the air
FLYER_GROUND_SEARCH = 6000.0  # how far below a flying enemy to look for the ground
PLAYER_HALF_HEIGHT = 81.0  # a player body's centre is this far above its feet
# The footprint check: is there room for a whole body, not just a point.
FOOTPRINT_RAYS = 6  # directions checked around the body
FOOTPRINT_RADIUS = 45.0  # where the floor is sampled; a player body is 42 wide from its centre
FOOTPRINT_STEP = 32.0  # the floor around it may differ by this much before it counts as an edge
FOOTPRINT_REACH = 58.0  # how far out from its middle nothing may be in the way
FOOTPRINT_HEIGHTS = (38.0, 88.0, 138.0)  # shin, waist and chest height above the ground
DROP_START = 45.0  # how far above the estimated ground a clone starts
DROP_LIMIT = 450.0  # if it falls further than this there's no ground: put it back and hover
DROP_SPEED = 3.0  # how much faster than real time a clone falls, so it lands at once

CLONE_MUZZLE_HEIGHT = 35.0
CLONE_MUZZLE_REACH = 60.0

HEAD_BONES = ("Head", "head", "Neck", "Spine2")

AIM_FUNCTIONS = (
    "WillowGame.WillowPlayerController:GetAdjustedAimFor",
    "WillowGame.WillowWeapon:GetAdjustedAim",
)
# The functions the game calls to ask where a shot starts.
ORIGIN_FUNCTIONS = (
    "WillowGame.WillowWeapon:InstantFireStartTrace",
    "WillowGame.WillowPawn:GetWeaponStartTraceLocation",
)
# Where the game creates the visible bullet.
ADD_PROJECTILE = "WillowGame.WillowLightProjectileManager:AddProj"
# What a shot does to the gun in Samuel's hands: animation and muzzle flash, camera kick, and
# crosshair bloom. Clone shots skip all of these. The gunshot sound is left alone.
OWN_GUN_EFFECTS = (
    "WillowGame.WillowPawn:WeaponFired",
    "WillowGame.WillowPlayerController:AddWeaponKick",
    "WillowGame.WillowWeapon:AddAccuracyImpulse",
)

# The running sequence. Each planned shot is (clone index or None for Samuel, target).
_plan: list[tuple] = []  # (None, target) or (None, target, how) - see _gun_plan
_targets: list[UObject] = []
# A watch on each target. When the game clears a dead enemy out of memory, which it can do
# in the middle of a use, its watch goes dead and the target is dropped before anything can
# touch what's left of it.
_target_watch: dict[int, WeakPointer] = {}


def _watched(target: UObject) -> UObject:
    """
    Puts a watch on any enemy we hold on to between frames, so it's dropped the moment the game
    clears it from memory. Without one, reading a dead, cleared enemy (its location, bIsDead,
    a bone) reads freed memory and crashes the game (the crash of 2026-12-05, mid-chain).
    """
    try:
        address = target._get_address()
        if address not in _target_watch:
            _target_watch[address] = WeakPointer(target)
    except Exception:  # noqa: BLE001
        pass
    return target
_clones: list[UObject] = []
# When each clone started arriving, keyed by its address. Also marks it as already revealed.
_arrivals: dict[int, float] = {}
# Which enemy each clone is currently facing, keyed by the clone's address.
_looks: dict[int, UObject] = {}
# Clones still falling to the ground: the height each started from, keyed by its address.
_drops: dict[int, float] = {}
# Aiming, all keyed by the clone's address and all in radians: the direction each clone was
# put down facing (the middle of its firing arc), and the direction it's facing right now.
_homes: dict[int, float] = {}
_yaws: dict[int, float] = {}
# Remembered line-of-sight answers: (clone, target) -> (when it was checked, whether it's clear).
_sightings: dict[tuple[int, int], tuple[float, bool]] = {}
_last_aim_update = 0.0
# The dump, per clone: rounds left, when it may next fire, and since when it has had nothing
# to shoot at.
_shots_left: dict[int, int] = {}
# The ground height under each target, keyed by its address, worked out once per use.
_target_grounds: dict[int, float] = {}
_next_shots: dict[int, float] = {}
_held_fire: dict[int, float] = {}
_next_shot = 0.0
_cooldown_until = 0.0

_stage = "idle"  # idle -> windup -> dump -> linger -> idle
_rumble = 0  # which build-up rumble layer is playing (0 none yet, -1 stopped at the impact)
_stage_started = 0.0
_release_time = 0.0
_time_slowed = False
# Where Samuel stood, and which way he faced (in unreal yaw units), when the skill started.
_anchor: tuple[Point, int] = ((0.0, 0.0, 0.0), 0)

POST_RENDER = "WillowGame.WillowGameViewportClient:PostRender"

# Set only for the instant a shot is being fired, and read by the hooks below.
_shot_target: UObject | None = None
_shot_origin: Point | None = None
_shot_point: Point | None = None
_shot_sure = False  # the shot being fired comes from a crit seeker, so it doesn't stray
# Where each target's head was last seen, keyed by its address, so the shooting can carry on
# into an enemy that has already dropped.
_last_heads: dict[int, Point] = {}
# Clones that found nothing in their arc and have been let off the leash to turn freely.
_freed: set[int] = set()
# Clones put down behind an enemy with a clear line to its head. Their shots don't stray.
_crit_seekers: set[int] = set()
_crit_counts: dict[int, int] = {}  # how many of them each enemy has behind it
# How many clones are hanging in the sky so far this use, for stepping their heights.
_sky_count = 0
# How many echoes this use has made, and how many rounds a clone gets, for arming them.
_echoes = 0
_clone_shots = 3
# The targets still standing, by address, so the moment one drops can be noticed.
_standing: set[int] = set()
# Clones in impossible stances: the direction that counts as "up" for each (the way the wall or
# ceiling it's standing on faces), keyed by the clone's address.
_stances: dict[int, Point] = {}
# The golden spiral for the current use: how far it's spun, and how many points are used up.
_spiral_spin = 0.0
_spiral_next = 0
# The last enemy each clone was dealing with, keyed by the clone's address.
_last_target: dict[int, UObject] = {}

_stats: dict[str, int] = {}


def _now() -> float:
    return time.monotonic()


def _count(key: str) -> None:
    _stats[key] = _stats.get(key, 0) + 1


def _vec(point: Point) -> Any:
    return unrealsdk.make_struct("Vector", X=point[0], Y=point[1], Z=point[2])


def _is_samuel(pc: UObject) -> bool:
    try:
        cls = pc.PlayerClass
        return cls is not None and cls._path_name() == f"{slot.PACKAGE}.Character.CharClass_Seventh"
    except Exception:  # noqa: BLE001
        return False


# ==================================================================================================
# Targeting


def _view_location(pc: UObject) -> Point:
    pawn = pc.Pawn
    try:
        loc = pawn.GetPawnViewLocation()
    except Exception:  # noqa: BLE001
        loc = pawn.Location
        return (loc.X, loc.Y, loc.Z + pawn.BaseEyeHeight)
    return (loc.X, loc.Y, loc.Z)


# Bosses too big to aim at by the head. Haderax is 49 m long: aiming at the weak spot on his
# back, his head can be 60 m further off and nowhere near the crosshair, so Reverie found "no
# enemies in view" (2026-12-13). For these, whichever bone of theirs is nearest the crosshair
# when Reverie looks is the spot everyone aims at.
AIM_ANY_BONE = {
    "PawnBalance_Anemone_SandWormBoss",  # Haderax the Invincible
}
_aim_bone: dict[int, str] = {}  # boss -> the bone everyone shoots at this use
_bone_names: dict[str, list[str]] = {}  # skeleton -> its bone names


def _aims_any_bone(target: UObject) -> bool:
    try:
        return str(target.BalanceDefinitionState.BalanceDefinition.Name) in AIM_ANY_BONE
    except Exception:  # noqa: BLE001
        return False


def _bones_of(mesh: UObject) -> list[str]:
    key = str(mesh.SkeletalMesh.Name)
    if key not in _bone_names:
        names = []
        for i in range(400):
            name = str(mesh.GetBoneName(i))
            if name in ("None", ""):
                break
            names.append(name)
        _bone_names[key] = names
    return _bone_names[key]


def _pick_aim_bone(target: UObject, eye: Point, forward: Point) -> None:
    """For a boss in AIM_ANY_BONE: the bone nearest the crosshair becomes where everyone aims."""
    best, best_dot = None, -2.0
    mesh = target.Mesh
    for bone in _bones_of(mesh):
        loc = mesh.GetBoneLocation(bone, 0)
        delta = (loc.X - eye[0], loc.Y - eye[1], loc.Z - eye[2])
        dist = math.sqrt(sum(d * d for d in delta))
        if dist < 1.0:
            continue
        dot = sum(d * f for d, f in zip(delta, forward, strict=True)) / dist
        if dot > best_dot:
            best, best_dot = bone, dot
    if best is not None:
        _aim_bone[target._get_address()] = best
        blackbox.note(f"aiming at {best} on {target.BalanceDefinitionState.BalanceDefinition.Name}", every=1.0)


def _head_location(target: UObject) -> Point:
    mesh = target.Mesh
    bone = _aim_bone.get(target._get_address()) if _aim_bone else None
    if bone is not None and mesh is not None:
        try:
            loc = mesh.GetBoneLocation(bone, 0)
            return (loc.X, loc.Y, loc.Z)
        except Exception:  # noqa: BLE001
            pass
    if mesh is not None:
        for bone in HEAD_BONES:
            try:
                if mesh.MatchRefBone(bone) != -1:
                    loc = mesh.GetBoneLocation(bone, 0)
                    return (loc.X, loc.Y, loc.Z)
            except Exception:  # noqa: BLE001
                continue
    loc = target.Location
    return (loc.X, loc.Y, loc.Z + 0.7 * target.GetCollisionHeight())


def _view_direction(pc: UObject) -> Point:
    rot = pc.Rotation
    pitch = rot.Pitch * math.pi / 32768.0
    yaw = rot.Yaw * math.pi / 32768.0
    return (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))


def _is_valid_target(pc: UObject, target: UObject) -> bool:
    try:
        return (
            target is not None
            and not target.bIsDead
            and not target.bDeleteMe
            and target.IsEnemy(pc.Pawn)
        )
    except Exception:  # noqa: BLE001
        return False


def _far_range(pc: UObject) -> float:
    """
    How far away an enemy in the crosshair can be, by gun. Long Look stretches it from the
    ordinary range out to the gun's furthest, a fifth of the way per point.
    """
    furthest = FAR_RANGE.get(_weapon_kind(pc), FAR_RANGE["other"])
    return MAX_RANGE + (furthest - MAX_RANGE) * skills.share("Long Look")


GOLDEN_MEAN_TARGETS = 34  # with Golden Mean every enemy in view is a target (a Fibonacci cap)


def _max_targets() -> int:
    return GOLDEN_MEAN_TARGETS if skills.has("Golden Mean") else MAX_TARGETS


def find_targets(pc: UObject) -> list[UObject]:
    """Finds the enemies Fan the Hammer would shoot, closest to the crosshair first."""
    eye = _view_location(pc)
    forward = _view_direction(pc)
    max_range = _far_range(pc)
    crosshair = math.cos(math.radians(CROSSHAIR_ANGLE))

    scored: list[tuple[float, UObject]] = []
    pawn = ENGINE.GetCurrentWorldInfo().PawnList
    guard = 0
    while pawn is not None and guard < 500:
        guard += 1
        candidate, pawn = pawn, pawn.NextPawn
        # Any enemy pawn counts, not just ordinary enemies: turrets, vehicles, bosses' parts and
        # the like are pawns of other kinds. Players (and Samuel's clones, which are player
        # bodies) never do.
        if "Player" in candidate.Class.Name or not _is_valid_target(pc, candidate):
            continue

        if _aims_any_bone(candidate):
            try:
                _pick_aim_bone(candidate, eye, forward)
            except Exception:  # noqa: BLE001
                pass
        head = _head_location(candidate)
        delta = (head[0] - eye[0], head[1] - eye[1], head[2] - eye[2])
        dist = math.sqrt(sum(d * d for d in delta))
        if dist < 1.0 or dist > max_range:
            continue
        dot = sum(d * f for d, f in zip(delta, forward, strict=True)) / dist
        if dot < (MIN_VIEW_DOT if dist <= MAX_RANGE else crosshair):
            continue
        # The controller's own LineOfSightTo always reports False for players here; the pawn's
        # version works. TODO: confirm it really rejects enemies behind cover.
        try:
            if not pc.Pawn.LineOfSightTo(candidate):
                continue
        except Exception:  # noqa: BLE001
            pass
        scored.append((_off_aim(candidate, eye, forward, dist, dot), dist, candidate))

    # Whoever the crosshair is on comes first (the nearer, if it's on more than one); then the
    # rest by how far off it they are.
    scored.sort(key=lambda entry: (entry[0], entry[1]))
    _aim_off.clear()
    for off, _dist, candidate in scored:
        _aim_off[candidate._get_address()] = off
    return [candidate for _off, _dist, candidate in scored[:_max_targets()]]


# Reverie only starts if Samuel is at least roughly looking at an enemy: its body within this
# many degrees of the crosshair. That enemy is the main target; the rest come from the wide view.
AIM_ANGLE = 10.0
_aim_off: dict[int, float] = {}  # how far off the crosshair each enemy was at the last look, degrees


def _off_aim(candidate: UObject, eye: Point, forward: Point, dist: float, head_dot: float) -> float:
    """
    How far off the crosshair an enemy is, in degrees; 0 if the crosshair is on its body.

    Measured to its head or its middle, whichever is nearer the crosshair, less the angle its
    body covers: a big enemy up close is "aimed at" long before its head is dead centre.
    """
    angle = math.degrees(math.acos(max(-1.0, min(1.0, head_dot))))
    radius = 40.0
    try:
        here = candidate.Location
        delta = (here.X - eye[0], here.Y - eye[1], here.Z - eye[2])
        far = math.sqrt(sum(d * d for d in delta))
        if far > 1.0:
            dot = sum(d * f for d, f in zip(delta, forward, strict=True)) / far
            angle = min(angle, math.degrees(math.acos(max(-1.0, min(1.0, dot)))))
        radius = float(candidate.CylinderComponent.CollisionRadius)
    except Exception:  # noqa: BLE001
        pass
    return max(0.0, angle - math.degrees(math.atan2(radius, max(1.0, dist))))


def _rotation_towards(origin: Point, point: Point, spread: float = 0.0) -> Any:
    """
    The direction from one point to another, as the game wants it.

    Args:
        origin: Where the shot starts.
        point: What it's aimed at.
        spread: How far the shot may stray from true, in radians. It lands somewhere at random
                inside a cone that wide.
    """
    dx, dy, dz = point[0] - origin[0], point[1] - origin[1], point[2] - origin[2]
    yaw = math.atan2(dy, dx)
    pitch = math.atan2(dz, math.hypot(dx, dy))
    if spread > 0.0:
        # The square root spreads the shots evenly over the cone, not bunched in the middle.
        stray = spread * math.sqrt(random.random())
        around = random.uniform(0.0, math.tau)
        yaw += stray * math.cos(around)
        pitch += stray * math.sin(around)
    return unrealsdk.make_struct(
        "Rotator",
        Pitch=int(pitch * 32768.0 / math.pi) & 0xFFFF,
        Yaw=int(yaw * 32768.0 / math.pi) & 0xFFFF,
        Roll=0,
    )


# ==================================================================================================
# Clones


def samuel_body(pc: UObject) -> UObject | None:
    """
    Samuel's own body: the player pawn, or its driver while he's in a vehicle. Never the
    vehicle itself: copying "his pawn" while he drove copied the car, and cars piled up
    wherever he'd been.
    """
    pawn = pc.Pawn if pc is not None else None
    if pawn is None:
        return None
    if "PlayerPawn" in pawn.Class.Name:
        return pawn
    driver = getattr(pawn, "Driver", None)
    return driver if driver is not None and "PlayerPawn" in driver.Class.Name else None


def in_vehicle(pc: UObject) -> bool:
    pawn = pc.Pawn if pc is not None else None
    return pawn is not None and "PlayerPawn" not in pawn.Class.Name


def _idle_clones(pc: UObject) -> list[UObject]:
    """
    Finds clone bodies already in the level that can be reused.

    The game refuses to destroy a player body once it exists, so clones are never removed:
    they're hidden when not needed and brought back the next time. A clone is any player body
    built from the same template as Samuel's that nobody is controlling.
    """
    pawn = samuel_body(pc)
    if pawn is None:
        return []
    mine = pawn._get_address()
    template = pawn.ObjectArchetype._get_address()
    found = []
    for other in unrealsdk.find_all("WillowPlayerPawn"):
        address = other._get_address()
        if address in (mine, template) or other.Name.startswith("Default__"):
            continue
        try:
            if other.Controller is None and other.ObjectArchetype._get_address() == template:
                found.append(other)
        except Exception:  # noqa: BLE001
            continue
    return found


# With no points in Second Self, the one clone is a hallucination: its body unseen, only its
# figure drawn in light, flickering between the palette's colours. It never fires.
_phantom: int | None = None
PHANTOM_SPLIT = 3.0  # pixels the two colours drift apart


def _set_phantom(clone: UObject, on: bool) -> None:
    global _phantom  # noqa: PLW0603
    try:
        clone.Mesh.bUpdateSkelWhenNotRendered = True
        clone.Mesh.SetHidden(on)
        if clone.Weapon is not None:
            clone.Weapon.SetHidden(on)
    except Exception:  # noqa: BLE001
        pass
    if on:
        _phantom = clone._get_address()


def _draw_phantom(canvas: Any, project: Any) -> None:
    if _phantom is None:
        return
    clone = next((c for c in _clones if c._get_address() == _phantom), None)
    if clone is None or clone.bHidden:
        return
    try:
        if clone.Weapon is not None:
            clone.Weapon.SetHidden(True)
        pull = PHANTOM_SPLIT * (1.0 + math.sin(_now() * 9.0))
        paint._draw_figure(canvas, lambda p: paint._shifted(project(p), -pull, 0.0), clone, palette.main())
        paint._draw_figure(canvas, lambda p: paint._shifted(project(p), pull, 1.0), clone, palette.second())
    except Exception:  # noqa: BLE001
        _count("phantom draw failures")


def _place(clone: UObject, location: Any, rotation: Any) -> None:
    """
    Puts a clone somewhere, as an apparition: no collision, no gravity.

    The usual calls for this (SetLocation, SetPhysics, SetCollision) are all refused on these
    bodies, as tested in the live game. What does work is switching the collision type, and
    writing the position straight onto the actor then telling it to refresh.
    """
    clone.SetCollisionType(unrealsdk.find_enum("ECollisionType").COLLIDE_NoCollision)
    clone.Physics = unrealsdk.find_enum("EPhysics").PHYS_None
    clone.Location = location
    clone.Rotation = rotation
    clone.ForceUpdateComponents(False, False)


# The loadout: clones carry and fire Samuel's other equipped guns, not just the one in his
# hands. The guns are dealt round the clones in turn, the one in his hands first. Every shot
# is still Samuel's (his gear's bonuses apply), fired by that gun from the clone.
CLONE_LOADOUT = True


def _armoury() -> bool:
    """Armoury: clones carry Samuel's other equipped guns. Without it they carry his own."""
    return CLONE_LOADOUT and skills.has("Armoury")


def _loadout(pc: UObject) -> list[UObject]:
    """Samuel's equipped guns: the rest by slot, then the one in his hands last, so even a lone
    clone carries something different from him."""
    pawn = pc.Pawn
    held = pawn.Weapon if pawn is not None else None
    others: list[tuple[int, UObject]] = []
    try:
        item = pawn.InvManager.InventoryChain
        guard = 0
        while item is not None and guard < 200:  # capped: a looped chain must never freeze the game
            guard += 1
            if "Weapon" in item.Class.Name and (held is None or item._get_address() != held._get_address()):
                slot = int(getattr(item, "QuickSelectSlot", 0) or 0)
                if slot > 0:
                    others.append((slot, item))
            item = item.Inventory
    except Exception:  # noqa: BLE001
        pass
    guns = [gun for _slot, gun in sorted(others, key=lambda pair: pair[0])]
    return guns + ([held] if held is not None else [])


def _clone_gun(pc: UObject, index: int) -> UObject | None:
    """The gun a clone carries and fires."""
    guns = _loadout(pc) if _armoury() else [pc.Pawn.Weapon]
    return guns[index % len(guns)] if guns else None


def _arm(clone: UObject, weapon: UObject) -> None:
    """
    Puts a copy of Samuel's current gun in a clone's hand.

    The copy is a real weapon in the clone's own inventory, which is what makes the game attach
    it to the hand. It is only for show: every shot is still fired by Samuel's own gun.
    """
    wanted = repr(weapon.DefinitionData)
    held = clone.Weapon
    if held is not None:
        if repr(held.DefinitionData) == wanted:
            return
        # Samuel has switched guns since this clone was last used.
        try:
            clone.InvManager.RemoveFromInventory(held)
            held.Destroy()
        except Exception:  # noqa: BLE001
            pass

    gun = weapon.CreateWeaponFromDef(weapon.DefinitionData, clone, False)
    if gun is None:
        return
    clone.InvManager.AddInventory(gun, True, False, False)
    clone.InvManager.SetCurrentWeapon(gun, False)


def _beside_samuel(index: int) -> Point:
    """The fallback spot for a clone: next to where Samuel stood when the skill started."""
    origin, yaw_units = _anchor
    yaw = yaw_units * math.pi / 32768.0
    forward = (math.cos(yaw), math.sin(yaw))
    right = (-forward[1], forward[0])
    fwd, side, up = CLONE_OFFSETS[index % len(CLONE_OFFSETS)]
    return (
        origin[0] + forward[0] * fwd + right[0] * side,
        origin[1] + forward[1] * fwd + right[1] * side,
        origin[2] + up,
    )


def _posse_spots(pc: UObject, index: int) -> list[Point]:
    """
    Where a clone would like to stand for the pistol's "posse" formation, best spot first.

    The posse stands between Samuel and the enemies, fanned out either side of his line of
    sight so the whole group is in view with the enemies beyond them. Clone 0 and 1 are the
    inner pair, 2 and 3 the next pair out and slightly back, and so on, so it grows outwards
    with the number of clones.

    There's no way to ask the game where the ground is from here, so height is estimated: it
    slides from Samuel's height to the enemies' height along the way. Each spot comes with
    fallbacks (tucked in, pulled closer, raised) for when the first choice can't be seen
    because of a wall, a slope or a tunnel. Clones hover a little anyway.
    """
    origin, _yaw = _anchor
    alive = [t for t in _targets if _is_valid_target(pc, t)]
    if not alive:
        return []

    # Heights here are body-centre heights: the ground under each enemy, plus half a body.
    focus = (
        sum(t.Location.X for t in alive) / len(alive),
        sum(t.Location.Y for t in alive) / len(alive),
        sum(_ground_below_target(pc, t) for t in alive) / len(alive) + PLAYER_HALF_HEIGHT,
    )
    dx, dy = focus[0] - origin[0], focus[1] - origin[1]
    distance = math.hypot(dx, dy)
    if distance < 1.0:
        return []
    ahead = (dx / distance, dy / distance)
    right = (-ahead[1], ahead[0])

    depth = max(POSSE_MIN_DEPTH, min(POSSE_MAX_DEPTH, distance * POSSE_DEPTH))
    # Never stand on top of the enemies.
    depth = min(depth, max(POSSE_CLOSEST, distance - POSSE_KEEP_CLEAR))
    spacing = max(POSSE_MIN_SPACING, min(POSSE_MAX_SPACING, depth * 0.35))

    rank = index // 2
    side = 1.0 if index % 2 == 0 else -1.0
    sideways = side * (0.6 + 0.9 * rank) * spacing
    depth = max(POSSE_CLOSEST, depth - rank * 70.0)

    spots = []
    for sideways_scale, depth_scale, lift in POSSE_FALLBACKS:
        along = depth * depth_scale
        across = sideways * sideways_scale
        height = origin[2] + (focus[2] - origin[2]) * (along / distance)
        spots.append(
            (
                origin[0] + ahead[0] * along + right[0] * across,
                origin[1] + ahead[1] * along + right[1] * across,
                height + CLONE_HOVER + lift,
            ),
        )
    return spots


def _feet(actor: UObject) -> float:
    """The height of the ground an actor is standing on, going by where its feet are."""
    return actor.Location.Z - actor.GetCollisionHeight()


def _ground_below_target(pc: UObject, target: UObject) -> float:
    """
    The height of the ground under an enemy, for working out where clones near it can stand.

    For something on foot that's just its feet. For something flying or mid-jump it's the
    ground far below, found with a ray. Worked out once per enemy per use of the skill.
    """
    address = target._get_address()
    known = _target_grounds.get(address)
    if known is not None:
        return known

    feet = _feet(target)
    ground = feet
    try:
        loc = target.Location
        start = (loc.X, loc.Y, feet - 5.0)
        hit, where = _ray(pc, start, (loc.X, loc.Y, feet - FLYER_GROUND_SEARCH))
        if hit is not None and "Pawn" not in hit and feet - where[2] > AIRBORNE_HEIGHT:
            ground = where[2]
            _count("targets in the air")
    except Exception:  # noqa: BLE001
        pass
    _target_grounds[address] = ground
    return ground


def _primary(pc: UObject) -> UObject | None:
    """
    The main target: the enemy that was nearest the crosshair when the skill was used.

    If it's dead, the title passes to the next nearest still standing.
    """
    for target in _targets:
        if _is_valid_target(pc, target):
            return target
    return None


def _lively_spots(pc: UObject) -> list[Point]:
    """
    Random spots for one clone, most-wanted first: some right beside an enemy, the rest
    scattered between Samuel and the group. Heights are a little above the estimated ground,
    ready to be dropped onto it.
    """
    origin, _yaw = _anchor
    alive = [t for t in _targets if _is_valid_target(pc, t)]
    if not alive:
        return []
    my_ground = origin[2] - PLAYER_HALF_HEIGHT
    # Most clones build the scene around the main target; the rest go and find someone else.
    primary = _primary(pc)
    on_primary = primary is not None and random.random() < PRIMARY_FOCUS

    beside: list[Point] = []
    for _attempt in range(3):
        target = primary if on_primary else random.choice(alive)
        loc = target.Location
        # The side of the enemy that faces Samuel, give or take, so the clone is in view.
        towards_samuel = math.atan2(origin[1] - loc.Y, origin[0] - loc.X)
        angle = towards_samuel + math.radians(random.uniform(-NEAR_ENEMY_ARC, NEAR_ENEMY_ARC))
        reach = random.uniform(*NEAR_ENEMY_RANGE) + target.GetCollisionRadius()
        beside.append(
            (
                loc.X + math.cos(angle) * reach,
                loc.Y + math.sin(angle) * reach,
                _ground_below_target(pc, target) + PLAYER_HALF_HEIGHT + DROP_START,
            ),
        )

    # The scattered spots fan out along the line to the main target, or for the clones going
    # elsewhere, along the line to the middle of the whole group.
    around = [primary] if on_primary else alive
    focus = (
        sum(t.Location.X for t in around) / len(around),
        sum(t.Location.Y for t in around) / len(around),
        sum(_ground_below_target(pc, t) for t in around) / len(around),
    )
    dx, dy = focus[0] - origin[0], focus[1] - origin[1]
    distance = math.hypot(dx, dy)
    scattered: list[Point] = []
    if distance > 1.0:
        ahead = (dx / distance, dy / distance)
        right = (-ahead[1], ahead[0])
        for _attempt in range(4):
            fraction = random.uniform(*SCATTER_DEPTH)
            along = fraction * distance
            # Wider the further out it is, so the group opens up like a fan.
            across = random.uniform(-1.0, 1.0) * SCATTER_WIDTH * (0.4 + fraction)
            ground = my_ground + (focus[2] - my_ground) * fraction
            scattered.append(
                (
                    origin[0] + ahead[0] * along + right[0] * across,
                    origin[1] + ahead[1] * along + right[1] * across,
                    ground + PLAYER_HALF_HEIGHT + DROP_START,
                ),
            )

    # Anywhere in view: a random direction inside his field of vision and a random distance.
    # The height is a guess between his ground and the enemies'; the ground search sorts it out
    # or throws the spot away.
    field: list[Point] = []
    view = _view_direction(pc)
    facing = math.atan2(view[1], view[0])
    for _attempt in range(4):
        angle = facing + math.radians(random.uniform(-FIELD_HALF_ANGLE, FIELD_HALF_ANGLE))
        # Out as far as the enemies, when they're further than usual.
        reach = random.uniform(FIELD_DEPTH[0], max(FIELD_DEPTH[1], distance))
        blend = min(1.0, reach / distance) if distance > 1.0 else 0.0
        ground = my_ground + (focus[2] - my_ground) * blend
        field.append(
            (
                origin[0] + math.cos(angle) * reach,
                origin[1] + math.sin(angle) * reach,
                ground + PLAYER_HALF_HEIGHT + DROP_START,
            ),
        )

    # Each clone leads with one kind of spot and falls back through the others, so across a
    # group the three kinds all get used.
    roll = random.random()
    if roll < NEAR_ENEMY_CHANCE:
        order = [beside, field, scattered]
    elif roll < NEAR_ENEMY_CHANCE + (1.0 - NEAR_ENEMY_CHANCE) / 2:
        order = [field, scattered, beside]
    else:
        order = [scattered, field, beside]
    return [spot for group in order for spot in group]


def _too_crowded(pc: UObject, spot: Point, taken: list[Point]) -> bool:
    origin, _yaw = _anchor
    if math.dist(spot, origin) < MIN_FROM_SAMUEL:
        return True
    if any(math.dist(spot, other) < CLONE_MIN_SEPARATION for other in taken):
        return True

    # Too close to another clone in the picture, even if far apart in the world.
    eye = _view_location(pc)
    mine = (spot[0] - eye[0], spot[1] - eye[1], spot[2] - eye[2])
    mine_length = math.sqrt(sum(c * c for c in mine)) or 1.0
    for other in taken:
        theirs = (other[0] - eye[0], other[1] - eye[1], other[2] - eye[2])
        theirs_length = math.sqrt(sum(c * c for c in theirs)) or 1.0
        cosine = sum(a * b for a, b in zip(mine, theirs, strict=True)) / (mine_length * theirs_length)
        if math.degrees(math.acos(max(-1.0, min(1.0, cosine)))) < MIN_VIEW_SEPARATION:
            return True

    for target in _targets:
        if not _is_valid_target(pc, target):
            continue
        loc = target.Location
        if math.hypot(spot[0] - loc.X, spot[1] - loc.Y) < MIN_FROM_ENEMY + target.GetCollisionRadius():
            return True
    return False


def _start_drop(clone: UObject) -> None:
    """Lets a freshly placed clone fall onto whatever ground is under it."""
    try:
        clone.bCollideWorld = True
        clone.Physics = unrealsdk.find_enum("EPhysics").PHYS_Falling
        _drops[clone._get_address()] = clone.Location.Z
    except Exception:  # noqa: BLE001
        _count("drop failures")


def _update_grounding(pc: UObject) -> None:
    """
    Watches falling clones: notes when they land, and catches any that found no ground.

    Clones also run on their own clock here. While the world is slowed they keep moving at
    full speed, so they land at once and stand there breathing normally in the frozen scene.
    """
    world_speed = max(0.02, ENGINE.GetCurrentWorldInfo().TimeDilation)
    physics = unrealsdk.find_enum("EPhysics")

    for clone in _clones:
        address = clone._get_address()
        falling = address in _drops
        try:
            pace = (DROP_SPEED if falling else 1.0) * glitch.clock(clone)
            clone.CustomTimeDilation = min(60.0, pace / world_speed)
            if not falling:
                continue
            if clone.Physics == physics.PHYS_Walking:
                del _drops[address]
                _count("clones landed")
                _reveal(pc, clone)
            elif _stage != "windup":
                # Out of time: the shooting has started, so it appears wherever it has got to.
                clone.Physics = physics.PHYS_None
                del _drops[address]
                _count("clones caught mid-fall")
                _reveal(pc, clone)
            elif _drops[address] - clone.Location.Z > DROP_LIMIT:
                # Nothing under it. Put it back where it started and let it hover.
                location = clone.Location
                clone.Physics = physics.PHYS_None
                clone.Location = _vec((location.X, location.Y, _drops[address] - DROP_START))
                clone.ForceUpdateComponents(False, False)
                del _drops[address]
                _count("clones left hovering")
                _reveal(pc, clone)
        except Exception:  # noqa: BLE001
            _drops.pop(address, None)
            _count("grounding failures")


def _ray(pc: UObject, start: Point, end: Point) -> tuple[str | None, Point]:
    """
    Casts a ray through the world and reports the first thing it hits.

    The game's own trace functions do nothing when called from here. What does work is the
    gun's "what would this bullet hit" function, run as a test so nothing is actually fired:
    it traces from inside the game's script and hands back the impact. Confirmed in the live
    game: straight down from Samuel's eye, it reports the ground at eye height.

    Returns:
        The class name of what was hit (None if nothing), and where.
    """
    impact = pc.Pawn.Weapon.CalcWeaponFire(
        _vec(start), _vec(end), [], unrealsdk.make_struct("Vector"), True,
    )
    if isinstance(impact, tuple):
        impact = impact[0]
    hit = impact.HitActor
    if hit is None:
        return None, end
    where = impact.HitLocation
    return hit.Class.Name, (where.X, where.Y, where.Z)


def _ground_under(pc: UObject, spot: Point) -> float | None:
    """
    Finds the height of the ground at a spot, near the height the spot was guessed at.

    The search starts a little above the guess so that on layered terrain it finds the layer
    the guess was aiming for and not a walkway overhead.

    Returns:
        The ground's height, or None if there's no usable ground there.
    """
    top = (spot[0], spot[1], spot[2] + GROUND_SEARCH_UP)
    bottom = (spot[0], spot[1], spot[2] - GROUND_SEARCH_DOWN)
    hit, where = _ray(pc, top, bottom)
    if hit is None:
        _count("why no ground: nothing below")
        return None
    if "Pawn" in hit:
        _count("why no ground: somebody there")
        return None
    if top[2] - where[2] < 4.0:
        # The search started inside something solid: this spot is in a wall or a rock.
        _count("why no ground: inside something solid")
        return None
    ground = where[2]

    # Room to stand: nothing between knee height and just over head height.
    low = (spot[0], spot[1], ground + 30.0)
    high = (spot[0], spot[1], ground + PLAYER_HALF_HEIGHT * 2 + 15.0)
    blocked, _where = _ray(pc, low, high)
    if blocked is not None and "Pawn" not in blocked:
        _count("why no ground: no headroom")
        return None
    if not _has_room(pc, spot[0], spot[1], ground):
        return None
    return ground


def _has_room(pc: UObject, x: float, y: float, ground: float) -> bool:
    """
    Whether a whole body fits at a spot, not just its centre line.

    A single ray straight down misses thin things: it can land on top of a railing, or slip
    past one that would run through the clone's chest. So this checks the body's footprint:

    - The floor all the way round has to be at about the same height. That rejects railing
      tops, crate edges, steps and the lips of ledges.
    - Nothing may cross the space the body fills, checked outwards from its middle at shin,
      waist and chest height. That rejects railings, posts, poles and walls it would clip.
    """
    directions = [
        (math.cos(turn * math.tau / FOOTPRINT_RAYS), math.sin(turn * math.tau / FOOTPRINT_RAYS))
        for turn in range(FOOTPRINT_RAYS)
    ]

    for dx, dy in directions:
        px, py = x + dx * FOOTPRINT_RADIUS, y + dy * FOOTPRINT_RADIUS
        hit, where = _ray(
            pc,
            (px, py, ground + FOOTPRINT_STEP * 2),
            (px, py, ground - FOOTPRINT_STEP * 2),
        )
        if hit is None or "Pawn" in hit:
            # No floor under this side of it, or somebody is standing there.
            _count("spots on an edge")
            return False
        if abs(where[2] - ground) > FOOTPRINT_STEP:
            _count("spots on uneven footing")
            return False

    for height in FOOTPRINT_HEIGHTS:
        middle = (x, y, ground + height)
        for dx, dy in directions:
            edge = (x + dx * FOOTPRINT_REACH, y + dy * FOOTPRINT_REACH, ground + height)
            hit, _where = _ray(pc, middle, edge)
            if hit is not None and "Pawn" not in hit:
                _count("spots clipping something")
                return False
    return True


def _in_view(pc: UObject, point: Point) -> bool:
    """Whether Samuel has a clear line from his eyes to a point. Other bodies don't count."""
    eye = _view_location(pc)
    hit, where = _ray(pc, eye, point)
    if hit is None or "Pawn" in hit:
        return True
    return math.dist(eye, where) >= math.dist(eye, point) - 25.0


def _trace_surface(pc: UObject, start: Point, end: Point) -> tuple[str | None, Point, float]:
    """
    Like `_ray`, but also says which way the surface it hit is facing.

    Returns:
        The class name of what was hit (None if nothing), where, and how far the surface
        faces upward: 1 is flat floor, 0 is a sheer wall, -1 is a ceiling.
    """
    impact = pc.Pawn.Weapon.CalcWeaponFire(
        _vec(start), _vec(end), [], unrealsdk.make_struct("Vector"), True,
    )
    if isinstance(impact, tuple):
        impact = impact[0]
    hit = impact.HitActor
    if hit is None:
        return None, end, (0.0, 0.0, 0.0)
    where = impact.HitLocation
    normal = impact.HitNormal
    return hit.Class.Name, (where.X, where.Y, where.Z), (normal.X, normal.Y, normal.Z)


def _rotation_from_axes(forward: Point, up: Point) -> Any:
    """
    The rotation that points a body's front along `forward` and its head along `up`.

    Both must be unit length and at right angles. This is what lets a clone stand on a wall or
    hang from a ceiling: its "up" is whatever the surface says it is.
    """
    yaw = math.atan2(forward[1], forward[0])
    pitch = math.atan2(forward[2], math.hypot(forward[0], forward[1]))
    sin_yaw, cos_yaw = math.sin(yaw), math.cos(yaw)
    sin_pitch, cos_pitch = math.sin(pitch), math.cos(pitch)
    # Where the body's right side and head would point with no roll at all; the roll is then
    # however far the wanted "up" is turned from one towards the other.
    right = (-sin_yaw, cos_yaw, 0.0)
    head = (-sin_pitch * cos_yaw, -sin_pitch * sin_yaw, cos_pitch)
    roll = math.atan2(
        sum(a * b for a, b in zip(up, right, strict=True)),
        sum(a * b for a, b in zip(up, head, strict=True)),
    )
    return unrealsdk.make_struct(
        "Rotator",
        Pitch=int(pitch * 32768.0 / math.pi) & 0xFFFF,
        Yaw=int(yaw * 32768.0 / math.pi) & 0xFFFF,
        Roll=int(roll * 32768.0 / math.pi) & 0xFFFF,
    )


def _along_surface(direction: Point, normal: Point) -> Point:
    """The part of a direction that runs along a surface, as a unit vector."""
    into = sum(d * n for d, n in zip(direction, normal, strict=True))
    flat = (
        direction[0] - normal[0] * into,
        direction[1] - normal[1] * into,
        direction[2] - normal[2] * into,
    )
    length = math.sqrt(sum(c * c for c in flat))
    if length < 0.05:
        # Looking straight along the surface's normal: any direction along it will do.
        spare = (0.0, 0.0, 1.0) if abs(normal[2]) < 0.9 else (1.0, 0.0, 0.0)
        return _along_surface(spare, normal)
    return (flat[0] / length, flat[1] / length, flat[2] / length)


def _sky_point(eye: Point, direction: Point, target_height: float, length: float) -> Point:
    """
    Where along a line out from Samuel's eye a sky clone hangs.

    How high: each sky clone hangs the golden ratio higher than the one before, a staircase
    climbing away above the main target. The first is SKY_BASE_HEIGHT up; after SKY_STEPS of
    them the staircase starts again, so a sky full of clones has depth and not just distance.
    """
    global _sky_count  # noqa: PLW0603
    wanted_height = target_height + SKY_BASE_HEIGHT * GOLDEN_RATIO ** (_sky_count % SKY_STEPS)
    if direction[2] > 0.12:
        # Follow the line out until it's that high. A point that's up in the picture ends up
        # a long way up in the world.
        reach = (wanted_height - eye[2]) / direction[2]
    else:
        reach = length * GOLDEN_RATIO
    # Always beyond the main target, never absurdly far.
    reach = max(length * 1.15, min(max(SKY_MAX_DISTANCE, length * GOLDEN_RATIO), reach))
    point = (
        eye[0] + direction[0] * reach,
        eye[1] + direction[1] * reach,
        eye[2] + direction[2] * reach,
    )
    if point[2] < wanted_height and direction[2] <= 0.12:
        # The line was too flat to get there. Lift it straight up the rest of the way.
        point = (point[0], point[1], min(wanted_height, point[2] + SKY_MAX_LIFT))
    _sky_count += 1
    return point


def _wide_sky_spot(pc: UObject) -> Point | None:
    """
    A place in open sky, chosen to fill the whole screen and not just the area round the target.

    The spiral round the main target only reaches so far, so its sky clones bunch up above the
    fight. These are laid out on the screen itself: each one is the golden ratio's step across
    from the last, edge to edge, and a different golden step up, from just above the middle of
    the view to near the top. No two share a column or a row.
    """
    global _sky_paint_next  # noqa: PLW0603
    primary = _primary(pc)
    if primary is None:
        return None
    eye = _view_location(pc)
    view = _view_direction(pc)
    flat = math.hypot(view[0], view[1])
    if flat < 0.05:
        return None
    right = (-view[1] / flat, view[0] / flat, 0.0)
    up = (
        view[1] * right[2] - view[2] * right[1],
        view[2] * right[0] - view[0] * right[2],
        view[0] * right[1] - view[1] * right[0],
    )
    if up[2] < 0.0:
        up = (-up[0], -up[1], -up[2])
    loc = primary.Location
    length = math.dist(eye, (loc.X, loc.Y, loc.Z))

    for _attempt in range(SKY_PAINT_TRIES):
        _sky_paint_next += 1
        across = (_spiral_spin + _sky_paint_next / GOLDEN_RATIO) % 1.0
        height = (_spiral_spin * GOLDEN_RATIO + _sky_paint_next / GOLDEN_RATIO**2) % 1.0
        sideways = math.tan(math.radians(SKY_PAINT_HALF_WIDTH)) * (across * 2.0 - 1.0)
        low, high = SKY_PAINT_HEIGHTS
        upward = math.tan(math.radians(low + (high - low) * height))
        direction = (
            view[0] + right[0] * sideways + up[0] * upward,
            view[1] + right[1] * sideways + up[1] * upward,
            view[2] + right[2] * sideways + up[2] * upward,
        )
        size = math.sqrt(sum(c * c for c in direction))
        direction = (direction[0] / size, direction[1] / size, direction[2] / size)
        reach = max(SPIRAL_RANGE, length * GOLDEN_RATIO)
        end = (
            eye[0] + direction[0] * reach,
            eye[1] + direction[1] * reach,
            eye[2] + direction[2] * reach,
        )
        hit, _where, _normal = _trace_surface(pc, eye, end)
        if hit is not None:
            _count("sky paint points with something there")
            continue
        _count("sky paint points")
        return _sky_point(eye, direction, loc.Z, length)
    return None


def _next_spiral_spot(pc: UObject) -> tuple[Point | None, Point | None]:
    """
    The next place a clone should stand, taken from a golden spiral drawn on Samuel's view.

    The composition is decided in the picture, not on the ground. Points are laid out the way
    seeds sit in a sunflower: each one is turned by the golden angle from the last and pushed a
    little further out. That spreads them evenly, and no two ever line up, which is the
    opposite of a firing squad. The spiral is centred on the main target, so the arrangement
    winds outward from it and leads the eye back to it. It's also squashed to the proportions
    of a golden rectangle, wider than it is tall, like the view it sits in.

    Each point is then projected out from Samuel's eye into the level. Where that ray lands on
    floor, a clone can stand, and it will appear at exactly that point in the picture. Points
    that land on a wall or in the sky are skipped for now; those are where the impossible
    stances and the sky clones will go.

    The whole spiral is spun by a random amount each time the skill is used, and each point is
    nudged a little, so the structure holds but no two casts are the same.
    """
    global _spiral_next  # noqa: PLW0603
    primary = _primary(pc)
    if primary is None:
        return None, None

    eye = _view_location(pc)
    loc = primary.Location
    towards = (loc.X - eye[0], loc.Y - eye[1], loc.Z - eye[2])
    length = math.sqrt(sum(c * c for c in towards))
    flat = math.hypot(towards[0], towards[1])
    if length < 1.0 or flat < 1.0:
        return None, None
    centre = (towards[0] / length, towards[1] / length, towards[2] / length)
    # Two directions at right angles to the line to the target: across the view, and up it.
    across = (-centre[1] * length / flat, centre[0] * length / flat, 0.0)
    up = (
        centre[1] * across[2] - centre[2] * across[1],
        centre[2] * across[0] - centre[0] * across[2],
        centre[0] * across[1] - centre[1] * across[0],
    )
    if up[2] < 0.0:
        up = (-up[0], -up[1], -up[2])

    view = _view_direction(pc)
    total = max(1, CLONE_COUNT * SPIRAL_POINTS_PER_CLONE)

    for _attempt in range(SPIRAL_TRIES):
        _spiral_next += 1
        if _spiral_next > total * 2:
            return None, None
        angle = _spiral_spin + _spiral_next * GOLDEN_ANGLE + math.radians(random.uniform(-6.0, 6.0))
        # From the inner ring out to the full reach, so nobody lands on top of the target.
        share = SPIRAL_INNER + (1.0 - SPIRAL_INNER) * math.sqrt(min(1.0, _spiral_next / total))
        radius = math.radians(SPIRAL_REACH) * share
        radius *= random.uniform(0.94, 1.06)
        sideways = math.tan(radius) * math.cos(angle)
        upward = math.tan(radius) * math.sin(angle) / GOLDEN_RATIO

        direction = (
            centre[0] + across[0] * sideways + up[0] * upward,
            centre[1] + across[1] * sideways + up[1] * upward,
            centre[2] + across[2] * sideways + up[2] * upward,
        )
        size = math.sqrt(sum(c * c for c in direction))
        direction = (direction[0] / size, direction[1] / size, direction[2] / size)
        if sum(d * v for d, v in zip(direction, view, strict=True)) < math.cos(math.radians(50.0)):
            _count("spiral points off screen")
            continue

        reach = max(SPIRAL_RANGE, length * GOLDEN_RATIO)
        end = (
            eye[0] + direction[0] * reach,
            eye[1] + direction[1] * reach,
            eye[2] + direction[2] * reach,
        )
        hit, where, normal = _trace_surface(pc, eye, end)
        if hit is None:
            # Open sky. A clone can hang there, upside down, at a random distance out along
            # the same line, so it still sits at exactly this point in the picture.
            _count("spiral points in the sky")
            if len(_stances) >= max(1, round(CLONE_COUNT * MAX_STANCE_SHARE)):
                continue
            return _sky_point(eye, direction, loc.Z, length), (0.0, 0.0, -1.0)
        if "Pawn" in hit:
            continue
        if normal[2] >= FLOOR_FACING:
            return (where[0], where[1], where[2] + PLAYER_HALF_HEIGHT), None

        # A wall or a ceiling. A clone can stand on it anyway, up to a share of the group.
        _count("spiral points on walls or ceilings")
        if len(_stances) >= max(1, round(CLONE_COUNT * MAX_STANCE_SHARE)):
            continue
        # Its centre is half a body out from the surface, along the surface's own "up".
        centre_point = (
            where[0] + normal[0] * (PLAYER_HALF_HEIGHT + 2.0),
            where[1] + normal[1] * (PLAYER_HALF_HEIGHT + 2.0),
            where[2] + normal[2] * (PLAYER_HALF_HEIGHT + 2.0),
        )
        # Room for a whole body standing out from it.
        near = (where[0] + normal[0] * 12.0, where[1] + normal[1] * 12.0, where[2] + normal[2] * 12.0)
        far = (
            where[0] + normal[0] * (PLAYER_HALF_HEIGHT * 2 + 20.0),
            where[1] + normal[1] * (PLAYER_HALF_HEIGHT * 2 + 20.0),
            where[2] + normal[2] * (PLAYER_HALF_HEIGHT * 2 + 20.0),
        )
        blocked, _where = _ray(pc, near, far)
        if blocked is not None and "Pawn" not in blocked:
            _count("stance spots with no room")
            continue
        return centre_point, normal
    return None, None


def _distance_to_segment(point: Point, start: Point, end: Point) -> float:
    """How far a point is from the straight line between two others."""
    line = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
    length_squared = sum(c * c for c in line)
    if length_squared < 1.0:
        return math.dist(point, start)
    along = sum((point[i] - start[i]) * line[i] for i in range(3)) / length_squared
    along = max(0.0, min(1.0, along))
    nearest = (start[0] + line[0] * along, start[1] + line[1] * along, start[2] + line[2] * along)
    return math.dist(point, nearest)


def _in_firing_lane(pc: UObject, point: Point) -> bool:
    """
    Whether a clone standing here would be in Samuel's way.

    That means in the path of any shot he's about to take (the straight line from his eyes to
    each target's head), or square in the middle of his view where he's aiming.
    """
    eye = _view_location(pc)
    for target in _targets:
        if not _is_valid_target(pc, target):
            continue
        if _distance_to_segment(point, eye, _head_location(target)) < FIRING_LANE_CLEARANCE:
            return True

    forward = _view_direction(pc)
    ahead = (
        eye[0] + forward[0] * CROSSHAIR_LANE_LENGTH,
        eye[1] + forward[1] * CROSSHAIR_LANE_LENGTH,
        eye[2] + forward[2] * CROSSHAIR_LANE_LENGTH,
    )
    return _distance_to_segment(point, eye, ahead) < FIRING_LANE_CLEARANCE


# The game's gun types, in the order of its WeaponType choices.
WEAPON_TYPES = ("pistol", "shotgun", "smg", "sniper", "rifle", "rocket")


def _weapon_kind(pc: UObject) -> str:
    """
    What sort of gun Samuel is holding: "pistol", "shotgun", "smg", "sniper", "rifle" (assault
    rifles), "rocket", or "other".
    """
    try:
        return _gun_kind(pc.Pawn.Weapon)
    except Exception:  # noqa: BLE001
        return "other"


def _gun_kind(gun: UObject | None) -> str:
    """What sort of gun this is (see _weapon_kind)."""
    try:
        value = gun.DefinitionData.WeaponTypeDefinition.WeaponType
    except Exception:  # noqa: BLE001
        return "other"
    # The game hands this back as a plain number, which is its place in the list.
    if isinstance(value, int):
        return WEAPON_TYPES[value] if 0 <= value < len(WEAPON_TYPES) else "other"
    kind = str(getattr(value, "name", value)).lower()
    for name, label in (
        ("shotgun", "shotgun"),
        ("pistol", "pistol"),
        ("smg", "smg"),
        ("sniper", "sniper"),
        ("assault", "rifle"),
        ("rocket", "rocket"),
    ):
        if name in kind:
            return label
    return "other"


def _assigned_target(pc: UObject, index: int) -> UObject | None:
    """
    Which enemy a clone belongs to. Clones are shared out, not left to pick for themselves.

    The main target gets the golden share of the group, about 62% of them, and they're the
    first to arrive. The rest are dealt round the other enemies in turn. Six clones on three
    enemies is four, one and one. With only one enemy standing, everyone gets it.
    """
    alive = [t for t in _targets if _is_valid_target(pc, t)]
    if not alive:
        return None
    others = alive[1:]
    on_main = max(1, round(CLONE_COUNT / GOLDEN_RATIO))
    if not others or index < on_main:
        return alive[0]
    return others[(index - on_main) % len(others)]


# The back of the picture: some clones stand on the ground beyond the enemies, out past the
# main target and spread across the view, facing back at the fight.
BEYOND_CHANCE = 0.382
BEYOND_DEPTH = (1.15, 1.618)  # how far out, as multiples of the main target's distance
BEYOND_SPREAD = 0.42  # how far either side, as a share of that distance
BEYOND_TRIES = 6
CLEAR_SHOT = True  # a ground spot only counts if the clone would have a clear shot at an enemy from it


def _clear_shot(pc: UObject, spot: Point) -> bool:
    """Whether a clone standing here could shoot any of the enemies."""
    if not CLEAR_SHOT:
        return True
    muzzle = (spot[0], spot[1], spot[2] + CLONE_MUZZLE_HEIGHT)
    for target in _targets:
        if not _is_valid_target(pc, target):
            continue
        head = _head_location(target)
        try:
            hit, where = _ray(pc, muzzle, head)
        except Exception:  # noqa: BLE001
            continue
        if hit is None or "Pawn" in hit or math.dist(muzzle, where) >= math.dist(muzzle, head) - 40.0:
            return True
    return False


def _beyond_spot(pc: UObject, taken: list[Point]) -> Point | None:
    """A spot on the ground past the main target, with a clear shot back at the fight."""
    primary = _primary(pc)
    if primary is None:
        return None
    eye = _view_location(pc)
    loc = primary.Location
    flat = math.hypot(loc.X - eye[0], loc.Y - eye[1])
    if flat < 200.0:
        return None
    toward = ((loc.X - eye[0]) / flat, (loc.Y - eye[1]) / flat)
    side = (-toward[1], toward[0])
    base = _ground_below_target(pc, primary)
    for _attempt in range(BEYOND_TRIES):
        reach = flat * random.uniform(*BEYOND_DEPTH)
        across = reach * random.uniform(-BEYOND_SPREAD, BEYOND_SPREAD)
        guess = (
            eye[0] + toward[0] * reach + side[0] * across,
            eye[1] + toward[1] * reach + side[1] * across,
            base + PLAYER_HALF_HEIGHT + DROP_START,
        )
        ground = _ground_under(pc, guess)
        if ground is None:
            continue
        spot = (guess[0], guess[1], ground + PLAYER_HALF_HEIGHT + 2.0)
        chest = (spot[0], spot[1], spot[2] + 30.0)
        if _too_crowded(pc, spot, taken) or not _in_view(pc, chest) or not _clear_shot(pc, spot):
            continue
        return spot
    return None


# Where a clone goes depends on the gun it carries (with the loadout, each clone has its own):
#   shotgun  up close: right behind the enemy (the crit-seeker spot), piling onto the main target
#   sniper   far and high: rooftops, ledges and cliff tops past the target, else the sky
#   rifle    middle distance, out to either side of the target: a crossfire
#   rocket   high above and round the target
#   smg      a tight ring close round Samuel
#   pistol   (and anything else) the usual spiral and mix
GUN_SPOTS = True
SNIPER_DEPTH = (1.0, 1.8)  # multiples of the main target's distance
SNIPER_SPREAD = 0.55
SNIPER_RISE = 250.0  # a perch has to be at least this far above the target's ground
RIFLE_DEPTH = (0.45, 0.8)
RIFLE_SIDE = (0.35, 0.65)  # how far out to the side, as a share of the target's distance
ROCKET_RING = (450.0, 1100.0)  # how far round the target
ROCKET_RISE = 200.0
SMG_RING = (260.0, 800.0)  # how far from Samuel
GUN_SPOT_TRIES = 8


def _perch(pc: UObject, xy: tuple[float, float], floor: float, ceiling: float) -> Point | None:
    """The top surface at a spot (a roof, a ledge, a cliff top), if it faces up."""
    try:
        hit, where, normal = _trace_surface(pc, (xy[0], xy[1], ceiling), (xy[0], xy[1], floor))
    except Exception:  # noqa: BLE001
        return None
    if hit is None or "Pawn" in hit or normal[2] < FLOOR_FACING:
        return None
    return (where[0], where[1], where[2] + PLAYER_HALF_HEIGHT + 2.0)


def _usable(pc: UObject, spot: Point, taken: list[Point]) -> bool:
    chest = (spot[0], spot[1], spot[2] + 30.0)
    return (
        not _too_crowded(pc, spot, taken)
        and not _in_firing_lane(pc, chest)
        and _in_view(pc, chest)
        and _clear_shot(pc, spot)
    )


def _gun_spot(pc: UObject, kind: str, taken: list[Point]) -> Point | None:
    """A spot suited to the gun a clone carries, or None to use the usual choices."""
    primary = _primary(pc)
    if primary is None:
        return None
    eye = _view_location(pc)
    loc = primary.Location
    flat = math.hypot(loc.X - eye[0], loc.Y - eye[1])
    if flat < 150.0:
        return None
    toward = ((loc.X - eye[0]) / flat, (loc.Y - eye[1]) / flat)
    side = (-toward[1], toward[0])
    base = _ground_below_target(pc, primary)
    origin, _yaw = _anchor
    for attempt in range(GUN_SPOT_TRIES):
        if kind == "sniper":
            reach = flat * random.uniform(*SNIPER_DEPTH)
            across = reach * random.uniform(-SNIPER_SPREAD, SNIPER_SPREAD)
            xy = (eye[0] + toward[0] * reach + side[0] * across, eye[1] + toward[1] * reach + side[1] * across)
            spot = _perch(pc, xy, base - 400.0, base + 4000.0)
            if spot is None or spot[2] - PLAYER_HALF_HEIGHT < base + SNIPER_RISE:
                continue
        elif kind == "rifle":
            reach = flat * random.uniform(*RIFLE_DEPTH)
            # Alternate sides, so the rifles make a crossfire.
            out = flat * random.uniform(*RIFLE_SIDE) * (1 if (len(taken) + attempt) % 2 else -1)
            guess = (eye[0] + toward[0] * reach + side[0] * out, eye[1] + toward[1] * reach + side[1] * out,
                     base + PLAYER_HALF_HEIGHT + DROP_START)
            ground = _ground_under(pc, guess)
            if ground is None:
                continue
            spot = (guess[0], guess[1], ground + PLAYER_HALF_HEIGHT + 2.0)
        elif kind == "rocket":
            angle = random.uniform(0.0, math.tau)
            reach = random.uniform(*ROCKET_RING)
            xy = (loc.X + math.cos(angle) * reach, loc.Y + math.sin(angle) * reach)
            spot = _perch(pc, xy, base - 200.0, base + 3000.0)
            if spot is None or spot[2] - PLAYER_HALF_HEIGHT < base + ROCKET_RISE:
                continue
        elif kind == "smg":
            facing = math.atan2(toward[1], toward[0]) + math.radians(random.uniform(-70.0, 70.0))
            reach = random.uniform(*SMG_RING)
            guess = (origin[0] + math.cos(facing) * reach, origin[1] + math.sin(facing) * reach,
                     origin[2] + DROP_START)
            ground = _ground_under(pc, guess)
            if ground is None:
                continue
            spot = (guess[0], guess[1], ground + PLAYER_HALF_HEIGHT + 2.0)
        else:
            return None
        if _usable(pc, spot, taken):
            _count(f"clones placed for a {kind}")
            return spot
    _count(f"no {kind} spot found")
    return None


def _find_spot(pc: UObject, clone: UObject, index: int, rotation: Any) -> Point:
    """
    Puts a clone in the best spot available, standing on the ground, and returns where.

    Each candidate is checked against the real level: is there ground near the height it was
    guessed at, is there room to stand, and can Samuel see it. A spot that fails any of those
    is skipped. If every spot fails, the clone hovers beside Samuel as a last resort.
    """
    taken = [(c.Location.X, c.Location.Y, c.Location.Z) for c in _clones]

    # Crit seekers: right behind the enemy it's been given, with a clear line to the back of
    # its head. A shotgun always wants this; any other gun wants it some of the time.
    kind = _gun_kind(_clone_gun(pc, index)) if _armoury() else _weapon_kind(pc)
    shotgun = ENABLE_GUN_FORMATIONS and kind == "shotgun"
    if GUN_SPOTS and _armoury() and kind in ("sniper", "rifle", "rocket", "smg"):
        try:
            spot = _gun_spot(pc, kind, taken)
            if spot is not None:
                _place(clone, _vec(spot), rotation)
                return spot
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] gun spot failed:\n" + traceback.format_exc())
    if shotgun or (ENABLE_CRIT_SEEKERS and random.random() < CRIT_SEEKER_STEP * skills.grade("Crit Seekers")):
        try:
            enemy = _assigned_target(pc, index)
            if shotgun and GUN_SPOTS and random.random() < 0.618:
                enemy = _primary(pc) or enemy  # shotguns pile onto the main target
            if enemy is not None and not shotgun:
                # Don't pile them up behind the same enemy.
                key = enemy._get_address()
                if _crit_counts.get(key, 0) >= CRIT_SEEKERS_PER_ENEMY:
                    enemy = None
            if enemy is not None:
                loc = enemy.Location
                # Behind is judged from the way the enemy itself is facing.
                behind = enemy.Rotation.Yaw * math.pi / 32768.0 + math.pi
                head = _head_location(enemy)
                for _attempt in range(CRIT_SEEKER_TRIES):
                    angle = behind + math.radians(
                        random.uniform(-BEHIND_ENEMY_ARC, BEHIND_ENEMY_ARC),
                    )
                    reach = random.uniform(*BEHIND_ENEMY_RANGE) + enemy.GetCollisionRadius()
                    guess = (
                        loc.X + math.cos(angle) * reach,
                        loc.Y + math.sin(angle) * reach,
                        _ground_below_target(pc, enemy) + PLAYER_HALF_HEIGHT + DROP_START,
                    )
                    ground = _ground_under(pc, guess)
                    if ground is None:
                        continue
                    spot = (guess[0], guess[1], ground + PLAYER_HALF_HEIGHT + 2.0)
                    chest = (spot[0], spot[1], spot[2] + 30.0)
                    if (
                        _too_crowded(pc, spot, taken)
                        or _in_firing_lane(pc, chest)
                        or not _in_view(pc, chest)
                    ):
                        continue
                    # Nothing solid between its gun and the enemy's head, or it's no good.
                    muzzle = (spot[0], spot[1], spot[2] + CLONE_MUZZLE_HEIGHT)
                    hit, where = _ray(pc, muzzle, head)
                    if not (
                        hit is None
                        or "Pawn" in hit
                        or math.dist(muzzle, where) >= math.dist(muzzle, head) - 40.0
                    ):
                        _count("crit spots with no line to the head")
                        continue
                    _place(clone, _vec(spot), rotation)
                    _crit_seekers.add(clone._get_address())
                    _crit_counts[enemy._get_address()] = (
                        _crit_counts.get(enemy._get_address(), 0) + 1
                    )
                    _count("clones placed behind an enemy")
                    return spot
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] crit seeker failed:\n" + traceback.format_exc())

    # The back of the picture: on the ground beyond the enemies.
    if random.random() < BEYOND_CHANCE:
        try:
            spot = _beyond_spot(pc, taken)
            if spot is not None:
                _place(clone, _vec(spot), rotation)
                _count("clones placed beyond the enemies")
                return spot
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] beyond spot failed:\n" + traceback.format_exc())

    # First choice: the next free point on the golden spiral round the main target.
    try:
        for _attempt in range(SPIRAL_SPOTS_PER_CLONE):
            guess = None
            if (
                _attempt == 0
                and random.random() < SKY_PAINT_CHANCE
                and len(_stances) < max(1, round(CLONE_COUNT * MAX_STANCE_SHARE))
            ):
                # Out in the open, some go up into the sky, spread across the whole screen.
                guess, surface = _wide_sky_spot(pc), (0.0, 0.0, -1.0)
            if guess is None:
                guess, surface = _next_spiral_spot(pc)
            if guess is None:
                break
            if surface is not None:
                # An impossible stance: standing out from a wall, or hanging from a ceiling.
                chest = (
                    guess[0] + surface[0] * 30.0,
                    guess[1] + surface[1] * 30.0,
                    guess[2] + surface[2] * 30.0,
                )
                if (
                    _too_crowded(pc, guess, taken)
                    or _in_firing_lane(pc, chest)
                    or not _in_view(pc, chest)
                ):
                    continue
                # It has to be able to see the enemy it's been given from there, or it will
                # hang in the sky with nothing to shoot.
                given = _assigned_target(pc, index)
                if given is not None:
                    head = _head_location(given)
                    hit, where = _ray(pc, chest, head)
                    if not (
                        hit is None
                        or "Pawn" in hit
                        or math.dist(chest, where) >= math.dist(chest, head) - 60.0
                    ):
                        _count("stance spots that can't see their enemy")
                        continue
                address = clone._get_address()
                _stances[address] = surface
                # It can't turn on the spot the way a standing clone does, so it isn't held
                # to a firing arc: it shoots whatever it has a clear line to.
                _freed.add(address)
                eye = _view_location(pc)
                facing = _along_surface(
                    (eye[0] - guess[0], eye[1] - guess[1], eye[2] - guess[2]), surface,
                )
                _place(clone, _vec(guess), _rotation_from_axes(facing, surface))
                _count("clones in impossible stances")
                return guess
            ground = _ground_under(pc, guess)
            if ground is None:
                continue
            spot = (guess[0], guess[1], ground + PLAYER_HALF_HEIGHT + 2.0)
            chest = (spot[0], spot[1], spot[2] + 30.0)
            if (
                _too_crowded(pc, spot, taken)
                or _in_firing_lane(pc, chest)
                or not _in_view(pc, chest)
            ):
                continue
            if not _clear_shot(pc, spot):
                _count("spiral spots with no shot")
                continue
            _place(clone, _vec(spot), rotation)
            _count("clones placed on the spiral")
            return spot
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] spiral search failed:\n" + traceback.format_exc())

    # Then random spots; the tidy formation is the fallback when none of those work out.
    lively = _lively_spots(pc)
    candidates = [*lively, *_posse_spots(pc, index), _beside_samuel(index)]
    try:
        for choice, guess in enumerate(candidates):
            ground = _ground_under(pc, guess)
            if ground is None:
                _count("spots with no ground")
                continue
            spot = (guess[0], guess[1], ground + PLAYER_HALF_HEIGHT + 2.0)
            if choice < len(candidates) - 1 and _too_crowded(pc, spot, taken):
                continue
            chest = (spot[0], spot[1], spot[2] + 30.0)
            if choice < len(candidates) - 1 and _in_firing_lane(pc, chest):
                _count("spots in the line of fire")
                continue
            if not _in_view(pc, chest):
                _count("spots out of sight")
                continue
            if choice < len(candidates) - 1 and not _clear_shot(pc, spot):
                _count("spots with no shot")
                continue
            _place(clone, _vec(spot), rotation)
            if choice < len(lively):
                _count("clones placed at random")
            elif choice < len(candidates) - 1:
                _count("clones placed in formation")
            else:
                _count("clones placed beside Samuel")
            return spot
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] spot search failed:\n" + traceback.format_exc())

    spot = _beside_samuel(index)
    _place(clone, _vec(spot), rotation)
    _count("clones left hovering beside Samuel")
    return spot


def address_is_crit(clone: UObject) -> bool:
    """Whether a clone was put right behind an enemy for a headshot."""
    return clone._get_address() in _crit_seekers


def _summon_clone(pc: UObject, index: int, fixed: Point | None = None) -> None:
    """
    Brings in one clone.

    Args:
        pc: Samuel's controller.
        index: Which clone this is, counting from 0.
        fixed: Put it here, on the ground at this point, and don't look for a spot. Used for
               echoes, which appear where an enemy died. If there's no ground there, no clone.
    """
    pawn = samuel_body(pc)
    if pawn is None:
        return  # never copy a vehicle into a "clone"
    _origin, yaw_units = _anchor
    rotation = unrealsdk.make_struct("Rotator", Pitch=0, Yaw=yaw_units, Roll=0)
    location = _vec(_beside_samuel(index))

    in_use = {clone._get_address() for clone in _clones} | {c._get_address() for c, _t in _leaving}
    # Reuse the ones already holding a gun first (they're taken from the end of the list).
    idle = sorted(
        (clone for clone in _idle_clones(pc) if clone._get_address() not in in_use),
        key=lambda clone: clone.Weapon is not None,
    )
    try:
        if idle:
            clone = idle.pop()
        else:
            clone = pawn.Spawn(
                pawn.Class, None, "None", location, rotation, pawn.ObjectArchetype, True,
            )
            if clone is None:
                return
        clone.SetHidden(True)
        if fixed is None:
            location = _vec(_find_spot(pc, clone, index, rotation))
        else:
            ground = _ground_under(pc, fixed)
            if ground is None:
                return
            _place(clone, _vec((fixed[0], fixed[1], ground + PLAYER_HALF_HEIGHT + 2.0)), rotation)
        glitch.prepare(clone)
        _set_phantom(clone, index == 0 and delirium.phantom())
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] clone summon failed:\n" + traceback.format_exc())
        return
    _clones.append(clone)
    _clone_watch[clone._get_address()] = WeakPointer(clone)

    # Its size. Clones in the sky are scaled up with distance so they aren't specks; the odd
    # one on the ground arrives giant or tiny when Delirium is high.
    try:
        size = 1.0
        up = _stances.get(clone._get_address())
        here = clone.Location
        if up == (0.0, 0.0, -1.0):
            away = math.dist(_view_location(pc), (here.X, here.Y, here.Z))
            size = max(1.0, min(SKY_MAX_SIZE, away / SKY_SIZE_DISTANCE))
        elif ENABLE_ODD_SIZES and skills.has("Echoes") and up is None:
            size = delirium.odd_size()
            if size > 1.0:
                # Giants belong on the outer ring: well away from every enemy, and well off
                # to the side of the main target in the picture. Anywhere else, normal size.
                eye = _view_location(pc)
                spot = (here.X, here.Y, here.Z)
                alive = [t for t in _targets if _is_valid_target(pc, t)]
                near = any(
                    math.dist(spot, (t.Location.X, t.Location.Y, t.Location.Z)) < GIANT_MIN_DISTANCE
                    for t in alive
                )
                central = False
                if alive:
                    main = alive[0].Location
                    a = (spot[0] - eye[0], spot[1] - eye[1], spot[2] - eye[2])
                    b = (main.X - eye[0], main.Y - eye[1], main.Z - eye[2])
                    la = math.sqrt(sum(c * c for c in a)) or 1.0
                    lb = math.sqrt(sum(c * c for c in b)) or 1.0
                    cos = sum(x * y for x, y in zip(a, b, strict=True)) / (la * lb)
                    central = math.degrees(math.acos(max(-1.0, min(1.0, cos)))) < GIANT_MIN_ANGLE
                if near or central or address_is_crit(clone):
                    size = 1.0
                    _count("giants refused for being too close in")
        glitch.set_size(clone, size)
        if size != 1.0:
            _count("clones the wrong size")
            # It grows from its middle, so shift it to keep its feet where they were.
            axis = up if up is not None else (0.0, 0.0, 1.0)
            shift = PLAYER_HALF_HEIGHT * (size - 1.0)
            clone.Location = _vec(
                (here.X + axis[0] * shift, here.Y + axis[1] * shift, here.Z + axis[2] * shift),
            )
            clone.ForceUpdateComponents(False, False)
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] sizing a clone failed:\n" + traceback.format_exc())

    # The clone is put down facing one enemy, and that direction is the middle of its firing
    # arc from then on. It takes the nearest enemy it has a clear shot at; failing that, the
    # nearest one regardless, so it at least looks at the fight.
    address = clone._get_address()
    alive = sorted(
        (t for t in _targets if _is_valid_target(pc, t)),
        key=lambda t: math.hypot(t.Location.X - clone.Location.X, t.Location.Y - clone.Location.Y),
    )
    # Each clone looks first to the enemy it's been given: most to the main target, the rest
    # shared round the others, which is what puts a few off to the side dealing with someone else.
    given = _assigned_target(pc, index)
    if given is not None:
        alive.sort(key=lambda t: t._get_address() != given._get_address())
        if given._get_address() == _targets[0]._get_address():
            _count("clones given the main target")
        else:
            _count("clones given another enemy")
    if alive:
        _homes[address] = _bearing(clone, alive[0])
        for target in alive:
            _homes[address] = _bearing(clone, target)
            if _can_shoot(pc, clone, target):
                _looks[address] = _watched(target)
                break
        else:
            _homes[address] = _bearing(clone, alive[0])
    else:
        _homes[address] = yaw_units * math.pi / 32768.0
    _yaws[address] = _homes[address]
    _set_aim(clone, _homes[address], 0.0)

    try:
        mine = [c._get_address() for c in _clones]
        index = mine.index(clone._get_address()) if clone._get_address() in mine else len(_clones)
        _arm(clone, _clone_gun(pc, index) or pawn.Weapon)
    except Exception:  # noqa: BLE001
        # An unarmed clone still works; just say so.
        logging.error("[Fan the Hammer] arming a clone failed:\n" + traceback.format_exc())
    # A clone that's falling to the ground stays hidden until it lands; one that isn't (it fell
    # back to hovering beside Samuel) can be shown straight away.
    if clone._get_address() not in _drops:
        _reveal(pc, clone)


def _reveal(_pc: UObject, clone: UObject) -> None:
    """Starts a clone glitching into the world, at the spot it's been placed."""
    address = clone._get_address()
    if address in _arrivals:
        return
    _arrivals[address] = _now()
    location = clone.Location
    glitch.begin_arrival(
        clone,
        (location.X, location.Y, location.Z),
        _stances.get(address, (0.0, 0.0, 1.0)),
    )
    _count("arrivals")


def _turn(angle: float) -> float:
    """Wraps an angle in radians into the range -pi to pi."""
    return (angle + math.pi) % math.tau - math.pi


def _bearing(clone: UObject, target: UObject) -> float:
    """The compass direction, in radians, from a clone to a target."""
    loc, other = clone.Location, target.Location
    return math.atan2(other.Y - loc.Y, other.X - loc.X)


def _can_shoot(pc: UObject, clone: UObject, target: UObject) -> bool:
    """
    Whether a clone is allowed to shoot a target.

    A clone is not a turret. It was put down facing one way, and it may only shoot what's in
    front of it: within its firing arc of that direction, and with nothing solid between its
    gun and the target's head. The line-of-sight answer is remembered for a moment, since it
    costs a ray and gets asked every frame.
    """
    if not _is_valid_target(pc, target):
        return False
    address = clone._get_address()
    home = _homes.get(address)
    if home is None:
        return False
    if address not in _freed and (
        abs(_turn(_bearing(clone, target) - home)) > math.radians(CLONE_FIRE_ARC)
    ):
        return False

    key = (address, target._get_address())
    cached = _sightings.get(key)
    now = _now()
    if cached is not None and now - cached[0] < SIGHT_MEMORY:
        return cached[1]

    muzzle = _clone_muzzle(clone, target)
    head = _head_location(target)
    try:
        hit, where = _ray(pc, muzzle, head)
    except Exception:  # noqa: BLE001
        return False
    clear = (
        hit is None
        or "Pawn" in hit
        or math.dist(muzzle, where) >= math.dist(muzzle, head) - 40.0
    )
    _sightings[key] = (now, clear)
    return clear


def _pick_target(pc: UObject, clone: UObject) -> UObject | None:
    """The enemy a clone should deal with next: whichever it can shoot with the least turning."""
    address = clone._get_address()
    # The main target comes first for anyone who can shoot it.
    primary = _primary(pc)
    if primary is not None and _can_shoot(pc, clone, primary):
        return primary

    facing = _yaws.get(address, _homes.get(address, 0.0))
    best, best_turn = None, 0.0
    for target in _targets:
        if not _can_shoot(pc, clone, target):
            continue
        needed = abs(_turn(_bearing(clone, target) - facing))
        if best is None or needed < best_turn:
            best, best_turn = target, needed
    return best


def _update_aim(pc: UObject) -> None:
    """
    Turns each clone towards the enemy it's dealing with, at a believable speed.

    This runs every frame from arrival to leaving. A clone keeps its current enemy while it can
    still shoot it, otherwise looks for another inside its arc. With nothing left to shoot, it
    holds the pose it's in.
    """
    global _last_aim_update  # noqa: PLW0603
    now = _now()
    elapsed = min(0.1, now - _last_aim_update) if _last_aim_update else 0.0
    _last_aim_update = now
    max_step = math.radians(CLONE_TURN_RATE) * elapsed

    for clone in _clones:
        address = clone._get_address()
        if address not in _homes:
            continue
        target = _looks.get(address)
        if target is None or not _can_shoot(pc, clone, target):
            target = _pick_target(pc, clone)
            if target is None:
                _looks.pop(address, None)
            else:
                _looks[address] = _watched(target)

        yaw = _yaws.get(address, _homes[address])
        pitch = 0.0
        # What it looks at: its own enemy, or with none to shoot, where the main target is
        # or fell, so it faces the fight and not wherever it happened to arrive facing.
        head = None
        if target is not None:
            _last_target[address] = _watched(target)
            head = _head_location(target)
        elif _targets:
            head = _last_heads.get(_targets[0]._get_address())
        if head is not None:
            loc = clone.Location
            needed = _turn(math.atan2(head[1] - loc.Y, head[0] - loc.X) - yaw)
            yaw = _turn(yaw + max(-max_step, min(max_step, needed)))
            pitch = math.atan2(
                head[2] - (loc.Z + CLONE_MUZZLE_HEIGHT),
                math.hypot(head[0] - loc.X, head[1] - loc.Y),
            )
        _yaws[address] = yaw
        _set_aim(clone, yaw, pitch)


def _is_lined_up(clone: UObject, target: UObject) -> bool:
    """Whether a clone has finished turning onto a target and may pull the trigger."""
    yaw = _yaws.get(clone._get_address())
    if yaw is None:
        return False
    return abs(_turn(_bearing(clone, target) - yaw)) <= math.radians(CLONE_AIM_TOLERANCE)


def _dismiss_clones(leaving: bool = False) -> None:
    paint.hide_clones()
    if leaving:
        # Cut short by the next link: they glitch out on their own and are put away after.
        done = _now() + glitch.DEPART_TIME + 0.15
        for clone in _clones:
            try:
                if not glitch.is_leaving(clone):
                    glitch.begin_departure(clone)
                _leaving.append((clone, done))
            except Exception:  # noqa: BLE001
                pass
    for clone in [] if leaving else _clones:
        try:
            # Back to a normal body, normal size, hidden, whatever state its glitch was in.
            glitch.set_size(clone, 1.0)
            glitch.settle(clone, visible=False)
            # Park it: off its own clock, and not falling anywhere while it waits.
            clone.CustomTimeDilation = 1.0
            clone.Physics = unrealsdk.find_enum("EPhysics").PHYS_None
        except Exception:  # noqa: BLE001
            pass
    _clones.clear()
    _lingerers.clear()
    _early_fired.clear()
    _inherit_noted.clear()
    _release_early_rounds()
    _arrivals.clear()
    _looks.clear()
    _drops.clear()
    _homes.clear()
    _yaws.clear()
    _sightings.clear()
    _shots_left.clear()
    _next_shots.clear()
    _held_fire.clear()
    _target_grounds.clear()
    _last_heads.clear()
    _freed.clear()
    _last_target.clear()
    _stances.clear()
    _crit_seekers.clear()
    _crit_counts.clear()


def _clone_muzzle(clone: UObject, target: UObject) -> Point:
    """The point a clone's shot starts from: chest height, a little towards the target."""
    return _muzzle_towards(clone, _head_location(target))


def _muzzle_towards(clone: UObject, head: Point) -> Point:
    """The point a clone's shot starts from when it's shooting at a given point."""
    loc = clone.Location
    up = _stances.get(clone._get_address(), (0.0, 0.0, 1.0))
    base = (
        loc.X + up[0] * CLONE_MUZZLE_HEIGHT,
        loc.Y + up[1] * CLONE_MUZZLE_HEIGHT,
        loc.Z + up[2] * CLONE_MUZZLE_HEIGHT,
    )
    delta = (head[0] - base[0], head[1] - base[1], head[2] - base[2])
    dist = math.sqrt(sum(d * d for d in delta)) or 1.0
    return (
        base[0] + delta[0] / dist * CLONE_MUZZLE_REACH,
        base[1] + delta[1] / dist * CLONE_MUZZLE_REACH,
        base[2] + delta[2] / dist * CLONE_MUZZLE_REACH,
    )


def _set_aim(clone: UObject, yaw: float, pitch: float) -> None:
    """Points a clone: which way its body faces, and how far up or down it aims. In radians."""
    rotation = unrealsdk.make_struct(
        "Rotator", Pitch=0, Yaw=int(yaw * 32768.0 / math.pi) & 0xFFFF, Roll=0,
    )
    surface = _stances.get(clone._get_address())
    if surface is not None:
        # On a wall or ceiling, "up" is the surface's. The clone faces as near to where it's
        # aiming as it can while keeping its feet flat on that surface.
        aiming = (
            math.cos(pitch) * math.cos(yaw),
            math.cos(pitch) * math.sin(yaw),
            math.sin(pitch),
        )
        if surface == (0.0, 0.0, -1.0):
            # Hanging in the sky there's no surface to keep its feet on, so the whole body
            # tips to point straight at what it's shooting, still head-down.
            rotation = _rotation_from_axes(aiming, _along_surface(surface, aiming))
        else:
            rotation = _rotation_from_axes(_along_surface(aiming, surface), surface)
        # Its aim is told to match its body exactly, so the upper half doesn't twist or bend
        # away from the way the body has been turned.
        pitch = rotation.Pitch * math.pi / 32768.0
        yaw = rotation.Yaw * math.pi / 32768.0

    # Each step is tried on its own. They used to share one safety net, so if one of the
    # optional steps wasn't accepted the body was never told to refresh, and it kept showing
    # an old direction.
    try:
        clone.Rotation = rotation
    except Exception:  # noqa: BLE001
        _count("facing failures")
        return
    try:
        # A body turns towards its "desired" rotation by itself, so set that too or it drifts.
        clone.DesiredRotation = rotation
    except Exception:  # noqa: BLE001
        _count("desired rotation not accepted")
    # The visible body isn't simply drawn facing the way the actor faces. These bodies keep
    # their own "look" direction and an offset between the two, so that a player can turn their
    # aim without their feet sliding, and then step round to catch up. With nobody controlling
    # a clone that catch-up never happens, so the body stayed facing the way it was created.
    # Setting all of them to the same direction leaves nothing to catch up on.
    yaw_units = int(yaw * 32768.0 / math.pi) & 0xFFFF
    for name, value in (
        ("LookYaw", yaw_units),
        ("YawLastFrame", yaw_units),
        ("TurnGoalYaw", yaw_units),
        ("MeshYawOffset", 0),
        ("DesiredMeshYawOffset", 0),
    ):
        try:
            setattr(clone, name, value)
        except Exception:  # noqa: BLE001
            _count(f"{name} not accepted")
    try:
        # How far up or down a body with nobody controlling it aims, in 256ths of a turn.
        clone.RemoteViewPitch = (int(pitch * 32768.0 / math.pi) & 0xFFFF) >> 8
    except Exception:  # noqa: BLE001
        _count("aim pitch not accepted")
    try:
        # ... and which way it aims, in the same units. Left alone this stays at 0, which is
        # due "east" in the level, so every clone twisted its upper body towards east by up to
        # 60 degrees whatever it was shooting at. That was the long-running facing bug.
        clone.RemoteViewYaw = yaw_units >> 8
    except Exception:  # noqa: BLE001
        _count("aim yaw not accepted")
    try:
        clone.ForceUpdateComponents(False, False)
    except Exception:  # noqa: BLE001
        _count("facing refresh failures")


# ==================================================================================================
# Firing


def _ammo_snapshot(weapon: UObject) -> tuple[Any, Any]:
    reload_count = pool_value = None
    try:
        reload_count = weapon.ReloadCnt
    except Exception:  # noqa: BLE001
        pass
    try:
        pool_value = weapon.AmmoPool.Data.GetCurrentValue()
    except Exception:  # noqa: BLE001
        pass
    return reload_count, pool_value


def _ammo_restore(weapon: UObject, snapshot: tuple[Any, Any]) -> None:
    reload_count, pool_value = snapshot
    try:
        if reload_count is not None:
            weapon.ReloadCnt = reload_count
    except Exception:  # noqa: BLE001
        pass
    try:
        if pool_value is not None:
            weapon.AmmoPool.Data.SetCurrentValue(pool_value)
    except Exception:  # noqa: BLE001
        pass


def _clip_is_empty(weapon: UObject) -> bool:
    # ReloadCnt counts down: it's the rounds left before a reload is needed.
    try:
        return weapon.ReloadCnt <= 0
    except Exception:  # noqa: BLE001
        return False


# The chain's crit bonus: once Samuel has jumped to a clone in a use, every Fan the Hammer
# shot (all aimed at heads, so crits) hits harder, more the deeper the chain. The last step
# is the link where the giant CRITICAL! appears (crit.FROM_LINK).
CHAIN_CRIT_BONUS = (0.30, 0.40, 0.50)  # links 1, 2 and 3
CHAIN_CRIT_TOP = 2.00  # from the CRITICAL! link on


def chain_crit_bonus() -> float:
    """The extra crit damage for this use, from the chain (0 if Samuel hasn't jumped)."""
    if not _jump_used:
        return 0.0
    link = _chain + 1
    from . import crit  # noqa: PLC0415

    if link >= crit.FROM_LINK:
        return CHAIN_CRIT_TOP
    return CHAIN_CRIT_BONUS[min(link, len(CHAIN_CRIT_BONUS)) - 1]


def _fire(pc: UObject, shooter: int | None, target: UObject, at: Point | None = None,
          start: Point | None = None, boost: bool = True) -> None:
    """
    Fires one shot from Samuel's gun, from Samuel or from one of his clones.

    Args:
        pc: Samuel's controller.
        shooter: Which clone is firing, or None for Samuel himself.
        target: The enemy being shot at.
        at: Where to aim. Defaults to the target's head as it is now; pass the last place it
            was seen to keep shooting at an enemy that has already died.
    """
    global _shot_target, _shot_origin, _shot_point, _shot_sure  # noqa: PLW0603

    weapon = pc.Pawn.Weapon
    if shooter is not None and shooter < len(_clones):
        weapon = _clone_gun(pc, shooter) or weapon
    if weapon is None:
        return
    aim = at if at is not None else _head_location(target)

    origin: Point | None = None
    _shot_sure = False
    if start is not None:
        # One of Samuel's own shots, fired from somewhere else (see the gun behaviours).
        origin, _shot_sure = start, True
    elif shooter is not None and shooter < len(_clones):
        clone = _clones[shooter]
        origin = _muzzle_towards(clone, aim)
        _shot_sure = clone._get_address() in _crit_seekers

    # A phantom round: fired by a clone, or fired after the gun has run dry.
    phantom = origin is not None or _clip_is_empty(weapon)
    snapshot = _ammo_snapshot(weapon) if phantom else None

    if shooter is not None and shooter < len(_clones) and at is None:
        _looks[_clones[shooter]._get_address()] = _watched(target)

    _shot_target, _shot_origin, _shot_point = target, origin, aim
    # Fan the Hammer's own damage: the gun's damage is raised for this one shot, then put back.
    from . import perks  # noqa: PLC0415

    boost = (power.damage() * (1.0 + chain_crit_bonus()) * perks.streak_bonus()) if boost else 1.0
    hand = pc.Pawn.Weapon
    inherit = hand is not None and weapon._get_address() != hand._get_address()
    saved_damage = None
    if boost > 1.001 or inherit:
        try:
            saved_damage = (float(weapon.InstantHitDamage), float(weapon.StatusEffectDamage))
            hit, status = saved_damage
            if inherit:
                hit, status = _inherit_bonuses(hand, weapon, hit, status)
            weapon.InstantHitDamage = hit * boost
            weapon.StatusEffectDamage = status * boost
        except Exception:  # noqa: BLE001
            saved_damage = None
    try:
        weapon.FireAmmunition()
        _count("clone shots" if origin is not None and start is None else "own shots")
        if origin is not None and start is None:
            try:
                _count(f"clone shots from {str(weapon.DefinitionData.WeaponTypeDefinition.WeaponType).split('.')[-1].split(':')[0]}")
            except Exception:  # noqa: BLE001
                pass
        if phantom:
            _count("phantom rounds")
    finally:
        _shot_target, _shot_origin, _shot_point = None, None, None
        if saved_damage is not None:
            try:
                weapon.InstantHitDamage, weapon.StatusEffectDamage = saved_damage
            except Exception:  # noqa: BLE001
                pass
        if snapshot is not None:
            _ammo_restore(weapon, snapshot)


def _hand_bonus(hand: UObject, stat: str) -> tuple[float, float]:
    """(scale, flat) the game has put on the gun in Samuel's hand for one damage stat."""
    scale = flat = 0.0
    for mod in getattr(hand, f"{stat}ModifierStack"):
        kind = int(mod.Type)
        if kind == 0:  # MT_Scale: badass rank, skills, class mod, relics
            scale += float(mod.Value)
        elif kind == 2:  # MT_PostAdd: a shield's amp
            flat += float(mod.Value)
    return scale, flat


def _inherit_bonuses(hand: UObject, gun: UObject, hit: float, status: float) -> tuple[float, float]:
    """
    Inheritance: a clone firing one of Samuel's holstered guns gets the bonuses on the gun in
    his hand. The game only ever puts them (shield amp, relic, badass rank, class mod, skills) on
    the gun he's holding; holstered guns carry none (checked 2026-12-13: a Bee's +152,771 amp
    and +23.6% gun damage on the revolver in hand, nothing on the other three).
    """
    scale, flat = _hand_bonus(hand, "InstantHitDamage")
    hit = hit * (1.0 + scale) + flat
    status_scale, status_flat = _hand_bonus(hand, "StatusEffectDamage")
    status = status * (1.0 + status_scale) + status_flat
    if scale or flat:
        _count("clone shots with inherited bonuses")
        key = gun._get_address()
        if key not in _inherit_noted:
            _inherit_noted.add(key)
            try:
                blackbox.note(
                    f"inheritance: {gun.GetShortHumanReadableName()} gets +{scale:.1%} and +{flat:,.0f} "
                    f"from {hand.GetShortHumanReadableName()}",
                )
            except Exception:  # noqa: BLE001
                pass
    return hit, status


_inherit_noted: set[int] = set()  # guns already named in the blackbox this use


# Samuel's own burst goes where he's aiming, like any shot (it used to snap to heads like the
# clones' do). Shots a gun's move fires from somewhere else are still aimed for him.
OWN_SHOTS_FREE = True


def _on_adjusted_aim(_obj: UObject, args: Any, *_: Any) -> Any:
    """Points a clone's shot (or a move's) at its target's head, ignoring the crosshair and spread."""
    if _shot_target is None:
        return None
    if OWN_SHOTS_FREE and _shot_origin is None:
        return None  # his own gun, in his own hands: the crosshair decides
    try:
        spread = 0.0
        if _shot_origin is not None:
            origin = _shot_origin
            # Only clones can miss. Samuel's own shots are always true.
            accuracy = CRIT_SEEKER_ACCURACY if _shot_sure else CLONE_ACCURACY
            spread = math.radians(CLONE_WORST_SPREAD) * (1.0 - max(0.0, min(1.0, accuracy)))
        else:
            start = args.StartFireLoc
            origin = (start.X, start.Y, start.Z)
        aim = _shot_point if _shot_point is not None else _head_location(_shot_target)
        rotation = _rotation_towards(origin, aim, spread)
    except Exception:  # noqa: BLE001
        return None
    _count("aim overrides")
    return Block, rotation


def _on_shot_origin(_obj: UObject, _args: Any, _ret: Any, func: Any) -> Any:
    """Makes a clone's shot start from the clone rather than from Samuel's gun."""
    if _shot_origin is None:
        return None
    try:
        _count(f"origin via {func.func.Name}")
    except Exception:  # noqa: BLE001
        _count("origin overrides")
    return Block, _vec(_shot_origin)


def _on_add_projectile(_obj: UObject, args: Any, _ret: Any, func: Any) -> Any:
    """
    Makes a clone's bullet visibly leave from the clone.

    The game normally draws every bullet's tracer from the gun's muzzle, wherever the shot
    really started. For a clone's shot, the bullet is re-created with that turned off.
    """
    if _shot_origin is None:
        return None
    with prevent_hooking_direct_calls():
        index = func(
            _vec(_shot_origin),
            args.EndTrace,
            args.ProjectileInstigator,
            args.FiringModeDefinition,
            False,  # bStartParticleTracerAtWeapon
            args.bOvercharged,
            args.bRicochetTowardsEnemy,
        )
    _count("clone bullets")
    return Block, index


NO_RECOIL = True  # while the skill runs, Samuel's own shots don't kick or lose accuracy either


def _on_own_gun_effect(_obj: UObject, _args: Any, _ret: Any, func: Any) -> Any:
    """
    Stops a clone's shot from kicking, flashing or animating Samuel's own gun, and stops
    Samuel's own shots from kicking while the skill runs (some shotguns threw the view about).
    """
    if _shot_origin is not None:
        return Block
    if NO_RECOIL and _is_running():
        try:
            if func.func.Name in ("AddWeaponKick", "AddAccuracyImpulse"):
                return Block
        except Exception:  # noqa: BLE001
            pass
    return None


# ==================================================================================================
# The sequence


def _is_running() -> bool:
    return _stage != "idle"


def _hold_stage(seconds: float) -> None:
    """Pushes the current stage's clock back, so it starts that much later."""
    global _stage_started  # noqa: PLW0603
    _stage_started += seconds


def _set_stage(stage: str) -> None:
    global _stage, _stage_started  # noqa: PLW0603
    blackbox.note(f"reverie stage {_stage} -> {stage} (chain {_chain}, clones {len(_clones)})")
    _stage = stage
    _stage_started = _now()


def _curve(points: tuple[tuple[float, float], ...], position: float) -> float:
    """Reads a value off a curve of (position, value) points joined by straight lines."""
    if position <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if position <= x1:
            return y0 + (y1 - y0) * (position - x0) / (x1 - x0)
    return points[-1][1]


def _set_game_speed(speed: float) -> None:
    """
    Slows or restores time for the whole game.

    Note this is the whole game: in co-op it would slow every player, not just Samuel.
    """
    global _time_slowed  # noqa: PLW0603
    world = ENGINE.GetCurrentWorldInfo()
    try:
        world.Game.SetGameSpeed(speed)
    except Exception:  # noqa: BLE001
        world.TimeDilation = speed
    _time_slowed = speed != 1.0


def try_activate(pc: UObject) -> bool:
    """Starts Fan the Hammer if it's ready and there's something to shoot."""
    global _targets, _cooldown_until, _anchor, _chain_granted  # noqa: PLW0603


    if _is_running():
        if not (CHAIN and _chain_granted and _now() < _chain_until and _stage in ("dump", "linger")):
            return False
        # The next link, straight away. This use's clones fade out by themselves.
        _finish(handover=True)
    global _chain, _chain_kill  # noqa: PLW0603
    _update_chain()
    if _now() < _cooldown_until and not _chain:
        logging.info(f"[Fan the Hammer] cooling down, {_cooldown_until - _now():.1f}s left")
        return False
    if pc.Pawn is None or pc.Pawn.Weapon is None:
        return False
    if in_vehicle(pc):
        logging.info("[Fan the Hammer] not from a vehicle")
        return False

    _targets = find_targets(pc)
    _target_watch.clear()
    for target in _targets:
        _target_watch[target._get_address()] = WeakPointer(target)
    if not _targets:
        logging.info("[Fan the Hammer] no enemies in view")
        return False
    try:
        main = _targets[0]
        off = _aim_off.get(main._get_address(), 0.0)
        blackbox.note(f"target pick: {main.Class.Name} {off:.1f} deg off, of {len(_targets)}")
        # A chain link is aimed by the jump, not by hand, so it's let through.
        if off > AIM_ANGLE and not _chain:
            logging.info(f"[Fan the Hammer] not looking at an enemy (nearest is {off:.0f} deg off)")
            _targets = []
            _target_watch.clear()
            return False
    except Exception:  # noqa: BLE001
        pass

    _stats.clear()
    from . import perks  # noqa: PLC0415

    perks.begin_use()
    # How many clones this use brings: fixed, all his skills allow (Presence no longer scales it).
    global CLONE_COUNT, _sky_count, _sky_paint_next, _echoes  # noqa: PLW0603
    _sky_paint_next = 0
    global _phantom  # noqa: PLW0603
    _phantom = None
    if ENABLE_DELIRIUM:
        CLONE_COUNT = delirium.clone_count()
        logging.info(
            f"[Fan the Hammer] Delirium {delirium.level():.0%}: {CLONE_COUNT} clone(s)",
        )
        delirium.add(delirium.GAIN_PER_USE)
    _sky_count = 0
    _echoes = 0
    _standing.clear()
    _standing.update(target._get_address() for target in _targets)
    # A fresh spiral for this use, spun to a random angle.
    global _spiral_next, _spiral_spin  # noqa: PLW0603
    _spiral_next = 0
    _spiral_spin = random.uniform(0.0, math.tau)
    location = pc.Pawn.Location
    _anchor = ((location.X, location.Y, location.Z), pc.Pawn.Rotation.Yaw)
    _cooldown_until = _now() + _cooldown()
    global _refund  # noqa: PLW0603
    _refund = 0.0
    # Each link in a chain comes faster, redder and more strained than the last.
    global WINDUP_TIME, BUILDUP_TIME, CLONE_ACCURACY  # noqa: PLW0603
    pace = max(CHAIN_FLOOR, CHAIN_SHORTEN ** _chain)
    WINDUP_TIME = BASE_WINDUP_TIME * pace
    BUILDUP_TIME = BASE_BUILDUP_TIME * pace
    if _chain and CHAIN_SKIP_INTRO:
        BUILDUP_TIME = 0.0  # a chained link goes straight to the drop
    paint.CHAIN_TIME = PAINT_CHAIN_TIME * pace
    warp.SHUTTER_RED = min(1.0, _chain / CHAIN_FULL)
    steady = BASE_CLONE_ACCURACY + (1.0 - BASE_CLONE_ACCURACY) * skills.share("Steady Echoes")
    CLONE_ACCURACY = min(1.0, steady + CHAIN_ACCURACY * _chain)
    if _chain and not delirium.phantom():
        CLONE_COUNT = min(delirium.ceiling(), CLONE_COUNT + CHAIN_CLONES * _chain)
        logging.info(f"[Fan the Hammer] chain link {_chain + 1}: {WINDUP_TIME:.2f}s wind-up, {CLONE_COUNT} clones")
    _chain_kill = False
    _fit_cache.clear()
    _set_stage("windup")
    _hold_stage(BUILDUP_TIME)
    global _rumble  # noqa: PLW0603
    shake.stop(pc)
    _rumble = 0
    global _jump_used, _jump_mark, _jump_target  # noqa: PLW0603
    _jump_used = False
    _chain_granted = False
    _jump_mark = 0
    _jump_target = 0
    # The equipped class mod decides the colours, including what the screen squeezes to.
    classmods.apply_palette(pc)
    sfx.play(palette.ACTIVE, skip_intro=bool(_chain) and CHAIN_SKIP_INTRO)
    icon.set_state("active")
    warp.set_colours(palette.squeeze())
    paint.crack_begin()
    try:
        first = _targets[0].Location
        warp.set_focus(math.dist(_view_location(pc), (first.X, first.Y, first.Z)))
    except Exception:  # noqa: BLE001
        pass
    paint.boost = 1.7 if warp.STYLE == "white" else 1.0
    warp.begin(pc, BUILDUP_TIME)
    # The clones' glitch takes the palette's main colour too.
    glitch.TINT = (*(c / 255.0 * 18.0 for c in palette.main()), 1.0)
    glitch.GLOW = (*(c / 255.0 * 9.0 for c in palette.main()), 1.0)
    # A few pieces of scenery take on the digistruct look, on the clones' spiral reversed.
    try:
        main = _targets[0].Location
        def first_hit(start: Point, finish: Point) -> tuple[Any, Point | None]:
            """The piece of the level a line from one point to another first lands on, and where."""
            impact = pc.Pawn.Weapon.CalcWeaponFire(
                _vec(start), _vec(finish), [], unrealsdk.make_struct("Vector"), True,
            )
            if isinstance(impact, tuple):
                impact = impact[0]
            if impact.HitActor is None:
                return None, None
            spot = impact.HitLocation
            return impact.HitInfo.HitComponent, (spot.X, spot.Y, spot.Z)

        paint.START_DELAY = BUILDUP_TIME
        paint.begin(
            _view_location(pc), _view_direction(pc), (main.X, main.Y, main.Z), _spiral_spin,
            first_hit, delirium.level() if ENABLE_DELIRIUM else 0.5, _projector(pc),
        )
        logging.info(f"[Fan the Hammer] scenery: {paint.last_report}")
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] scenery paint failed:\n" + traceback.format_exc())
    return True


def _arrival_time(index: int) -> float:
    """How many seconds into the wind-up a given clone arrives."""
    if CLONE_COUNT <= 1:
        return FIRST_ARRIVAL * WINDUP_TIME
    # Each gap between arrivals is the one before divided by the golden ratio, so they come
    # faster and faster as the release approaches.
    shrink = 1.0 / GOLDEN_RATIO
    spread = (1.0 - shrink**index) / (1.0 - shrink ** (CLONE_COUNT - 1))
    return (FIRST_ARRIVAL + (LAST_ARRIVAL - FIRST_ARRIVAL) * spread) * WINDUP_TIME


# The gun moves: what the gun in Samuel's hands does with Fan the Hammer. Each grows with
# the points in its skill (power.move: Dead Man's Hand or Shell Shock) by golden steps; maxed,
# they're meant to be absurd.
#   pistol   Dead Man's Hand: a headshot each, cycling; with power every shot can ricochet on
#            to the next enemy, and the cylinder grows by up to the golden ratio
#   shotgun  Both Barrels: point-blank blasts with knockback; with power each blast comes from
#            several sides at once, round the enemy on the golden angle
#   smg      Hornet Spiral: a stream of rounds out of a sunflower of muzzles in front of Samuel
#   sniper   The Long Line: one round enemy to enemy, hitting harder by the golden ratio at
#            each, and with power running the line back and forth
#   rifle    Fibonacci Volley: bursts growing 1, 1, 2, 3, 5, 8, 13 round the enemies
#   rocket   Judgement: rockets falling out of the sky onto each enemy, from points round it on
#            the golden angle
#   other    a shot per enemy in turn
GUN_BEHAVIOURS = True
PHI = (1 + 5 ** 0.5) / 2
GOLDEN_TURN = math.tau * (1 - 1 / PHI)
BARRELS_SHARE = 0.5
BARRELS_RANGE = 140.0  # how close to the enemy's head a blast goes off
BARRELS_GAP = 0.16
BARRELS_KNOCK = (750.0, 320.0)  # how hard an enemy is thrown back, and up
BARRELS_SIDES = 4  # extra directions per blast at full power
PISTOL_GROWTH = PHI  # the cylinder grows by up to this
PISTOL_GAP = 0.045  # fanning the hammer: about 22 rounds a second (0.028 outran the gun animation)
SMG_GROWTH = PHI ** 3  # the stream grows by up to this (about 4.2x a magazine)
SMG_GAP = 0.02  # a crazy burst: about 50 rounds a second (0.009 was too quick)
SMG_SPIRAL = 70.0  # how wide the sunflower of muzzles opens, unreal units at its edge
LINE_GAP = 0.045
LINE_PASSES = 2  # extra runs back and forth along the line at full power
VOLLEY_GAP = 0.03
VOLLEY_PAUSE = 0.11
FIBONACCI = (1, 1, 2, 3, 5, 8, 13, 21)
ROCKET_GROWTH = PHI
ROCKET_HEIGHT = (700.0, 1600.0)
ROCKET_GAP = 0.09
SHOTS_PER_FRAME = 8  # most of Samuel's own shots fired in one frame
MAX_MOVE_SHOTS = 89  # (a Fibonacci number) so no move drags on past the dump


def _gun_plan(pc: UObject, kind: str, shots_each: int) -> list[tuple[int | None, UObject, dict]]:
    """Samuel's own shots for the gun in his hands: (None, target, how)."""
    targets = list(_targets)
    plan: list[tuple[int | None, UObject, dict]] = []
    grown = power.move(kind)  # 0 to 1, from the skill that grows this gun's move
    if kind == "pistol":
        shots = max(1, round(shots_each * power.lerp(1.0, PISTOL_GROWTH, grown)))
        opening = min(PRIMARY_OPENING_SHOTS, shots)
        for k in range(shots):
            enemy = targets[0] if k < opening else targets[(k - opening) % len(targets)]
            plan.append((None, enemy, {"ricochet": grown, "gap": PISTOL_GAP}))
    elif kind == "shotgun":
        blasts = max(1, math.ceil(shots_each * BARRELS_SHARE))
        sides = 1 + power.steps(BARRELS_SIDES, grown)
        for k in range(blasts):
            enemy = targets[k % len(targets)]
            for side in range(sides):
                last = side == sides - 1
                plan.append((None, enemy, {
                    "barrels": True, "turn": side * GOLDEN_TURN,
                    "gap": BARRELS_GAP if last else 0.012, "knock": last,
                }))
    elif kind == "smg":
        shots = max(1, round(shots_each * power.lerp(1.0, SMG_GROWTH, grown)))
        for k in range(shots):
            plan.append((None, targets[k % len(targets)], {"spiral": k, "gap": SMG_GAP}))
    elif kind == "sniper":
        eye = _view_location(pc)
        left = targets[:]
        here = eye
        order = []
        while left:
            nxt = min(left, key=lambda e: math.dist(here, _head_location(e)))
            order.append(nxt)
            left.remove(nxt)
            here = _head_location(nxt)
        line = list(order)
        for _pass in range(power.steps(LINE_PASSES, grown)):
            if len(order) > 1:
                line += list(reversed(line[-len(order):]))[1:]
            else:
                line += order
        for k, enemy in enumerate(line):
            hits = max(1, round(PHI ** (k * power.lerp(0.5, 1.0, grown))))
            for _ in range(min(hits, 21)):
                plan.append((None, enemy, {"line_from": line[k - 1] if k else None, "gap": LINE_GAP}))
    elif kind == "rifle":
        rounds = len(targets) * (1 + power.steps(3, grown))
        for b in range(rounds):
            enemy = targets[b % len(targets)]
            size = FIBONACCI[min(b, power.steps(len(FIBONACCI) - 1, grown))] if grown > 0 else 3
            for s in range(size):
                plan.append((None, enemy, {"gap": VOLLEY_GAP if s < size - 1 else VOLLEY_PAUSE}))
    elif kind == "rocket":
        shots = max(1, round(shots_each * power.lerp(1.0, ROCKET_GROWTH, grown)))
        for k in range(shots):
            plan.append((None, targets[k % len(targets)], {"sky": k, "gap": ROCKET_GAP}))
    else:
        return []
    return plan[:MAX_MOVE_SHOTS]


def _move_start(pc: UObject, how: dict, target: UObject) -> Point | None:
    """Where one of Samuel's styled shots starts, or None for his gun."""
    head = _head_location(target)
    eye = _view_location(pc)
    if how.get("barrels"):
        span = math.dist(eye, head) or 1.0
        reach = min(BARRELS_RANGE, span * 0.5)
        back = [(eye[i] - head[i]) / span for i in range(3)]
        turn = how.get("turn", 0.0)
        if turn:
            # Round the enemy: the blast comes from the golden angle further round.
            yaw = math.atan2(back[1], back[0]) + turn
            flat = math.hypot(back[0], back[1])
            back = [math.cos(yaw) * flat, math.sin(yaw) * flat, back[2]]
        return tuple(head[i] + back[i] * reach for i in range(3))
    if how.get("line_from") is not None:
        before = how["line_from"]
        return _last_heads.get(before._get_address()) or (
            _head_location(before) if _is_valid_target(pc, before) else None
        )
    if "spiral" in how:
        # A sunflower of muzzles in front of Samuel, facing the target.
        k = how["spiral"]
        to = [head[i] - eye[i] for i in range(3)]
        span = math.sqrt(sum(c * c for c in to)) or 1.0
        to = [c / span for c in to]
        side = [-to[1], to[0], 0.0]
        side_len = math.hypot(side[0], side[1]) or 1.0
        side = [c / side_len for c in side]
        up = [
            to[1] * side[2] - to[2] * side[1],
            to[2] * side[0] - to[0] * side[2],
            to[0] * side[1] - to[1] * side[0],
        ]
        radius = SMG_SPIRAL * math.sqrt((k % 34) / 34.0)
        angle = k * GOLDEN_TURN
        return tuple(
            eye[i] + to[i] * 60.0 + (side[i] * math.cos(angle) + up[i] * math.sin(angle)) * radius
            for i in range(3)
        )
    if "sky" in how:
        k = how["sky"]
        angle = k * GOLDEN_TURN
        height = random.uniform(*ROCKET_HEIGHT)
        across = height * 0.35
        return (head[0] + math.cos(angle) * across, head[1] + math.sin(angle) * across, head[2] + height)
    return None


CLONE_MOVES = True


def _clone_move(pc: UObject, index: int, target: UObject) -> int:
    """
    One beat of a clone's fire, as its own gun's move. Returns how many of its rounds it used.
      rifle    a burst (3, rising to 5 with power)
      smg      two rounds at once
      shotgun  a blast that throws the enemy back
      sniper   a round that carries on through to the next enemy
      pistol   a round that may ricochet on to the next enemy (with power)
    """
    kind = _gun_kind(_clone_gun(pc, index)) if (CLONE_MOVES and _armoury()) else "other"
    if kind == "rifle":
        burst = 3 + power.steps(2, power.move("rifle"))
        for _ in range(burst):
            _fire(pc, index, target)
        return burst
    if kind == "smg":
        _fire(pc, index, target)
        _fire(pc, index, target)
        return 2
    _fire(pc, index, target)
    if kind == "shotgun":
        _knock_back(pc, target)
    elif kind == "sniper":
        _ricochet(pc, target)
    elif kind == "pistol" and random.random() < power.move("pistol") * 0.618:
        _ricochet(pc, target)
    return 1


def _ricochet(pc: UObject, target: UObject) -> None:
    """A pistol round carries on from its enemy's head to the nearest other enemy."""
    others = [t for t in _targets if _is_valid_target(pc, t) and t._get_address() != target._get_address()]
    if not others:
        return
    head = _head_location(target)
    nxt = min(others, key=lambda e: math.dist(head, _head_location(e)))
    _fire(pc, None, nxt, start=head)
    _count("ricochets")


def _knock_back(pc: UObject, target: UObject) -> None:
    """Throws an enemy back from Samuel, Both Barrels style."""
    try:
        eye = _view_location(pc)
        loc = target.Location
        flat = math.hypot(loc.X - eye[0], loc.Y - eye[1]) or 1.0
        push, lift = BARRELS_KNOCK
        target.Velocity = _vec(((loc.X - eye[0]) / flat * push, (loc.Y - eye[1]) / flat * push, lift))
        target.SetPhysics(unrealsdk.find_enum("EPhysics").PHYS_Falling)
        _count("enemies knocked back")
    except Exception:  # noqa: BLE001
        _count("knockbacks refused")


def _build_plan(pc: UObject) -> None:
    """
    Works out who shoots whom, in order, for the dump.

    Everyone empties a full cylinder. Samuel works through the targets in turn; each clone does
    the same starting one enemy along, so they're never all on the same one.
    """
    weapon = pc.Pawn.Weapon
    try:
        shots_each = max(1, min(int(weapon.ClipSize), MAX_SHOTS_EACH))
    except Exception:  # noqa: BLE001
        shots_each = 6

    # The gun in his hands decides how he fires.
    kind = _weapon_kind(pc)
    styled = _gun_plan(pc, kind, shots_each) if GUN_BEHAVIOURS else []
    if styled:
        _plan.extend(styled)
        _count(f"fan the hammer as a {kind}")
    # Otherwise (a pistol, or anything else): he opens on the main target, then works through
    # everyone in turn.
    opening = min(PRIMARY_OPENING_SHOTS, shots_each)
    for round_index in range(0 if styled else shots_each):
        if round_index < opening:
            _plan.append((None, _targets[0]))
        else:
            _plan.append((None, _targets[(round_index - opening) % len(_targets)]))

    # Clones aren't planned. Each gets its share of a cylinder and decides shot by shot what it
    # can hit.
    global _clone_shots  # noqa: PLW0603
    clone_shots = max(1, round(min(shots_each, CLONE_CYLINDER) * power.lerp(
        max(0.0, min(1.0, CLONE_MAG_SHARE)), PHI, skills.share("Full Cylinders"))))
    _clone_shots = clone_shots
    now = _now()
    for order, clone in enumerate(_clones):
        address = clone._get_address()
        # Less whatever it fired a hair early, before the release.
        _shots_left[address] = 0 if address == _phantom else max(0, clone_shots - _early_fired.get(address, 0))
        # Staggered, so they don't all fire on the same beat.
        _next_shots[address] = now + CLONE_SHOT_GAP * (order + 1) / (len(_clones) + 1)

    logging.info(
        f"[Fan the Hammer] {len(_targets)} target(s), {shots_each} round(s) for Samuel, "
        f"{len(_clones)} clone(s) with {clone_shots} each at {CLONE_ACCURACY:.0%} accuracy",
    )


CHAIN_RING_CELLS = 56  # code "characters" round the whole ring
CHAIN_RING_BAND = 3  # half the ring's thickness, in pixels
CHAIN_RING_FLIP = 11.0  # how many times a second the code changes
# Each link turns the ring redder, as the eye on the icon does: by the third it's blood red,
# the colour of a critical hit.
CHAIN_RING_RED = (0.78, 0.0, 0.04)
CHAIN_RING_STRESS = {1: 0.0, 2: 0.5}  # how red each link is: the first stays white; 1.0 from the third on


def _bleed_colour(hue: float) -> tuple[float, float, float]:
    """
    A colour for the code's colour bleed, running round the class mod's three colours as
    `hue` goes from 0 to 1, blending between them. With no class mod that's red, green, blue.
    """
    colours = (palette.main(), palette.second(), palette.third())
    place = (hue % 1.0) * 3
    k = int(place) % 3
    blend = place - int(place)
    a, b = colours[k], colours[(k + 1) % 3]
    return tuple((x + (y - x) * blend) / 255.0 for x, y in zip(a, b, strict=True))  # type: ignore[return-value]


def _ring_bits(cell: int, tick: int) -> int:
    """A cell's code: 0 a thin gap, 1 a half-height mark, 2 a full block. Changes now and then."""
    # Most cells hold still; a few flip each tick, like code rewriting itself.
    seed = (cell * 2654435761 + (tick // (1 + cell % 5)) * 40503) & 0xFFFFFFFF
    return (seed >> 13) % 3


def _draw_chain_ring(canvas: Any) -> None:
    """
    The time left to start the next link: a fat ring of flickering code round the crosshair,
    ghostly white with an acid colour bleed, draining clockwise.
    """
    if not (CHAIN_RING and _chain_granted):
        return
    now = _now()
    left = _chain_until - now
    if left <= 0.0:
        return
    share = min(1.0, left / max(0.01, _chain_window_len))
    # The last second: it flickers, faster as it goes.
    if left < 1.0 and int(now * (8 + 10 * (1.0 - left))) % 2:
        return
    import colorsys

    x, y = canvas.SizeX / 2.0, canvas.SizeY / 2.0
    radius = canvas.SizeY * CHAIN_RING_RADIUS
    tick = int(now * CHAIN_RING_FLIP)
    cells = max(1, int(CHAIN_RING_CELLS * share + 0.999))
    step = math.tau / CHAIN_RING_CELLS
    wobble = 0.6 * math.sin(now * 23.0)  # a faint shake, like the icon

    stress = CHAIN_RING_STRESS.get(_chain, 1.0)

    def color(r: float, g: float, b: float, a: int, red: float = 0.0) -> Any:
        # Pulled toward blood red by `red` (0 none, 1 all the way).
        r, g, b = (c + (t - c) * red for c, t in zip((r, g, b), CHAIN_RING_RED, strict=True))
        return unrealsdk.make_struct("Color", R=int(r * 255), G=int(g * 255), B=int(b * 255), A=a)

    def arc(rad: float, a0: float, a1: float, col: Any, dx: float = 0.0, dy: float = 0.0) -> None:
        canvas.Draw2DLine(
            x + dx + rad * math.sin(a0), y + dy - rad * math.cos(a0),
            x + dx + rad * math.sin(a1), y + dy - rad * math.cos(a1), col,
        )

    end = share * math.tau
    for k in range(cells):
        a0 = k * step
        a1 = min(end, a0 + step * 0.82)  # a small gap between characters
        if a1 <= a0:
            continue
        bits = _ring_bits(k, tick)
        # The acid bleed: two colour copies split either side, the hue running round the ring.
        hue = (k / CHAIN_RING_CELLS + now * 0.35) % 1.0
        for side, shift in ((-1, 0.0), (1, 0.5)):
            r, g, b = _bleed_colour(hue + shift)
            col = color(r, g, b, 120, stress * 0.7)
            off = 2.0 + wobble
            arc(radius + side * (CHAIN_RING_BAND + 1), a0, a1, col, side * off, -side * off * 0.5)
        # The ghost: a soft white glow either side.
        glow = color(1.0, 1.0, 1.0, 45 + int(25 * stress), stress)
        arc(radius - CHAIN_RING_BAND - 2, a0, a1, glow)
        arc(radius + CHAIN_RING_BAND + 2, a0, a1, glow)
        # The code itself, bright white: full blocks, half marks, or a thin line.
        core = color(1.0, 1.0, 1.0, 225 if bits else 150, stress)
        reach = CHAIN_RING_BAND if bits == 2 else (1 if bits == 1 else 0)
        lean = 1 if bits == 1 and k % 2 else 0  # half marks sit on alternating sides
        for d in range(-reach + lean, reach + 1 + lean):
            arc(radius + d, a0, a1, core)
    # The leading edge: a bright tick where the ring is draining from.
    tip = color(1.0, 1.0, 1.0, 255, stress * 0.8)
    sx, sy = math.sin(end), -math.cos(end)
    canvas.Draw2DLine(
        x + (radius - CHAIN_RING_BAND - 3) * sx, y + (radius - CHAIN_RING_BAND - 3) * sy,
        x + (radius + CHAIN_RING_BAND + 3) * sx, y + (radius + CHAIN_RING_BAND + 3) * sy, tip,
    )


_chain_window_len = 5.0  # how long the current window was when it opened


def _chain_window() -> float:
    """Seconds to start the next link: shorter the longer the chain already is."""
    return max(CHAIN_WINDOW_FLOOR, CHAIN_WINDOW * CHAIN_WINDOW_SHRINK ** max(0, _chain - 1))


def _grant_chain() -> None:
    """The marked target is dead: the next link can start now, even mid-dump."""
    global _chain, _chain_granted, _chain_until, _cooldown_until  # noqa: PLW0603
    _chain += 1
    _chain_granted = True
    # The next link has to start within the window, counted from the kill.
    global _chain_window_len  # noqa: PLW0603
    _chain_window_len = _chain_window()
    _chain_until = _now() + _chain_window_len
    _cooldown_until = 0.0
    logging.info(f"[Fan the Hammer] chain x{_chain}: ready again")


_refund = 0.0  # Borrowed Time: seconds taken off the next cooldown by this use's kills


def _on_target_died(pc: UObject, target: UObject) -> None:
    """A target has just dropped. Delirium rises, and it may leave an echo behind."""
    global _echoes, _refund  # noqa: PLW0603
    delirium.add(delirium.GAIN_PER_KILL)
    _refund += BORROWED_TIME_STEP * skills.grade("Borrowed Time")
    _count("targets killed")
    global _chain_kill, _mark_killed_at, _mark_killed_where  # noqa: PLW0603
    if _jump_used and (not _jump_target or target._get_address() == _jump_target):
        _chain_kill = True
        if CHAIN and skills.has("Chain Reaction") and not _chain_granted:
            _grant_chain()
        if _jump_target:
            _count("marked targets killed")
            global _icon_impact_until  # noqa: PLW0603
            icon.set_state("impact", again=True)
            _icon_impact_until = _now() + ICON_IMPACT_TIME
            _mark_killed_at = time.perf_counter()
            _mark_killed_where = _last_heads.get(target._get_address())
    if not ENABLE_ECHOES or not skills.has("Echoes") or _stage != "dump" or _echoes >= delirium.MAX_ECHOES:
        return
    if random.random() >= delirium.echo_chance():
        return
    head = _last_heads.get(target._get_address())
    if head is None:
        return

    # An echo: a new clone glitches in where the enemy died and joins the shooting.
    before = len(_clones)
    if delirium.phantom():
        return  # a hallucination leaves no echoes
    _summon_clone(pc, before, (head[0], head[1], head[2] - 60.0))
    if len(_clones) == before:
        return
    _echoes += 1
    _count("echoes")
    address = _clones[-1]._get_address()
    # It may shoot at anyone, and it starts once it has finished arriving.
    _freed.add(address)
    _shots_left[address] = _clone_shots
    _next_shots[address] = _now() + 0.3


def _facing_report(pc: UObject) -> str:
    """
    What each standing clone was really facing, for chasing the facing bug.

    For each clone on the ground: the direction it was told to face, the direction the game
    says it's facing, its separate "look" direction, and the direction its body is actually
    pointing, worked out from where its hips are. All in degrees. If the last number minus the
    first is about the same for every clone, they're facing right and only look wrong; if it
    varies from clone to clone, the body really isn't following.
    """
    rows = []
    for clone in _clones:
        address = clone._get_address()
        if address in _stances or address not in _yaws:
            continue
        try:
            mesh = clone.Mesh
            wanted = math.degrees(_yaws[address]) % 360
            actual = (clone.Rotation.Yaw & 0xFFFF) * 360 / 65536
            look = (clone.LookYaw & 0xFFFF) * 360 / 65536
            left = mesh.GetBoneLocation("L_Thigh", 0)
            right = mesh.GetBoneLocation("R_Thigh", 0)
            across = math.atan2(right.Y - left.Y, right.X - left.X)
            # A body's front is a quarter turn round from the line across its hips.
            body = (math.degrees(across) - 90.0) % 360
            rows.append(
                f"told {wanted:.0f} game {actual:.0f} look {look:.0f} body {body:.0f} "
                f"(body-told {(body - wanted + 180) % 360 - 180:+.0f})",
            )
        except Exception as ex:  # noqa: BLE001
            rows.append(f"unreadable ({type(ex).__name__})")
    return "; ".join(rows) if rows else "no standing clones"


def _finish(handover: bool = False) -> None:
    """
    Ends a use. With `handover`, the next link of a chain is starting straight away: the
    clones are left to glitch out by themselves, and the cooldown and icon are left alone.
    """
    if LOG_FACING and _clones:
        try:
            logging.info(f"[Fan the Hammer] facing: {_facing_report(get_pc())}")
        except Exception:  # noqa: BLE001
            pass
    if _stage != "idle" or _stats:
        logging.info(f"[Fan the Hammer] done: {dict(sorted(_stats.items()))}")
        refused = {**glitch.failures(), **warp.refused()}
        if refused:
            logging.info(f"[Fan the Hammer] steps the game refused: {refused}")
    # The chain: a kill after a jump makes the skill ready again at once.
    global _chain, _chain_until, _cooldown_until  # noqa: PLW0603
    if _stage != "idle" and not handover:
        if _chain_granted and _now() < _chain_until:
            # The marked target died: the next link is still waiting, until the window shuts.
            _cooldown_until = 0.0
        elif _chain_granted:
            # Earned, but the window shut while this use was still going: half cooldown.
            logging.info(f"[Fan the Hammer] chain lapsed at {_chain}")
            _chain = 0
            _cooldown_until = _now() + _cooldown() * CHAIN_LAPSE_COOLDOWN - _refund
        else:
            # No kill on the marked target (or no jump): the chain is over, and the skill
            # cools down from now, the moment it finished, not from when it started.
            if _chain:
                logging.info(f"[Fan the Hammer] chain ended at {_chain}")
                _chain = 0
            _cooldown_until = _now() + _cooldown() - _refund
        if _refund:
            logging.info(f"[Fan the Hammer] Borrowed Time: {_refund:.2f}s back")
    warp.end()
    # The sound is left to ring out; the next use starts it over.
    # The icon after a use: ready again mid-chain (redder the deeper it goes), recharging,
    # or simply ready.
    if handover:
        pass
    elif _chain:
        icon.set_state(f"chain{min(3, _chain)}")
    elif _now() < _cooldown_until:
        lapsed = _cooldown_until - _now() <= _cooldown() * CHAIN_LAPSE_COOLDOWN + 0.05
        icon.set_state("recharge_half" if lapsed else "recharge", again=True)
    else:
        icon.set_state("ready")
    paint.end()
    paint.crack_end()
    if _time_slowed:
        _set_game_speed(1.0)
    _plan.clear()
    _targets.clear()
    _stats.clear()
    _dismiss_clones(leaving=handover)
    _set_stage("idle")


# The clones' first shots go off a hair before the release, while time is still slow, so their
# guns are seen firing in slow motion. Time is let run a little for it (dead still, a muzzle
# flash never gets to bloom). 0 puts their first shots back on the release.
CLONE_LEAD = 0.25  # seconds (real) the clones take to fire those first shots
# Time is NOT sped up for it (0.2 here made a stutter: slow, quicker, stopped). The slowdown only
# ever goes one way until the drop, so the shots go off at whatever speed the curve has reached.
CLONE_LEAD_SPEED = 0.0  # a floor on game speed while they fire; 0 leaves the curve alone
# Then time stops dead for this long, the shots hanging in the air, before the release.
CLONE_HANG = 0.5
CLONE_HANG_SPEED = 0.001  # "stopped": the game won't take a true zero
CLONE_LEAD_SPREAD = 0.6  # the clones' turns fill this share of the lead, so the last one's flash has time to bloom
_early_fired: dict[int, int] = {}  # clone address -> rounds it has already used, before the release


# Those first shots are silent: the slowdown is the quiet before the drop, and gunshots in it
# stepped on the sound. Only these; every shot from the release on is heard.
MUTE_EARLY_SHOTS = True
SHOT_SOUNDS = ("WillowGame.WillowWeapon:PlayFiringSound",)
_muting = False  # an early clone shot is being fired right now


def _on_shot_sound(*_: Any) -> Any:
    if not _muting:
        return None
    _count("early shots muted")
    return Block


# By then time is all but stopped, so a rocket (or any slow round) would hang a hand's width from
# the muzzle, unseen. The world's slowdown is left alone; instead, once time stops, those rounds
# are put on their own clock and fly out a few metres through the stopped world before the drop.
# Finding them means searching every object in the game (up to half a second, timed 2026-12-11),
# so it's done once a use, only if a clone fired a launcher, and only once time has stopped.
EARLY_SHOT_SPEED = 0.5  # how fast those rounds move through the stop, as a share of normal
EARLY_SHOT_CLOCK_MOST = 400.0  # the most a round's own clock may be run up
_early_from: float | None = None  # game time the first early shot went off
_early_launcher = False  # a clone fired a launcher early: its rockets want finding
_early_rounds: list[WeakPointer] = []  # the early shots' rounds, to put back on the world's clock


def _find_early_rounds(pc: UObject, speed: float) -> None:
    """Once time has stopped: puts the rockets the clones just fired on their own clock."""
    global _early_launcher  # noqa: PLW0603
    if not _early_launcher or _early_from is None:
        return
    _early_launcher = False
    try:
        mine = pc.Pawn._get_address()
        found = list(unrealsdk.find_all("WillowProjectile", exact=False))
    except Exception:  # noqa: BLE001
        return
    clock = max(1.0, min(EARLY_SHOT_CLOCK_MOST, EARLY_SHOT_SPEED / max(0.0001, speed)))
    for shot in found:
        try:
            if shot.Name.startswith("Default__") or shot.Instigator is None:
                continue
            if shot.Instigator._get_address() != mine or float(shot.CreationTime) < _early_from - 0.01:
                continue
            shot.CustomTimeDilation = clock
            _early_rounds.append(WeakPointer(shot))
            _count("early rounds on their own clock")
        except Exception:  # noqa: BLE001
            continue


def _release_early_rounds() -> None:
    """The release (or the use ending): the early shots' rounds go back on the world's clock."""
    global _early_from, _early_launcher  # noqa: PLW0603
    _early_from, _early_launcher = None, False
    for pointer in _early_rounds:
        try:
            shot = pointer()
            if shot is not None:
                shot.CustomTimeDilation = 1.0
        except Exception:  # noqa: BLE001
            pass
    _early_rounds.clear()


def _early_target(pc: UObject, clone: UObject) -> UObject | None:
    """Who a clone fires its early shot at: its own enemy, else any it can shoot, else the main one."""
    target = _looks.get(clone._get_address())
    if target is not None and _is_valid_target(pc, target):
        return target
    try:
        target = _pick_target(pc, clone)
    except Exception:  # noqa: BLE001
        target = None
    if target is not None and _is_valid_target(pc, target):
        return target
    for main in _targets:
        if _is_valid_target(pc, main):
            return main
    return None


def _early_clone_shots(pc: UObject, progress: float) -> None:
    """
    Each clone's first shot, one after another across the lead-in (`progress` 0 to 1).

    Every clone fires one (2026-12-13: only 3 of 10 did, the rest still glitching in, not yet
    turned onto their enemy, or without one in sight when their turn came). A clone not yet on
    its enemy is snapped onto it (time's all but stopped: the turn can't be seen), and any still
    unfired when time stops fires then (`progress` past 1).
    """
    global _early_from, _early_launcher  # noqa: PLW0603
    count = len(_clones)
    for index, clone in enumerate(_clones):
        address = clone._get_address()
        if address in _early_fired or address == _phantom:
            continue
        if progress < (index + 1) / (count + 1):
            continue
        if glitch.is_arriving(clone):
            if progress <= 1.0 / CLONE_LEAD_SPREAD:
                continue  # it gets its turn when time stops
            glitch.settle_arrivals()
        target = _early_target(pc, clone)
        if target is None:
            _count("early shots with no enemy left")
            continue
        _looks[address] = _watched(target)
        if not _is_lined_up(clone, target):
            try:
                yaw = _bearing(clone, target)
                head = _head_location(target)
                loc = clone.Location
                pitch = math.atan2(
                    head[2] - (loc.Z + CLONE_MUZZLE_HEIGHT), math.hypot(head[0] - loc.X, head[1] - loc.Y),
                )
                _yaws[address] = yaw
                _set_aim(clone, yaw, pitch)
                _count("early shots snapped onto their enemy")
            except Exception:  # noqa: BLE001
                pass
        if _early_from is None:
            try:
                _early_from = float(ENGINE.GetCurrentWorldInfo().TimeSeconds)
            except Exception:  # noqa: BLE001
                _early_from = 0.0
        global _muting  # noqa: PLW0603
        _muting = MUTE_EARLY_SHOTS
        try:
            _early_fired[address] = _clone_move(pc, index, target)
        finally:
            _muting = False
        _count("clone shots before the release")
        try:
            if _gun_kind(_clone_gun(pc, index)) == "rocket":
                _early_launcher = True
        except Exception:  # noqa: BLE001
            pass


# Every clone in use is watched, so one the game deletes under us (one fallen out of the world,
# say) is dropped before it's touched: writing to a deleted clone crashed the game (2026-12-14,
# setting its clock in _update_grounding, mid-chain).
_clone_watch: dict[int, WeakPointer] = {}


def _prune_dead_clones() -> None:
    """Forgets any clone the game has deleted since last frame, everywhere it's held."""
    if not _clone_watch:
        return
    dead = {address for address, watch in _clone_watch.items() if watch() is None}
    if not dead:
        return
    for address in dead:
        del _clone_watch[address]
    _clones[:] = [c for c in _clones if c._get_address() not in dead]
    _leaving[:] = [e for e in _leaving if e[0]._get_address() not in dead]
    for address in dead:
        glitch._active.pop(address, None)
        _drops.pop(address, None)
    _count("clones deleted by the game")
    try:
        blackbox.note(f"{len(dead)} clone(s) deleted by the game: forgotten")
    except Exception:  # noqa: BLE001
        pass


def _advance(pc: UObject) -> None:
    """Runs one frame of the sequence."""
    global _next_shot, _release_time, _rumble  # noqa: PLW0603
    _prune_dead_clones()
    now = _now()
    elapsed = now - _stage_started

    # Drop any target the game has cleared out of memory since last frame.
    gone = {address for address, watch in _target_watch.items() if watch() is None}
    if gone:
        for address in gone:
            _target_watch.pop(address, None)
            _standing.discard(address)
        _targets[:] = [t for t in _targets if t._get_address() not in gone]
        _plan[:] = [entry for entry in _plan if entry[1]._get_address() not in gone]
        for store in (_looks, _last_target):
            for key in [k for k, t in store.items() if t._get_address() in gone]:
                store.pop(key, None)
        _count("targets cleared from memory mid-use")

    # Remember where every living target's head is, for shooting on after it drops, and
    # notice the moment one does drop.
    for target in list(_targets):
        address = target._get_address()
        if _is_valid_target(pc, target):
            try:
                _last_heads[address] = _head_location(target)
            except Exception:  # noqa: BLE001
                pass
        elif address in _standing:
            _standing.discard(address)
            try:
                _on_target_died(pc, target)
            except Exception:  # noqa: BLE001
                logging.error("[Fan the Hammer] echo failed:\n" + traceback.format_exc())

    _update_grounding(pc)
    glitch.update()
    paint.update()
    paint.update_clones(_clones, lambda c: glitch.is_arriving(c) or glitch.is_leaving(c))
    _update_aim(pc)
    _update_jump(pc)

    if _stage == "windup":
        # The shutter holds time dead still for its instant; then the curve takes over.
        if elapsed < 0.0:
            # The build-up: time starts to drag before the impact.
            _set_game_speed(1.0 - BUILDUP_SLOW * max(0.0, 1.0 + elapsed / BUILDUP_TIME) ** BUILDUP_SLOW_CURVE)
            warp.build_up(1.0 + elapsed / BUILDUP_TIME)
            # A faint rumble that grows halfway through (Sanctuary's phase-in, much smaller).
            layer = 1 if elapsed < -BUILDUP_TIME / 2 else 2
            while 0 <= _rumble < layer:
                _rumble += 1
                shake.rumble(pc, _rumble)
        else:
            if _rumble > 0:
                shake.stop(pc)  # the impact: time all but stops, so the rumble can't run on
                _rumble = -1
            speed = 0.001 if warp.frozen() else _curve(WINDUP_SPEED_CURVE, elapsed / WINDUP_TIME)
            if _chain:
                # Time straining to hold: the slow-down judders.
                strain = CHAIN_STRAIN * min(1.0, _chain / CHAIN_FULL)
                wobble = math.sin(now * math.tau * 8.0) + 0.5 * math.sin(now * math.tau * 13.7)
                speed = max(0.0005, speed * (1.0 + strain * wobble))
            lead = elapsed - (WINDUP_TIME - CLONE_HANG - CLONE_LEAD)
            if CLONE_LEAD > 0.0 and 0.0 <= lead < CLONE_LEAD:
                speed = max(speed, CLONE_LEAD_SPEED)
                try:
                    _early_clone_shots(pc, lead / (CLONE_LEAD * CLONE_LEAD_SPREAD))
                except Exception:  # noqa: BLE001
                    _count("early clone shot failures")
            elif CLONE_LEAD > 0.0 and lead >= CLONE_LEAD:
                speed = min(speed, CLONE_HANG_SPEED)  # the hang: everything they fired, stopped in the air
                try:
                    _early_clone_shots(pc, 99.0)  # anyone who missed their turn fires now
                except Exception:  # noqa: BLE001
                    _count("early clone shot failures")
                _find_early_rounds(pc, speed)  # bar the rockets, which fly on through it
            _set_game_speed(speed)
        warp.wind_up(min(1.0, elapsed / WINDUP_TIME))

        # Clones arrive one at a time.
        while len(_clones) < CLONE_COUNT and elapsed >= (
            _arrival_time(len(_clones))
        ):
            before = len(_clones)
            _summon_clone(pc, before)
            if len(_clones) == before:
                break  # couldn't make one; don't spin on it

        if elapsed >= WINDUP_TIME:
            _set_game_speed(RELEASE_SPEED)
            _release_early_rounds()
            _release_time = now
            warp.release()
            shake.jolt(pc)
            paint.release()
            # Anyone still glitching in is made solid now: the shooting starts.
            glitch.settle_arrivals()
            _build_plan(pc)
            _next_shot = now
            _set_stage("dump")
        return

    warp.settle(now - _release_time)

    if _time_slowed:
        # The release: let the overshoot settle back to normal speed.
        settle = min(1.0, (now - _release_time) / RELEASE_SETTLE)
        _set_game_speed(RELEASE_SPEED + (1.0 - RELEASE_SPEED) * settle)

    if _stage == "dump":
        # Nobody stops because the enemy dropped. Everyone empties their gun: into whoever is
        # still standing, and failing that, into the spot where their enemy went down.
        alive = [t for t in _targets if _is_valid_target(pc, t)]
        if elapsed > DUMP_TIMEOUT:
            paint.tear()
            _plan.clear()
            _set_stage("linger")
            return

        # Samuel's own shots, on his own beat.
        # Several shots a frame when the gun's move is faster than the frame rate.
        fired_this_frame = 0
        while _plan and now >= _next_shot and fired_this_frame < SHOTS_PER_FRAME:
            fired_this_frame += 1
            _shooter, target, *rest = _plan.pop(0)
            how = rest[0] if rest else {}
            if _is_valid_target(pc, target) and how:
                _fire(pc, None, target, start=_move_start(pc, how, target))
                if how.get("barrels") and how.get("knock", True):
                    _knock_back(pc, target)
                if how.get("ricochet", 0.0) > 0.0 and random.random() < how["ricochet"]:
                    _ricochet(pc, target)
            elif _is_valid_target(pc, target):
                _fire(pc, None, target)
            elif alive:
                _fire(pc, None, alive[len(_plan) % len(alive)])
            else:
                remembered = _last_heads.get(target._get_address())
                if remembered is not None:
                    _fire(pc, None, target, remembered)
                    _count("shots into the fallen")
            _next_shot = max(_next_shot, now - 0.05) + (how.get("gap", SHOT_GAP) if how else SHOT_GAP)

        clones_done = True
        for index, clone in enumerate(_clones):
            address = clone._get_address()
            if _shots_left.get(address, 0) <= 0:
                continue
            clones_done = False
            # An echo that's still glitching in doesn't fire until it's really there.
            if now < _next_shots.get(address, 0.0) or glitch.is_arriving(clone):
                continue

            target = _looks.get(address)
            if target is not None:
                _held_fire.pop(address, None)
                if not _is_lined_up(clone, target):
                    continue
                spent = _clone_move(pc, index, target)
                _shots_left[address] -= spent - 1
            elif alive:
                # Enemies are standing but none are in this clone's arc. After a beat it's let
                # off the leash and may turn to face any of them.
                since = _held_fire.setdefault(address, now)
                if now - since >= CLONE_GIVE_UP and address not in _freed:
                    _freed.add(address)
                    _count("clones let off the leash")
                continue
            else:
                # Everyone is down. It unloads into where its enemy fell.
                fallen = _last_target.get(address)
                remembered = _last_heads.get(fallen._get_address()) if fallen is not None else None
                if remembered is None and _last_heads:
                    remembered = next(iter(_last_heads.values()))
                if remembered is None:
                    _shots_left[address] = 0
                    continue
                _fire(pc, index, fallen if fallen is not None else _targets[0], remembered)
                _count("shots into the fallen")

            _shots_left[address] -= 1
            _next_shots[address] = now + CLONE_SHOT_GAP

        if not _plan and clones_done:
            # The last shots tear the glitching scenery apart; harder with the finisher.
            finisher = ENABLE_FINISHER and skills.has("All of Me") and delirium.finisher()
            paint.tear(1.6 if finisher else 1.0)
            if finisher:
                # The finisher: at full Delirium, every clone turns its gun on the main target
                # and they all fire together, once.
                remembered = _last_heads.get(_targets[0]._get_address()) if _targets else None
                if remembered is not None:
                    for index in range(len(_clones)):
                        try:
                            _fire(pc, index, _targets[0], remembered)
                        except Exception:  # noqa: BLE001
                            break
                    _count("finishers")
            _set_stage("linger")
        return

    if _stage == "linger":
        linger = _linger()
        if elapsed >= linger:
            _finish()
        elif elapsed >= linger - glitch.DEPART_TIME:
            # The last moments of the linger are the clones glitching back out.
            for clone in _clones:
                if not glitch.is_leaving(clone):
                    glitch.begin_departure(clone)
        elif linger > CLONE_LINGER:
            # Superposition's extra time: only a few clones stay on, as echoes, thinning out as
            # it runs down. The rest leave when they would have without it.
            if not _lingerers:
                _lingerers.update(_pick_echoes(pc))
            fade = elapsed / max(0.01, linger - glitch.DEPART_TIME)
            for clone in _clones:
                try:
                    if clone._get_address() in _lingerers:
                        glitch.echo(clone, fade)
                    elif elapsed >= CLONE_LINGER - glitch.DEPART_TIME and not glitch.is_leaving(clone):
                        glitch.begin_departure(clone)
                except Exception:  # noqa: BLE001
                    pass


ECHO_PER_RANKS = 2  # Superposition: one clone stays on as an echo for every this many points


def _pick_echoes(pc: UObject) -> set[int]:
    """The clones Superposition keeps: the ones nearest Samuel, one per two points."""
    wanted = max(1, math.ceil(skills.grade("Superposition") / ECHO_PER_RANKS))
    try:
        here = pc.Pawn.Location
        spot = (here.X, here.Y, here.Z)
    except Exception:  # noqa: BLE001
        return {clone._get_address() for clone in _clones[:wanted]}
    ranked = sorted(
        (c for c in _clones if not c.bHidden),
        key=lambda c: math.dist(spot, (c.Location.X, c.Location.Y, c.Location.Z)),
    )
    return {clone._get_address() for clone in ranked[:wanted]}


_screen_size = [1920.0, 1080.0]  # as last seen while drawing; used when composing off-screen


def _projector(pc: UObject, canvas: Any = None) -> Any:
    """
    Makes a function that says where on screen a point in the world is.

    The game's own call for this always answers "the middle of the screen" from where this
    mod draws, so the sum is done here from where Samuel is looking and how wide his view is.
    The function returns None for anything behind him.
    """
    eye = _view_location(pc)
    rot = pc.Rotation
    pitch = rot.Pitch * math.pi / 32768.0
    yaw = rot.Yaw * math.pi / 32768.0
    forward = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
    right = (-math.sin(yaw), math.cos(yaw), 0.0)
    up = (-math.sin(pitch) * math.cos(yaw), -math.sin(pitch) * math.sin(yaw), math.cos(pitch))
    try:
        fov = float(pc.GetFOVAngle())
    except Exception:  # noqa: BLE001
        fov = 90.0
    if not 10.0 <= fov <= 170.0:
        fov = 90.0
    if canvas is not None:
        _screen_size[:] = [float(canvas.SizeX), float(canvas.SizeY)]
    width, height = _screen_size
    scale = (width / 2.0) / math.tan(math.radians(fov) / 2.0)

    def project(point: Point) -> tuple[float, float] | None:
        delta = (point[0] - eye[0], point[1] - eye[1], point[2] - eye[2])
        depth = sum(d * f for d, f in zip(delta, forward, strict=True))
        if depth < 10.0:
            return None
        across = sum(d * r for d, r in zip(delta, right, strict=True))
        above = sum(d * u for d, u in zip(delta, up, strict=True))
        return (width / 2.0 + across / depth * scale, height / 2.0 - above / depth * scale)

    def unproject(x: float, y: float, distance: float) -> Point:
        """The point in the world that sits at a place on screen, a given distance away."""
        sideways, upward = (x - width / 2.0) / scale, -(y - height / 2.0) / scale
        ray = tuple(f + r * sideways + u * upward for f, r, u in zip(forward, right, up, strict=True))
        size = math.sqrt(sum(c * c for c in ray)) or 1.0
        return (
            eye[0] + ray[0] / size * distance,
            eye[1] + ray[1] / size * distance,
            eye[2] + ray[2] / size * distance,
        )

    project.unproject = unproject  # type: ignore[attr-defined]
    project.size = (width, height)  # type: ignore[attr-defined]
    return project


def _on_post_render(_obj: UObject, args: Any, *_: Any) -> None:
    """Draws the Delirium readout, and a lock-on marker over each target during the wind-up."""
    if SHOW_DELIRIUM and ENABLE_DELIRIUM:
        try:
            if _is_samuel(get_pc()):
                canvas = args.Canvas
                canvas.SetPos(40.0, 40.0)
                canvas.SetDrawColor(MARKER_COLOR[0], MARKER_COLOR[1], MARKER_COLOR[2], 255)
                canvas.DrawText(
                    f"REVERIE {delirium.level():.0%}   CLONES {delirium.clone_count()}",
                )
        except Exception:  # noqa: BLE001
            _count("readout failures")
    try:
        _draw_chain_ring(args.Canvas)
    except Exception:  # noqa: BLE001
        _count("chain ring failures")
    if not _is_running():
        return
    try:
        project = _projector(get_pc(), args.Canvas)
    except Exception:  # noqa: BLE001
        _count("projection failures")
        return
    try:
        warp.draw(args.Canvas)
    except Exception:  # noqa: BLE001
        _count("warp-in ring failures")
    try:
        paint.draw(args.Canvas, project)
        _draw_jump_mark(args.Canvas, project)
        _draw_jump_target(args.Canvas, project)
        # The crack in his vision: it spreads through the wind-up, holds for a breath after
        # the release, and is gone.
        if _stage == "windup":
            spread = min(1.0, (_now() - _stage_started) / WINDUP_TIME)
        elif _stage == "dump" and _now() - _stage_started < 0.35:
            spread = 1.0
        else:
            spread = 0.0
        if spread > 0.0 and _targets:
            where = _last_heads.get(_targets[0]._get_address())
            figures = []
            for clone in _clones:
                if not clone.bHidden:
                    here = clone.Location
                    spot = project((here.X, here.Y, here.Z))
                    if spot is not None:
                        figures.append(spot)
            paint.draw_crack(
                args.Canvas, project.size, project(where) if where is not None else None, figures, spread,
            )
        paint.draw_beam(args.Canvas, project)
        # Through the wind-up every clone's figure is drawn all the time, so they stay visible
        # whatever the screen filter is doing; afterwards only on their glitch flicks.
        paint.draw_clones(args.Canvas, project, _stage == "windup")
        _draw_phantom(args.Canvas, project)
    except Exception:  # noqa: BLE001
        _count("scenery bar failures")
    if _stage != "windup" or not _targets:
        return
    try:
        canvas = args.Canvas
        progress = max(0.0, min(1.0, (_now() - _stage_started) / WINDUP_TIME))
        size = MARKER_START_SIZE + (MARKER_END_SIZE - MARKER_START_SIZE) * progress
        gap = size * 0.35
        color = unrealsdk.make_struct(
            "Color", R=palette.main()[0], G=palette.main()[1], B=palette.main()[2], A=MARKER_COLOR[3],
        )
        main = _targets[0]._get_address()
        for target in _targets:
            if target.bIsDead or target.bDeleteMe:
                continue
            screen = project(_head_location(target))
            if screen is None:
                continue
            x, y = screen
            is_main = target._get_address() == main
            reach = size * (PRIMARY_MARKER_SCALE if is_main else 1.0)
            # Four ticks closing in on the head.
            canvas.Draw2DLine(x - reach, y, x - gap, y, color)
            canvas.Draw2DLine(x + gap, y, x + reach, y, color)
            canvas.Draw2DLine(x, y - reach, x, y - gap, color)
            canvas.Draw2DLine(x, y + gap, x, y + reach, color)
            if is_main:
                # The main target also gets a diamond round it, so it reads as the one.
                canvas.Draw2DLine(x - reach, y, x, y - reach, color)
                canvas.Draw2DLine(x, y - reach, x + reach, y, color)
                canvas.Draw2DLine(x + reach, y, x, y + reach, color)
                canvas.Draw2DLine(x, y + reach, x - reach, y, color)
        _count("marker frames")
    except Exception:  # noqa: BLE001
        _count("marker failures")


# ==================================================================================================
# The jump: hold the pick key through the wind-up, look at a clone, press the jump key, and
# Samuel swaps places with it. The keys are in keys.py and can be rebound.

JUMP = True
JUMP_HOLD_TIME = 0.3  # seconds the pick key must be held before it counts as a hold, not a tap
JUMP_AIM = 20.0  # degrees off the crosshair a clone's body may be and still be picked (was 25; 8 felt too strict)
JUMP_BODY = 45.0  # a clone's body, in game units across: the crosshair on any of it counts as on it
JUMP_MARK_SIZE = 30.0  # pixels
# Whether the clones on walls, ceilings and in the sky can be jumped to as well. Samuel lands
# in the air beside them and hangs there while time is stopped, then drops when it lets go.
JUMP_ANYWHERE = True
JUMP_CLEARANCE = 60.0  # how far out from a wall or ceiling he lands, beyond where the clone's middle is
JUMP_ROOM = 8.0  # extra room needed round his body, in game units, so he can't land touching a wall
JUMP_CHECKS_PER_FRAME = 2  # new landing spots checked per frame while picking, to keep it smooth
_fit_cache: dict[int, tuple[Point, Point | None]] = {}  # clone -> (where it stood, landing spot or None)
_jump_used = False  # one jump per use, for now
_jump_mark = 0  # the clone marked to jump to, by address; 0 for none
_jump_cleanup_until = 0.0  # keep undoing the teleport's cutscene mode until this time
_jump_origin: tuple[float, float, float] | None = None  # where the last jump left from


def _jump_armed(pc: UObject) -> bool:
    """Whether Samuel is holding the pick key during the wind-up, and hasn't jumped yet."""
    if not JUMP or not skills.has("The Swap") or _jump_used or _stage != "windup":
        return False
    if _now() - _stage_started + BUILDUP_TIME < JUMP_HOLD_TIME:
        return False
    return _holding_pick(pc)


_pad_down: set[str] = set()  # controller buttons held right now (tracked from the input itself)


def _holding_pick(pc: UObject) -> bool:
    """Whether the pick key (keyboard) or pick button (controller) is held."""
    if keys.pad(keys.PAD_HOLD) in _pad_down:
        return True
    key = keys.HOLD.key
    if not key:
        return False
    try:
        return key in {str(k) for k in pc.PlayerInput.PressedKeys}
    except Exception:  # noqa: BLE001
        return False


def _on_input_key(_obj: UObject, args: Any, *_: Any) -> Any:
    """Controller buttons for the jumps (the SDK's keybinds can't take controller buttons)."""
    try:
        key = str(args.Key)
        if not key.startswith("XboxTypeS_"):
            return None
        event = getattr(args.Event, "name", str(args.Event))
        if event.endswith("IE_Released"):
            _pad_down.discard(key)
            return None
        if not event.endswith("IE_Pressed"):  # only presses from here (not repeats, axes or double clicks)
            return None
        _pad_down.add(key)
        if key == keys.pad(keys.PAD_JUMP) and key != keys.pad(keys.PAD_HOLD):
            return on_jump_key()
        if key == keys.pad(keys.PAD_BACK) and key != keys.pad(keys.PAD_HOLD):
            return on_back_key()
    except Exception:  # noqa: BLE001
        pass
    return None


def _landing_point(pc: UObject, clone: UObject) -> Point:
    """Where Samuel's middle would be if he took this clone's place."""
    there = clone.Location
    half = pc.Pawn.GetCollisionHeight()
    surface = _stances.get(clone._get_address())
    if surface is None:
        # Its feet, whatever size it is: the ground under where it stands.
        ground = _ground_under(pc, (there.X, there.Y, there.Z))
        return (there.X, there.Y, (ground + half + 4.0) if ground is not None else there.Z)
    if surface == (0.0, 0.0, -1.0):
        # In the sky: right where it hangs.
        return (there.X, there.Y, there.Z)
    # On a wall or a ceiling: a little further out from it than the clone is.
    return (
        there.X + surface[0] * JUMP_CLEARANCE,
        there.Y + surface[1] * JUMP_CLEARANCE,
        there.Z + surface[2] * JUMP_CLEARANCE - (half if surface[2] < -0.5 else 0.0),
    )


def _fits(pc: UObject, centre: Point, origin: Point | None = None) -> bool:
    """
    Whether a player body has room at a point: nothing solid inside where it would be.

    Rays are cast both outward from the middle and inward from just outside the body, so it's
    caught whether the middle is in the open with a wall too close, or is inside the wall.
    Rays starting inside solid ground pass straight through it, though, so if a point known to
    be in the open is given, nothing solid may lie between it and the middle either.
    """
    half = pc.Pawn.GetCollisionHeight()
    reach = pc.Pawn.GetCollisionRadius() + JUMP_ROOM

    def blocked(start: Point, finish: Point) -> bool:
        hit, _where = _ray(pc, start, finish)
        return hit is not None and "Pawn" not in hit

    if origin is not None and math.dist(origin, centre) > 1.0 and blocked(origin, centre):
        return False
    for height in (half - reach, 0.0, -(half - reach) + 10.0):
        middle = (centre[0], centre[1], centre[2] + height)
        for k in range(6):
            angle = k * math.tau / 6.0
            edge = (middle[0] + math.cos(angle) * reach, middle[1] + math.sin(angle) * reach, middle[2])
            if blocked(middle, edge) or blocked(edge, middle):
                return False
    top = (centre[0], centre[1], centre[2] + half + 6.0)
    bottom = (centre[0], centre[1], centre[2] - half + 12.0)
    return not (blocked(centre, top) or blocked(top, centre) or blocked(bottom, centre))


def _landing_spot(pc: UObject, clone: UObject, allow_new: bool = True) -> Point | None:
    """
    Where Samuel would land on this clone, or None if he wouldn't fit there.

    The answer is remembered for as long as the clone stays where it is, because each check
    costs a few dozen rays.
    """
    loc = clone.Location
    here = (loc.X, loc.Y, loc.Z)
    address = clone._get_address()
    cached = _fit_cache.get(address)
    if cached is not None and math.dist(cached[0], here) < 1.0:
        return cached[1]
    if not allow_new:
        return None
    # The clone itself stands in the open, so it's the known-open point to check from.
    origin = (here[0], here[1], here[2] + (0.0 if address in _stances else 30.0))
    spot = _landing_point(pc, clone)
    if not _fits(pc, spot, origin) and address in _stances:
        # Off a wall or ceiling, try a bit further out before giving up on it.
        surface = _stances[address]
        further = tuple(spot[i] + surface[i] * JUMP_CLEARANCE for i in range(3))
        spot = further if _fits(pc, further, origin) else None
    elif spot is not None and not _fits(pc, spot, origin):
        spot = None
    _fit_cache[address] = (here, spot)
    if spot is None:
        _count("jump spots with no room")
    return spot


def _jump_candidate(pc: UObject) -> UObject | None:
    """The clone on the ground nearest the crosshair, if any is close enough to it."""
    eye = _view_location(pc)
    view = _view_direction(pc)
    best, best_off = None, JUMP_AIM
    new_checks = JUMP_CHECKS_PER_FRAME
    for clone in _clones:
        try:
            address = clone._get_address()
            # Unless jumping anywhere is allowed, only ones standing on the ground.
            if clone.bHidden or glitch.is_leaving(clone) or (address in _stances and not JUMP_ANYWHERE):
                continue
            loc = clone.Location
            delta = (loc.X - eye[0], loc.Y - eye[1], loc.Z - eye[2])
            length = math.sqrt(sum(c * c for c in delta))
            if length < 150.0:
                continue
            dot = sum(d * v for d, v in zip(delta, view, strict=True)) / length
            # He has to be looking at it: how far off the crosshair its body is (0 if on it).
            size = max(1.0, float(clone.DrawScale3D.Z) * float(clone.DrawScale))
            off = math.degrees(math.acos(max(-1.0, min(1.0, dot)))) - math.degrees(math.atan2(JUMP_BODY * size, length))
            off = max(0.0, off)
            if off > best_off or (off == best_off and best is not None):
                continue
            # Only somewhere he'd fit. Checking is costly, so only a couple of new ones a frame.
            cached = address in _fit_cache
            if not cached:
                if new_checks <= 0:
                    continue
                new_checks -= 1
            if _landing_spot(pc, clone) is None:
                continue
            best, best_off = clone, off
        except Exception:  # noqa: BLE001
            continue
    return best


def _end_teleport_cutscene(pc: UObject) -> None:
    """
    Undoes the cutscene mode the game's teleport switches on.

    The teleport belongs to fast travel, which hides the HUD and locks the controls for its
    tunnel and unlocks them when that finishes. Used on its own nothing unlocks them, so this
    does it.
    """
    try:
        if pc.bCinematicMode:
            pc.SetCinematicMode(False, False, True, True, True, True)
            pc.bCinematicMode = False
        for name in ("bIgnoreMoveInput", "bIgnoreLookInput", "bIgnoreButtonInput"):
            setattr(pc, name, 0)
        pc.MyHUD.bShowHUD = True
        if pc.Pawn is not None:
            pc.Pawn.SetHidden(False)
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] undoing the teleport's cutscene failed:\n" + traceback.format_exc())


JUMP_DIRECT = True  # move Samuel directly; False uses the game's fast-travel teleport
ARRIVE_WITHIN = 60.0  # units: closer than this to the landing spot counts as arrived


def _move_player(pc: UObject, dest: Point, facing: Any) -> str:
    """
    Puts Samuel at `dest`, facing `facing`. Returns how it was done.

    The jumps used the game's TeleportPlayer, which is fast travel's: it brings its cutscene
    mode, tunnel and fades with it, and the white-out came with jumps (2026-12-04). So he's
    moved directly, the way the clones are (SetLocation is refused): position written, the
    body refreshed, facing set. If that doesn't land him there, the teleport does it instead.
    """
    pawn = pc.Pawn
    if JUMP_DIRECT:
        try:
            pawn.Velocity = _vec((0.0, 0.0, 0.0))
            pawn.Location = _vec(dest)
            pawn.ForceUpdateComponents(False, False)
            pc.SetRotation(facing)
            try:
                pc.ClientSetRotation(facing, False)
            except Exception:  # noqa: BLE001
                pass
            now = pawn.Location
            if math.dist((now.X, now.Y, now.Z), dest) <= ARRIVE_WITHIN:
                return "direct"
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] direct move failed:\n" + traceback.format_exc())
    try:
        pc.bHideTeleportTunnel = True  # no fast-travel tunnel for a jump
    except Exception:  # noqa: BLE001
        pass
    pc.TeleportPlayer(_vec(dest), facing, True, True)
    _kill_teleport_fade(pc)
    return "teleport"


def _kill_teleport_fade(pc: UObject) -> None:
    """
    THE WHITE-OUT (found 2026-12-02 from the clips): the teleport is fast travel's, and the HUD
    fades the screen in from white after it (WillowHUD.ScreenFade*). Its timer runs on game
    time, so in Reverie's slow-mo the white held for a second or more. Straight after a jump,
    any HUD screen fade is cancelled.
    """
    try:
        hud = pc.myHUD
        if hud is None or float(hud.ScreenFadeOpacity) <= 0.0 and float(hud.ScreenFadeStartOpacity) <= 0.0:
            return
        hud.ScreenFadeOpacity = 0.0
        hud.ScreenFadeStartOpacity = 0.0
        hud.ScreenFadeDuration = 0.0
        _count("teleport white fades cancelled")
    except Exception:  # noqa: BLE001
        pass


CAMERA_CLEAR = 130.0  # a clone whose middle is nearer the eye than this (times its size) is in the camera
_jump_clone = 0  # the clone the last jump swapped with
_hidden_for_camera: list[Any] = []


def _clear_camera(pc: UObject) -> None:
    """
    Straight after a jump: no clone may sit where the camera is. If one does, the view is
    inside its glowing body and the whole screen goes white (the white-out, 2026-12-02). The
    swapped clone is put back on Samuel's old spot; any other is hidden until it's clear.
    """
    try:
        eye = _view_location(pc)
    except Exception:  # noqa: BLE001
        return
    for clone in list(_clones):
        try:
            loc = clone.Location
            size = max(1.0, float(clone.DrawScale3D.Z) * float(clone.DrawScale))
            near = math.dist(eye, (loc.X, loc.Y, loc.Z)) < CAMERA_CLEAR * size
            address = clone._get_address()
            if near and address == _jump_clone and _jump_origin is not None:
                glitch.relocate(clone, _jump_origin, (0.0, 0.0, 1.0))
                _place(clone, _vec(_jump_origin), clone.Rotation)
                _count("swapped clones pulled out of the camera")
                logging.info("[Fan the Hammer] the swapped clone was in the camera after a jump: put back")
            elif near and not clone.bHidden:
                clone.SetHidden(True)
                _hidden_for_camera.append(WeakPointer(clone))
                _count("clones hidden out of the camera")
                logging.info("[Fan the Hammer] a clone was in the camera after a jump: hidden")
        except Exception:  # noqa: BLE001
            continue
    # Anything hidden comes back once the camera has moved off it.
    for pointer in list(_hidden_for_camera):
        clone = pointer()
        if clone is None or clone.bDeleteMe:
            _hidden_for_camera.remove(pointer)
            continue
        loc = clone.Location
        if math.dist(eye, (loc.X, loc.Y, loc.Z)) >= CAMERA_CLEAR * 1.5:
            clone.SetHidden(False)
            _hidden_for_camera.remove(pointer)


def _update_jump(pc: UObject) -> None:
    """Every frame: picks the clone to mark, and keeps the teleport from locking the controls."""
    global _jump_mark  # noqa: PLW0603
    if _jump_cleanup_until and _now() < _jump_cleanup_until:
        try:
            if pc.bCinematicMode or pc.bIgnoreMoveInput:
                _end_teleport_cutscene(pc)
        except Exception:  # noqa: BLE001
            pass
        _clear_camera(pc)
        _kill_teleport_fade(pc)
    if _revive_clear_until and _now() < _revive_clear_until:
        _clear_revive_screen(pc)
    if _jump_armed(pc):
        chosen = _jump_candidate(pc)
        _jump_mark = chosen._get_address() if chosen is not None else 0
    else:
        _jump_mark = 0


def _draw_jump_mark(canvas: Any, project: Any) -> None:
    """A double diamond over the clone that a jump would land on."""
    if not _jump_mark:
        return
    clone = next((c for c in _clones if c._get_address() == _jump_mark), None)
    if clone is None:
        return
    loc = clone.Location
    spot = project((loc.X, loc.Y, loc.Z + 30.0))
    if spot is None:
        return
    x, y = spot
    main = palette.main()
    color = unrealsdk.make_struct("Color", R=main[0], G=main[1], B=main[2], A=255)
    pulse = 1.0 + 0.15 * math.sin(time.perf_counter() * 12.0)
    for size in (JUMP_MARK_SIZE * pulse, JUMP_MARK_SIZE * pulse / GOLDEN_RATIO):
        canvas.Draw2DLine(x - size, y, x, y - size, color)
        canvas.Draw2DLine(x, y - size, x + size, y, color)
        canvas.Draw2DLine(x + size, y, x, y + size, color)
        canvas.Draw2DLine(x, y + size, x - size, y, color)


# The marked target: the enemy the clone Samuel swapped with was aiming at. Killing that one,
# and only that one, keeps a chain going.
MARK_SIZE = 46.0  # pixels
MARK_SPIN = 1.6  # turns a second
_jump_target = 0  # its address; 0 for none
_mark_killed_at = 0.0  # when it died, for the burst
_mark_killed_where: Point | None = None


MARK_BAND = 2  # half the thickness of the marked target's code lines, in pixels
MARK_CELLS = 7  # code "characters" along each side of the big square


def _code_line(canvas: Any, a: tuple[float, float], b: tuple[float, float], cells: int, salt: int, stress: float, now: float) -> None:
    """
    A straight line drawn the way the chain ring is: flickering code blocks, ghost white with
    a soft glow, two acid colour copies split either side, pulled toward blood red by `stress`.
    """
    import colorsys

    length = math.dist(a, b)
    if length < 1.0:
        return
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    nx, ny = -uy, ux
    tick = int(now * CHAIN_RING_FLIP)
    wobble = 0.6 * math.sin(now * 23.0)

    def color(r: float, g: float, bl: float, alpha: int, red: float) -> Any:
        r, g, bl = (c + (t - c) * red for c, t in zip((r, g, bl), CHAIN_RING_RED, strict=True))
        return unrealsdk.make_struct("Color", R=int(r * 255), G=int(g * 255), B=int(bl * 255), A=alpha)

    def seg(p0: float, p1: float, off: float, col: Any, dx: float = 0.0, dy: float = 0.0) -> None:
        canvas.Draw2DLine(
            a[0] + ux * p0 + nx * off + dx, a[1] + uy * p0 + ny * off + dy,
            a[0] + ux * p1 + nx * off + dx, a[1] + uy * p1 + ny * off + dy, col,
        )

    step = length / cells
    for k in range(cells):
        p0, p1 = k * step, k * step + step * 0.82
        bits = _ring_bits(k + salt, tick)
        hue = ((k + salt) / CHAIN_RING_CELLS + now * 0.35) % 1.0
        for side, shift in ((-1, 0.0), (1, 0.5)):
            r, g, bl = _bleed_colour(hue + shift)
            off = 2.0 + wobble
            seg(p0, p1, side * (MARK_BAND + 1), color(r, g, bl, 120, stress * 0.7), side * off, -side * off * 0.5)
        glow = color(1.0, 1.0, 1.0, 45 + int(25 * stress), stress)
        seg(p0, p1, -MARK_BAND - 2, glow)
        seg(p0, p1, MARK_BAND + 2, glow)
        core = color(1.0, 1.0, 1.0, 225 if bits else 150, stress)
        reach = MARK_BAND if bits == 2 else (1 if bits == 1 else 0)
        lean = 1 if bits == 1 and k % 2 else 0
        for d in range(-reach + lean, reach + 1 + lean):
            seg(p0, p1, d, core)


def _draw_jump_target(canvas: Any, project: Any) -> None:
    """
    A spinning bounty mark on the marked target, and a burst when it dies, drawn in the chain
    ring's style: ghost-white code with the acid bleed, as red as the link it would earn.
    """
    now = time.perf_counter()
    if _mark_killed_where is not None and now - _mark_killed_at < 0.45:
        # The burst: rings of code flying out from where it died, in the new link's colour.
        spot = project(_mark_killed_where)
        if spot is not None:
            grow = (now - _mark_killed_at) / 0.45
            stress = CHAIN_RING_STRESS.get(_chain, 1.0)
            for n, scale in enumerate((1.0, 1.0 / GOLDEN_RATIO)):
                radius = MARK_SIZE * (0.6 + 3.0 * grow) * scale
                points = [
                    (spot[0] + radius * math.cos(k * math.tau / 12), spot[1] + radius * math.sin(k * math.tau / 12))
                    for k in range(13)
                ]
                for k, (a, b) in enumerate(zip(points, points[1:], strict=False)):
                    _code_line(canvas, a, b, 1, k + n * 12, stress, now)
    if not _jump_target:
        return
    target = next((t for t in _targets if t._get_address() == _jump_target), None)
    if target is None or not _is_valid_target(get_pc(), target):
        return
    spot = project(_head_location(target))
    if spot is None:
        return
    x, y = spot
    # As red as the link killing it would earn.
    stress = CHAIN_RING_STRESS.get(_chain + 1, 1.0)
    pulse = 1.0 + 0.12 * math.sin(now * 14.0)
    turn = now * math.tau * MARK_SPIN
    # Two squares turning against each other, a golden step apart in size.
    for n, (scale, direction) in enumerate(((1.0, 1.0), (1.0 / GOLDEN_RATIO, -1.0))):
        radius = MARK_SIZE * pulse * scale
        corners = [
            (x + radius * math.cos(turn * direction + k * math.pi / 2), y + radius * math.sin(turn * direction + k * math.pi / 2))
            for k in range(5)
        ]
        cells = MARK_CELLS if n == 0 else max(3, int(MARK_CELLS / GOLDEN_RATIO))
        for k, (a, b) in enumerate(zip(corners, corners[1:], strict=False)):
            _code_line(canvas, a, b, cells, k * cells + n * 40, stress, now)
    # Ticks pointing in at the head.
    for k in range(4):
        angle = k * math.pi / 2 + math.pi / 4
        outer, inner = MARK_SIZE * 1.6 * pulse, MARK_SIZE * 1.1 * pulse
        _code_line(
            canvas,
            (x + outer * math.cos(angle), y + outer * math.sin(angle)),
            (x + inner * math.cos(angle), y + inner * math.sin(angle)),
            2, 90 + k * 2, stress, now,
        )


def on_jump_key() -> Any:
    """The jump key was pressed. Swaps Samuel with the marked clone, if he's picking one."""
    pc = get_pc()
    if pc is None or not _is_running() or not _jump_armed(pc):
        return None  # not picking: the key does what it normally does
    clone = next((c for c in _clones if c._get_address() == _jump_mark), None) or _jump_candidate(pc)
    if clone is not None:
        try:
            _jump_to(pc, clone)
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] jump failed:\n" + traceback.format_exc())
    # While picking, the key never switches weapons, even if nothing was marked.
    return Block


def on_back_key() -> Any:
    """
    The jump-back key was pressed. While holding the pick key, takes Samuel back to where
    his last jump left from, at any time: handy when a jump lands him somewhere bad.
    """
    global _jump_cleanup_until  # noqa: PLW0603
    pc = get_pc()
    if pc is None or pc.Pawn is None or _jump_origin is None or not skills.has("The Swap"):
        return None
    try:
        if not _holding_pick(pc):
            return None  # not holding the pick key: the key does what it normally does
        _move_player(pc, _jump_origin, pc.Rotation)
        _jump_cleanup_until = _now() + 1.5
        _end_teleport_cutscene(pc)
        _count("jumps back")
        logging.info("[Fan the Hammer] jumped back to the last jump's start")
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] jump back failed:\n" + traceback.format_exc())
    return Block


def _jump_to(pc: UObject, clone: UObject) -> None:
    """Swaps Samuel and a clone: he lands where it stood, facing the fight; it takes his place."""
    global _jump_used, _jump_mark, _jump_cleanup_until  # noqa: PLW0603
    pawn = pc.Pawn
    here = pawn.Location
    old = (here.X, here.Y, here.Z)
    dest = _landing_spot(pc, clone)
    if dest is None:
        _count("jumps refused for no room")
        return
    # Land facing the main target, or where it fell.
    aim = _last_heads.get(_targets[0]._get_address()) if _targets else None
    if aim is None:
        yaw_now = pc.Rotation.Yaw * math.pi / 32768.0
        aim = (dest[0] + math.cos(yaw_now), dest[1] + math.sin(yaw_now), dest[2])
    yaw = math.atan2(aim[1] - dest[1], aim[0] - dest[0])
    pitch = math.atan2(aim[2] - (dest[2] + pawn.BaseEyeHeight), math.hypot(aim[0] - dest[0], aim[1] - dest[1]))
    facing = unrealsdk.make_struct(
        "Rotator",
        Pitch=int(pitch * 32768.0 / math.pi) & 0xFFFF,
        Yaw=int(yaw * 32768.0 / math.pi) & 0xFFFF,
        Roll=0,
    )
    global _jump_origin, _jump_clone  # noqa: PLW0603
    _jump_origin = old
    _jump_clone = clone._get_address()
    how = _move_player(pc, dest, facing)
    blackbox.note(f"jump {math.dist(old, dest) / 100:.0f} m ({how})")
    sfx.play_jump(_chain + 1)  # more strained the deeper the chain
    _jump_cleanup_until = _now() + 1.5
    _end_teleport_cutscene(pc)
    # The clone takes Samuel's old spot and turns to face its enemy from there.
    # Everything that remembers where the clone was, or which way up, has to forget it, or
    # the clone gets dragged back (its arrival glitch pins it to its old spot every frame).
    address = clone._get_address()
    _drops.pop(address, None)
    _stances.pop(address, None)
    try:
        glitch.set_size(clone, 1.0)
        clone.Physics = unrealsdk.find_enum("EPhysics").PHYS_None
    except Exception:  # noqa: BLE001
        pass
    glitch.relocate(clone, old, (0.0, 0.0, 1.0))
    _place(clone, _vec(old), unrealsdk.make_struct("Rotator", Pitch=0, Yaw=pawn.Rotation.Yaw, Roll=0))
    address = clone._get_address()
    for key in [k for k in _sightings if k[0] == address]:
        _sightings.pop(key, None)
    target = _looks.get(address) or (_targets[0] if _targets else None)
    if target is not None:
        _homes[address] = _bearing(clone, target)
        _yaws[address] = _homes[address]
        _set_aim(clone, _homes[address], 0.0)
    _jump_used = True
    _jump_mark = 0
    _count("jumps")
    # Its enemy becomes the marked target: the one that has to die.
    global _jump_target  # noqa: PLW0603
    marked = _looks.get(address) or _last_target.get(address) or (_targets[0] if _targets else None)
    _jump_target = marked._get_address() if marked is not None else 0
    logging.info(f"[Fan the Hammer] jumped {math.dist(old, dest) / 100:.0f} m to a clone")


ICON_IMPACT_TIME = 0.42  # seconds the kill impact shows before the in-use icon comes back
_icon_impact_until = 0.0


def _update_icon() -> None:
    """Moves the icon on when its moment is over: impact to in use, recharging to ready, chain to ready."""
    shown = icon.state()
    now = _now()
    if shown == "impact" and now >= _icon_impact_until:
        if _is_running():
            icon.set_state(f"chain{min(3, _chain)}" if _chain_granted else "active")
        else:
            icon.set_state("ready")
    elif shown.startswith("recharge") and now >= _cooldown_until:
        icon.set_state("ready")
    elif shown.startswith("chain") and not _chain:
        icon.set_state("ready")
    elif shown.startswith("chain") and _is_running() and now >= _chain_until:
        icon.set_state("active")  # the window shut mid-use: no next link after all


def _update_chain() -> None:
    """The next link wasn't started in time after the marked kill: the chain breaks, half cooldown."""
    global _chain, _chain_granted, _cooldown_until  # noqa: PLW0603
    if not _chain or _is_running() or _now() < _chain_until:
        return
    logging.info(f"[Fan the Hammer] chain lapsed at {_chain}")
    _chain = 0
    _chain_granted = False
    _cooldown_until = _now() + _cooldown() * CHAIN_LAPSE_COOLDOWN
    icon.set_state("recharge_half", again=True)


def _update_leaving() -> None:
    """Puts away the clones of a cut-short use once they've glitched out."""
    if not _leaving:
        return
    _prune_dead_clones()
    if not _is_running():
        glitch.update()
    now = _now()
    for entry in [e for e in _leaving if now >= e[1]]:
        _leaving.remove(entry)
        clone = entry[0]
        try:
            glitch.set_size(clone, 1.0)
            glitch.settle(clone, visible=False)
            clone.CustomTimeDilation = 1.0
            clone.Physics = unrealsdk.find_enum("EPhysics").PHYS_None
        except Exception:  # noqa: BLE001
            pass


# Samuel is immune to his own damage (Judgement's rockets landing round him, mostly) while
# Fan the Hammer runs and for a few seconds after, so late rockets can't get him either.
SELF_IMMUNE = True
SELF_IMMUNE_AFTER = 6.0  # seconds after the skill ends
SELF_DAMAGE_FUNCTIONS = (
    "WillowGame.WillowPlayerPawn:TakeDamage",
    "WillowGame.WillowPawn:TakeRadiusDamage",
)
_immune_until = 0.0


def _on_self_damage(obj: UObject, args: Any, *_: Any) -> Any:
    """Blocks damage Samuel does to himself during (and just after) Fan the Hammer."""
    if not SELF_IMMUNE or (not _is_running() and _now() >= _immune_until):
        return None
    try:
        pc = get_pc()
        if pc is None or pc.Pawn is None or obj._get_address() != pc.Pawn._get_address():
            return None
        by = args.InstigatedBy
        if by is not None and by._get_address() == pc._get_address():
            _count("own damage blocked")
            return Block
    except Exception:  # noqa: BLE001
        return None
    return None


# Downed (Fight For Your Life): the game doesn't pass the action skill key on, so it's
# watched here, and a press starts Fan the Hammer as usual (cooldown and chain rules apply).
DOWNED_FIRE = True
_downed_key_down = False


def _action_key(pc: UObject) -> str | None:
    """The key the action skill is bound to (falls back to the clone-pick key)."""
    try:
        for binding in pc.PlayerInput.Bindings:
            if "ActionSkill" in str(binding.Command):
                return str(binding.Name)
    except Exception:  # noqa: BLE001
        pass
    return keys.HOLD.key


# Downed, the game halves mouse speed and sags the aim about 5 degrees on a 3 second cycle
# (GD_PlayerShared.injured.PlayerInjuredDefinition: 0.5 and 900). With a Jakobs revolver's kick
# (the hardest of any pistol, and kept even when zoomed) it was near impossible to land a shot
# to get back up (2026-12-14). Samuel keeps his full mouse speed and a third of the sag. Each
# body keeps its own copy of these, so only his are changed.
DOWNED_MOUSE_SPEED = 1.0  # the game's 0.5
DOWNED_AIM_SAG = 300.0  # the game's 900


def _steady_when_downed(pc: UObject) -> None:
    pawn = pc.Pawn
    if pawn is None or not _is_samuel(pc):
        return
    if pawn.InjuredMouseSensitivityMultiplier != DOWNED_MOUSE_SPEED:
        pawn.InjuredMouseSensitivityMultiplier = DOWNED_MOUSE_SPEED
    if pawn.InjuredViewDropStrength != DOWNED_AIM_SAG:
        pawn.InjuredViewDropStrength = DOWNED_AIM_SAG


def _watch_downed_key(pc: UObject) -> None:
    global _downed_key_down  # noqa: PLW0603
    pawn = pc.Pawn
    try:
        downed = DOWNED_FIRE and pawn is not None and bool(pawn.IsInjured()) and not bool(pawn.IsInjuredDead())
    except Exception:  # noqa: BLE001
        downed = False
    if not downed:
        _downed_key_down = False
        return
    key = _action_key(pc)
    try:
        down = key is not None and key in {str(k) for k in pc.PlayerInput.PressedKeys}
    except Exception:  # noqa: BLE001
        down = False
    if down and not _downed_key_down:
        _count("used while downed")
        try:
            try_activate(pc)
        except Exception:  # noqa: BLE001
            logging.error("[Fan the Hammer] failed to start while downed:\n" + traceback.format_exc())
            _finish()
    _downed_key_down = down


def _on_player_tick(obj: UObject, *_: Any) -> None:
    blackbox.note("alive", every=10.0)  # a heartbeat: the last one says roughly when it stopped
    classmods.tick(obj)
    try:
        from . import varkids  # noqa: PLC0415

        varkids.tick(obj)
    except Exception:  # noqa: BLE001
        pass
    try:
        _watch_downed_key(obj)
    except Exception:  # noqa: BLE001
        pass
    try:
        _steady_when_downed(obj)
    except Exception:  # noqa: BLE001
        pass
    try:
        reverie.tick()
        reverie.roam_tick()
    except Exception:  # noqa: BLE001
        pass
    if _is_running():
        global _immune_until  # noqa: PLW0603
        _immune_until = _now() + SELF_IMMUNE_AFTER
    try:
        _update_leaving()
        _update_chain()
        warp.tick()
        warp.guard_tick(_is_running() or _stage != "idle")
    except Exception:  # noqa: BLE001
        pass
    try:
        perks.tick()  # bonus hits, dealt outside the damage that earned them
    except Exception:  # noqa: BLE001
        pass
    try:
        _update_icon()
    except Exception:  # noqa: BLE001
        pass
    if not _is_running():
        blackbox.hang_disarm()
        return
    blackbox.hang_arm()
    try:
        _advance(obj)
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] failed mid-sequence:\n" + traceback.format_exc())
        _finish()
    if not _is_running():
        blackbox.hang_disarm()


def _on_start_action_skill(obj: UObject, *_: Any) -> Any:
    if not _is_samuel(obj):
        return None
    try:
        try_activate(obj)
    except Exception:  # noqa: BLE001
        logging.error("[Fan the Hammer] failed to start:\n" + traceback.format_exc())
        _finish()
    # Samuel never runs the Commando's turret.
    return Block


# THE WHITE-OUT (pinned down 2026-12-03 from the clips: every one was a Second Wind out of
# Fight For Your Life during Reverie). Being downed lays a grey screen over the view, and the
# revive clears it with its own screen effects (the downed fade, the re-rez flash), which are
# particles running on game time. In Reverie's slow-mo they held the screen white for a second
# or more. So a revive while Reverie runs takes them off at once, and keeps them off a moment.
INPUT_KEY = "WillowGame.WillowUIInteraction:InputKey"  # every key and button press, controller included
REVIVE_FUNCTIONS = (
    "WillowGame.WillowPlayerPawn:GoFromInjuredToHealthy",
    "WillowGame.WillowPlayerPawn:GoFromInjuredToHealthyClient",
)
REVIVE_SCREENS = ("Re_Rez", "DownState", "Injured", "Desat")
REVIVE_CLEAR_TIME = 2.5  # real seconds the revive's screen effects are kept off
_revive_clear_until = 0.0


def _clear_revive_screen(pc: UObject) -> None:
    try:
        pc.ClearInjuredScreenFadeParticle()
    except Exception:  # noqa: BLE001
        pass
    try:
        for record in list(pc.ScreenParticleRecords):
            template = record.Template
            name = template.Name if template is not None else ""
            if str(record.Tag) == "InjuredScreenFade" or any(w in name for w in REVIVE_SCREENS):
                blackbox.note(f"hide screen particle {name} {record.Tag}")
                pc.HideScreenParticle(template, record.Tag, False)
                _count("revive screens cleared")
    except Exception:  # noqa: BLE001
        pass


def _on_revived(obj: UObject, *_: Any) -> None:
    global _revive_clear_until  # noqa: PLW0603
    try:
        pc = get_pc()
        if pc is None or obj is not pc.Pawn or not (_is_running() or _time_slowed):
            return
        _revive_clear_until = _now() + REVIVE_CLEAR_TIME
        blackbox.note("revived during Reverie: clearing the revive screens")
        _clear_revive_screen(pc)
        logging.info("[Fan the Hammer] revived during Reverie: the revive's screen effects taken off")
    except Exception:  # noqa: BLE001
        pass


def enable() -> None:
    disable()
    for name in REVIVE_FUNCTIONS:
        add_hook(name, Type.POST, HOOK_ID, _on_revived)
    add_hook(INPUT_KEY, Type.PRE, HOOK_ID, _on_input_key)
    add_hook(
        "WillowGame.WillowPlayerController:PlayerTick", Type.PRE, HOOK_ID, _on_player_tick,
    )
    add_hook(
        "WillowGame.WillowPlayerController:StartActionSkill",
        Type.PRE,
        HOOK_ID,
        _on_start_action_skill,
    )
    for name in AIM_FUNCTIONS:
        add_hook(name, Type.PRE, HOOK_ID, _on_adjusted_aim)
    for name in ORIGIN_FUNCTIONS:
        add_hook(name, Type.PRE, HOOK_ID, _on_shot_origin)
    add_hook(ADD_PROJECTILE, Type.PRE, HOOK_ID, _on_add_projectile)
    for name in OWN_GUN_EFFECTS:
        add_hook(name, Type.PRE, HOOK_ID, _on_own_gun_effect)
    for name in SHOT_SOUNDS:
        add_hook(name, Type.PRE, HOOK_ID, _on_shot_sound)
    add_hook(POST_RENDER, Type.POST, HOOK_ID, _on_post_render)
    for name in SELF_DAMAGE_FUNCTIONS:
        add_hook(name, Type.PRE, HOOK_ID, _on_self_damage)
    from . import perks  # noqa: PLC0415

    perks.enable()


def disable() -> None:
    for name in (
        "WillowGame.WillowPlayerController:PlayerTick",
        "WillowGame.WillowPlayerController:StartActionSkill",
        *AIM_FUNCTIONS,
        *ORIGIN_FUNCTIONS,
        ADD_PROJECTILE,
        *OWN_GUN_EFFECTS,
        *SHOT_SOUNDS,
        *SELF_DAMAGE_FUNCTIONS,
    ):
        remove_hook(name, Type.PRE, HOOK_ID)
    remove_hook(POST_RENDER, Type.POST, HOOK_ID)
    for name in REVIVE_FUNCTIONS:
        remove_hook(name, Type.POST, HOOK_ID)
    remove_hook(INPUT_KEY, Type.PRE, HOOK_ID)
    from . import perks  # noqa: PLC0415

    perks.disable()
    _finish()
