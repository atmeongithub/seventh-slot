"""
The moment reality gives way: what the screen does when the skill is used.

The look is taken from the idea of time being compressed around one person. The world loses
its colour and goes hard and contrasty, like a photograph, while the things that matter keep
theirs. The view stretches wide as time is drawn back, and snaps in on the release.

Two things are driven here, both confirmed to exist in the live game:
- the player's colour grading (desaturation, contrast, bloom), through the game's own
  "override post process settings" call,
- the field of view.

There's no sound yet. A first attempt lives in tools/make_sound.py; when it comes back, it has
to be played straight through Windows (the `winsound` module works in-game), since the game's
own sound system only plays sounds that shipped with it.
"""

from __future__ import annotations

import math
import time
import os
from typing import Any

import unrealsdk
from mods_base import ENGINE
from unrealsdk.unreal import UObject

from . import blast, crit, palette, ripple

# The screen filter. OFF for now at the user's request (2026-11-16): no grey, no squeeze, no
# whiteout, so the glitch effects in the world show in their own colours. The view still
# stretches and snaps. Set to True to bring the filter back; STYLE below picks which one.
FILTER = False

# The grade while time is compressed. Each is a setting on the game's post-process struct.
DESATURATION = 0.88  # 0 is full colour, 1 is black and white
SHADOWS = 0.09  # lifts the black point, crushing dark areas to black
MIDTONES = 0.78  # under 1 darkens the middle, for a harder picture
HIGHLIGHTS = 0.72  # under 1 pushes bright areas towards white
BLOOM = 1.9  # how much bright things glow
BLEND_IN = 0.22  # seconds to arrive at the grade
BLEND_OUT = 0.45  # seconds to leave it

# The squeeze: through the wind-up the grade keeps tightening from the one above to this,
# until the picture is nearly pure black and white with almost no greys left.
SQUEEZE = True
# What the squeeze ends in. One of:
#   "white"            the picture blows out to white, with only the darkest lines left
#   "black_and_white"  hard black and white, no greys
#   "colour"           black and white, with the class mod's colours breaking through at the end
#   "grey"             no squeeze at all: the plain grey filter, held steady
#   "bend"             no grey at all: the world blurs away around the main target and the
#                      view itself shudders, as if space is being pulled tight round it
STYLE = "bend"
# The bend. It tightens through the wind-up like the others.
BEND_BLUR = (3.0, 22.0)  # how big the blur is, at the start and at the release
BEND_BLUR_AMOUNT = (0.25, 1.0)  # how much of the blur is applied, start and release
BEND_SHARP_ZONE = (900.0, 180.0)  # how deep the in-focus slice round the target is, in game units
BEND_BLOOM = (1.0, 2.4)  # glow
BEND_DRAIN = 0.3  # how much colour drains by the release: a hint, not a grey filter
BEND_SHUDDER = 0.0  # degrees the view pulses in and out by. Off: the user didn't want a shake.
BEND_SHUDDER_RATE = (2.0, 11.0)  # pulses a second, at the start and at the release
# The whiteout.
WHITE_SHADOWS = 0.0  # nothing is pushed to black except what's black already
WHITE_HIGHLIGHTS = 0.13  # anything brighter than this, which is nearly everything, goes white
WHITE_MIDTONES = 1.35  # over 1 lifts what's left towards white
WHITE_BLOOM = 2.6  # more glow, so the white bleeds
SQUEEZE_DESATURATION = 1.0
SQUEEZE_SHADOWS = 0.30  # everything darker than this goes to black
SQUEEZE_HIGHLIGHTS = 0.42  # everything brighter than this goes to white
SQUEEZE_MIDTONES = 1.0
SQUEEZE_BLOOM = 1.2  # less glow, or the hard whites would smear
SQUEEZE_START = 0.12  # how far into the wind-up it begins, once the first grade has faded in
SQUEEZE_EDGE = 0.06  # how soft the step from off to on is; smaller is harder
# The class mod's colours don't run the whole wind-up. The squeeze is black and white, and
# the colours only break through near the end, and only part of the way.
COLOUR_FROM = 0.78  # how far into the wind-up the colours start to come through
COLOUR_STRENGTH = 0.6  # how far they get by the release: 0 is none, 1 is the full colour run
SQUEEZE_BEND = 1.6  # over 1 holds off, then tightens faster and faster towards the release

# The shutter: the entry into the skill. The instant the button is pressed, time stops dead
# and the whole screen snaps to hard black and white, like a camera shutter. Then the colour
# bleeds back and the slow-down takes over. It's a moment, not a filter that stays on.
SHUTTER = True
SHUTTER_HOLD = 0.12  # real seconds the hard cut and the dead stop last
SHUTTER_FADE = 0.5  # real seconds for the colour to bleed back
SHUTTER_BLACK = 0.30  # everything darker than this goes to black
SHUTTER_WHITE = 0.42  # everything brighter than this goes to white
SHUTTER_RED = 0.0  # set by the skill: 0 is black and white, 1 is the reddest (deep in a chain)
SHUTTER_BLOOM = 1.2

# The warp in: one event as the skill starts. A ring bursts out from the middle of the
# screen to past its corners, and the view is shoved wide and comes back, once.
WARP_IN = False  # off at the user's request (2026-11-16)
WARP_IN_TIME = 0.5  # real seconds for the ring to cross the screen
WARP_IN_PUSH = 16.0  # degrees the view is shoved out by at the height of it
WARP_IN_RINGS = ((1.0, "main", 4), (0.93, "second", 2), (0.86, "white", 1))  # size, colour, thickness
WARP_IN_SEGMENTS = 48  # straight pieces each ring is drawn with

# The field of view through the wind-up, as (fraction of the wind-up, degrees added) points
# joined by straight lines: it stretches wide as time is drawn back.
FOV_CURVE = ((0.0, 0.0), (0.18, 9.0), (0.8, 15.0), (1.0, 19.0))
# The lens slam on the drop: the view lurches out this many degrees on the bass hit and
# snaps back, falling to about a third every LENS_SLAM_DECAY seconds.
LENS_SLAM = 0.0  # off with the blast (2026-11-19); was 16
LENS_SLAM_DECAY = 0.11
RELEASE_PUNCH = -7.0  # degrees at the instant of release: the view snaps in tighter than normal
RELEASE_SETTLE = 0.35  # seconds for that to ease back to normal

_controller: UObject | None = None
_normal_fov = 0.0
_graded = False
_colours: tuple[float, float, float] | None = None  # the colour squeeze in force, if any
_coloured = 0.0  # how much colour has broken through this use
_began_at = 0.0  # when this use started, in real seconds
_shutter_on = False  # the shutter's hard cut is on screen
_shutter_due = False  # the shutter is waiting for the end of the build-up
_focus = 1500.0  # how far away the main target is, in game units
_squeezed = 0.0  # how far the grade has been tightened this use, 0 to 1
_refused: dict[str, int] = {}


def _refuse(what: str) -> None:
    _refused[what] = _refused.get(what, 0) + 1


def refused() -> dict[str, int]:
    """What the game wouldn't do since this was last asked. For the log."""
    seen = dict(_refused)
    _refused.clear()
    return seen


def _curve(points: tuple[tuple[float, float], ...], position: float) -> float:
    if position <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:], strict=False):
        if position <= x1:
            return y0 + (y1 - y0) * (position - x0) / (x1 - x0)
    return points[-1][1]


def _local_player() -> Any:
    return ENGINE.GamePlayers[0]


# Every grade Reverie lays on applies at once, with no blending. The game blends each of these
# over a second of GAME time, and a teleport (a jump to a clone) restarts the blend from nothing:
# the highlights start at zero, which is pure white. In Reverie's slow-mo a game second lasts
# until the release, so a jump whited the screen out for about two seconds.
BLEND_FIELDS = ("Bloom", "DOF", "MotionBlur", "Scene", "RimShader")


def _pp() -> Any:
    """A fresh set of post-process settings whose changes land instantly."""
    settings = unrealsdk.make_struct("PostProcessSettings")
    for field in BLEND_FIELDS:
        try:
            setattr(settings, f"bOverride_{field}_InterpolationDuration", True)
            setattr(settings, f"{field}_InterpolationDuration", 0.0)
        except Exception:  # noqa: BLE001
            pass
    return settings


# Letting go of the grade (shutter opening, glow cooling, the end) drops our overrides, and with
# them the zero blend times above: the level's own settings come back with their own blends, a
# game second each, and a jump in that window still whited out, about half the time (2026-12-02).
# A guard override can't fix it: adding one cuts short the grade that's fading out. So while
# Reverie runs, the level's own blend times (the world default and every post-process volume)
# are set to 0 as well, and put back once it has been over for GUARD_TAIL real seconds.
GUARD = True
GUARD_TAIL = 6.0
NO_MOTION_BLUR = False  # was a white-out guess (2026-12-02); the cause was elsewhere, so the level's blur stays
_calmed: dict[str, dict[str, float]] = {}  # path -> field -> the level's own blend time
_quiet_since = 0.0


def let_go(blend: float) -> None:
    """Fades Reverie's grade out over `blend`."""
    _local_player().ClearPostProcessSettingsOverride(blend)


def _level_settings() -> list[tuple[str, Any]]:
    """(path, holder) for every place the level keeps post-process settings."""
    out: list[tuple[str, Any]] = []
    try:
        wi = _local_player().Actor.WorldInfo
        out.append((wi._path_name() + ".Default", wi))
    except Exception:  # noqa: BLE001
        pass
    for volume in unrealsdk.find_all("PostProcessVolume", exact=False):
        if "Default__" not in volume._path_name() and not volume.bDeleteMe:
            out.append((volume._path_name(), volume))
    return out


def _settings_of(holder: Any) -> Any:
    return holder.DefaultPostProcessSettings if holder.Class.Name.endswith("WorldInfo") else holder.Settings


# Finding the level's post-process volumes means searching every object in the game, which took
# about 7 ms a frame on average (up to 50) while the guard was on (timed 2026-12-11). Once a
# Reverie's places are calmed, it only looks again for new ones (a level streaming in) this often.
CALM_RESCAN = 2.0  # seconds
_calm_scanned = 0.0


def _calm() -> None:
    global _calm_scanned  # noqa: PLW0603
    now = time.perf_counter()
    if _calmed and now - _calm_scanned < CALM_RESCAN:
        return
    _calm_scanned = now
    for path, holder in _level_settings():
        if path in _calmed:
            continue
        try:
            settings = _settings_of(holder)
            _calmed[path] = {f"{f}_InterpolationDuration": float(getattr(settings, f"{f}_InterpolationDuration")) for f in BLEND_FIELDS}
            for field in BLEND_FIELDS:
                setattr(settings, f"{field}_InterpolationDuration", 0.0)
            if NO_MOTION_BLUR:
                # A jump is a camera move of up to 100 m in one frame: under a 90 degree turn the
                # level's camera motion blur smears the whole jump across the screen (suspected
                # white-out, 2026-12-02). The drop's boom still turns its own blur on.
                _calmed[path]["bEnableMotionBlur"] = bool(settings.bEnableMotionBlur)
                settings.bEnableMotionBlur = False
        except Exception:  # noqa: BLE001
            _refuse("calming the level's blends")


def _uncalm() -> None:
    holders = dict(_level_settings())
    for path, saved in _calmed.items():
        holder = holders.get(path)
        if holder is None:
            continue  # gone with its map
        try:
            settings = _settings_of(holder)
            for name, value in saved.items():
                setattr(settings, name, value)
        except Exception:  # noqa: BLE001
            pass
    _calmed.clear()


def guard_tick(running: bool) -> None:
    """Every frame: instant level blends while Reverie runs, the level's own once it's long over."""
    global _quiet_since  # noqa: PLW0603
    now = time.perf_counter()
    if not running and _glow_phase == "rising" and not _shutter_on:
        # Backstop (2026-12-04): a glow left rising after Reverie ended kept the class mod's
        # colour world on the screen for good, and a shield break or going down (bright
        # blue-white flashes) blew out to solid white through it. Whatever the exit path,
        # with Reverie over the glow cools off.
        glow_cool()
        try:
            from . import blackbox  # noqa: PLC0415

            blackbox.note("glow found still rising after Reverie: cooled")
        except Exception:  # noqa: BLE001
            pass
    if GUARD and (running or _glow_phase):
        _quiet_since = now
        _calm()  # cheap once done: already-calmed places are skipped
        return
    if _calmed and now - _quiet_since >= GUARD_TAIL:
        _uncalm()


def _grade(squeeze: float = 0.0, colour: float = 0.0) -> Any:
    """
    Builds the post-process settings for the compressed-time look.

    Args:
        squeeze: 0 is the grade the wind-up starts with; 1 is the hard black and white it
                 ends on.
        colour: How much of the class mod's colours has broken through the black and
                white, from 0 to 1.
    """

    def between(start: float, finish: float) -> float:
        return start + (finish - start) * squeeze

    if STYLE == "bend":
        # No colour grade to speak of. The world goes soft everywhere except a slice at
        # the main target's distance, and that slice narrows as time runs down.
        bent = _pp()
        for name, value in (
            ("bOverride_EnableDOF", True),
            ("bEnableDOF", True),
            ("bOverride_DOF_FocusDistance", True),
            ("DOF_FocusDistance", _focus),
            ("bOverride_DOF_FocusInnerRadius", True),
            ("DOF_FocusInnerRadius", between(*BEND_SHARP_ZONE)),
            ("bOverride_DOF_BlurKernelSize", True),
            ("DOF_BlurKernelSize", between(*BEND_BLUR)),
            ("bOverride_DOF_MaxNearBlurAmount", True),
            ("DOF_MaxNearBlurAmount", between(*BEND_BLUR_AMOUNT)),
            ("bOverride_DOF_MaxFarBlurAmount", True),
            ("DOF_MaxFarBlurAmount", between(*BEND_BLUR_AMOUNT)),
            ("bOverride_DOF_FalloffExponent", True),
            ("DOF_FalloffExponent", 2.0),
            ("bOverride_EnableBloom", True),
            ("bEnableBloom", True),
            ("bOverride_Bloom_Scale", True),
            ("Bloom_Scale", between(*BEND_BLOOM)),
            ("bOverride_Scene_Desaturation", True),
            ("Scene_Desaturation", BEND_DRAIN * squeeze),
            ("bOverride_EnableSceneEffect", True),
            ("bEnableSceneEffect", True),
        ):
            try:
                setattr(bent, name, value)
            except Exception:  # noqa: BLE001
                _refuse(f"bend setting {name}")
        return bent

    # Where each of red, green and blue snaps from off to on at full squeeze. In black and
    # white they all snap at the same brightness; a colour squeeze gives each its own, and
    # keeps the colour in the picture instead of draining it.
    low, high = SQUEEZE_SHADOWS, SQUEEZE_HIGHLIGHTS
    mids, glow = SQUEEZE_MIDTONES, SQUEEZE_BLOOM
    if STYLE == "white":
        low, high, mids, glow = WHITE_SHADOWS, WHITE_HIGHLIGHTS, WHITE_MIDTONES, WHITE_BLOOM
    middle = (low + high) / 2.0
    snaps = (middle, middle, middle)
    edge = (high - low) / 2.0
    drained = SQUEEZE_DESATURATION
    if STYLE == "colour" and _colours is not None and colour > 0.0:
        # Part of the way from black and white towards the colour run.
        snaps = tuple(middle + (snap - middle) * colour for snap in _colours)
        edge = edge + (SQUEEZE_EDGE - edge) * colour
        drained = SQUEEZE_DESATURATION * (1.0 - colour)

    def channels(start: float, offset: float) -> Any:
        return unrealsdk.make_struct(
            "Vector",
            X=between(start, snaps[0] + offset),
            Y=between(start, snaps[1] + offset),
            Z=between(start, snaps[2] + offset),
        )

    settings = _pp()

    def grey(value: float) -> Any:
        return unrealsdk.make_struct("Vector", X=value, Y=value, Z=value)

    for name, value in (
        ("bOverride_Scene_Desaturation", True),
        ("Scene_Desaturation", between(DESATURATION, drained)),
        ("bOverride_Scene_Shadows", True),
        ("Scene_Shadows", channels(SHADOWS, -edge)),
        ("bOverride_Scene_MidTones", True),
        ("Scene_MidTones", grey(between(MIDTONES, mids))),
        ("bOverride_Scene_HighLights", True),
        ("Scene_HighLights", channels(HIGHLIGHTS, edge)),
        ("bOverride_EnableBloom", True),
        ("bEnableBloom", True),
        ("bOverride_Bloom_Scale", True),
        ("Bloom_Scale", between(BLOOM, glow)),
        ("bOverride_EnableSceneEffect", True),
        ("bEnableSceneEffect", True),
    ):
        try:
            setattr(settings, name, value)
        except Exception:  # noqa: BLE001
            _refuse(f"grade setting {name}")
    return settings


def _set_fov(extra: float) -> None:
    if _controller is None:
        return
    try:
        _controller.SetFOV(_normal_fov + extra)
    except Exception:  # noqa: BLE001
        _refuse("field of view")


SHUTTER_STYLE = "colour"  # "colour": the drop blows the colour out; "mono": the old hard black and white


def _shutter_grade() -> Any:
    """The shutter's hard cut: ultra-saturated colour, or (the old way) hard black and white."""
    if SHUTTER_STYLE == "colour":
        tables = _load_luts()
        settings = _pp()
        table = _tone(tables[-1]) if tables else None
        if table is not None:
            settings.bOverride_Scene_ColorGradingLUT = True
            settings.ColorGrading_LookupTable = table
        for name, value in (
            ("bOverride_EnableBloom", True),
            ("bEnableBloom", True),
            ("bOverride_Bloom_Scale", True),
            ("Bloom_Scale", SHUTTER_BLOOM),
            ("bOverride_EnableSceneEffect", True),
            ("bEnableSceneEffect", True),
        ):
            try:
                setattr(settings, name, value)
            except Exception:  # noqa: BLE001
                _refuse(f"shutter setting {name}")
        return settings
    settings = _pp()
    for name, value in (
        ("bOverride_Scene_Desaturation", True),
        ("Scene_Desaturation", 1.0),
        ("bOverride_Scene_Shadows", True),
        ("Scene_Shadows", unrealsdk.make_struct(
            "Vector", X=SHUTTER_BLACK - 0.12 * SHUTTER_RED,
            Y=SHUTTER_BLACK + 0.06 * SHUTTER_RED, Z=SHUTTER_BLACK + 0.06 * SHUTTER_RED,
        )),
        ("bOverride_Scene_HighLights", True),
        ("Scene_HighLights", unrealsdk.make_struct(
            "Vector", X=SHUTTER_WHITE - 0.14 * SHUTTER_RED,
            Y=SHUTTER_WHITE + 0.35 * SHUTTER_RED, Z=SHUTTER_WHITE + 0.35 * SHUTTER_RED,
        )),
        ("bOverride_Scene_MidTones", True),
        ("Scene_MidTones", unrealsdk.make_struct("Vector", X=1.0, Y=1.0, Z=1.0)),
        ("bOverride_EnableBloom", True),
        ("bEnableBloom", True),
        ("bOverride_Bloom_Scale", True),
        ("Bloom_Scale", SHUTTER_BLOOM),
        ("bOverride_EnableSceneEffect", True),
        ("bEnableSceneEffect", True),
    ):
        try:
            setattr(settings, name, value)
        except Exception:  # noqa: BLE001
            _refuse(f"shutter setting {name}")
    return settings


def frozen() -> bool:
    """Whether the shutter is holding time dead still right now."""
    return _shutter_on


def set_focus(distance: float) -> None:
    """Says how far away the main target is, for the bend to keep sharp."""
    global _focus  # noqa: PLW0603
    _focus = max(100.0, distance)


def set_colours(snaps: tuple[float, float, float] | None) -> None:
    """Chooses what the squeeze ends in: three snap points for a colour squeeze, None for black and white."""
    global _colours  # noqa: PLW0603
    _colours = snaps


def _close_shutter() -> None:
    global _shutter_on, _graded  # noqa: PLW0603
    _set_grain(False)  # the build-up's grain goes as the colour hits
    try:
        ripple.start()
    except Exception:  # noqa: BLE001
        _refuse("ripple")
    try:
        blast.start()
    except Exception:  # noqa: BLE001
        _refuse("blast")
    try:
        crit.start()
    except Exception:  # noqa: BLE001
        _refuse("crit")
    boom_start()
    if SHUTTER_STYLE == "colour":
        _graded = False  # the build-up's grey is replaced, not cleared later
        glow_start()
        _shutter_on = True
        return
    try:
        _local_player().OverridePostProcessSettings(_shutter_grade(), 0.0)
        _shutter_on = True
    except Exception:  # noqa: BLE001
        _refuse("shutter")


# The build-up before the shutter: the colours swell past normal, harder and harder, until
# the shutter cuts everything to black and white. The game's own saturation setting can't go
# past normal, so this swaps through our own colour lookup tables (assets/SJ_LUTs.upk, made
# by tools/make_luts.py), each more saturated than the last.
SATURATE = True
SATURATE_CURVE = 1.6  # higher holds back longer, then surges late
LUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "SJ_LUTs.upk")
LUT_STEPS = 9
_luts: list[Any] = []
_lut_shown = -1


def _load_luts() -> list[Any]:
    """The saturation tables, loaded once."""
    if _luts or not os.path.exists(LUT_FILE):
        return _luts
    try:
        try:
            unrealsdk.find_object("Texture2D", "SJ_LUTs.SJ_LUT_Sat_00")
        except Exception:  # noqa: BLE001
            unrealsdk.load_package(LUT_FILE).ObjectFlags |= 0x4000
        for k in range(LUT_STEPS):
            table = unrealsdk.find_object("Texture2D", f"SJ_LUTs.SJ_LUT_Sat_{k:02d}")
            table.ObjectFlags |= 0x4000
            _luts.append(table)
    except Exception:  # noqa: BLE001
        _luts.clear()
        _refuse("loading colour tables")
    return _luts


SOFT_SHARE = 0.5  # "Soft" screen colour: this share of the way up each set of tables


def _tone(table: Any) -> Any:
    """
    A colour table, after the player's Screen colour setting: as it is (Full), the one halfway
    down its own set (Soft), or None, meaning leave the screen's colours alone (Off).
    """
    try:
        from . import settings as player  # noqa: PLC0415

        mode = player.colour()
    except Exception:  # noqa: BLE001
        mode = "Full"
    if table is None or mode == "Full":
        return table
    if mode == "Off":
        return None
    path = table._path_name()
    for tables in (_luts, *_glow_worlds.values(), [_glow_tables[k] for k in sorted(_glow_tables)]):
        names = [t._path_name() for t in tables]
        if path in names:
            return tables[round(names.index(path) * SOFT_SHARE)]
    return table


def show_lut(table: Any) -> None:
    """Puts one colour lookup table on the whole screen."""
    settings = _pp()
    table = _tone(table)
    if table is not None:
        settings.bOverride_Scene_ColorGradingLUT = True
        settings.ColorGrading_LookupTable = table
    _local_player().OverridePostProcessSettings(settings, 0.0)


BUILD_DRAIN_CURVE = 0.6  # how fast the colour drains (below 1 drains early)
BUILD_GRAIN = (0.02, 0.12)  # film grain, from the start of the build-up to the end
BUILD_CONTRAST = 0.0  # how much the shadows crush (0.44 was jet black; the user preferred just a light drain)
BUILD_WHITES = 0.0  # how hard the whites blow out (0.7 was blinding)
BUILD_SNAP = 1.0  # share of the build-up the colour takes to drain
BUILD_DESAT = 0.5  # how much colour is gone by the drop (1 would be black and white)
# The implosion: the drop's focus shockwave run in reverse through the build-up. A sharp
# shell starts far out and is sucked in toward Samuel through the world, gathering pace,
# while the blur round it thickens; then the drop throws it back out.
BUILD_PULL = True
BUILD_PULL_FROM = 12000.0  # where the shell starts, in unreal units
BUILD_PULL_TO = 350.0  # where it ends, just before the drop
BUILD_PULL_CURVE = 2.2  # over 1: drifts in at first, then rushes the last stretch
BUILD_PULL_BLUR = (0.15, 0.7)  # blur beyond the shell, from the start to the end
BUILD_PULL_BAND = 220.0
BUILD_PULL_SMEAR = 0.6  # motion blur while the view closes in (0 off)
# The view closes in through the build-up, then the drop bursts it back out.
BUILD_FOV = 22.0  # degrees narrower by the end
BUILD_FOV_CURVE = 1.6
BUILD_BLOOM = (1.0, 1.4)  # glow round the bright parts, from the start to the end
_grain_was: list[tuple[Any, bool]] = []


def _set_grain(on: bool) -> None:
    """The game ships with its film grain switched off; this turns it on and back off."""
    try:
        if on and not _grain_was:
            chain = _local_player().PlayerPostProcess
            for effect in chain.Effects if chain is not None else []:
                if effect is not None and effect.Class.Name == "UberPostProcessEffect":
                    _grain_was.append((effect, bool(effect.bEnableImageGrain)))
                    effect.bEnableImageGrain = True
        elif not on:
            for effect, was in _grain_was:
                effect.bEnableImageGrain = was
            _grain_was.clear()
    except Exception:  # noqa: BLE001
        _refuse("film grain")


# The glow: from the drop the colour keeps swelling until the shooting's over, then cools
# back to normal slowly. A new link in a chain cuts it off with its own grey build-up.
GLOW_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "SJ_Saturation.upk")
GLOW_START = 3.2  # saturation the drop hits at
GLOW_TOP = 5.0  # the most it builds to
GLOW_RISE = 0.3  # how much it builds each second
GLOW_COOL = 4.0  # seconds to cool back to normal after the shooting
_glow_tables: dict[int, Any] = {}
_glow_phase = ""  # "", "rising" or "cooling"
_glow_since = 0.0
_glow_from = 1.0
_glow_level = 0


GLOW_WORLD_STEPS = 21  # tables in each class mod's colour world (tools/make_glows.py)
GLOW_VERSION = 9  # matches make_glows.VERSION
_glow_worlds: dict[str, list[Any]] = {}


def _glow_world(name: str) -> list[Any]:
    """A class mod palette's colour world, mild to full, loaded the first time. Empty if missing."""
    if name in _glow_worlds:
        return _glow_worlds[name]
    package = f"SJ_Glows{GLOW_VERSION}_{name}"
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", f"{package}.upk")
    tables: list[Any] = []
    if os.path.exists(path):
        try:
            try:
                unrealsdk.find_object("Texture2D", f"{package}.{package}_L00")
            except Exception:  # noqa: BLE001
                unrealsdk.load_package(path).ObjectFlags |= 0x4000
            for k in range(GLOW_WORLD_STEPS):
                table = unrealsdk.find_object("Texture2D", f"{package}.{package}_L{k:02d}")
                table.ObjectFlags |= 0x4000
                tables.append(table)
        except Exception:  # noqa: BLE001
            tables = []
            _refuse(f"loading the {name} glow")
    _glow_worlds[name] = tables
    return tables


def _glow_table(level: float) -> Any:
    """
    The table for a glow `level` (1.0 to GLOW_TOP): from the equipped class mod's colour
    world if it has one, otherwise plain saturation.
    """
    world = _glow_world(palette.ACTIVE)
    if world:
        share = max(0.0, min(1.0, (level - 1.0) / max(0.01, GLOW_TOP - 1.0)))
        return world[round(share * (len(world) - 1))]
    if not _glow_tables and os.path.exists(GLOW_FILE):
        try:
            try:
                unrealsdk.find_object("Texture2D", "SJ_Saturation.SJ_Sat_010")
            except Exception:  # noqa: BLE001
                unrealsdk.load_package(GLOW_FILE).ObjectFlags |= 0x4000
            for tenth in range(10, 51):
                table = unrealsdk.find_object("Texture2D", f"SJ_Saturation.SJ_Sat_{tenth:03d}")
                table.ObjectFlags |= 0x4000
                _glow_tables[tenth] = table
        except Exception:  # noqa: BLE001
            _glow_tables.clear()
            _refuse("loading saturation tables")
    return _glow_tables.get(max(10, min(50, round(level * 10))))


def _glow_now() -> float:
    if _glow_phase == "rising":
        return min(GLOW_TOP, GLOW_START + GLOW_RISE * (time.perf_counter() - _glow_since))
    if _glow_phase == "cooling":
        share = min(1.0, (time.perf_counter() - _glow_since) / GLOW_COOL)
        return 1.0 + (_glow_from - 1.0) * (1.0 - share) ** 2  # eases out: lingers, then lets go
    return 1.0


def _show_glow(force: bool = False) -> None:
    global _glow_level  # noqa: PLW0603
    level = _glow_now()
    tenth = round((level - 1.0) / max(0.01, GLOW_TOP - 1.0) * 40)  # fine enough for any table set
    if tenth == _glow_level and not force:
        return
    table = _glow_table(level)
    if table is None:
        return
    try:
        show_lut(table)
        _glow_level = tenth
    except Exception:  # noqa: BLE001
        _refuse("glow")


# The boom on the drop, two ways that know where the world is:
#   zoom   motion blur cranked and the view slammed out on the bass hit, so the whole world
#          smears outward from the centre for an instant
#   focus  the focus blur swept out from Samuel: a thin sharp shell tears outward through the
#          real world (it slices the ground and climbs walls at their true distance), everything
#          else blurred
# Testing: each use takes the next of BOOM_TESTS.
BOOM = True
BOOM_TESTS = ("both",)  # zoom and focus together (picked 2026-11-19)
_boom_next = 0
_boom_mode = ""
_boom_since = -1.0
BOOM_ZOOM_TIME = 0.35  # real seconds the motion blur is cranked
BOOM_ZOOM_SLAM = 32.0  # degrees the view slams out
BOOM_ZOOM_DECAY = 0.09
BOOM_FOCUS_TIME = 1.1  # real seconds for the focus shell to sweep out
BOOM_FOCUS_REACH = 30000.0  # how far it gets, in unreal units (300 m)
BOOM_FOCUS_BAND = 180.0  # how thick the sharp shell is
BOOM_FOCUS_CURVE = 1.3  # over 1: lingers near Samuel where it's easy to see, then races off
BOOM_FOCUS_NEAR = 0.1  # how much things nearer than the shell blur (1 is fully)
BOOM_FOCUS_STRENGTH = 0.6  # how hard the blur beyond the shell hits at the start (1 is fully)


def _boom_settings(settings: Any, since: float) -> bool:
    """Adds the boom to a set of post-process settings. False once it's over."""
    zoom = _boom_mode in ("zoom", "both") and since < BOOM_ZOOM_TIME
    focus = _boom_mode in ("focus", "both") and since < BOOM_FOCUS_TIME
    values: list[tuple[str, Any]] = []
    if zoom:
        values += [
            ("bEnableMotionBlur", True), ("MotionBlur_Amount", 1.0), ("MotionBlur_MaxVelocity", 2.0),
            ("MotionBlur_FullMotionBlur", True), ("MotionBlur_CameraRotationThreshold", 180.0),
            ("MotionBlur_CameraTranslationThreshold", 100000.0),
        ]
    if focus:
        share = min(1.0, since / BOOM_FOCUS_TIME) ** BOOM_FOCUS_CURVE
        values += [
            ("bEnableDOF", True), ("DOF_FocusType", 0), ("DOF_FocusDistance", 350.0 + BOOM_FOCUS_REACH * share),
            # The shell thickens with distance, so it still reads far away.
            ("DOF_FocusInnerRadius", BOOM_FOCUS_BAND + 0.05 * BOOM_FOCUS_REACH * share), ("DOF_FalloffExponent", 1.0),
            # The blur eases off as the shell goes out, and the near blur is kept light so
            # Samuel's own view (his gun, what's right in front of him) isn't smeared.
            ("DOF_BlurKernelSize", 16.0), ("DOF_MaxNearBlurAmount", BOOM_FOCUS_NEAR * (1.0 - share)),
            # Strong close by, fading away as it goes out, like a shockwave losing energy.
            ("DOF_MaxFarBlurAmount", BOOM_FOCUS_STRENGTH * (1.0 - 0.75 * share)),
            ("DOF_MinBlurAmount", 0.0),
        ]
    for name, value in values:
        flag = "bOverride_" + name.replace("bEnable", "Enable")
        for attr, val in ((flag, True), (name, value)):
            try:
                setattr(settings, attr, val)
            except Exception:  # noqa: BLE001
                _refuse(f"boom setting {attr}")
    return zoom or focus


def boom_start() -> None:
    """The drop: the boom begins."""
    global _boom_next, _boom_mode, _boom_since  # noqa: PLW0603
    if not BOOM or not BOOM_TESTS:
        _boom_mode = ""
        return
    _boom_mode = BOOM_TESTS[_boom_next % len(BOOM_TESTS)]
    _boom_next += 1
    _boom_since = time.perf_counter()
    try:
        from mods_base import get_pc

        get_pc().ClientMessage(f"boom: {_boom_mode}", "", False)
    except Exception:  # noqa: BLE001
        pass


def _boom_tick() -> None:
    """While the boom is on, every frame: the glow's colour table plus the boom."""
    global _boom_mode, _glow_level  # noqa: PLW0603
    if not _boom_mode:
        return
    since = time.perf_counter() - _boom_since
    settings = _pp()
    if _glow_phase:
        table = _tone(_glow_table(_glow_now()))
        if table is not None:
            settings.bOverride_Scene_ColorGradingLUT = True
            settings.ColorGrading_LookupTable = table
    still_on = _boom_settings(settings, since)
    try:
        _local_player().OverridePostProcessSettings(settings, 0.0)
    except Exception:  # noqa: BLE001
        _refuse("boom")
    if not still_on:
        _boom_mode = ""
        _glow_level = -1  # the glow puts its own settings back next frame


def glow_start() -> None:
    """The drop: full colour, and it keeps building."""
    global _glow_phase, _glow_since  # noqa: PLW0603
    _glow_phase, _glow_since = "rising", time.perf_counter()
    _show_glow(force=True)


def glow_cool() -> None:
    """The shooting's over: start cooling back to normal."""
    global _glow_phase, _glow_since, _glow_from  # noqa: PLW0603
    if _glow_phase != "rising":
        return
    _glow_from = _glow_now()
    _glow_phase, _glow_since = "cooling", time.perf_counter()


def glow_stop() -> None:
    """Gone at once (a new link is starting, or everything's being put back)."""
    global _glow_phase, _glow_level  # noqa: PLW0603
    if _glow_phase:
        _glow_phase, _glow_level = "", 0
        try:
            let_go(0.1)
        except Exception:  # noqa: BLE001
            _refuse("clearing glow")


def tick() -> None:
    """Every frame, used or not: moves the glow and the ripple along."""
    global _glow_phase  # noqa: PLW0603
    try:
        ripple.tick()
    except Exception:  # noqa: BLE001
        _refuse("ripple")
    try:
        blast.tick()
    except Exception:  # noqa: BLE001
        _refuse("blast")
    try:
        crit.tick()
    except Exception:  # noqa: BLE001
        _refuse("crit")
    if _boom_mode:
        _boom_tick()
        return
    if not _glow_phase or _shutter_on:
        return
    if _glow_phase == "cooling" and time.perf_counter() - _glow_since >= GLOW_COOL:
        glow_stop()
        return
    _show_glow()


def build_up(progress: float) -> None:
    """
    Called every frame of the build-up, with how far through it is from 0 to 1: the colour
    drains to a grainy black and white, ready for the drop to blow it out.
    """
    global _graded  # noqa: PLW0603
    if not SATURATE or _shutter_on:
        return
    amount = max(0.0, min(1.0, progress))
    _set_grain(True)
    try:
        settings = _pp()
        settings.bOverride_Scene_Desaturation = True
        snap = min(1.0, amount / BUILD_SNAP)
        snap = snap * snap * (3 - 2 * snap)  # a smooth fade, eased in and out
        settings.Scene_Desaturation = BUILD_DESAT * snap
        settings.bOverride_Scene_ImageGrainScale = True
        settings.Scene_ImageGrainScale = BUILD_GRAIN[0] + (BUILD_GRAIN[1] - BUILD_GRAIN[0]) * amount
        hard = snap
        crush = BUILD_CONTRAST * hard
        settings.bOverride_Scene_Shadows = True
        settings.Scene_Shadows = unrealsdk.make_struct("Vector", X=crush, Y=crush, Z=crush)
        settings.bOverride_Scene_HighLights = True
        if BUILD_PULL:
            pull = amount ** BUILD_PULL_CURVE
            focus = BUILD_PULL_FROM + (BUILD_PULL_TO - BUILD_PULL_FROM) * pull
            for name, value in (
                ("bOverride_EnableDOF", True), ("bEnableDOF", True),
                ("bOverride_DOF_FocusType", True), ("DOF_FocusType", 0),
                ("bOverride_DOF_FocusDistance", True), ("DOF_FocusDistance", focus),
                ("bOverride_DOF_FocusInnerRadius", True), ("DOF_FocusInnerRadius", BUILD_PULL_BAND + 0.05 * focus),
                ("bOverride_DOF_FalloffExponent", True), ("DOF_FalloffExponent", 1.0),
                ("bOverride_DOF_BlurKernelSize", True), ("DOF_BlurKernelSize", 14.0),
                ("bOverride_DOF_MaxFarBlurAmount", True),
                ("DOF_MaxFarBlurAmount", BUILD_PULL_BLUR[0] + (BUILD_PULL_BLUR[1] - BUILD_PULL_BLUR[0]) * pull),
                ("bOverride_DOF_MaxNearBlurAmount", True), ("DOF_MaxNearBlurAmount", 0.1 * pull),
                ("bOverride_DOF_MinBlurAmount", True), ("DOF_MinBlurAmount", 0.0),
            ):
                try:
                    setattr(settings, name, value)
                except Exception:  # noqa: BLE001
                    _refuse(f"pull setting {name}")
        if BUILD_PULL_SMEAR:
            for name, value in (
                ("bOverride_EnableMotionBlur", True), ("bEnableMotionBlur", True),
                ("bOverride_MotionBlur_Amount", True), ("MotionBlur_Amount", BUILD_PULL_SMEAR),
                ("bOverride_MotionBlur_FullMotionBlur", True), ("MotionBlur_FullMotionBlur", True),
            ):
                try:
                    setattr(settings, name, value)
                except Exception:  # noqa: BLE001
                    _refuse(f"pull setting {name}")
        white = 1 - BUILD_WHITES * hard
        settings.Scene_HighLights = unrealsdk.make_struct("Vector", X=white, Y=white, Z=white)
        settings.bOverride_EnableBloom = True
        settings.bEnableBloom = True
        settings.bOverride_Bloom_Scale = True
        settings.Bloom_Scale = BUILD_BLOOM[0] + (BUILD_BLOOM[1] - BUILD_BLOOM[0]) * amount
        _local_player().OverridePostProcessSettings(settings, 0.0)
        _graded = True
    except Exception:  # noqa: BLE001
        _refuse("build-up grade")
    if BUILD_FOV and _normal_fov > 0.0:
        _set_fov(-BUILD_FOV * amount ** BUILD_FOV_CURVE)


def begin(pc: UObject, delay: float = 0.0) -> None:
    """Time starts to compress: the colour drains and the view begins to stretch."""
    global _controller, _normal_fov, _graded, _squeezed, _coloured  # noqa: PLW0603
    end(cool=False)
    global _began_at, _shutter_due, _lut_shown  # noqa: PLW0603
    _lut_shown = -1
    # With a delay, the shutter waits: it lands on the impact at the end of the build-up.
    _began_at = time.perf_counter() + delay
    _shutter_due = SHUTTER and delay > 0.0
    if SHUTTER and delay <= 0.0:
        _close_shutter()
    _squeezed = 0.0
    _coloured = 0.0
    _controller = pc
    try:
        _normal_fov = float(pc.DesiredFOV)
    except Exception:  # noqa: BLE001
        _normal_fov = 0.0
        _refuse("reading field of view")

    if not FILTER:
        return
    try:
        _local_player().OverridePostProcessSettings(_grade(), BLEND_IN)
        _graded = True
    except Exception:  # noqa: BLE001
        _refuse("colour grade")


def wind_up(progress: float) -> None:
    """Called every frame of the wind-up, with how far through it is from 0 to 1."""
    global _shutter_on, _shutter_due  # noqa: PLW0603
    if _shutter_due and time.perf_counter() >= _began_at:
        _shutter_due = False
        _close_shutter()
    if _shutter_on and time.perf_counter() - _began_at >= SHUTTER_HOLD:
        # The shutter opens: colour bleeds back in.
        _shutter_on = False
        if not _glow_phase:
            try:
                let_go(SHUTTER_FADE)
            except Exception:  # noqa: BLE001
                _refuse("opening the shutter")
    if _normal_fov > 0.0 and progress >= 0.0:  # before the drop, the build-up owns the view
        stretch = _curve(FOV_CURVE, progress)
        since = time.perf_counter() - _began_at
        if LENS_SLAM and since >= 0.0:
            stretch += LENS_SLAM * math.exp(-since / LENS_SLAM_DECAY)
        if _boom_mode in ("zoom", "both") and since >= 0.0:
            stretch += BOOM_ZOOM_SLAM * math.exp(-since / BOOM_ZOOM_DECAY)
        if WARP_IN and 0.0 <= since < WARP_IN_TIME:
            # One shove out and back, in time with the ring.
            stretch += WARP_IN_PUSH * math.sin(math.pi * since / WARP_IN_TIME)
        if FILTER and STYLE == "bend":
            # The view pulses in and out, faster and harder as the release comes.
            rate = BEND_SHUDDER_RATE[0] + (BEND_SHUDDER_RATE[1] - BEND_SHUDDER_RATE[0]) * progress
            stretch += BEND_SHUDDER * progress * math.sin(time.perf_counter() * math.tau * rate)
        _set_fov(stretch)
    # Tighten the grade a step at a time. It's only sent to the game when it has moved
    # enough to see, not every frame.
    global _squeezed, _coloured  # noqa: PLW0603
    if SQUEEZE and STYLE != "grey" and _graded and progress > SQUEEZE_START:
        amount = min(1.0, (progress - SQUEEZE_START) / (1.0 - SQUEEZE_START)) ** SQUEEZE_BEND
        colour = 0.0
        if STYLE == "colour" and _colours is not None and progress > COLOUR_FROM:
            colour = COLOUR_STRENGTH * min(1.0, (progress - COLOUR_FROM) / (1.0 - COLOUR_FROM))
        if (
            amount - _squeezed >= 0.02
            or (amount >= 1.0 and _squeezed < 1.0)
            or abs(colour - _coloured) >= 0.03
        ):
            _squeezed = amount
            _coloured = colour
            try:
                _local_player().OverridePostProcessSettings(_grade(amount, colour), 0.0)
            except Exception:  # noqa: BLE001
                _refuse("squeezing the colour grade")


def draw(canvas: Any) -> None:
    """Draws the warp-in ring. Call every frame while the skill runs; it only lasts a moment."""
    if not WARP_IN:
        return
    since = time.perf_counter() - _began_at
    if not 0.0 <= since < WARP_IN_TIME:
        return
    width, height = float(canvas.SizeX), float(canvas.SizeY)
    middle_x, middle_y = width / 2.0, height / 2.0
    # It leaves fast and slows as it reaches the corners.
    reach = math.hypot(width, height) / 2.0 * 1.1 * (since / WARP_IN_TIME) ** 0.65
    colours = {"main": palette.main(), "second": palette.second(), "white": (255, 255, 255)}
    for size, which, thick in WARP_IN_RINGS:
        radius = reach * size
        if radius < 2.0:
            continue
        r, g, b = colours[which]
        line = unrealsdk.make_struct("Color", R=r, G=g, B=b, A=255)
        for layer in range(thick):
            ring = radius - layer
            before = (middle_x + ring, middle_y)
            for step in range(1, WARP_IN_SEGMENTS + 1):
                angle = math.tau * step / WARP_IN_SEGMENTS
                here = (middle_x + ring * math.cos(angle), middle_y + ring * math.sin(angle))
                canvas.Draw2DLine(before[0], before[1], here[0], here[1], line)
                before = here


def release() -> None:
    """Time lets go: the colour starts coming back and the view snaps in."""
    global _graded  # noqa: PLW0603
    try:
        crit.clear()  # the word is gone when the shooting starts
    except Exception:  # noqa: BLE001
        _refuse("crit")
    if _graded:
        try:
            let_go(BLEND_OUT)
        except Exception:  # noqa: BLE001
            _refuse("clearing colour grade")
        _graded = False
    if _normal_fov > 0.0:
        _set_fov(RELEASE_PUNCH)


def settle(seconds_since_release: float) -> None:
    """Called every frame after the release, easing the view back to normal."""
    if _normal_fov <= 0.0:
        return
    left = max(0.0, 1.0 - seconds_since_release / RELEASE_SETTLE)
    _set_fov(RELEASE_PUNCH * left)


def end(cool: bool = True) -> None:
    """
    Puts everything back as it was. Safe to call at any time, any number of times. With
    `cool`, a glow left from the drop cools off slowly instead of going at once.
    """
    global _controller, _graded, _normal_fov, _shutter_on, _shutter_due  # noqa: PLW0603
    _shutter_due = False
    _set_grain(False)
    if cool and _glow_phase:
        glow_cool()
        _shutter_on = False
    else:
        glow_stop()
    if _shutter_on:
        _shutter_on = False
        try:
            let_go(0.1)
        except Exception:  # noqa: BLE001
            _refuse("clearing the shutter")
    if _graded:
        try:
            let_go(0.1)
        except Exception:  # noqa: BLE001
            _refuse("clearing colour grade")
        _graded = False
    if _controller is not None and _normal_fov > 0.0:
        _set_fov(0.0)
    _controller = None
    _normal_fov = 0.0
