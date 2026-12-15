"""
Reverie: the daydream Samuel is sinking into. In quiet moments the game paints a scene into
the shot he's looking at: composed, lit, focused, and then gone, so he's never sure it
happened.

Each scene reads the composition in front of him and paints a moment that suits it. The
first: THE FIGURE AT THE VANISHING POINT (after Vertigo and The Third Man). Down a long
street or corridor, where its lines meet, another Samuel stands with his back turned. The
focus racks to him and the world goes soft and warm. He turns his head toward you, as if he
heard you, turns away, and is gone.

The figure is one of Samuel's own clone bodies (always loaded, fully under our control);
other characters come later, where they're loaded.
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

# Finding the shot: rays fanned round the centre of the view, looking for the longest clear
# line with ground at its end.
LOOK_RAYS = 24
# The corner of the eye: the figure goes near the edge of the frame, never the middle.
EDGE_BAND = (22.0, 38.0)  # degrees off the centre of the view, either side
LOOK_TILT = 3.0  # degrees up and down
LOOK_RANGE = 9000.0
NEAREST = 1500.0  # the end of the line has to be at least this far away
STAND_BACK = 0.94  # the figure stands this far along the line, short of where it ends

# He only appears when Samuel can't see it happen: the spot is outside the view, or the view
# is turning fast. He's gone the moment Samuel looks straight at him.
REVEAL_TURN = 70.0  # degrees a second of turning that hides him popping in
REVEAL_WAIT = 20.0  # seconds to wait for such a moment before giving up
LOOKED_AT = 9.0  # degrees from the crosshair that counts as looking straight at him
HALF_VIEW = 46.0  # degrees: outside this, a spot is out of view
# The beats, in real seconds from when he's revealed.
APPEAR = 0.0
TURN_TO = 1.6  # he starts to turn his head toward Samuel
HOLD = 2.4  # ... holds the look
TURN_AWAY = 3.0  # ... turns away
GONE = 3.8  # ... and is gone, the next moment it can't be seen
LINGER_MAX = 8.0  # ... or this much later regardless
LOOK_ANGLE = 55.0  # degrees he turns toward Samuel at the most
LENS_IN = 0.8  # seconds for the focus and colour to come in
LENS_OUT = 1.4  # ... and to drift back after

# The lens: off. Focus and colour were too much: the scenes have to be subtle.
LENS = False
# (When on: focus on the figure, everything else soft, a warm haze.)
FOCUS_BAND = 220.0
BLUR = 0.75
WARM = (1.06, 1.0, 0.86)  # mid-tones: a summer haze
DRAIN = 0.12  # a touch of the colour gone

_scene: dict[str, Any] = {}


def _fth() -> Any:
    return sys.modules["seventh_slot.fan_the_hammer"]


def _the_shot(pc: Any) -> tuple[tuple[float, float, float], float, float] | None:
    """The end of the longest clear line in view: (where to stand, how far, which way it runs)."""
    fth = _fth()
    eye = fth._view_location(pc)
    rot = pc.Rotation
    yaw0, pitch0 = rot.Yaw * math.pi / 32768, rot.Pitch * math.pi / 32768
    best = None
    for k in range(LOOK_RAYS):
        # Either edge of the frame, spread by golden steps.
        side = 1.0 if k % 2 else -1.0
        share = (k * 0.6180339887) % 1.0
        off = EDGE_BAND[0] + (EDGE_BAND[1] - EDGE_BAND[0]) * share
        yaw = yaw0 + side * math.radians(off)
        pitch = min(pitch0, 0.05) + math.radians(LOOK_TILT) * math.sin(k * 2.399)
        aim = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
        end = tuple(eye[i] + aim[i] * LOOK_RANGE for i in range(3))
        try:
            hit, where = fth._ray(pc, eye, end)
        except Exception:  # noqa: BLE001
            continue
        reach = math.dist(eye, where) if hit is not None else LOOK_RANGE
        if reach < NEAREST or (best is not None and reach <= best[1]):
            continue
        spot = tuple(eye[i] + aim[i] * reach * STAND_BACK for i in range(3))
        ground = fth._ground_under(pc, (spot[0], spot[1], spot[2] + 200.0))
        if ground is None:
            continue
        best = ((spot[0], spot[1], ground + fth.PLAYER_HALF_HEIGHT + 2.0), reach * STAND_BACK, yaw)
    return best


def _lens(strength: float, focus: float) -> None:
    """The scene's look, `strength` from 0 to 1."""
    warp = sys.modules["seventh_slot.warp"]
    settings = warp._pp()  # instant blends, or a jump whites out
    s = max(0.0, min(1.0, strength))
    for name, value in (
        ("bOverride_EnableDOF", True), ("bEnableDOF", True),
        ("bOverride_DOF_FocusType", True), ("DOF_FocusType", 0),
        ("bOverride_DOF_FocusDistance", True), ("DOF_FocusDistance", focus),
        ("bOverride_DOF_FocusInnerRadius", True), ("DOF_FocusInnerRadius", FOCUS_BAND),
        ("bOverride_DOF_FalloffExponent", True), ("DOF_FalloffExponent", 1.0),
        ("bOverride_DOF_BlurKernelSize", True), ("DOF_BlurKernelSize", 12.0),
        ("bOverride_DOF_MaxNearBlurAmount", True), ("DOF_MaxNearBlurAmount", BLUR * s),
        ("bOverride_DOF_MaxFarBlurAmount", True), ("DOF_MaxFarBlurAmount", BLUR * s),
        ("bOverride_DOF_MinBlurAmount", True), ("DOF_MinBlurAmount", 0.0),
        ("bOverride_Scene_MidTones", True),
        ("Scene_MidTones", unrealsdk.make_struct(
            "Vector", X=1 + (WARM[0] - 1) * s, Y=1 + (WARM[1] - 1) * s, Z=1 + (WARM[2] - 1) * s)),
        ("bOverride_Scene_Desaturation", True), ("Scene_Desaturation", DRAIN * s),
    ):
        try:
            setattr(settings, name, value)
        except Exception:  # noqa: BLE001
            pass
    try:
        warp._local_player().OverridePostProcessSettings(settings, 0.0)
    except Exception:  # noqa: BLE001
        pass


def _wanted() -> bool:
    """The player's Hallucinations setting."""
    try:
        from . import settings  # noqa: PLC0415

        return settings.hallucinations()
    except Exception:  # noqa: BLE001
        return True


def play(pc: Any | None = None) -> bool:
    from . import blackbox  # noqa: PLC0415

    blackbox.note("hallucination scene starting")
    """Paints the scene into the current shot, if the shot allows it. True if it did."""
    pc = pc or get_pc()
    fth = _fth()
    if not ENABLED or not _wanted() or _scene or pc is None or pc.Pawn is None or fth._is_running():
        return False
    shot = _the_shot(pc)
    if shot is None:
        logging.info("[Reverie] no long line in view for the vanishing point")
        return False
    stand, distance, line_yaw = shot
    in_use = {c._get_address() for c in fth._clones}
    idle = [c for c in fth._idle_clones(pc) if c._get_address() not in in_use]
    pawn = fth.samuel_body(pc)
    if pawn is None:
        return False
    try:
        if idle:
            body = idle[0]
        else:
            body = pawn.Spawn(pawn.Class, None, "None", pawn.Location, pawn.Rotation, pawn.ObjectArchetype, True)
            if body is None:
                return False
        away = line_yaw  # back to Samuel: facing down the line, away from him
        fth._place(body, fth._vec(stand), unrealsdk.make_struct(
            "Rotator", Pitch=0, Yaw=int(away * 32768 / math.pi) & 0xFFFF, Roll=0))
        fth.glitch.settle(body, visible=True)
        fth._set_aim(body, away, 0.0)
        try:
            if body.Weapon is not None:
                body.Weapon.SetHidden(True)
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        logging.error("[Reverie] couldn't stage the figure")
        return False
    body.SetHidden(True)  # not yet: he appears when it can't be seen happening
    _scene.update(
        body=WeakPointer(body), started=0.0, armed=time.perf_counter(), distance=distance, away=away,
        toward=math.atan2(pawn.Location.Y - stand[1], pawn.Location.X - stand[0]),
        spot=stand, last_yaw=pc.Rotation.Yaw, last_time=time.perf_counter(),
    )
    logging.info(f"[Reverie] the figure at the vanishing point, {distance / 100:.0f} m down the line")
    return True


def _turn(away: float, toward: float, share: float) -> float:
    """A heading turned `share` of the way from `away` toward `toward`, capped at LOOK_ANGLE."""
    delta = (toward - away + math.pi) % math.tau - math.pi
    limit = math.radians(LOOK_ANGLE)
    return away + max(-limit, min(limit, delta)) * share


def _angle_off_view(pc: Any, spot: tuple[float, float, float]) -> float:
    """Degrees between the centre of the view and a spot."""
    fth = _fth()
    eye = fth._view_location(pc)
    ahead = fth._view_direction(pc)
    to = [spot[i] + (60.0 if i == 2 else 0.0) - eye[i] for i in range(3)]
    span = math.sqrt(sum(c * c for c in to)) or 1.0
    dot = sum(ahead[i] * to[i] / span for i in range(3))
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))


def tick() -> None:
    """Every frame: waits for an unseen moment, plays the scene's beats, then puts everything back."""
    if not _scene:
        return
    fth = _fth()
    body = _scene["body"]()
    pc = get_pc()
    now = time.perf_counter()
    if body is None or pc is None or fth._is_running():
        _end()
        return
    off = _angle_off_view(pc, _scene["spot"])
    turned = abs(((pc.Rotation.Yaw - _scene["last_yaw"] + 32768) % 65536) - 32768) * 180 / 32768
    rate = turned / max(1e-3, now - _scene["last_time"])
    _scene["last_yaw"], _scene["last_time"] = pc.Rotation.Yaw, now
    unseen = off > HALF_VIEW or rate > REVEAL_TURN  # a moment Samuel can't see a change in
    if not _scene["started"]:
        # Waiting to appear: while the spot is out of view, or the view is turning fast.
        if unseen:
            body.SetHidden(False)
            _scene["started"] = now
            logging.info(f"[Reverie] he's there ({'out of view' if off > HALF_VIEW else 'while turning'})")
        elif now - _scene["armed"] > REVEAL_WAIT:
            _end()
        return
    # Looked straight at: gone, that instant.
    if off < LOOKED_AT:
        logging.info("[Reverie] looked at: gone")
        _end()
        return
    age = now - _scene["started"]
    # The lens comes in, holds, and drifts back out after he's gone.
    if LENS and age < GONE:
        _lens(min(1.0, age / LENS_IN), _scene["distance"])
    # His head: away, then toward Samuel, then away again.
    if age < TURN_TO:
        share = 0.0
    elif age < HOLD:
        share = min(1.0, (age - TURN_TO) / (HOLD - TURN_TO) * 1.6)
    elif age < TURN_AWAY:
        share = 1.0
    else:
        share = max(0.0, 1.0 - (age - TURN_AWAY) / 0.35)
    try:
        fth._set_aim(body, _turn(_scene["away"], _scene["toward"], share), 0.0)
    except Exception:  # noqa: BLE001
        pass
    # His time's up: he goes the next moment it can't be seen, or after a long hold anyway.
    if age >= GONE and (unseen or age >= GONE + LINGER_MAX):
        _end()


def _end() -> None:
    body = _scene.get("body")
    body = body() if body is not None else None
    if body is not None:
        try:
            body.SetHidden(True)
        except Exception:  # noqa: BLE001
            pass
    _scene.clear()
    if not LENS:
        return
    try:
        sys.modules["seventh_slot.warp"].let_go(LENS_OUT)
    except Exception:  # noqa: BLE001
        pass


# ----------------------------------------------------------------------------------------
# Roaming: the scene finds its own moments as Samuel walks about, out of combat.
#
# Nothing is ever placed, moved or removed where he can see it. Every second or so the game
# predicts where his eyes will be in a moment (golden steps ahead along how he's moving), and
# looks from there for a spot he'll be able to see then but can't see now: round a corner,
# past a doorway, beyond a crest. The figure is put there straight away, really standing
# there, and his own movement reveals it. It's taken away only when it's out of sight again,
# or the instant he looks straight at it.

AMBIENT = True
CHECK = 0.8  # seconds between looks for a spot
AHEAD = (1.0, 1.618, 2.618)  # seconds ahead to predict where he'll be looking from
STILL_STEP = 220.0  # if he's standing still, assume he's about to step this far forward
SPOT_RAYS = 8  # rays per look; looks are spread over time so no frame does much
SPOT_SPREAD = 32.0  # degrees either side of where he's heading
SPOT_RANGE = (1800.0, 5500.0)  # how far from his future eye the figure stands
NOT_NEAR = 1400.0  # never closer than this to where he is now
QUIET_RANGE = 3500.0  # no living enemy within this: out of combat
REVEALED_STAY = 9.0  # seconds he stays after being seen, before slipping away unseen
UNSEEN_GIVE_UP = 14.0  # seconds placed but never seen before he's quietly taken away

_roam: dict[str, Any] = {}
_next_check = 0.0
_last_scene = -1e9


def _sees(pc: Any, eye: tuple[float, float, float], spot: tuple[float, float, float]) -> bool:
    """Whether there's a clear line from an eye to the figure's chest at a spot."""
    fth = _fth()
    chest = (spot[0], spot[1], spot[2] + 40.0)
    try:
        hit, where = fth._ray(pc, eye, chest)
    except Exception:  # noqa: BLE001
        return False
    return hit is None or "Pawn" in hit or math.dist(eye, where) >= math.dist(eye, chest) - 60.0


def _quiet(pc: Any) -> bool:
    """Out of combat: no living enemy nearby, and the skill isn't running."""
    fth = _fth()
    if fth._is_running():
        return False
    me = pc.Pawn.Location
    pawn = pc.WorldInfo.PawnList
    guard = 0
    while pawn is not None and guard < 400:
        guard += 1
        other, pawn = pawn, pawn.NextPawn
        if "Player" in other.Class.Name or not fth._is_valid_target(pc, other):
            continue
        if math.dist((me.X, me.Y, me.Z), (other.Location.X, other.Location.Y, other.Location.Z)) < QUIET_RANGE:
            return False
    return True


_ahead_turn = 0


def _future_spot(pc: Any, one: bool = False, rng: tuple[float, float] | None = None) -> tuple[tuple[float, float, float], float] | None:
    """A spot hidden from him now but in view from where he's about to be: (spot, facing)."""
    fth = _fth()
    rng = rng or SPOT_RANGE
    eye = fth._view_location(pc)
    pawn = pc.Pawn
    vel = pawn.Velocity
    speed = math.hypot(vel.X, vel.Y)
    look = fth._view_direction(pc)
    heading = math.atan2(vel.Y, vel.X) if speed > 60.0 else math.atan2(look[1], look[0])
    global _ahead_turn  # noqa: PLW0603
    aheads = AHEAD
    if one:
        _ahead_turn = (_ahead_turn + 1) % len(AHEAD)
        aheads = (AHEAD[_ahead_turn],)
    for ahead in aheads:
        if speed > 60.0:
            future = (eye[0] + vel.X * ahead, eye[1] + vel.Y * ahead, eye[2])
        else:
            future = (eye[0] + math.cos(heading) * STILL_STEP * ahead, eye[1] + math.sin(heading) * STILL_STEP * ahead, eye[2])
        # Don't predict through a wall.
        if not _sees(pc, eye, (future[0], future[1], future[2] - 40.0)):
            continue
        for k in range(SPOT_RAYS):
            side = 1.0 if k % 2 else -1.0
            off = math.radians(SPOT_SPREAD) * ((k * 0.6180339887) % 1.0) * side
            yaw = heading + off
            pitch = math.radians(-2.0 + 3.0 * math.sin(k * 2.399))
            aim = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
            end = tuple(future[i] + aim[i] * rng[1] for i in range(3))
            try:
                hit, where = fth._ray(pc, future, end)
            except Exception:  # noqa: BLE001
                continue
            reach = math.dist(future, where) if hit is not None else rng[1]
            reach = min(reach - 90.0, rng[1] * random.uniform(0.6, 1.0))
            if reach < rng[0]:
                continue
            guess = tuple(future[i] + aim[i] * reach for i in range(3))
            ground = fth._ground_under(pc, (guess[0], guess[1], guess[2] + 200.0))
            if ground is None:
                continue
            spot = (guess[0], guess[1], ground + fth.PLAYER_HALF_HEIGHT + 2.0)
            me = pawn.Location
            if math.dist(spot, (me.X, me.Y, me.Z)) < NOT_NEAR:
                continue
            if _sees(pc, eye, spot) or not _sees(pc, future, spot):
                continue  # visible already, or still won't be
            return spot, yaw
    return None


def _take_body(pc: Any) -> Any:
    fth = _fth()
    in_use = {c._get_address() for c in fth._clones}
    idle = [c for c in fth._idle_clones(pc) if c._get_address() not in in_use]
    if idle:
        try:
            idle[0].Mesh.SetHidden(False)
        except Exception:  # noqa: BLE001
            pass
        return idle[0]
    pawn = fth.samuel_body(pc)
    if pawn is None:
        return None  # in a vehicle: never copy the car
    return pawn.Spawn(pawn.Class, None, "None", pawn.Location, pawn.Rotation, pawn.ObjectArchetype, True)


def roam_tick() -> None:
    """Every frame: looks ahead for a moment, places him, and takes him away unseen."""
    global _next_check, _last_scene  # noqa: PLW0603
    if not (ENABLED and AMBIENT and _wanted()):
        return
    pc = get_pc()
    if pc is None or pc.Pawn is None:
        return
    fth = _fth()
    if fth.in_vehicle(pc):
        # No scenes from the road: put away anything showing and wait till he's on foot.
        if _glimpse:
            _glimpse_end()
        if _tab:
            _tab_end()
        if _roam:
            _roam_end()
        return
    now = time.perf_counter()
    if _glimpse:
        _glimpse_tick()
        return
    if _tab:
        _tab_tick()
        return
    if _roam:
        body = _roam["body"]()
        if body is None or fth._is_running():
            _roam_end()
            return
        eye = fth._view_location(pc)
        off = _angle_off_view(pc, _roam["spot"])
        visible = off < HALF_VIEW and _sees(pc, eye, _roam["spot"])
        if visible and off < LOOKED_AT:
            logging.info("[Reverie] looked straight at: gone")
            _roam_end()
            return
        if visible and not _roam["seen"]:
            _roam["seen"] = now
            logging.info(f"[Reverie] seen, {math.dist(eye, _roam['spot']) / 100:.0f} m away")
        if not visible:
            seen = _roam["seen"]
            if (seen and now - seen > 1.5) or (not seen and now - _roam["placed"] > UNSEEN_GIVE_UP):
                _roam_end()
                return
            if seen and now - seen > REVEALED_STAY:
                _roam_end()
                return
        return
    if now < _next_check or now - _last_scene < _every():
        return
    _next_check = now + CHECK
    try:
        if sweep_strays(pc):
            logging.info("[Reverie] put away a stray clone")
        if not _quiet(pc):
            return
        scene = random.choice(_scene_choices())
        if scene == "glimpse":
            if _glimpse_start(pc):
                _last_scene = now
            return
        if _tab_start(pc, scene):
            _last_scene = now
        return
        found = _future_spot(pc)
        if found is None:
            return
        spot, yaw = found
        body = _take_body(pc)
        if body is None:
            return
        fth._place(body, fth._vec(spot), unrealsdk.make_struct(
            "Rotator", Pitch=0, Yaw=int(yaw * 32768 / math.pi) & 0xFFFF, Roll=0))
        fth.glitch.settle(body, visible=True)
        fth._set_aim(body, yaw, 0.0)
        try:
            if body.Weapon is not None:
                body.Weapon.SetHidden(True)
        except Exception:  # noqa: BLE001
            pass
        _roam.update(body=WeakPointer(body), spot=spot, placed=now, seen=0.0)
        _last_scene = now
        logging.info("[Reverie] placed out of sight, ahead of where he's heading")
    except Exception:  # noqa: BLE001
        logging.error("[Reverie] roaming failed")


def _roam_end() -> None:
    body = _roam.get("body")
    body = body() if body is not None else None
    if body is not None:
        _put_away(body)
    _roam.clear()


# ----------------------------------------------------------------------------------------
# The glimpse: someone from his life, already walking out of the shot as he comes upon it.
# A spot is found that he can't see now but will in a moment (as for the other Samuel), and
# from it a way out: a direction that takes her out of his coming line of sight within a few
# steps, behind a corner or past a doorway. She's placed there already walking, so by the time
# he rounds the corner he catches her mid-stride, leaving. Once she's out of sight, she's gone.
#
# The figure is a borrowed model on a spawned actor, using that character's own animation tree
# (the engine sets it up; building animation nodes by hand crashed the game). Moving the actor
# itself is refused, so its mesh piece is moved instead, and the actor is kept and reused.

_OLD_SCENES = ("glimpse",)  # which roaming scenes run: "self" (the other Samuel), "glimpse"
_OLD_CAST = ("Moxxi",)  # who can be glimpsed, by model name, if loaded here
WALK_SPEED = 150.0  # unreal units a second, near enough a walk
EXIT_RANGE = (120.0, 700.0)  # how far she walks before she's out of his coming view
EXIT_STEP = 45.0
EXIT_DIRECTIONS = 6
GLIMPSE_MAX = 9.0  # seconds she's out at the most

_glimpse: dict[str, Any] = {}
_actors: dict[str, WeakPointer] = {}  # model name -> the kept actor wearing it


def _cast_member(pc: Any) -> Any:
    """A loaded character from the cast to borrow: their pawn, or None."""
    pawn = pc.WorldInfo.PawnList
    found = []
    guard = 0
    # Capped like every other walk of the list: while an area streams in, the list can loop
    # back on itself, and an uncapped walk then never ends and the game freezes.
    while pawn is not None and guard < 400:
        guard += 1
        mesh = pawn.Mesh
        if mesh is not None and mesh.SkeletalMesh is not None and "Player" not in pawn.Class.Name:
            if any(name.lower() in mesh.SkeletalMesh.Name.lower() for name in GLIMPSE_CAST):
                found.append(pawn)
        pawn = pawn.NextPawn
    return random.choice(found) if found else None


def _actor_for(pc: Any, source: Any, slot: int = 0) -> Any:
    """The kept actor wearing a character's model, made the first time."""
    key = f"{source.Mesh.SkeletalMesh.Name}#{slot}#anim"
    pointer = _actors.get(key)
    actor = pointer() if pointer is not None else None
    if actor is not None and not actor.bDeleteMe:
        return actor
    kind = unrealsdk.find_class("SkeletalMeshActorSpawnable")
    actor = pc.Spawn(kind, pc, "SJGlimpse", pc.Pawn.Location, pc.Rotation, None, True)
    if actor is None:
        return None
    part = actor.SkeletalMeshComponent
    part.SetSkeletalMesh(source.Mesh.SkeletalMesh, False)
    for i in range(source.Mesh.GetNumElements()):
        try:
            part.SetMaterial(i, source.Mesh.GetMaterial(i))
        except Exception:  # noqa: BLE001
            pass
    part.AnimSets = list(source.Mesh.AnimSets)
    # No animation tree: a character's tree is driven by its brain and movement, which a prop
    # hasn't got, so it fell back to the T-pose. The actor's own single-animation player is
    # used instead (see _animate).
    part.AbsoluteTranslation = True
    part.AbsoluteRotation = True
    try:
        part.ForcedLodModel = 1  # always the full-detail model (it was picking a cheap one)
    except Exception:  # noqa: BLE001
        pass
    actor.SetHidden(True)
    part.SetHidden(True)
    _actors[key] = WeakPointer(actor)
    return actor


# Animation names to look for in a character's own sets, best first. Anything aiming, crouched,
# hurt or turning is skipped.
IDLE_WORDS = ("idle_relaxed", "idle_relax", "relaxed", "idle_stand", "idle")
WALK_WORDS = ("walk_f", "walk_fwd", "walkfwd", "walk_forward", "walk")
SKIP_WORDS = ("aim", "crouch", "injur", "hurt", "turn", "_l", "_r", "left", "right", "back", "bwd",
              "fire", "reload", "hit", "death", "dead", "ads", "melee", "jump", "fall", "land")
# Deep in the Reverie a figure may stand in the bind pose instead: the mannequin under the
# person. From this depth, this often.
TPOSE_FROM = 0.786
TPOSE_CHANCE = 0.382
_anim_names: dict[str, tuple[str | None, str | None]] = {}


def _pick_anims(part: Any) -> tuple[str | None, str | None]:
    """The best idle and walk animations in a mesh's sets: (idle, walk)."""
    key = part.SkeletalMesh.Name if part.SkeletalMesh is not None else ""
    if key in _anim_names:
        return _anim_names[key]
    names = []
    for aset in part.AnimSets:
        if aset is None:
            continue
        for seq in aset.Sequences:
            if seq is not None:
                names.append(str(seq.SequenceName))

    def best(words: tuple[str, ...]) -> str | None:
        for word in words:
            fits = [n for n in names if word in n.lower()
                    and not any(s in n.lower().replace(word, "") for s in SKIP_WORDS)]
            if fits:
                return min(fits, key=len)
        return None

    picked = (best(IDLE_WORDS), best(WALK_WORDS))
    _anim_names[key] = picked
    logging.info(f"[Reverie] {key}: idle {picked[0]}, walk {picked[1]}")
    return picked


def _animate(actor: Any, walking: bool, tpose: bool = False) -> None:
    """Plays a figure's own idle or walk on loop, or leaves it in the bind pose."""
    part = actor.SkeletalMeshComponent
    node = part.Animations
    if node is None or not hasattr(node, "SetAnim"):
        return
    if tpose:
        node.StopAnim()
        node.SetAnim("None")
        return
    idle, walk = _pick_anims(part)
    name = (walk or idle) if walking else (idle or walk)
    if name is None:
        return
    if str(node.AnimSeqName) != name or not node.bPlaying:
        node.SetAnim(name)
        node.PlayAnim(True, 1.0, random.uniform(0.0, 1.0) if not walking else 0.0)


def _way_out(pc: Any, future: tuple[float, float, float], spot: tuple[float, float, float]) -> tuple[float, float] | None:
    """A walking direction that takes her out of view from `future` soon: (heading, distance)."""
    fth = _fth()
    line = math.atan2(spot[1] - future[1], spot[0] - future[0])
    best = None
    for k in range(EXIT_DIRECTIONS):
        # Mostly across his view, either way, by golden steps.
        side = 1.0 if k % 2 else -1.0
        heading = line + side * math.radians(55.0 + 70.0 * ((k * 0.6180339887) % 1.0))
        travelled = 0.0
        last = spot
        while travelled < EXIT_RANGE[1]:
            travelled += EXIT_STEP
            point = (spot[0] + math.cos(heading) * travelled, spot[1] + math.sin(heading) * travelled, spot[2])
            ground = fth._ground_under(pc, (point[0], point[1], point[2] + 60.0))
            if ground is None or abs(ground + fth.PLAYER_HALF_HEIGHT - spot[2]) > 60.0:
                break  # a drop or a step too big: no walking that way
            # The way has to be clear at her chest and knees: she walks past things, not into them.
            blocked = False
            for lift in (40.0, -45.0):
                a = (last[0], last[1], last[2] + lift)
                b = (point[0] + math.cos(heading) * 40.0, point[1] + math.sin(heading) * 40.0, point[2] + lift)
                hit, _where = fth._ray(pc, a, b)
                if hit is not None and "Pawn" not in hit:
                    blocked = True
            if blocked:
                break
            last = point
            if not _sees(pc, future, (point[0], point[1], ground + fth.PLAYER_HALF_HEIGHT)):
                if travelled >= EXIT_RANGE[0]:
                    return (heading, travelled)
                break
    return best


SCREEN_EDGE = 62.0  # degrees off the crosshair still on screen (with a margin)
HIDE_HOLD = 0.35  # seconds she must stay fully hidden before she's taken away


def _glimpse_hidden(pc: Any, eye: tuple[float, float, float], where: tuple[float, float, float]) -> bool:
    """True only when no part of her could be on screen: off the edge, or head to feet behind cover."""
    if _angle_off_view(pc, where) > SCREEN_EDGE:
        return True
    for lift in (35.0, -10.0, -70.0):  # head, chest, legs (_sees adds 40)
        if _sees(pc, eye, (where[0], where[1], where[2] + lift)):
            return False
    return True


def _glimpse_start(pc: Any) -> bool:
    fth = _fth()
    source = _cast_member(pc)
    if source is None:
        return False
    eye = fth._view_location(pc)
    found = _future_spot(pc, one=True)
    if found is None:
        return False
    spot, _yaw = found
    if not _glimpse_hidden(pc, eye, spot):
        return False
    # Where he'll be looking from when he sees her: the nearer of the predictions that can.
    vel = pc.Pawn.Velocity
    future = (eye[0] + vel.X * 1.618, eye[1] + vel.Y * 1.618, eye[2])
    way = _way_out(pc, future, spot)
    if way is None:
        return False
    heading, distance = way
    actor = _actor_for(pc, source)
    if actor is None:
        return False
    feet = spot[2] - fth.PLAYER_HALF_HEIGHT
    _glimpse.update(actor=WeakPointer(actor), start=(spot[0], spot[1], feet), heading=heading,
                    exit=distance, began=time.perf_counter(), seen=0.0, out=False)
    _glimpse_pose(actor, 0.0)
    _animate(actor, walking=True)
    actor.SetHidden(False)
    actor.SkeletalMeshComponent.SetHidden(False)
    logging.info(f"[Reverie] a glimpse of {source.Mesh.SkeletalMesh.Name}: walking out of sight in {distance / 100:.1f} m")
    return True


def _glimpse_pose(actor: Any, walked: float) -> tuple[float, float, float]:
    fth = _fth()
    start, heading = _glimpse["start"], _glimpse["heading"]
    x = start[0] + math.cos(heading) * walked
    y = start[1] + math.sin(heading) * walked
    pc = get_pc()
    ground = fth._ground_under(pc, (x, y, start[2] + fth.PLAYER_HALF_HEIGHT + 60.0)) if pc is not None else None
    z = ground if ground is not None else start[2]
    part = actor.SkeletalMeshComponent
    part.SetTranslation(unrealsdk.make_struct("Vector", X=x, Y=y, Z=z))
    part.SetRotation(unrealsdk.make_struct("Rotator", Pitch=0, Yaw=int(heading * 32768 / math.pi) & 0xFFFF, Roll=0))
    actor.Velocity = unrealsdk.make_struct("Vector", X=math.cos(heading) * WALK_SPEED, Y=math.sin(heading) * WALK_SPEED, Z=0.0)
    return (x, y, z + fth.PLAYER_HALF_HEIGHT)


def _glimpse_tick() -> None:
    actor = _glimpse["actor"]()
    pc = get_pc()
    if actor is None or pc is None or _fth()._is_running():
        _glimpse_end()
        return
    now = time.perf_counter()
    walked = (now - _glimpse["began"]) * WALK_SPEED
    where = _glimpse_pose(actor, walked)
    eye = _fth()._view_location(pc)
    hidden = _glimpse_hidden(pc, eye, where)
    if not hidden:
        _glimpse["hid"] = 0.0
        if not _glimpse["seen"]:
            _glimpse["seen"] = now
            logging.info("[Reverie] glimpsed")
        return  # never taken away while any of her might be on screen
    if not _glimpse.get("hid"):
        _glimpse["hid"] = now
    if now - _glimpse["hid"] < HIDE_HOLD:
        return
    # Fully out of sight for a moment: gone, once seen, past her way out, or out too long.
    if _glimpse["seen"] or walked > _glimpse["exit"] + 200.0 or now - _glimpse["began"] > GLIMPSE_MAX:
        logging.info("[Reverie] gone, out of sight")
        _glimpse_end()


def _glimpse_end() -> None:
    actor = _glimpse.get("actor")
    actor = actor() if actor is not None else None
    if actor is not None:
        try:
            actor.SetHidden(True)
            actor.SkeletalMeshComponent.SetHidden(True)
        except Exception:  # noqa: BLE001
            pass
    _glimpse.clear()


# ----------------------------------------------------------------------------------------
# The tableaux: the other paintings, all on the rules the glimpse taught us. A figure is only
# ever put out or taken away when no part of it could be on screen; after that it simply
# stands or walks in the world, really there, until he's not looking.
#
#   wanderer  (Friedrich)    far off on high ground, back turned, looking out at what he sees
#   piazza    (de Chirico)   a tiny still figure far across an open space, facing him
#   mirage    (Lean)         far out, walking toward him, never getting any closer
#   passing   (Wong Kar-wai) someone close crosses his path, from cover into cover
#   twins     (Kubrick)      two of the same person, side by side, far off, facing him
#   self                     the other Samuel, back turned; the deeper the Reverie, the more
#                            he turns to look

DEPTH = None  # how deep the Reverie is, 0..1; None: Presence sets it (see depth())


def depth() -> float:
    """
    How deep the Reverie is, 0 to 1, from Presence: 0 at its floor, 1 when full. Presence climbs
    in a fight and drains after, so the strange scenes come in the quiet straight after a big one.
    """
    if DEPTH is not None:
        return DEPTH
    from . import delirium  # noqa: PLC0415

    floor = delirium.FLOOR_LOW  # the lowest it can rest, so a higher level also deepens the quiet scenes
    return max(0.0, min(1.0, (delirium.level() - floor) / (1.0 - floor)))


# Seconds between scenes: rare when shallow, often when deep.
EVERY_SHALLOW = 90.0
EVERY_DEEP = 25.0


def _every() -> float:
    return EVERY_SHALLOW + (EVERY_DEEP - EVERY_SHALLOW) * depth()
SCENES = ("glimpse", "wanderer", "piazza", "mirage", "passing", "twins", "self")
SCENE_DEPTHS = {"glimpse": 0.0, "wanderer": 0.0, "self": 0.0, "passing": 0.236,
                "piazza": 0.236, "mirage": 0.382, "twins": 0.618}
GLIMPSE_CAST = ("Moxxi", "Tannis", "Marcus", "Hammerlock", "Zed", "Mordecai", "Brick", "Scooter")
FAR_RANGE = (2600.0, 9000.0)  # how far off the far figures stand
SIDE_ANGLES = (75.0, 150.0)  # degrees off his view where they wait, off screen, for him to turn
FAR_RAYS = 8
FAR_PITCH = (-1.2, 0.8)
PASSING_RANGE = (1100.0, 2400.0)
PASSING_TRIES = 3
TWIN_GAP = 75.0
MIRAGE_WALK = 110.0
TABLEAU_MAX = 25.0  # seconds a scene waits, unseen, before it's quietly taken away
LOOK_AWAY_SCENES = ("self",)  # scenes that vanish when looked straight at
SELF_TURN_FROM = 0.382  # Reverie depth where the other Samuel starts turning to look
SELF_TURN_AFTER = 1.0  # seconds after being seen that he starts to turn
SELF_TURN_TIME = 1.6

_tab: dict[str, Any] = {}


def _scene_choices() -> list[str]:
    deep = depth()
    return [s for s in SCENES if deep >= SCENE_DEPTHS.get(s, 0.0)] or ["glimpse"]


def _off_screen_spots(pc: Any, rng: tuple[float, float]) -> list[tuple[tuple[float, float, float], float, float]]:
    """Spots off screen to the side or behind, with a clear line from his eye: (spot, yaw, height)."""
    fth = _fth()
    eye = fth._view_location(pc)
    look = fth._view_direction(pc)
    base = math.atan2(look[1], look[0])
    feet = pc.Pawn.Location.Z - fth.PLAYER_HALF_HEIGHT
    found = []
    for k in range(FAR_RAYS):
        side = 1.0 if k % 2 else -1.0
        off = math.radians(SIDE_ANGLES[0] + (SIDE_ANGLES[1] - SIDE_ANGLES[0]) * ((k * 0.6180339887) % 1.0))
        yaw = base + side * off + random.uniform(-0.08, 0.08)
        pitch = math.radians(random.uniform(*FAR_PITCH))
        aim = (math.cos(pitch) * math.cos(yaw), math.cos(pitch) * math.sin(yaw), math.sin(pitch))
        end = tuple(eye[i] + aim[i] * rng[1] for i in range(3))
        try:
            hit, where = fth._ray(pc, eye, end)
        except Exception:  # noqa: BLE001
            continue
        reach = math.dist(eye, where) - 90.0 if hit is not None else rng[1]
        reach = min(reach, rng[1] * random.uniform(0.618, 1.0))
        if reach < rng[0]:
            continue
        guess = tuple(eye[i] + aim[i] * reach for i in range(3))
        ground = fth._ground_under(pc, (guess[0], guess[1], guess[2] + 300.0))
        if ground is None:
            continue
        spot = (guess[0], guess[1], ground + fth.PLAYER_HALF_HEIGHT + 2.0)
        if not _sees(pc, eye, spot) or not _glimpse_hidden(pc, eye, spot):
            continue
        found.append((spot, yaw, ground - feet))
    return found


def _walk_to_cover(pc: Any, future: tuple, eye: tuple | None, spot: tuple, heading: float) -> float | None:
    """How far she walks from a spot along a heading before she's hidden from `future` (and `eye`)."""
    fth = _fth()
    travelled = 0.0
    last = spot
    while travelled < EXIT_RANGE[1]:
        travelled += EXIT_STEP
        point = (spot[0] + math.cos(heading) * travelled, spot[1] + math.sin(heading) * travelled, spot[2])
        ground = fth._ground_under(pc, (point[0], point[1], point[2] + 60.0))
        if ground is None or abs(ground + fth.PLAYER_HALF_HEIGHT - spot[2]) > 60.0:
            return None
        for lift in (40.0, -45.0):
            a = (last[0], last[1], last[2] + lift)
            b = (point[0] + math.cos(heading) * 40.0, point[1] + math.sin(heading) * 40.0, point[2] + lift)
            hit, _where = fth._ray(pc, a, b)
            if hit is not None and "Pawn" not in hit:
                return None
        last = point
        here = (point[0], point[1], ground + fth.PLAYER_HALF_HEIGHT)
        if not _sees(pc, future, here) and (eye is None or _glimpse_hidden(pc, eye, here)):
            return travelled if travelled >= 100.0 else None
    return None


def _figure(pc: Any, source: Any, slot: int, spot: tuple, heading: float, speed: float,
            face: float | None, **extra: Any) -> dict[str, Any] | None:
    actor = _actor_for(pc, source, slot)
    if actor is None:
        return None
    feet = spot[2] - _fth().PLAYER_HALF_HEIGHT
    fig = {"actor": WeakPointer(actor), "start": (spot[0], spot[1], feet), "heading": heading,
           "speed": speed, "face": face, "z": feet}
    fig.update(extra)
    return fig


def _tab_start(pc: Any, kind: str) -> bool:
    fth = _fth()
    eye = fth._view_location(pc)
    figs: list[dict[str, Any]] = []
    walk_end = None
    if kind == "self":
        found = _future_spot(pc, one=True)
        if found is None:
            return False
        spot, yaw = found
        if not _glimpse_hidden(pc, eye, spot):
            return False
        body = _take_body(pc)
        if body is None:
            return False
        fth._place(body, fth._vec(spot), unrealsdk.make_struct(
            "Rotator", Pitch=0, Yaw=int(yaw * 32768 / math.pi) & 0xFFFF, Roll=0))
        fth.glitch.settle(body, visible=True)
        fth._set_aim(body, yaw, 0.0)
        try:
            if body.Weapon is not None:
                body.Weapon.SetHidden(True)
        except Exception:  # noqa: BLE001
            pass
        figs.append({"pawn": WeakPointer(body), "spot": spot, "away": yaw})
    else:
        source = _cast_member(pc)
        if source is None:
            return False
        if kind == "passing":
            found = _future_spot(pc, one=True, rng=PASSING_RANGE)
            if found is None:
                return False
            spot, _yaw = found
            if not _glimpse_hidden(pc, eye, spot):
                return False
            vel = pc.Pawn.Velocity
            future = (eye[0] + vel.X * 1.618, eye[1] + vel.Y * 1.618, eye[2])
            line = math.atan2(spot[1] - future[1], spot[0] - future[0])
            for k in range(PASSING_TRIES):
                side = 1.0 if k % 2 else -1.0
                heading = line + side * math.radians(70.0 + 40.0 * ((k * 0.6180339887) % 1.0))
                out = _walk_to_cover(pc, future, None, spot, heading)
                if out is None:
                    continue
                back = _walk_to_cover(pc, future, eye, spot, heading + math.pi)
                if back is None:
                    continue
                start = (spot[0] - math.cos(heading) * back, spot[1] - math.sin(heading) * back, spot[2])
                fig = _figure(pc, source, 0, start, heading, WALK_SPEED, None)
                if fig is not None:
                    figs.append(fig)
                    walk_end = back + out + 150.0
                break
        else:
            spots = _off_screen_spots(pc, FAR_RANGE)
            if not spots:
                # Nowhere open to the sides: somewhere far ahead he'll come upon instead.
                found = _future_spot(pc, one=True, rng=FAR_RANGE)
                if found is None or not _glimpse_hidden(pc, eye, found[0]):
                    return False
                feet = pc.Pawn.Location.Z - fth.PLAYER_HALF_HEIGHT
                spots = [(found[0], found[1], found[0][2] - fth.PLAYER_HALF_HEIGHT - feet)]
            me = pc.Pawn.Location
            if kind == "wanderer":
                spot, yaw, _h = max(spots, key=lambda s: s[2])  # the highest ground on offer
                fig = _figure(pc, source, 0, spot, yaw, 0.0, yaw)  # back to him, looking out
                figs += [fig] if fig else []
            else:
                spot, yaw, _h = max(spots, key=lambda s: math.dist(s[0], (me.X, me.Y, me.Z)))
                toward = yaw + math.pi
                if kind == "piazza":
                    fig = _figure(pc, source, 0, spot, toward, 0.0, toward)
                    figs += [fig] if fig else []
                elif kind == "mirage":
                    hold = math.hypot(spot[0] - me.X, spot[1] - me.Y)
                    fig = _figure(pc, source, 0, spot, toward, MIRAGE_WALK, toward,
                                  hold=hold, dir=(math.cos(yaw), math.sin(yaw)))
                    figs += [fig] if fig else []
                elif kind == "twins":
                    across = yaw + math.pi / 2
                    for slot, side in enumerate((-0.5, 0.5)):
                        x = spot[0] + math.cos(across) * TWIN_GAP * side
                        y = spot[1] + math.sin(across) * TWIN_GAP * side
                        ground = fth._ground_under(pc, (x, y, spot[2] + 200.0))
                        if ground is None:
                            return False
                        fig = _figure(pc, source, slot, (x, y, ground + fth.PLAYER_HALF_HEIGHT + 2.0), toward, 0.0, toward)
                        if fig is None:
                            return False
                        figs.append(fig)
    if not figs:
        return False
    _tab.update(kind=kind, figs=figs, began=time.perf_counter(), seen=0.0, hid=0.0, walk_end=walk_end)
    tpose = depth() >= TPOSE_FROM and random.random() < TPOSE_CHANCE
    for fig in figs:
        _fig_pose(pc, eye, fig, 0.0)
        actor = fig.get("actor")
        actor = actor() if actor is not None else None
        if actor is not None:
            _animate(actor, walking=bool(fig.get("speed")), tpose=tpose and not fig.get("speed"))
            actor.SetHidden(False)
            actor.SkeletalMeshComponent.SetHidden(False)
    who = "Samuel" if kind == "self" else source.Mesh.SkeletalMesh.Name
    logging.info(f"[Reverie] {kind}: {who}, out of sight")
    return True


def _fig_pose(pc: Any, eye: tuple, fig: dict[str, Any], t: float) -> tuple[float, float, float] | None:
    fth = _fth()
    if fig.get("pawn") is not None:
        body = fig["pawn"]()
        if body is None:
            return None
        seen = _tab.get("seen")
        deep = depth()
        if seen and deep > SELF_TURN_FROM:
            spot = fig["spot"]
            toward = math.atan2(eye[1] - spot[1], eye[0] - spot[0])
            share = min(1.0, max(0.0, (time.perf_counter() - seen - SELF_TURN_AFTER) / SELF_TURN_TIME))
            share *= min(1.0, (deep - SELF_TURN_FROM) / (1.0 - SELF_TURN_FROM))
            fth._set_aim(body, _turn(fig["away"], toward, share), 0.0)
        return fig["spot"]
    actor = fig["actor"]()
    if actor is None:
        return None
    start, heading, speed = fig["start"], fig["heading"], fig["speed"]
    if fig.get("hold"):
        me = pc.Pawn.Location
        x, y = me.X + fig["dir"][0] * fig["hold"], me.Y + fig["dir"][1] * fig["hold"]
        drift = 250.0
    else:
        x = start[0] + math.cos(heading) * speed * t
        y = start[1] + math.sin(heading) * speed * t
        drift = 80.0
    ground = fth._ground_under(pc, (x, y, fig["z"] + fth.PLAYER_HALF_HEIGHT + 60.0)) if speed else None
    if ground is not None and abs(ground - fig["z"]) < drift:
        fig["z"] += (ground - fig["z"]) * 0.25  # eased, so steps and slopes don't jitter
    face = fig["face"] if fig["face"] is not None else heading
    part = actor.SkeletalMeshComponent
    part.SetTranslation(unrealsdk.make_struct("Vector", X=x, Y=y, Z=fig["z"]))
    part.SetRotation(unrealsdk.make_struct("Rotator", Pitch=0, Yaw=int(face * 32768 / math.pi) & 0xFFFF, Roll=0))
    actor.Velocity = unrealsdk.make_struct("Vector", X=math.cos(heading) * speed, Y=math.sin(heading) * speed, Z=0.0)
    return (x, y, fig["z"] + fth.PLAYER_HALF_HEIGHT)


def _tab_tick() -> None:
    pc = get_pc()
    fth = _fth()
    if pc is None or pc.Pawn is None or fth._is_running():
        _tab_end()
        return
    now = time.perf_counter()
    t = now - _tab["began"]
    eye = fth._view_location(pc)
    hidden = True
    for fig in _tab["figs"]:
        where = _fig_pose(pc, eye, fig, t)
        if where is None:
            _tab_end()
            return
        if hidden and not _glimpse_hidden(pc, eye, where):
            hidden = False
    if not hidden:
        _tab["hid"] = 0.0
        if not _tab["seen"]:
            _tab["seen"] = now
            logging.info(f"[Reverie] {_tab['kind']} seen")
        # The other Samuel can't be looked at: the moment the crosshair finds him, he's gone.
        if _tab["kind"] in LOOK_AWAY_SCENES and _angle_off_view(pc, _tab["figs"][0]["spot"]) < LOOKED_AT:
            logging.info(f"[Reverie] {_tab['kind']} looked straight at: gone")
            _tab_end()
        return  # otherwise never taken away while any of it might be on screen
    if not _tab["hid"]:
        _tab["hid"] = now
    if now - _tab["hid"] < HIDE_HOLD:
        return
    walked_out = _tab["walk_end"] is not None and t * WALK_SPEED > _tab["walk_end"]
    if _tab["seen"] or walked_out or t > TABLEAU_MAX:
        logging.info(f"[Reverie] {_tab['kind']} gone, out of sight")
        _tab_end()


def _tab_end() -> None:
    for fig in _tab.get("figs", ()):
        thing = fig.get("actor") or fig.get("pawn")
        thing = thing() if thing is not None else None
        if thing is None:
            continue
        try:
            thing.SetHidden(True)
            if fig.get("pawn") is not None:
                _put_away(thing)
            if fig.get("actor") is not None:
                thing.SkeletalMeshComponent.SetHidden(True)
                thing.Velocity = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
        except Exception:  # noqa: BLE001
            pass
    _tab.clear()


def _put_away(body: Any) -> None:
    """Hides a borrowed clone body: the body and its gun, and stops it moving."""
    try:
        body.SetHidden(True)
        if body.Weapon is not None:
            body.Weapon.SetHidden(True)
        body.Velocity = unrealsdk.make_struct("Vector", X=0.0, Y=0.0, Z=0.0)
    except Exception:  # noqa: BLE001
        pass


def sweep_strays(pc: Any) -> int:
    """Hides any clone body left standing about outside the skill and outside a scene."""
    fth = _fth()
    if fth._is_running() or _tab or _roam:
        return 0
    n = 0
    for body in fth._idle_clones(pc):
        if not body.bHidden:
            _put_away(body)
            n += 1
    return n
