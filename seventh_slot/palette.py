"""
The colours of Samuel's effects, in one place.

Everything that draws in colour (the glitching scenery, the lock-on markers, the clones'
glitch tint) asks here what to use. Changing ACTIVE changes all of them together. The plan
is for his class mods to pick the palette: each mod would name one of these, and equipping
it would call `use()`.

Colours are red, green, blue, each 0 to 255.
"""

from __future__ import annotations

Color = tuple[int, int, int]

# Each palette: the main colour, the clashing second colour, and a rare third.
PALETTES: dict[str, tuple[Color, Color, Color]] = {
    "rainbow": ((255, 0, 0), (0, 255, 0), (0, 0, 255)),  # no class mod: pure red, green, blue
    "blood": ((255, 20, 35), (0, 245, 235), (255, 0, 160)),  # red, cyan, magenta
    "jakobs": ((255, 170, 40), (120, 50, 10), (255, 240, 200)),  # brass, wood, bone
    "void": ((150, 60, 255), (60, 255, 140), (255, 255, 255)),  # violet, acid green, white
    "frost": ((60, 190, 255), (255, 255, 255), (255, 60, 90)),  # ice blue, white, a red shock
    "gold": ((255, 205, 0), (255, 255, 255), (255, 90, 0)),  # for the golden ratio itself
    "mirage": ((240, 190, 120), (40, 220, 210), (255, 110, 90)),  # desert sand, turquoise, coral
    "neon": ((255, 30, 170), (20, 230, 255), (255, 255, 255)),  # hot pink, electric cyan, white
    "ink": ((240, 232, 215), (15, 12, 12), (220, 0, 20)),  # bone, ink, one drop of red
    "absinthe": ((90, 230, 70), (240, 220, 140), (20, 60, 20)),  # green fairy, sugar gold, wormwood
    "prism": ((255, 60, 220), (60, 230, 255), (255, 230, 60)),  # magenta, cyan, gold: split light
    "dreamer": ((30, 50, 160), (255, 200, 60), (190, 60, 255)),  # night blue, gold, violet
}

ACTIVE = "rainbow"


def use(name: str) -> bool:
    """Switches every effect to a named palette. Returns False if there's no such palette."""
    global ACTIVE  # noqa: PLW0603
    if name not in PALETTES:
        return False
    ACTIVE = name
    return True


def main() -> Color:
    return PALETTES[ACTIVE][0]


def second() -> Color:
    return PALETTES[ACTIVE][1]


def third() -> Color:
    return PALETTES[ACTIVE][2]


def bars() -> tuple[Color, ...]:
    """Colours for the hard bars: the main colour twice as often as the others."""
    return (main(), second(), (255, 255, 255), main())


def washes() -> tuple[Color, ...]:
    """Colours for the wash over glitching scenery: mostly the main colour."""
    return (main(), main(), second(), third())


# The colours the whole screen is squeezed down to at the height of the wind-up.
#
# With no class mod it ends in pure black and white. A class mod swaps that for its own
# colours. Each entry gives, for red, green and blue in turn, how bright a part of the
# picture has to be before that colour snaps fully on. Colours with a low number come on
# first, so going from dark to bright the picture steps through a run of colours:
#   blood (0.20, 0.62, 0.62): black, then red, then white
#   gold  (0.20, 0.26, 0.70): black, then red-orange, then yellow, then white
#   void  (0.42, 0.72, 0.14): black, then blue, then violet, then white
SQUEEZES: dict[str, tuple[float, float, float]] = {
    "blood": (0.20, 0.62, 0.62),
    "gold": (0.20, 0.26, 0.70),
    "void": (0.42, 0.72, 0.14),
    "jakobs": (0.18, 0.34, 0.75),
    "frost": (0.66, 0.30, 0.16),
    "mirage": (0.22, 0.34, 0.62),  # black, red-orange, sand, white
    "neon": (0.30, 0.74, 0.40),  # black, magenta-blue, pink, white
    "ink": (0.50, 0.52, 0.53),  # near-pure black and white, the faintest warm edge
    "absinthe": (0.45, 0.20, 0.70),  # black, green, yellow-green, white
    "prism": (0.35, 0.55, 0.25),
    "dreamer": (0.60, 0.48, 0.18),  # black, blue, violet, white
}
# Set by the class mods: the palette whose squeeze is in force, or None for black and white.
squeeze_from: str | None = None


def squeeze() -> tuple[float, float, float] | None:
    """The colour squeeze in force, or None for plain black and white."""
    return SQUEEZES.get(squeeze_from) if squeeze_from is not None else None
