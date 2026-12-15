"""
How invested Samuel is in Reverie, from his skill points.

Two kinds of answer:

- level(): the share of all his power-skill points ([P] in the design doc) that he has spent,
  0 to 1. It sets Reverie's damage multiplier: PHI ** 4 (about 6.85x) with every one maxed.
- move(skill): one skill's own share, for the gun moves each skill grows. Dead Man's Hand
  drives the pistol and sniper moves, Shell Shock the shotgun, SMG, rifle and launcher ones,
  Full Cylinders how much of a cylinder the clones fire.

The golden ratio sets the curves (see fan_the_hammer.py, "the gun moves").
"""

from __future__ import annotations

from . import skills

PHI = (1 + 5 ** 0.5) / 2

DAMAGE_STEPS = 4.0  # with every power skill maxed, shots deal PHI ** this times as much: about 6.85x

# The power skills ([P] in the design doc).
POWER_SKILLS = (
    "Calculated", "Steady Echoes", "Crit Seekers", "Dead Man's Hand", "Golden Mean",
    "Shell Shock", "Chain Reaction",
    "Second Self", "Full Cylinders", "Multitudes", "All of Me",
)

# Which skill grows each gun's move.
MOVE_SKILL = {
    "pistol": "Dead Man's Hand", "sniper": "Dead Man's Hand",
    "shotgun": "Shell Shock", "smg": "Shell Shock", "rifle": "Shell Shock", "rocket": "Shell Shock",
}


def level() -> float:
    """The share of every power-skill point that Samuel has spent, 0 to 1."""
    skills._load_max()
    spent = sum(skills.grade(name) for name in POWER_SKILLS)
    total = sum(skills.MAX.get(name, 1) for name in POWER_SKILLS)
    return max(0.0, min(1.0, spent / total)) if total else 0.0


def damage() -> float:
    """Reverie's damage multiplier, on every shot it fires (Samuel's and the clones')."""
    return PHI ** (DAMAGE_STEPS * level())


def move(kind: str) -> float:
    """How grown a gun's move is, 0 to 1, from the skill that drives it."""
    skill = MOVE_SKILL.get(kind)
    return skills.share(skill) if skill else 0.0


def lerp(low: float, high: float, amount: float) -> float:
    """A value from `low` (0) to `high` (1)."""
    return low + (high - low) * max(0.0, min(1.0, amount))


def steps(maximum: int, amount: float) -> int:
    """A count from 0 to `maximum`."""
    return round(maximum * max(0.0, min(1.0, amount)))
