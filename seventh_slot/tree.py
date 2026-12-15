"""
Samuel's skill tree: Reverie at the root, and Melancholia, Fury and Jealousy (draft 3 in
design/samuel-jakobs.md).

How the game models a tree (found by probing the live game): the class definition names a
`SkillTreeDefinition` by path; its `Root` is a branch holding the action skill, whose `Children`
are the three trees. Each tree branch has six tiers (the skills in it and the points to open the
next) and a layout saying which of the three cells in each row are used.

Everything here is built by copying the Commando's objects and rewriting them, so the menu,
icons and point rules all work as they do for him. The copied skills' own effects are cleared.

What each skill does (see skills.py, which reads Samuel's points):
- the plain stat skills (STOCK below) get the game's own stat effects, built here, so the game
  applies them and the menu shows their numbers;
- the rest are read by the mod's code: fan_the_hammer.py, delirium.py, power.py and perks.py.
"""

from __future__ import annotations

from typing import Any

import os

import unrealsdk
from mods_base import get_pc
from unrealsdk import logging

KEEP_ALIVE = 0x4000
PACKAGE = "GD_Seventh"
TREE_PATH = f"{PACKAGE}.SkillTree.SkillTree_Seventh"
SRC = "GD_Soldier_Skills"
TWO, ONE, THREE = (True, False, True), (False, True, False), (True, True, True)

# The action skill: copied from the Commando's (its icon and slot), renamed.
ROOT_SKILL = ("Scorpio.Skill_Scorpio", "Reverie",
              "Samuel slips into a waking dream. Time slows, the world drains and floods with "
              "colour, and he empties his gun into every head he can see, joined by the "
              "[skill]other Samuels[-skill]. Kill the "
              "[skill]marked[-skill] target and it can run again.")

# Per tree: the branch it copies, its title, then tiers of (name, ranks, icon copied from, text).
TREES = [
    ("Guerrilla", "MELANCHOLIA", [
        [("Crosshair Eye", 5, "Guerrilla.LaserSight", "+6.18% [skill]critical hit damage[-skill] per rank."),
         ("Steady Hand", 5, "Gunpowder.Steady", "+8% accuracy and -6% recoil per rank. Doubled with [skill]Jakobs[-skill] guns.")],
        [("Family Iron", 5, "Gunpowder.Impact", "+3.82% gun damage per rank with [skill]Jakobs[-skill] guns."),
         ("Long Look", 5, "Gunpowder.LongBowTurret", "Reverie reaches targets in your crosshair 40 m further per rank. Rifles and launchers reach 250 m, snipers 400 m.")],
        [("Steady Echoes", 5, "Gunpowder.Expertise", "Your clones' aim tightens per rank, from 40% up to dead on."),
         ("Calculated", 1, "Gunpowder.DutyCalls", "Reverie's shots always [skill]crit[-skill], and each headshot in a row deals about 10% more than the last, compounding.")],
        [("Crit Seekers", 5, "Guerrilla.Onslaught", "+12% chance per rank that a clone appears behind its enemy for a clear headshot."),
         ("Ricochet Geometry", 5, "Gunpowder.Ranger", "Critical hits have a 6.18% chance per rank to ricochet into another enemy.")],
        [("Last Rites", 5, "Survival.Preparation", "Enemies below 38.2% health take +12% [skill]critical hit damage[-skill] per rank."),
         ("Dead Man's Hand", 1, "Gunpowder.DoOrDie", "Pistol and sniper moves at full: pistol rounds ricochet head to head, and [skill]The Long Line[-skill] runs back and forth.")],
        [("Golden Mean", 1, "Gunpowder.Nuke", "Reverie's critical damage is multiplied by [skill]phi squared[-skill] (about 2.6), and every enemy in view is a target.")],
    ]),
    ("Gunpowder", "FURY", [
        [("Itchy Finger", 5, "Gunpowder.MetalStorm", "+6.18% fire rate and +6% reload speed per rank."),
         ("Short Fuse", 5, "Guerrilla.Onslaught", "[skill]Kill skill.[-skill] +6.18% gun damage and +6% move speed per rank.")],
        [("Quick Draw", 5, "Survival.QuickCharge", "-6.18% Reverie cooldown per rank."),
         ("Phantom Rounds", 5, "Survival.Mag-Lock", "6.18% chance per rank that a shot costs no ammo. Doubled with [skill]Jakobs[-skill] guns.")],
        [("The Swap", 1, "Guerrilla.ScorchedEarth", "Hold the action key and press 1 to trade places with a clone. Its enemy becomes the marked target. One point opens the next tier.")],
        [("Borrowed Time", 5, "Survival.Resourceful", "Kills during Reverie refund 0.382 seconds of cooldown each, per rank.")],
        [("Shell Shock", 5, "Gunpowder.Overload", "Shotgun, rifle, SMG and launcher moves grow per rank: more barrels, Fibonacci volleys, a wider spiral, more rockets from the sky.")],
        [("Chain Reaction", 1, "Guerrilla.DoubleUp", "Reverie marks a target. Kill it inside the window and Reverie re-arms: hold the action key to jump to it and go again, or press 2 to jump back. Miss the window and it goes on half cooldown. No limit on links: each window is shorter, and critical damage climbs, +30%, +40%, +50%, then +200% from the fourth link on, when the world says so: [skill]CRITICAL![-skill]")],
    ]),
    ("Survival", "JEALOUSY", [
        [("Deja Vu", 5, "Guerrilla.Grenadier", "4% chance per rank that a shot fires twice."),
         ("Out of Phase", 5, "Survival.PhalanxShield", "3% chance per rank that a bullet passes straight through you.")],
        [("Second Self", 5, "Survival.Gemini", "+1 clone of Samuel per rank, up to 5. Without it, Reverie brings only a [skill]hallucination[-skill] of one: a figure of light that never fires.")],
        [("Full Cylinders", 5, "Guerrilla.Able", "Each clone fires more of a cylinder per rank: from half, up to phi of one."),
         ("Echoes", 5, "Survival.LastDitchEffort", "12% chance per rank that a kill leaves a clone behind where it fell. The odd one arrives giant, or tiny.")],
        [("Multitudes", 5, "Survival.Forbearance", "+1 clone per rank, up to 10.")],
        [("Entangled", 5, "Survival.HealthY", "Damage to one target is also dealt to the others at 6% per rank."),
         ("Armoury", 1, "Guerrilla.CrisisManagement", "Clones carry your other equipped guns, stand where their gun belongs, and fire its move. Every clone shot carries your [skill]relic[-skill] and [skill]shield[-skill] bonuses."),
         ("Superposition", 5, "Survival.Grit", "After Reverie, 1 clone per 2 ranks stays as an echo for 0.5 seconds per rank, copying your shots at 10% per rank.")],
        [("All of Me", 1, "Guerrilla.DoubleUp", "Up to 13 clones. Keep Reverie running hot, using it and killing in quick succession, and at the peak every clone fires a finisher together into the main target.")],
    ]),
]

# What each skill is called on screen. The names above are what the code and saves know them by,
# and never change; this is only the label (tree, tooltips, class mod cards). The theme: Samuel
# sinking further into the digistruct's psychosis, said plainly, the way "Reverie" is.
SHOWN = {
    # Melancholia
    "Crosshair Eye": "Fixation",
    "Steady Hand": "Composure",
    "Family Iron": "Heirloom",
    "Long Look": "Thousand-Yard Stare",
    "Steady Echoes": "Unison",
    "Calculated": "Cold Arithmetic",
    "Crit Seekers": "Blind Spot",
    "Ricochet Geometry": "Angle of Incidence",
    # Fury
    "Itchy Finger": "Tremor",
    "Short Fuse": "Agitation",
    "Quick Draw": "Relapse",
    "The Swap": "Dissociation",
    "Chain Reaction": "Fugue",
    # Jealousy
    "Full Cylinders": "Compulsion",
    "Echoes": "Afterimage",
    "Armoury": "Inheritance",
}
_INTERNAL = {shown: name for name, shown in SHOWN.items()}


def shown(name: str) -> str:
    """A skill's name on screen."""
    return SHOWN.get(name, name)


def internal(label: str) -> str:
    """The name the code knows a skill by, from its name on screen."""
    return _INTERNAL.get(label, label)


# (tree, tier index) -> cells used, left to right; otherwise worked out from how many skills.
CELLS = {
    ("MELANCHOLIA", 2): (True, True, False),  # Calculated in the centre
    ("MELANCHOLIA", 4): (True, True, False),  # Last Rites left, Dead Man's Hand in the centre
}
# (tree, tier index) -> points spent in that tier that open the next; otherwise 5.
UNLOCK = {("FURY", 2): 1}  # one point in The Swap opens the next tier

# Icons borrowed from every class's trees. Their packages are loaded when the tree is built.
ICON_PACKAGES = ("GD_Siren_Streaming_SF", "GD_Mercenary_Streaming_SF", "GD_Assassin_Streaming_SF",
                 "GD_Lilac_Psycho_Streaming_SF", "GD_Tulip_Mechro_Streaming_SF")
A, M, S = "SharedSkillIcons_Assassin.", "SharedSkillIcons_Mercenary.", "SharedSkillIcons_Siren."
K, G = "UI_Lilac_SharedSkillIcons_Psyc.", "UI_Tulip_SharedSkillIcons_Mech."
ICONS = {
    # Melancholia
    "Crosshair Eye": A + "SkillIcon-BoomHeadshot",        # Zer0's Headsh0t
    "Steady Hand": M + "SkillIcon-SteadyAsSheGoes",       # Salvador's Steady as She Goes
    "Family Iron": M + "SkillIcon-ImYourHuckleberry",     # Salvador's I'm Your Huckleberry (pistols)
    "Long Look": A + "SkillIcon-Squint",                  # Zer0's 0ptics
    "Calculated": G + "SkillIcon-Mechro16",               # Gaige's Fancy Mathematics
    "Steady Echoes": S + "SkillIcon-Foresight",           # Maya's Foresight
    "Crit Seekers": A + "SkillIcon-Backstab",             # Zer0's Backstab
    "Ricochet Geometry": G + "SkillIcon-Mechro37",        # Gaige's The Nth Degree (ricochets)
    "Last Rites": A + "SkillIcon-Execute",                # Zer0's Execute
    "Dead Man's Hand": M + "SkillIcon-5Shots",            # Salvador's 5 Shots or 6
    "Golden Mean": A + "SkillIcon-Escalation",            # Zer0's Critical Ascensi0n
    # Fury
    "Itchy Finger": M + "SkillIcon-AllInTheReflexes",     # Salvador's All in the Reflexes
    "Short Fuse": K + "SkillIcon-Psycho18",               # Krieg's Light the Fuse
    "Quick Draw": M + "SkillIcon-QuickDraw",              # Salvador's Quick Draw
    "Phantom Rounds": M + "SkillIcon-KeepFiring",         # Salvador's Keep Firing...
    "The Swap": A + "AAIcon-AssassinAA",                  # Zer0's Decepti0n (the decoy)
    "Borrowed Time": S + "SkillIcon-Quicken",             # Maya's Quicken (cooldown)
    "Shell Shock": M + "SkillIcon-LayWaste",              # Salvador's Lay Waste
    "Chain Reaction": S + "SkillIcon-ChainReaction",      # Maya's Chain Reaction
    # Jealousy
    "Deja Vu": A + "SkillIcon-TwitchyTrigger",            # Zer0's Tw0 Fang (shots fire twice)
    "Out of Phase": S + "SkillIcon-Ward",                 # Maya's Ward
    "Second Self": M + "SkillIcon-DivergentLikeness",     # Salvador's Divergent Likeness
    "Full Cylinders": M + "SkillIcon-FilledToTheBrim",    # Salvador's Filled to the Brim
    "Echoes": A + "SkillIcon-Grim",                       # Zer0's Grim
    "Multitudes": A + "SkillIcon-KillingSpree",           # Zer0's Many Must Fall
    "Entangled": S + "SkillIcon-Subsequence",             # Maya's Sub-Sequence (jumps between enemies)
    "Armoury": M + "AAIcon-MercAA",                       # Salvador's Gunzerking
    "Superposition": G + "SkillIcon-Mechro25",            # Gaige's Sharing is Caring
    "All of Me": A + "SkillIcon-DeathBlossom",            # Zer0's Death Bl0ss0m
}

# The plain stat skills: (stat, per rank, Jakobs). Jakobs is None (any gun), "double" (twice
# as much with a Jakobs gun) or "only" (with a Jakobs gun, nothing otherwise).
ATT = "D_Attributes."
STOCK = {
    "Crosshair Eye": [(ATT + "GameplayAttributes.PlayerCriticalHitBonus", 0.0618, None)],
    "Steady Hand": [(ATT + "Weapon.WeaponSpread", -0.08, "double"),
                    (ATT + "Weapon.WeaponPerShotAccuracyImpulse", -0.06, "double")],
    "Family Iron": [(ATT + "Weapon.WeaponDamage", 0.0382, "only")],
    "Itchy Finger": [(ATT + "Weapon.WeaponFireInterval", -0.0618, None),
                     (ATT + "Weapon.WeaponReloadSpeed", -0.06, None)],
    "Short Fuse": [(ATT + "Weapon.WeaponDamage", 0.0618, None),
                   (ATT + "GameplayAttributes.FootSpeed", 0.06, None)],
}
# Kill skills keep their template's kill-skill rules (type and constraints).
KILL_SKILLS = {"Short Fuse"}
# The tooltip line for each stat, borrowed from the Commando's skills ((path, new text) to
# borrow a copy with different words).
PRESENTATIONS = {
    "WeaponDamage": "Gunpowder.Impact:AttributePresentationDefinition_4",
    "FootSpeed": "Guerrilla.Onslaught:AttributePresentationDefinition_2",
    "PlayerCriticalHitBonus": "Gunpowder.Ranger:AttributePresentationDefinition_5",
    "WeaponFireInterval": "Gunpowder.Ranger:AttributePresentationDefinition_4",
    "WeaponReloadSpeed": "Guerrilla.Ready:AttributePresentationDefinition_0",
    "WeaponPerShotAccuracyImpulse": "Gunpowder.Steady:AttributePresentationDefinition_1",
    "WeaponSpread": ("Guerrilla.LaserSight:AttributePresentationDefinition_0", "Accuracy: $NUMBER$"),
}
# Axton's Steady has a stat worth one thing normally and another with Hyperion guns; the
# Jakobs stats here are built the same way, keyed on Jakobs.
JAKOBS_TEMPLATE = "GD_Soldier_Skills.Misc.Att_Steady_RecoilPerLevel"

CLEAR_ARRAYS = ("SkillEffectDefinitions", "SkillEffectPresentations", "SkillConstraints",
                "EventResponses", "SkillActivationActions", "SkillDeactivationActions",
                "CustomEvents", "DamageEvents", "KillEvents", "TrackedActiveSkills")


def _find(cls: str, path: str) -> Any:
    try:
        return unrealsdk.find_object(cls, path)
    except ValueError:
        return None


# The borrowed icons recoloured, one colour per tree, by tools/build_skill_icons.py.
COLOUR_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "SJ_SkillPaint.upk")
COLOUR_PACKAGE = "SJ_SkillPaint"
# Reverie's own big icon at the top of the tree, by tools/make_reverie_icon.py.
REVERIE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "SJ_ReverieBrot.upk")
REVERIE_PACKAGE = "SJ_ReverieBrot"
KEEP_ALIVE = 0x4000


# The two borrowed action skill icons are wide banners, about four normal icons across. A picture's
# whole rectangle takes clicks (see-through parts too), so at full size they sit over the skills
# beside them. Shrunk to this much: still bigger than the rest, but clear of their neighbours.
WIDE_ICON_SCALE = 0.55


def _encode_scale_matrix(scale: float) -> bytes:
    """A SWF MATRIX record: scaled evenly, no rotation, no translation."""
    value = round(scale * 65536)
    bits = max(value.bit_length() + 1, 2)
    out = "1" + format(bits, "05b") + format(value, f"0{bits}b") * 2 + "0" + "00000"
    out += "0" * (-len(out) % 8)
    return int(out, 2).to_bytes(len(out) // 8, "big")


def _scaled_movie_data(raw: bytes, scale: float) -> bytes | None:
    """
    The icon movie's data with its one picture placed at `scale`. The movie places its shape
    with an empty matrix (PlaceObject2, flags 0x06); that matrix is swapped for a scaled one.
    """
    import struct  # noqa: PLC0415
    import zlib  # noqa: PLC0415

    if raw[:1] not in (b"C", b"F"):
        return None
    body = zlib.decompress(raw[8:]) if raw[:1] == b"C" else raw[8:]
    # Past the frame rectangle (5 bits of size, then four values of that size), rate and count.
    pos = ((body[0] >> 3) * 4 + 5 + 7) // 8 + 4
    while pos < len(body):
        code_len = struct.unpack_from("<H", body, pos)[0]
        code, length, start = code_len >> 6, code_len & 63, pos + 2
        if length == 63:
            length = struct.unpack_from("<I", body, start)[0]
            start += 4
        data = body[start:start + length]
        if code == 26 and data[:1] == b"\x06" and len(data) == 6 and data[5:6] == b"\x00":
            placed = data[:5] + _encode_scale_matrix(scale)
            tag = struct.pack("<H", (26 << 6) | 63) + struct.pack("<I", len(placed)) + placed
            new_body = body[:pos] + tag + body[start + length:]
            header = raw[:4] + struct.pack("<I", len(new_body) + 8)
            return header + (zlib.compress(new_body) if raw[:1] == b"C" else new_body)
        if code == 0:
            break
        pos = start + length
    return None


def _coloured(movie: Any, package: str = COLOUR_PACKAGE) -> Any:
    """A copy of a borrowed icon movie showing our coloured picture; the original if there's none."""
    try:
        picture = movie.References[0].Name
    except Exception:  # noqa: BLE001
        return movie
    texture = _find("Texture2D", f"{package}.{picture}")
    if texture is None:
        return movie
    copy = _find("SwfMovie", f"{package}.{movie.Name}")
    if copy is None:
        copy = unrealsdk.construct_object("SwfMovie", texture.Outer, movie.Name, KEEP_ALIVE, movie)
    copy.RawData = movie.RawData
    # Only the borrowed banners in skill slots; Reverie's own icon at the top keeps its size.
    if package == COLOUR_PACKAGE and movie.Name.startswith("AAIcon-") and WIDE_ICON_SCALE != 1.0:
        try:
            scaled = _scaled_movie_data(bytes(movie.RawData), WIDE_ICON_SCALE)
            if scaled is not None:
                copy.RawData = list(scaled)
        except Exception:  # noqa: BLE001
            logging.warning(f"[Seventh Slot] couldn't shrink {movie.Name}")
    texture.ObjectFlags |= KEEP_ALIVE
    copy.References = [texture]
    return copy


def _make(cls: str, outer: Any, name: str, template: Any) -> Any:
    found = _find(cls, f"{outer._path_name()}.{name}" if outer is not None else name)
    if found is not None:
        return found
    return unrealsdk.construct_object(cls, outer, name, KEEP_ALIVE, template)


def _package(outer: Any, name: str) -> Any:
    return _make("Package", outer, name, None)


def _init(value: float, attribute: Any = None) -> Any:
    return unrealsdk.make_struct(
        "AttributeInitializationData", BaseValueConstant=value, BaseValueAttribute=attribute,
        InitializationDefinition=None, BaseValueScaleConstant=1.0,
    )


def _jakobs_attribute(top: Any, name: str, normal: float, jakobs: float) -> Any:
    """A stat worth `normal` per rank, or `jakobs` with a Jakobs gun in hand."""
    template = _find("AttributeDefinition", JAKOBS_TEMPLATE)
    if template is None:
        raise ValueError(f"no {JAKOBS_TEMPLATE}")
    holder = _package(top, "Attributes")
    attr = _make("AttributeDefinition", holder, name, template)
    old_ctx = template.ContextResolverChain[0]
    old_val = template.ValueResolverChain[0]
    ctx = _make(old_ctx.Class.Name, attr, "Context", old_ctx)
    val = _make(old_val.Class.Name, attr, "Value", old_val)
    val.ValueIfNotMatched = _init(normal)
    entry = old_val.Manufacturers[0]
    val.Manufacturers = [unrealsdk.make_struct(
        entry._type.Name, AssociatedManufacturerName="Jakobs", ValueIfMatched=_init(jakobs),
    )]
    attr.ContextResolverChain = [ctx]
    attr.ValueResolverChain = [val]
    return attr


def _presentation(top: Any, stat: str) -> Any:
    entry = PRESENTATIONS.get(stat)
    if entry is None:
        return None
    path, text = (entry, None) if isinstance(entry, str) else entry
    found = _find("AttributePresentationDefinition", f"{SRC}.{path}")
    if found is None or text is None:
        return found
    copy = _make("AttributePresentationDefinition", _package(top, "Presentations"), stat, found)
    copy.Description = text
    return copy


def _stock_effects(top: Any, obj: Any, name: str) -> None:
    """Gives a plain stat skill its stat effects and tooltip lines."""
    impact = _find("SkillDefinition", f"{SRC}.Gunpowder.Impact")
    model = impact.SkillEffectDefinitions[0]
    effects, shown = [], []
    for k, (stat_path, per_rank, jakobs) in enumerate(STOCK[name]):
        stat = _find("AttributeDefinition", stat_path)
        if stat is None:
            raise ValueError(f"no {stat_path}")
        if jakobs is None:
            value = _init(per_rank)
        else:
            normal, special = (per_rank, 2.0 * per_rank) if jakobs == "double" else (0.0, per_rank)
            key = name.replace(" ", "").replace("'", "")
            value = _init(0.0, _jakobs_attribute(top, f"Att_{key}_{k}", normal, special))
        effects.append(unrealsdk.make_struct(
            "SkillEffectData",
            AttributeToModify=stat,
            bIncludeDuelingTargets=model.bIncludeDuelingTargets,
            bIncludeSelfAsTarget=model.bIncludeSelfAsTarget,
            bOnlyEffectTargetsInRange=model.bOnlyEffectTargetsInRange,
            bExcludeNonPlayerCharacters=model.bExcludeNonPlayerCharacters,
            EffectTarget=model.EffectTarget,
            TargetCriteria=model.TargetCriteria,
            TargetInstanceDataName=model.TargetInstanceDataName,
            ModifierType=model.ModifierType,
            BaseModifierValue=value,
            GradeToStartApplyingEffect=model.GradeToStartApplyingEffect,
            PerGradeUpgradeInterval=model.PerGradeUpgradeInterval,
            PerGradeUpgrade=value,
            BonusUpgradeList=[],
        ))
        line = _presentation(top, stat.Name)
        if line is not None and all(line is not s for s in shown):
            shown.append(line)
    obj.SkillEffectDefinitions = effects
    obj.SkillEffectPresentations = shown


def _skill(pkg: Any, name: str, ranks: int, src: str, text: str, keep_action: bool = False) -> Any:
    template = _find("SkillDefinition", f"{SRC}.{src}")
    if template is None:
        raise ValueError(f"no {src}")
    obj = _make("SkillDefinition", pkg, name.replace(" ", "").replace("'", "").replace("!", ""), template)
    obj.SkillName = shown(name)
    obj.SkillDescription = text
    obj.MaxGrade = ranks
    icon = ICONS.get(name)
    if icon is not None:
        found = _find("SwfMovie", icon)
        if found is not None:
            obj.SkillIcon = _coloured(found)
        else:
            logging.warning(f"[Seventh Slot] no icon {icon}")
    if not keep_action:
        for field in CLEAR_ARRAYS:
            try:
                setattr(obj, field, [])
            except Exception:  # noqa: BLE001
                pass
        obj.BehaviorProviderDefinition = None
        obj.TrackedActiveSkill = None
        obj.CustomStackCount = None
        obj.SkillType = 0
        if name in KILL_SKILLS:
            # A kill skill: switched on by kills, as the template is.
            obj.SkillType = template.SkillType
            obj.SkillConstraints = template.SkillConstraints
            obj.DurationType = template.DurationType
            obj.InitialDuration = template.InitialDuration
        if name in STOCK:
            _stock_effects(pkg.Outer, obj, name)
    return obj


def build(class_def: Any) -> bool:
    """Makes the tree (once) and points the class at it. False if the originals aren't loaded."""
    src_root = _find("SkillTreeBranchDefinition", f"{SRC}.SkillTree.Branch_ActionSkill_Turret")
    if src_root is None:
        return False
    for package in ICON_PACKAGES:
        try:
            unrealsdk.load_package(package)
        except Exception:  # noqa: BLE001
            logging.warning(f"[Seventh Slot] couldn't load {package} for skill icons")
    for package, file in ((COLOUR_PACKAGE, COLOUR_FILE), (REVERIE_PACKAGE, REVERIE_FILE)):
        if _find("Package", package) is None and os.path.exists(file):
            try:
                unrealsdk.load_package(file).ObjectFlags |= KEEP_ALIVE
            except Exception:  # noqa: BLE001
                logging.warning(f"[Seventh Slot] couldn't load {package} for skill icons")
    try:
        top = _package(None, PACKAGE)
        pkg = _package(top, "SkillTree")
        root_name, root_title, root_text = ROOT_SKILL
        root_skill = _skill(_package(top, "Reverie"), root_title, 1, root_name, root_text, keep_action=True)
        if root_skill.SkillIcon is not None:
            root_skill.SkillIcon = _coloured(root_skill.SkillIcon, REVERIE_PACKAGE)
        root = _make("SkillTreeBranchDefinition", pkg, "Branch_Reverie", src_root)
        root.Tiers[0].Skills = [root_skill]
        children = []
        for src_branch, title, tiers in TREES:
            branch_src = _find("SkillTreeBranchDefinition", f"{SRC}.SkillTree.Branch_{src_branch}")
            branch = _make("SkillTreeBranchDefinition", pkg, f"Branch_{title.title()}", branch_src)
            layout = _make(branch_src.Layout.Class.Name, pkg, f"Layout_{title.title()}", branch_src.Layout)
            skills_pkg = _package(top, title.title())
            branch.BranchName = title
            for i, tier in enumerate(tiers):
                branch.Tiers[i].Skills = [_skill(skills_pkg, *entry) for entry in tier]
                branch.Tiers[i].PointsToUnlockNextTier = UNLOCK.get((title, i), 5 if i < 5 else 1)
                cells = CELLS.get((title, i)) or {1: ONE, 2: TWO, 3: THREE}[len(tier)]
                for c in range(3):
                    layout.Tiers[i].bCellIsOccupied[c] = cells[c]
            branch.Layout = layout
            children.append(branch)
        root.Children = children
        tree = _make("SkillTreeDefinition", pkg, "SkillTree_Seventh", None)
        tree.Root = root
        class_def.SkillTreePath = TREE_PATH
    except Exception:  # noqa: BLE001
        import traceback
        logging.error("[Seventh Slot] skill tree build failed:\n" + traceback.format_exc())
        return False
    return True


def refresh_live() -> bool:
    """If Samuel is being played on the old tree, rebuilds his live tree from ours."""
    pc = get_pc()
    if pc is None or pc.PlayerSkillTree is None:
        return False
    try:
        current = pc.PlayerSkillTree.Branches[0].Definition
    except Exception:  # noqa: BLE001
        return False
    if current is not None and current.Name == "Branch_Reverie":
        return False
    cls = getattr(pc, "PlayerClass", None)
    if cls is None or "Seventh" not in cls.Name:
        return False
    pc.InitPlayerSkillTree()
    logging.info("[Seventh Slot] skill tree refreshed")
    return True


def grade(name: str) -> int | None:
    """Points Samuel has in one of his skills, or None if he isn't on his own tree.
    (The mod reads points through skills.py, which keeps the answers for a moment.)"""
    pc = get_pc()
    tree = pc.PlayerSkillTree if pc is not None else None
    if tree is None:
        return None
    try:
        if tree.Branches[0].Definition.Name != "Branch_Reverie":
            return None
        for slot in tree.Skills:
            if slot.Definition is not None and internal(str(slot.Definition.SkillName)) == name:
                return int(slot.Grade)
    except Exception:  # noqa: BLE001
        return None
    return 0
