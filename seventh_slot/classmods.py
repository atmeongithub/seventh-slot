"""
Samuel's class mods: a loot pool of his own, built the way the game builds everyone's.

THE POOL (see design/samuel-jakobs.md, "Class mods")
Nine mods, each a mood of his, each boosting three of his skills and two stats, and each with
its own look (and Reverie's colours while it's worn). Two legendaries boost five skills across
his trees. No capstones or one-point skills are ever on a mod.

RARITY, AS THE GAME DOES IT
A class mod is a definition (which skills and stats, its names, its look) plus parts rolled
from a rarity tier: the part that hands out skill points decides the rarity. Common: stats
only. Uncommon: one skill. Rare: two. Very rare: three. Legendary: its own definitions. The
name shifts to whichever of its skills rolled highest, as the Gunner becomes "Heavy Gunner".
The tiers are copies of the Commando's, pointed at Samuel's mods.

THE SKILL BOOSTS
For each skill a mod can boost there's a "grade modifier" stat that names the skill; a mod's
skill slots add points to it, exactly like the other classes' mods. (skills.py reads the
boosted grade, so the code skills feel the points too.)

DROPS
Each of the game's class mod rarity pools (enemies, chests, vendors and mission rewards all
draw from them) already has a slot for Samuel's class, weighted so it only rolls when he's
playing, but pointing at the Commando's mods. It's pointed at his own pools instead.

KEEPING THEM
The game can't write items it doesn't know into a save, so they'd vanish on reload. The mod
keeps its own record of the ones Samuel carries (saves/<save id>.json, next to this file) and
hands them back each time he arrives, the equipped one equipped.

THE LOOK
The Gunner's model (a boxy scope with three lenses) with its material recoloured. Its colour
zones, found by painting them red, green and blue and looking:
  A  the armour plates: the roof, the big side panels, the lens surround, the side handle
  B  the chassis under them: the box frame, the scope barrels, the lens rims
  C  the three lenses
plus a decal (tools/make_mod_skins.py) laid on the plates only.
"""

from __future__ import annotations

import json
import math
import os
import random
import time
import traceback
from typing import Any

import unrealsdk
from unrealsdk import logging
from unrealsdk.unreal import UObject

from . import palette

KEEP_ALIVE = 0x4000
SAMUEL_CLASS = "GD_Seventh.Character.CharClass_Seventh"
HERE = os.path.dirname(os.path.abspath(__file__))

SRC_MOD = "GD_ClassMods.A_Item_Soldier.ClassMod_Soldier_Gunner"
SRC_LEGENDARY = "GD_ClassMods.A_Item_Soldier.ClassMod_Soldier_Z_LegendarySoldier"
SRC_TITLE = "GD_ClassMods.Title.Title_ClassMod"
SRC_BASE = "GD_ItemGrades.ClassMods.BalDef_ClassMod_Soldier"
SRC_GRADE_MODIFIER = "GD_Soldier_Skills.SkillGradeModifiers.Overload"
MANUFACTURER = "GD_Manufacturers.Manufacturers.Jakobs"
# The rarity tiers: (our name, the Commando's tier copied, the Commando's pool copied).
TIERS = (
    ("01_Common", "BalDef_ClassMod_Soldier_01_Common", "Pool_ClassMod_Soldier_01_Common"),
    ("02_Uncommon", "BalDef_ClassMod_Soldier_02_Uncommon", "Pool_ClassMod_Soldier_02_Uncommon"),
    ("03_Rare", "BalDef_ClassMod_Soldier_03_Rare", "Pool_ClassMod_Soldier_03_Rare"),
    ("04_VeryRare", "BalDef_ClassMod_Soldier_04_VeryRare", "Pool_ClassMod_Soldier_04_VeryRare"),
    ("05_Legendary", "BalDef_ClassMod_Soldier_05_Legendary", "Pool_ClassMod_Soldier_05_Legendary"),
)
# The game's rarity pools, and which of our tiers each one's Gunslinger slot should draw from.
RARITY_POOLS = {
    "GD_Itempools.ClassModPools.Pool_ClassMod_01_Common": "01_Common",
    "GD_Itempools.ClassModPools.Pool_ClassMod_02_Uncommon": "02_Uncommon",
    "GD_Itempools.ClassModPools.Pool_ClassMod_04_Rare": "03_Rare",
    "GD_Itempools.ClassModPools.Pool_ClassMod_05_VeryRare": "04_VeryRare",
    "GD_Itempools.ClassModPools.Pool_ClassMod_06_Legendary": "05_Legendary",
    "GD_Itempools.ClassModPools.Pool_ClassMod_06_SlayerOfTerramorphous": "05_Legendary",
}

# The stats a mod can carry: (stat, how it's applied, the game's class mod curve, per grade).
# Fire rate, reload and spread go down to get better, so they use the negative curves.
A = "D_Attributes."
M = "GD_ClassMods.Misc."
STATS = {
    "fire rate": (A + "Weapon.WeaponFireInterval", 0, M + "Init_StatBonus_Weak_Negative", -0.01),
    "reload": (A + "Weapon.WeaponReloadSpeed", 0, M + "Init_StatBonus_Weak_Negative", -0.01),
    "accuracy": (A + "Weapon.WeaponSpread", 0, M + "Init_StatBonus_Weak_Negative", -0.01),
    "crit damage": (A + "GameplayAttributes.PlayerCriticalHitBonus", 0, M + "Init_StatBonus_Weak", 0.01),
    "gun damage": (A + "Weapon.WeaponDamage", 0, M + "Init_StatBonus_Weak", 0.01),
    "mag size": (A + "Weapon.WeaponClipSize", 0, M + "Init_StatBonus_Medium", 0.01),
    "cooldown": (A + "ActiveSkillCooldownResource.ActiveSkillCooldownConsumptionRate", 0, M + "Init_StatBonus_Medium", 0.01),
    "move speed": (A + "GameplayAttributes.FootSpeed", 0, M + "Init_StatBonus_Weak", 0.01),
    "max health": (A + "HealthResourcePool.HealthMaxValue_Player", 0, M + "Init_StatBonus_Medium", 0.01),
}

# The nine. key: (palette, name, (names when skill 1, 2 or 3 rolled highest), skills, stats)
MODS: dict[str, tuple[str, str, tuple[str, str, str], tuple[str, str, str], tuple[str, str]]] = {
    "Blood": ("blood", "Bloodshot", ("Trigger-Happy", "Hothead", "Shellshocked"),
              ("Itchy Finger", "Short Fuse", "Shell Shock"), ("fire rate", "reload")),
    "Gold": ("gold", "Divine Proportion", ("Golden Eye", "Golden Angle", "Golden Hour"),
             ("Crosshair Eye", "Ricochet Geometry", "Last Rites"), ("crit damage", "accuracy")),
    "Void": ("void", "Voidtouched", ("Hollow", "Legion", "Tangled"),
             ("Second Self", "Multitudes", "Entangled"), ("cooldown", "max health")),
    "Jakobs": ("jakobs", "Old Flame", ("Heirloom", "Steady Flame", "Phantom Flame"),
               ("Family Iron", "Steady Hand", "Phantom Rounds"), ("gun damage", "mag size")),
    "Frost": ("frost", "Cold Read", ("Long Read", "Backread", "Clear Read"),
              ("Long Look", "Crit Seekers", "Steady Echoes"), ("crit damage", "accuracy")),
    "Mirage": ("mirage", "Mirage", ("Heat Haze", "Fata Morgana", "Oasis"),
               ("Quick Draw", "Borrowed Time", "Superposition"), ("cooldown", "move speed")),
    "Neon": ("neon", "Afterimage", ("Double Take", "Ghost Trail", "Phase Shift"),
             ("Deja Vu", "Echoes", "Out of Phase"), ("fire rate", "move speed")),
    "Ink": ("ink", "Rorschach", ("Inkblot", "Mirror Blot", "Black Butterfly"),
            ("Last Rites", "Steady Echoes", "Second Self"), ("crit damage", "max health")),
    "Absinthe": ("absinthe", "Green Fairy", ("Louche", "Wormwood", "Sugar Cube"),
                 ("Full Cylinders", "Superposition", "Echoes"), ("mag size", "cooldown")),
}
# The legendaries. key: (palette, name, five skills, two stats)
LEGENDARIES: dict[str, tuple[str, str, tuple[str, ...], tuple[str, str]]] = {
    "Prism": ("prism", "Legendary Gunslinger",
              ("Crosshair Eye", "Quick Draw", "Second Self", "Phantom Rounds", "Steady Echoes"),
              ("cooldown", "gun damage")),
    "Dreamer": ("dreamer", "Legendary Dreamer",
                ("Multitudes", "Superposition", "Borrowed Time", "Long Look", "Entangled"),
                ("cooldown", "crit damage")),
}
# Handed to a character the first time this system sees them (they had these five before).
STARTERS = ("Blood", "Gold", "Void", "Jakobs", "Frost")
DEFAULT_PALETTE = "rainbow"  # no class mod: pure RGB

SRC_MATERIAL = "Item_ClassMods.Mat.Mati_ClassMod_Soldier_Gunner"
SKIN_FILE = os.path.join(HERE, "assets", "SJ_ModSkins3.upk")
SKIN_PACKAGE = "SJ_ModSkins3"
SKINS = True  # fresh materials (a copy of the Gunner's crashed the game), confirmed in game
# Per mod: plates, chassis, lenses, and the decal's colour (red, green, blue, 0-255). The
# lenses take the colour over their own glass tint, so they're kept saturated.
LOOKS: dict[str, dict[str, tuple[int, int, int]]] = {
    "Blood": {"A": (170, 6, 16), "B": (26, 8, 10), "C": (0, 230, 220), "decal": (255, 60, 110)},
    "Gold": {"A": (255, 138, 0), "B": (44, 28, 8), "C": (255, 120, 0), "decal": (255, 250, 210)},
    "Void": {"A": (110, 30, 230), "B": (12, 8, 22), "C": (40, 255, 120), "decal": (60, 255, 140)},
    "Jakobs": {"A": (215, 135, 35), "B": (72, 32, 12), "C": (255, 150, 30), "decal": (90, 44, 14)},
    "Frost": {"A": (190, 225, 255), "B": (20, 38, 62), "C": (255, 30, 70), "decal": (40, 150, 255)},
    "Mirage": {"A": (230, 175, 105), "B": (110, 60, 40), "C": (20, 230, 215), "decal": (255, 120, 90)},
    "Neon": {"A": (255, 20, 160), "B": (10, 8, 16), "C": (0, 230, 255), "decal": (0, 230, 255)},
    "Ink": {"A": (235, 228, 212), "B": (12, 10, 10), "C": (230, 0, 20), "decal": (8, 6, 6)},
    "Absinthe": {"A": (70, 210, 60), "B": (18, 40, 16), "C": (250, 220, 120), "decal": (240, 220, 140)},
    "Prism": {"A": (235, 235, 245), "B": (30, 20, 50), "C": (255, 40, 220), "decal": (60, 230, 255)},
    "Dreamer": {"A": (30, 50, 170), "B": (10, 10, 30), "C": (255, 200, 60), "decal": (255, 215, 110)},
}
LENS_GLOW = 2.4
DECAL_STRENGTH = 1.6
DECAL_ON_PLATES = (1.0, 0.0, 0.0, 0.0)  # which zones the decal is laid on: A only

SAVE_DIR = os.path.join(HERE, "saves")
SAVE_EVERY = 2.0  # seconds between checks for a change worth writing

_defs: dict[str, UObject] = {}  # key -> its ClassModDefinition (the nine and the legendaries)
_tiers: dict[str, UObject] = {}  # tier name -> its balance
_pools: dict[str, UObject] = {}  # tier name -> its item pool
_grade_attrs: dict[str, UObject] = {}  # skill name -> its grade modifier
_ready = False
_last_pawn = 0
_last_save_check = 0.0
_last_written = ""
_restored_for = None


def _find(cls: str, path: str) -> Any:
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


def _get_or_make(cls: str, outer: UObject | None, name: str, template: UObject | None) -> UObject:
    path = f"{outer._path_name()}.{name}" if outer is not None else name
    found = _find(cls, path)
    if found is not None:
        return found
    return unrealsdk.construct_object(cls, outer, name, KEEP_ALIVE, template)


def _init(value: float, attribute: Any = None, init: Any = None) -> Any:
    return unrealsdk.make_struct(
        "AttributeInitializationData", BaseValueConstant=value, BaseValueAttribute=attribute,
        InitializationDefinition=init, BaseValueScaleConstant=1.0,
    )


# ---- building ------------------------------------------------------------------------------

def _skill_definition(name: str) -> UObject | None:
    from . import tree  # noqa: PLC0415  (the name on screen may differ from the one the code uses)

    for skill in unrealsdk.find_all("SkillDefinition", exact=False):
        try:
            if skill._path_name().startswith("GD_Seventh.") and tree.internal(str(skill.SkillName)) == name:
                return skill
        except Exception:  # noqa: BLE001
            continue
    return None


def _grade_attr(pkg: UObject, name: str) -> UObject:
    """The stat a class mod adds to, to give a skill points: a copy of Axton's, naming ours."""
    if name in _grade_attrs:
        return _grade_attrs[name]
    skill = _skill_definition(name)
    if skill is None:
        raise ValueError(f"no skill {name}")
    template = unrealsdk.find_object("AttributeDefinition", SRC_GRADE_MODIFIER)
    holder = _get_or_make("Package", pkg, "SkillGradeModifiers", None)
    attr = _get_or_make(template.Class.Name, holder, skill.Name, template)
    owner_ctx, skill_ctx = template.ContextResolverChain[0], template.ContextResolverChain[1]
    ctx_a = _get_or_make(owner_ctx.Class.Name, attr, "Owner", owner_ctx)
    ctx_b = _get_or_make(skill_ctx.Class.Name, attr, "Skill", skill_ctx)
    ctx_b.AssociatedSkill = skill
    path = ctx_b.AssociatedSkillPathName
    names = [str(n) for n in path.PathComponentNames]
    parts = skill._path_name().split(".")  # GD_Seventh, Melancholia, CrosshairEye
    names[-len(parts):] = parts
    path.PathComponentNames = tuple(names)
    ctx_b.AssociatedSkillPathName = path
    value_res = template.ValueResolverChain[0]
    val = _get_or_make(value_res.Class.Name, attr, "Grade", value_res)
    attr.ContextResolverChain = [ctx_a, ctx_b]
    attr.ValueResolverChain = [val]
    _grade_attrs[name] = attr
    _present(pkg, attr, str(skill.SkillName))
    return attr


# Skills a mod gives fewer points in than its usual most: (mod, skill) -> the most points.
# Second Self on the Legendary Gunslinger: +5 more clones on top of everything else was too many.
SKILL_POINT_CAPS = {("Prism", "Second Self"): 3}
FULL_SKILL_POINTS = 5  # what a legendary's skill slot reaches at the top
LEGENDARY_UPGRADES = 3  # upgrades each skill slot of a legendary gets

# The card's skill lines ("+5 Two Fang Skill"): each skill boost needs a presentation, which
# the card looks up by attribute. A copy of Axton's, naming our skill, added to the game's
# default list and to each of our mods' own (as the DLC characters' legendaries do).
SRC_PRESENTATION = "GD_AttributePresentation.Skills_Soldier.AttrPresent_Overload"
DEFAULT_PRESENTATIONS = "GD_AttributePresentation._AttributeList.DefaultPresentationList"
_presentations: dict[str, UObject] = {}


def _present(pkg: UObject, attr: UObject, shown: str) -> UObject | None:
    if attr.Name in _presentations:
        return _presentations[attr.Name]
    try:
        template = unrealsdk.find_object("AttributePresentationDefinition", SRC_PRESENTATION)
        holder = _get_or_make("Package", pkg, "SkillPresentations", None)
        pres = _get_or_make("AttributePresentationDefinition", holder, f"AttrPresent_{attr.Name}", template)
        pres.Attribute = attr
        pres.Description = f"{shown} Skill"
        listing = unrealsdk.find_object("AttributePresentationListDefinition", DEFAULT_PRESENTATIONS)
        if not any(p is not None and p._path_name() == pres._path_name() for p in listing.Attributes):
            listing.Attributes = [*listing.Attributes, pres]
    except Exception:  # noqa: BLE001
        logging.error(f"[Seventh Slot] card text for {shown} failed:\n" + traceback.format_exc())
        return None
    _presentations[attr.Name] = pres
    return pres


def _set_stat(slot: Any, stat: str) -> None:
    path, modifier, init_path, per = STATS[stat]
    slot.AttributeToModify = unrealsdk.find_object("AttributeDefinition", path)
    slot.ModifierType = modifier
    init = unrealsdk.find_object("AttributeInitializationDefinition", init_path)
    slot.BaseModifierValue = _init(0.0, None, init)
    slot.PerGradeUpgrade = _init(per, None, init)
    slot.ConstraintAttribute = None


def _ui_stats(mod: UObject, stats: tuple[str, str]) -> None:
    """The item card's stat lines: one per stat, on Samuel alone (not his team)."""
    model = mod.UIStatList[0]
    lines = []
    for stat in stats:
        entry = unrealsdk.make_struct(
            model._type.Name,
            bDisplayAsModifierOnly=model.bDisplayAsModifierOnly,
            AttributeStyle=model.AttributeStyle,
            SupplementalAttributeStyle=model.SupplementalAttributeStyle,
            StatCombinationMethod=model.StatCombinationMethod,
            Attribute=unrealsdk.find_object("AttributeDefinition", STATS[stat][0]),
            ConstraintAttribute=None,
        )
        lines.append(entry)
    mod.UIStatList = lines


def _build_mod(pkg: UObject, key: str, legendary: bool) -> UObject:
    if legendary:
        pal, shown, skills, stats = LEGENDARIES[key]
        variants: tuple[str, ...] = ()
    else:
        pal, shown, variants, skills, stats = MODS[key]
    template = unrealsdk.find_object("ClassModDefinition", SRC_LEGENDARY if legendary else SRC_MOD)
    mod = _get_or_make("ClassModDefinition", pkg, f"ClassMod_Samuel_{key}", template)
    mod.RequiredPlayerClass = unrealsdk.find_object("PlayerClassIdentifierDefinition", "GD_Seventh.ClassId_Seventh")
    mod.ManufacturerOverride = unrealsdk.find_object("ManufacturerDefinition", MANUFACTURER)
    # Names: the plain one, then one per skill slot for when that slot rolled highest.
    prefixes = []
    for k, source in enumerate(template.PrefixList):
        if k > len(variants):
            break
        prefix = _get_or_make("ItemNamePartDefinition", pkg, f"Prefix_{key}_{k}", source)
        prefix.PartName = shown if k == 0 else variants[k - 1]
        prefixes.append(prefix)
    mod.PrefixList = prefixes
    # The slots: stats first, then the skills in order. Anything else on the template goes.
    slots = list(template.AttributeSlotEffects)
    kept = []
    stat_slots = {"PrimaryStatBonus": stats[0], "PrimaryStatBonus02": stats[1]}
    seen_stats = set()
    skill_index = 0
    for slot in slots:
        name = str(slot.SlotName)
        if name in stat_slots and name not in seen_stats:
            seen_stats.add(name)
            kept.append((slot, "stat", stat_slots[name]))
        elif name.startswith("Skill") and skill_index < len(skills):
            kept.append((slot, "skill", skills[skill_index]))
            skill_index += 1
    mod.AttributeSlotEffects = [slot for slot, _kind, _what in kept]
    for k, (_slot, kind, what) in enumerate(kept):
        slot = mod.AttributeSlotEffects[k]
        if kind == "stat":
            _set_stat(slot, what)
        else:
            slot.AttributeToModify = _grade_attr(pkg.Outer, what)
            most = SKILL_POINT_CAPS.get((key, what))
            if most is not None:
                # A slot's points are a base from the item's level (4 at level 50 and up, less
                # below) plus this much for each of its upgrades (3 on a legendary, 0.34 each:
                # 4 + 1.02 = 5). To top out lower, the upgrades are made to take points away:
                # 4 - 0.98 = 3. Below level 50 it stays that many short of the mod's other skills.
                per = 0.34
                for source in template.AttributeSlotEffects:
                    if str(source.SlotName) == str(slot.SlotName):
                        per = float(source.PerGradeUpgrade.BaseValueConstant)
                grown = slot.PerGradeUpgrade
                grown.BaseValueConstant = per - (FULL_SKILL_POINTS - most) / LEGENDARY_UPGRADES
                slot.PerGradeUpgrade = grown
    if skill_index < len(skills):
        logging.warning(f"[Seventh Slot] {key}: only {skill_index} skill slots for {len(skills)} skills")
    _ui_stats(mod, stats)
    # Its skill lines on the card (the template's own, naming Axton's skills, go).
    mod.CustomPresentations = [
        _presentations[s.AttributeToModify.Name] for s in mod.AttributeSlotEffects
        if s.AttributeToModify is not None and s.AttributeToModify.Name in _presentations
    ]
    if SKINS:
        try:
            _skin(pkg, mod, key, legendary)
        except Exception:  # noqa: BLE001
            logging.error(f"[Seventh Slot] class mod skin {key} failed:\n" + traceback.format_exc())
    _defs[key] = mod
    return mod


def _build_tiers(pkg: UObject) -> None:
    src_base = unrealsdk.find_object("ClassModBalanceDefinition", SRC_BASE)
    base = _get_or_make("ClassModBalanceDefinition", pkg, "BalDef_ClassMod_Samuel", src_base)
    base.ClassModDefinitions = [_defs[key] for key in MODS]
    for name, src_tier, src_pool in TIERS:
        tier_src = unrealsdk.find_object("ClassModBalanceDefinition", f"GD_ItemGrades.ClassMods.{src_tier}")
        if name == "05_Legendary":
            # The legendaries' tier is built fresh, not copied: a copy of the Commando's kept
            # rolling his Legendary Soldier whatever its lists said (he's cached inside it).
            # It shares his parts, and reads its mods from a base of its own listing ours.
            legend_base = _get_or_make("ClassModBalanceDefinition", pkg, "BalDef_ClassMod_Samuel_Legendaries", src_base)
            legend_base.ClassModDefinitions = [_defs[key] for key in LEGENDARIES]
            tier = _get_or_make("ClassModBalanceDefinition", pkg, f"BalDef_ClassMod_Samuel_{name}_Fresh", None)
            tier.RuntimePartListCollection = tier_src.RuntimePartListCollection
            tier.bInterpolateExpLevel = tier_src.bInterpolateExpLevel
            tier.BaseDefinition = legend_base
            tier.ClassModDefinitions = [_defs[key] for key in LEGENDARIES]
        else:
            tier = _get_or_make("ClassModBalanceDefinition", pkg, f"BalDef_ClassMod_Samuel_{name}", tier_src)
            tier.BaseDefinition = base
        _tiers[name] = tier
        pool_src = unrealsdk.find_object("ItemPoolDefinition", f"GD_Itempools.ClassModPools.{src_pool}")
        pool = _get_or_make("ItemPoolDefinition", pkg, f"Pool_ClassMod_Samuel_{name}", pool_src)
        entry = pool.BalancedItems[0]
        pool.BalancedItems = [unrealsdk.make_struct(
            entry._type.Name, ItmPoolDefinition=None, InvBalanceDefinition=tier,
            Probability=_init(1.0), bDropOnDeath=entry.bDropOnDeath,
        )]
        _pools[name] = pool


def hook_drops() -> int:
    """Points the game's rarity pools' Gunslinger slot at Samuel's own pools. Returns how many."""
    class_id = _find("PlayerClassIdentifierDefinition", "GD_Seventh.ClassId_Seventh")
    weight = class_id.ClassDropInitializationDefinition if class_id is not None else None
    if weight is None or not _pools:
        return 0
    hooked = 0
    for path, tier in RARITY_POOLS.items():
        pool = _find("ItemPoolDefinition", path)
        if pool is None:
            continue
        for k in range(len(pool.BalancedItems)):
            entry = pool.BalancedItems[k]
            init = entry.Probability.InitializationDefinition
            if init is not None and init._path_name() == weight._path_name():
                entry.ItmPoolDefinition = _pools[tier]
                hooked += 1
    return hooked


def ensure_objects() -> bool:
    """Builds the mods, tiers and pools once, and hooks them into the drops."""
    global _ready  # noqa: PLW0603
    if _ready:
        return True
    pkg_root = _find("Package", "GD_Seventh")
    if pkg_root is None or _find("ClassModDefinition", SRC_MOD) is None or _skill_definition("Second Self") is None:
        return False
    try:
        pkg = _get_or_make("Package", pkg_root, "ClassMods", None)
        _load_skins()
        for key in MODS:
            _build_mod(pkg, key, legendary=False)
        for key in LEGENDARIES:
            _build_mod(pkg, key, legendary=True)
        _build_tiers(pkg)
        hooked = hook_drops()
    except Exception:  # noqa: BLE001
        logging.error("[Seventh Slot] class mods failed to build:\n" + traceback.format_exc())
        return False
    _ready = True
    logging.info(f"[Seventh Slot] class mods: {len(MODS)} and {len(LEGENDARIES)} legendary, "
                 f"{len(_tiers)} tiers, {hooked} drop slots hooked")
    return True


# ---- the look ------------------------------------------------------------------------------

def _load_skins() -> None:
    if _find("Texture2D", f"{SKIN_PACKAGE}.Decal_Blood") is not None:
        return
    if os.path.exists(SKIN_FILE):
        try:
            unrealsdk.load_package(SKIN_FILE).ObjectFlags |= KEEP_ALIVE
        except Exception:  # noqa: BLE001
            logging.warning("[Seventh Slot] couldn't load the class mod skins")


def _linear(rgb: tuple[int, int, int], scale: float = 1.0) -> Any:
    return unrealsdk.make_struct("LinearColor", R=rgb[0] / 255 * scale, G=rgb[1] / 255 * scale,
                                 B=rgb[2] / 255 * scale, A=1.0)


def _skin(pkg_mods: UObject, mod: UObject, key: str, legendary: bool) -> None:
    """One mod's look: a fresh material (never a copy: that crashed), our decal, its loot beam."""
    source = unrealsdk.find_object("MaterialInstanceConstant", SRC_MATERIAL)
    name = f"Mati_ClassMod_Samuel_{key}_v3"
    mic = _find("MaterialInstanceConstant", f"{pkg_mods._path_name()}.{name}")
    if mic is None:
        mic = unrealsdk.construct_object("MaterialInstanceConstant", pkg_mods, name, KEEP_ALIVE)
    mic.SetParent(source.Parent)
    for entry in source.TextureParameterValues:
        if entry.ParameterValue is not None:
            mic.SetTextureParameterValue(entry.ParameterName, entry.ParameterValue)
    for entry in source.VectorParameterValues:
        mic.SetVectorParameterValue(entry.ParameterName, entry.ParameterValue)
    look = LOOKS[key]
    for zone in ("A", "B", "C"):
        colour = look[zone]
        glow = LENS_GLOW if zone == "C" else 1.0
        mic.SetVectorParameterValue(f"p_{zone}ColorShadow", _linear(colour, 0.22 * glow))
        mic.SetVectorParameterValue(f"p_{zone}ColorMidtone", _linear(colour, glow))
        light = tuple(min(255, int(c * 0.7 + 255 * 0.3)) for c in colour)
        mic.SetVectorParameterValue(f"p_{zone}ColorHilight", _linear(light, glow))
    mic.SetVectorParameterValue("p_DecalColor", _linear(look["decal"], DECAL_STRENGTH))
    r, g, b, a = DECAL_ON_PLATES
    mic.SetVectorParameterValue("p_DecalChannel", unrealsdk.make_struct("LinearColor", R=r, G=g, B=b, A=a))
    decal = _find("Texture2D", f"{SKIN_PACKAGE}.Decal_{key}")
    if decal is not None:
        decal.ObjectFlags |= KEEP_ALIVE
        mic.SetTextureParameterValue("p_Decal", decal)
    mod.OverrideMaterial = mic
    mod.NonCompositeSkeletalMesh = unrealsdk.find_object("ClassModDefinition", SRC_MOD).NonCompositeSkeletalMesh
    if legendary:
        # Legendaries keep the game's own orange beam: that's how you know.
        mod.LootBeamColorOverride = unrealsdk.make_struct("Color", R=0, G=0, B=0, A=0)
    else:
        main = look["A"]
        mod.LootBeamColorOverride = unrealsdk.make_struct("Color", R=main[0], G=main[1], B=main[2], A=255)


# ---- making items --------------------------------------------------------------------------

def _title() -> UObject:
    return unrealsdk.find_object("ItemNamePartDefinition", SRC_TITLE)


def item_data(key: str, tier: str, level: int, rng: random.Random | None = None) -> Any:
    """A full description of one of Samuel's mods at a rarity tier, its parts rolled."""
    rng = rng or random.Random()
    balance = _tiers[tier]
    parts = balance.RuntimePartListCollection

    def pick(data: Any) -> Any:
        choices = [entry.Part for entry in data.WeightedParts if entry.Part is not None]
        return rng.choice(choices) if choices else None

    mod = _defs[key]
    return unrealsdk.make_struct(
        "ItemDefinitionData",
        ItemDefinition=mod,
        BalanceDefinition=balance,
        ManufacturerDefinition=unrealsdk.find_object("ManufacturerDefinition", MANUFACTURER),
        ManufacturerGradeIndex=level,
        AlphaItemPartDefinition=pick(parts.AlphaPartData),
        BetaItemPartDefinition=pick(parts.BetaPartData),
        GammaItemPartDefinition=pick(parts.GammaPartData),
        MaterialItemPartDefinition=pick(parts.MaterialPartData),
        PrefixItemNamePartDefinition=mod.PrefixList[0],
        TitleItemNamePartDefinition=_title(),
        GameStage=level,
        UniqueId=rng.randint(1, 2_000_000_000),
    )


def _body(pc: UObject) -> UObject | None:
    pawn = pc.Pawn
    if pawn is not None and "Vehicle" in pawn.Class.Name:
        pawn = pawn.Driver
    return pawn


def _is_samuel(pc: UObject) -> bool:
    try:
        return pc.PlayerClass is not None and pc.PlayerClass._path_name() == SAMUEL_CLASS
    except Exception:  # noqa: BLE001
        return False


def _equipped(inv: UObject) -> UObject | None:
    found = inv.GetCurrentClassMod()
    if isinstance(found, tuple):
        found = found[0]
    return found


def _key_of(item: UObject | None) -> str | None:
    """Which of Samuel's mods an item is, if it's one of them."""
    if item is None:
        return None
    try:
        definition = item.DefinitionData.ItemDefinition
    except Exception:  # noqa: BLE001
        return None
    for key, mod in _defs.items():
        if definition is mod:
            return key
    return None


def _level(pc: UObject) -> int:
    try:
        return max(1, int(pc.PlayerReplicationInfo.ExpLevel))
    except Exception:  # noqa: BLE001
        return 1


def _add(inv: UObject, data: Any) -> UObject | None:
    before = {item._get_address() for item in inv.Backpack}
    inv.AddBackpackItemFromDefinitionData(data)
    new = [item for item in inv.Backpack if item._get_address() not in before]
    return new[0] if new else None


def drop_samples(pc: UObject, tier: str = "04_VeryRare", keys: tuple[str, ...] | None = None) -> int:
    """Drops one of each of Samuel's mods (or the named ones) at his feet, fanned out."""
    if not ensure_objects():
        return 0
    pawn = _body(pc)
    if pawn is None or pawn.InvManager is None:
        return 0
    inv = pawn.InvManager
    keys = keys or tuple(MODS)
    here = pawn.Location
    yaw = pc.Rotation.Yaw * math.pi / 32768
    dropped = 0
    for index, key in enumerate(keys):
        use = "05_Legendary" if key in LEGENDARIES else tier
        item = _add(inv, item_data(key, use, _level(pc)))
        if item is None:
            continue
        ang = yaw + (index - (len(keys) - 1) / 2) * 0.3
        spot = unrealsdk.make_struct("Vector", X=here.X + math.cos(ang) * 240, Y=here.Y + math.sin(ang) * 240, Z=here.Z + 40)
        toss = unrealsdk.make_struct("Vector", X=math.cos(ang) * 60, Y=math.sin(ang) * 60, Z=120)
        inv.RemoveFromInventory(item)
        item.DropFrom(spot, toss)
        dropped += 1
    return dropped


# ---- keeping them --------------------------------------------------------------------------

def _save_path(pc: UObject) -> str | None:
    try:
        save_id = int(pc.GetCachedSaveGame().SaveGameId)
    except Exception:  # noqa: BLE001
        return None
    return os.path.join(SAVE_DIR, f"{save_id}.json")


def _path(obj: Any) -> str | None:
    return obj._path_name() if obj is not None else None


def _record(item: UObject, equipped: bool) -> dict[str, Any]:
    d = item.DefinitionData
    return {
        "def": _path(d.ItemDefinition), "balance": _path(d.BalanceDefinition),
        "maker": _path(d.ManufacturerDefinition), "grade": int(d.ManufacturerGradeIndex),
        "alpha": _path(d.AlphaItemPartDefinition), "beta": _path(d.BetaItemPartDefinition),
        "gamma": _path(d.GammaItemPartDefinition), "material": _path(d.MaterialItemPartDefinition),
        "prefix": _path(d.PrefixItemNamePartDefinition), "title": _path(d.TitleItemNamePartDefinition),
        "stage": int(d.GameStage), "id": int(d.UniqueId), "equipped": equipped,
    }


def _from_record(rec: dict[str, Any]) -> Any:
    def obj(cls: str, path: str | None) -> Any:
        return _find(cls, path) if path else None

    balance = obj("ClassModBalanceDefinition", rec["balance"])
    if balance is None and rec.get("balance"):
        # A tier that's since been renamed: the current one of the same rarity.
        for name, tier in _tiers.items():
            if name in rec["balance"]:
                balance = tier
    return unrealsdk.make_struct(
        "ItemDefinitionData",
        ItemDefinition=obj("ClassModDefinition", rec["def"]),
        BalanceDefinition=balance,
        ManufacturerDefinition=obj("ManufacturerDefinition", rec["maker"]),
        ManufacturerGradeIndex=rec["grade"],
        AlphaItemPartDefinition=obj("ClassModPartDefinition", rec["alpha"]),
        BetaItemPartDefinition=obj("ClassModPartDefinition", rec["beta"]),
        GammaItemPartDefinition=obj("ClassModPartDefinition", rec["gamma"]),
        MaterialItemPartDefinition=obj("ClassModPartDefinition", rec["material"]),
        PrefixItemNamePartDefinition=obj("ItemNamePartDefinition", rec["prefix"]),
        TitleItemNamePartDefinition=obj("ItemNamePartDefinition", rec["title"]),
        GameStage=rec["stage"], UniqueId=rec["id"],
    )


def _carried(inv: UObject) -> list[tuple[UObject, bool]]:
    found = []
    worn = _equipped(inv)
    if _key_of(worn) is not None:
        found.append((worn, True))
    for item in inv.Backpack:
        if _key_of(item) is not None:
            found.append((item, False))
    return found


def _same(a: Any, b: Any) -> bool:
    try:
        return a is not None and b is not None and a._get_address() == b._get_address()
    except Exception:  # noqa: BLE001
        return False


def _equip(inv: UObject, item: UObject) -> bool:
    """Equips a class mod from the backpack."""
    try:
        inv.ReadyBackpackInventory(item, 0)
    except Exception:  # noqa: BLE001
        return False
    return _same(_equipped(inv), item)


# ---- points in skills he hasn't spent any in -----------------------------------------------
# A mod's points land on the live skill, and a skill only goes live once a point is spent in
# it. So when a mod boosts a skill he has no points in, that skill is switched on here at
# exactly the mod's points. Whenever the worn mod changes, the ones switched on here are
# switched off first and then on again at the new mod's points: the game puts a mod's points
# on the skills that are live when it's equipped, and these are made just after, so they never
# get the points twice. When the mod comes off, they go back to sleep.

_woken: set[str] = set()  # skills switched on here, by path
_worn_last = 0


def _mod_points(item: UObject, skill: UObject) -> int:
    try:
        result = item.IsModifyingSkill(skill, 0)
    except Exception:  # noqa: BLE001
        return 0
    if isinstance(result, tuple):
        modifying, amount = result[0], result[1]
        return int(amount) if modifying else 0
    return 0


def _wake_skills(pc: UObject, worn: UObject | None) -> None:
    manager = pc.GetSkillManager()
    tree_grades = {s.Definition._path_name(): int(s.Grade) for s in pc.PlayerSkillTree.Skills if s.Definition is not None}
    for path in list(_woken):
        skill = _find("SkillDefinition", path)
        if skill is not None and tree_grades.get(path, 0) == 0:
            try:
                manager.DeactivateSkill(pc, skill)
            except Exception:  # noqa: BLE001
                pass
        _woken.discard(path)
    if worn is None or _key_of(worn) is None:
        return
    woke = []
    for slot in worn.DefinitionData.ItemDefinition.AttributeSlotEffects:
        attr = slot.AttributeToModify
        if attr is None or not str(slot.SlotName).startswith("Skill"):
            continue
        skill = attr.ContextResolverChain[1].AssociatedSkill
        if skill is None or tree_grades.get(skill._path_name(), 0) != 0:
            continue
        points = _mod_points(worn, skill)
        if points <= 0 or manager.GetActiveSkillForInstigatorByDefinition(pc, skill) is not None:
            continue
        if manager.ActivateSkill(pc, skill, None, points, None):
            _woken.add(skill._path_name())
            woke.append(f"{skill.SkillName} {points}")
    if woke:
        logging.info(f"[Seventh Slot] class mod points on unspent skills: {', '.join(woke)}")


def _watch_worn(pc: UObject) -> None:
    global _worn_last  # noqa: PLW0603
    pawn = _body(pc)
    worn = _equipped(pawn.InvManager) if pawn is not None and pawn.InvManager is not None else None
    address = worn._get_address() if worn is not None else 0
    if address == _worn_last:
        return
    _worn_last = address
    _wake_skills(pc, worn)


def restore(pc: UObject) -> int:
    """Hands Samuel back the mods on his record (and equips the one he wore)."""
    global _restored_for  # noqa: PLW0603
    path = _save_path(pc)
    pawn = _body(pc)
    if path is None or pawn is None or pawn.InvManager is None:
        return 0
    inv = pawn.InvManager
    _restored_for = path
    if not os.path.exists(path):
        # First time this save is seen: whatever he's carrying is his record; if nothing,
        # he gets the five he used to be handed.
        given = 0
        if _carried(inv):
            _write(pc, force=True)
            logging.info("[Seventh Slot] first time on this save: recorded the class mods he carries")
            return 0
        for key in STARTERS:
            if _add(inv, item_data(key, "04_VeryRare", _level(pc))) is not None:
                given += 1
        _write(pc, force=True)
        logging.info(f"[Seventh Slot] first time on this save: {given} starter class mods")
        return given
    with open(path, encoding="utf-8") as f:
        records = json.load(f)
    have = {int(item.DefinitionData.UniqueId) for item, _worn in _carried(inv)}
    given = 0
    for rec in records:
        if rec["id"] in have:
            continue
        data = _from_record(rec)
        if data.ItemDefinition is None or data.BalanceDefinition is None:
            logging.warning(f"[Seventh Slot] couldn't rebuild a class mod: {rec.get('def')}")
            continue
        item = _add(inv, data)
        if item is None:
            continue
        given += 1
        if rec.get("equipped") and not _equip(inv, item):
            logging.warning("[Seventh Slot] couldn't re-equip the worn class mod")
    if given:
        logging.info(f"[Seventh Slot] handed back {given} class mod(s)")
    return given


def _write(pc: UObject, force: bool = False) -> None:
    global _last_written  # noqa: PLW0603
    path = _save_path(pc)
    pawn = _body(pc)
    if path is None or pawn is None or pawn.InvManager is None or (path != _restored_for and not force):
        return
    records = [_record(item, worn) for item, worn in _carried(pawn.InvManager)]
    text = json.dumps(records, indent=1)
    if text == _last_written and not force:
        return
    os.makedirs(SAVE_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    _last_written = text


def tick(pc: UObject) -> None:
    """Call often: builds everything once, hands mods back on arrival, keeps the record."""
    global _last_pawn, _last_save_check  # noqa: PLW0603
    try:
        if not _is_samuel(pc):
            return
        pawn = _body(pc)
        if pawn is None or not ensure_objects():
            return
        address = pawn._get_address()
        if address != _last_pawn:
            global _worn_last  # noqa: PLW0603
            _last_pawn = address
            _worn_last = 0  # a new body: its skills are fresh, so wake them again
            _woken.clear()
            hook_drops()  # the game's own weights are rebuilt now and then; keep ours hooked
            try:
                from . import revolvers  # noqa: PLC0415

                revolvers.apply()  # a new map may have loaded more Jakobs pistols (DLC ones)
            except Exception:  # noqa: BLE001
                logging.error("[Seventh Slot] revolvers failed:\n" + traceback.format_exc())
            restore(pc)
            return
        now = time.monotonic()
        if now - _last_save_check >= SAVE_EVERY:
            _last_save_check = now
            _watch_worn(pc)
            _write(pc)
    except Exception:  # noqa: BLE001
        logging.error("[Seventh Slot] class mods tick failed:\n" + traceback.format_exc())


def palette_of(key: str | None) -> str | None:
    if key in MODS:
        return MODS[key][0]
    if key in LEGENDARIES:
        return LEGENDARIES[key][0]
    return None


def apply_palette(pc: UObject) -> str:
    """Switches the effect colours to match the class mod Samuel has equipped."""
    worn = None
    try:
        pawn = _body(pc)
        if pawn is not None and pawn.InvManager is not None:
            worn = palette_of(_key_of(_equipped(pawn.InvManager)))
    except Exception:  # noqa: BLE001
        pass
    name = worn or DEFAULT_PALETTE
    palette.use(name)
    # With one of his mods on, the screen squeezes down to that mod's colours; with none,
    # to black and white.
    palette.squeeze_from = worn
    return name
