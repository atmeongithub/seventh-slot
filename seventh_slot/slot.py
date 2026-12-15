"""
Creates the seventh playable character and keeps it registered with the game.

How the game models a playable character (found by probing the live game):

- `PlayerClassDefinition`            - the class itself: pawn, skill tree, stats.
- `PlayerClassIdentifierDefinition`  - the class's name and its class mod / skin pools.
- `PlayerNameIdentifierDefinition`   - the character: name, icon, HUD bits, default save.
- `PlayerSaveGame`                   - the default profile a new game of that character starts from.

`WillowGlobals` holds the master lists (`PlayerNameIdentifiers`, `PlayerClassIdentifiers`) that
the character select screen is built from. A new `WillowGlobals` is made on every map load, so
registration has to be repeated each time.

The seventh character is Samuel Jakobs, the Gunslinger. Underneath he is still a clone of the
Commando: his own skills, action skill and body come later.
"""

from __future__ import annotations

from typing import Any

import unrealsdk
from unrealsdk import logging
from unrealsdk.unreal import UObject

KEEP_ALIVE = 0x4000

PACKAGE = "GD_Seventh"

# What gets cloned.
SRC_CLASS = "GD_Soldier.Character.CharClass_Soldier"
SRC_CLASS_ID = "GD_PlayerClassId.Soldier"
SRC_NAME_ID = "GD_PlayerNameId.Soldier"
SRC_SAVE = "GD_DefaultProfiles.Soldier.Profile_Soldier"

# Internal keys the game looks characters and classes up by. Keep these stable.
CHARACTER_KEY = "Samuel"
CLASS_KEY = "Gunslinger"

# What the player sees.
CHARACTER_NAME = "Samuel Jakobs"
CLASS_NAME = "Gunslinger"
ACTION_SKILL_NAME = "Reverie"
TAGLINE = "Heir to the Jakobs name. If it took more than one shot, you weren't using a Jakobs."
# The six originals use 0-5 and their level 30 variants use 6-11.
UI_SORT_ORDER = 12

_class_def: UObject | None = None
_class_id: UObject | None = None
_name_id: UObject | None = None


def _get_or_make(cls: str, outer: UObject | None, name: str, template: UObject | None) -> UObject:
    path = f"{outer._path_name()}.{name}" if outer is not None else name
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return unrealsdk.construct_object(cls, outer, name, KEEP_ALIVE, template)


def ensure_objects() -> bool:
    """
    Creates the seventh character's objects if they don't exist yet.

    Returns:
        True if the objects exist, False if the game hasn't loaded the originals to clone yet.
    """
    global _class_def, _class_id, _name_id  # noqa: PLW0603
    if _name_id is not None:
        return True

    try:
        src_class = unrealsdk.find_object("PlayerClassDefinition", SRC_CLASS)
        src_class_id = unrealsdk.find_object("PlayerClassIdentifierDefinition", SRC_CLASS_ID)
        src_name_id = unrealsdk.find_object("PlayerNameIdentifierDefinition", SRC_NAME_ID)
        src_save = unrealsdk.find_object("PlayerSaveGame", SRC_SAVE)
    except ValueError:
        return False

    pkg = _get_or_make("Package", None, PACKAGE, None)
    pkg_char = _get_or_make("Package", pkg, "Character", None)

    # Save files record the class by this path, so it must never change once saves exist.
    class_def = _get_or_make("PlayerClassDefinition", pkg_char, "CharClass_Seventh", src_class)
    class_id = _get_or_make(
        "PlayerClassIdentifierDefinition", pkg, "ClassId_Seventh", src_class_id,
    )
    name_id = _get_or_make("PlayerNameIdentifierDefinition", pkg, "NameId_Seventh", src_name_id)
    save = _get_or_make("PlayerSaveGame", pkg, "Profile_Seventh", src_save)

    class_id.ClassName = CLASS_KEY
    class_id.LocalizedClassName = CLASS_NAME.upper()
    class_id.LocalizedClassNameNonCaps = CLASS_NAME

    name_id.CharacterName = CHARACTER_KEY
    name_id.LocalizedCharacterName = CHARACTER_NAME
    name_id.LocalizedActionSkillDescription = ACTION_SKILL_NAME
    name_id.LocalizedPreferredWeaponDescription = TAGLINE
    name_id.CharacterClassId = class_id
    name_id.DefaultSaveGame = save
    name_id.UISortOrder = UI_SORT_ORDER
    name_id.XlastCharacterIdOffset = UI_SORT_ORDER
    name_id.IsDefaultNewCharacter = False

    class_def.CharacterNameId = name_id
    save.PlayerClassDefinition = class_def

    _class_def, _class_id, _name_id = class_def, class_id, name_id
    logging.info(f"[Seventh Slot] created {class_def._path_name()}")
    return True


def register(globals_obj: UObject) -> None:
    """Adds the seventh character to one WillowGlobals object's master lists, if missing."""
    if not ensure_objects():
        return
    assert _name_id is not None and _class_id is not None  # noqa: S101

    for array, obj in (
        (globals_obj.PlayerNameIdentifiers, _name_id),
        (globals_obj.PlayerClassIdentifiers, _class_id),
    ):
        address = obj._get_address()
        if not any(x is not None and x._get_address() == address for x in array):
            array.append(obj)


def register_everywhere() -> None:
    """Registers with every live WillowGlobals object."""
    if not ensure_objects():
        return
    # His own action skill icon, once the game has loaded the one it copies.
    from . import icon
    icon.apply(_name_id)
    # His own skill tree, once the Commando's it copies is loaded.
    from . import tree
    if _class_def is not None and _class_def.SkillTreePath != tree.TREE_PATH:
        tree.build(_class_def)
    for globals_obj in unrealsdk.find_all("WillowGlobals"):
        if not globals_obj.Name.startswith("Default__"):
            register(globals_obj)


def on_globals_lookup(obj: UObject, *_: Any) -> None:
    """Pre-hook for the WillowGlobals character lookups: make sure we're in the lists first."""
    register(obj)
