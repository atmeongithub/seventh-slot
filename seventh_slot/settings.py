"""
Player settings, shown in the mod's options (the SDK saves them). Everything reads them when it
needs them, through the small functions below, so a change takes effect on the next use.

- Reverie volume: the mod's sounds play through Windows, not the game, so the game's sliders
  don't reach them.
- Colour: how hard Reverie and the class mods' colour worlds hit the screen. "Soft" halves it;
  "Off" leaves the screen's colours alone (for anyone who'd rather avoid the flashing colour).
- Camera shake: Reverie's small rumble and jolt, scaled.
- Glitch scenery: how much of the world breaks into the glitch, or none (lighter on older PCs).
- Hallucinations: the quiet-time figures and scenes.
"""

from __future__ import annotations

from mods_base import BoolOption, DropdownOption, SliderOption

VOLUME = SliderOption(
    "Reverie volume", 100, 0, 100, step=5, is_integer=True,
    description="How loud Reverie's sounds are. They play through Windows, so the game's own volume sliders don't change them.",
)
COLOUR = DropdownOption(
    "Screen colour", "Full", ["Full", "Soft", "Off"],
    description="How hard Reverie's colour shifts and the class mods' colour worlds hit the screen. "
                "Soft is half strength; Off leaves the screen's colours alone (recommended if flashing colour bothers you).",
)
SHAKE = SliderOption(
    "Camera shake", 100, 0, 200, step=10, is_integer=True,
    description="Reverie's small rumble and jolt, as a percentage. 0 turns it off.",
)
DETAIL = DropdownOption(
    "Glitch scenery", "Full", ["Full", "Reduced", "Off"],
    description="How much of the world breaks into Reverie's glitch. Reduced or Off is lighter on older PCs.",
)
HALLUCINATIONS = BoolOption(
    "Hallucinations", True, "On", "Off",
    description="The quiet-time figures and scenes Samuel sees between fights.",
)
OPTIONS = [VOLUME, COLOUR, SHAKE, DETAIL, HALLUCINATIONS]


def volume() -> float:
    """0 to 1."""
    return max(0.0, min(1.0, VOLUME.value / 100.0))


def colour() -> str:
    return COLOUR.value


def shake() -> float:
    """0 to 2."""
    return max(0.0, SHAKE.value / 100.0)


def detail() -> float:
    """1 full, 0.5 reduced, 0 off."""
    return {"Full": 1.0, "Reduced": 0.5}.get(DETAIL.value, 0.0)


def hallucinations() -> bool:
    return bool(HALLUCINATIONS.value)
