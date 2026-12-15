"""
The keys for jumping to a clone. Both can be rebound in the mod's own keybind settings.

They live in their own file and only ever look the skill up when pressed, so reloading the
skill while working on it never leaves a key pointing at old code.
"""

from __future__ import annotations

import sys
from typing import Any

from mods_base import DropdownOption, keybind


def _skill() -> Any:
    return sys.modules.get("seventh_slot.fan_the_hammer")


def _on_jump() -> Any:
    skill = _skill()
    if skill is None:
        return None
    return skill.on_jump_key()


def _on_back() -> Any:
    skill = _skill()
    if skill is None:
        return None
    return skill.on_back_key()


HOLD = keybind(
    "Hold to pick a clone",
    "F",
    callback=lambda: None,
    description=(
        "Hold this through Fan the Hammer's wind-up to pick a clone to jump to. Set it to the "
        "same key as your action skill."
    ),
)
JUMP = keybind(
    "Jump to clone",
    "One",
    callback=_on_jump,
    description=(
        "While holding the pick key during Fan the Hammer, press this to swap places with the "
        "marked clone. At any other time the key does what it normally does."
    ),
)
BACK = keybind(
    "Jump back",
    "Two",
    callback=_on_back,
    description=(
        "While holding the pick key, press this to go back to where your last clone jump left "
        "from, at any time. Otherwise the key does what it normally does."
    ),
)
ALL = [HOLD, JUMP, BACK]

# Controller buttons. The SDK's keybind menu won't take controller buttons, so these are
# dropdowns in the mod's options instead, which a controller can work. They act alongside the
# keyboard keys above: hold the pick button through the wind-up, press the jump button.
PAD_BUTTONS = {
    "LB": "XboxTypeS_LeftShoulder",
    "RB": "XboxTypeS_RightShoulder",
    "LT": "XboxTypeS_LeftTrigger",
    "RT": "XboxTypeS_RightTrigger",
    "A": "XboxTypeS_A",
    "B": "XboxTypeS_B",
    "X": "XboxTypeS_X",
    "Y": "XboxTypeS_Y",
    "D-pad up": "XboxTypeS_DPad_Up",
    "D-pad down": "XboxTypeS_DPad_Down",
    "D-pad left": "XboxTypeS_DPad_Left",
    "D-pad right": "XboxTypeS_DPad_Right",
    "Left stick click": "XboxTypeS_LeftThumbStick",
    "Right stick click": "XboxTypeS_RightThumbStick",
    "Back / View": "XboxTypeS_Back",
}
PAD_HOLD = DropdownOption(
    "Controller: hold to pick a clone", "LB", list(PAD_BUTTONS),
    description="Hold this through Reverie's wind-up to pick a clone. Best left on your action skill button.",
)
PAD_JUMP = DropdownOption(
    "Controller: jump to clone", "Y", list(PAD_BUTTONS),
    description="While holding the pick button, press this to swap places with the marked clone. "
                "At any other time the button does what it normally does.",
)
PAD_BACK = DropdownOption(
    "Controller: jump back", "B", list(PAD_BUTTONS),
    description="While holding the pick button, press this to go back to where your last jump left from. "
                "At any other time the button does what it normally does.",
)
OPTIONS = [PAD_HOLD, PAD_JUMP, PAD_BACK]


def pad(option: DropdownOption) -> str:
    """The game's name for the button an option is set to."""
    return PAD_BUTTONS.get(option.value, "")
