# Seventh Slot: Samuel Jakobs, the Gunslinger

A seventh playable character for Borderlands 2.

Samuel Jakobs was born to the oldest name in guns, and the family gave him what it gives every
heir: a steady hand, a good revolver, and a name to live up to.

The Jakobs never trusted machines. So when the hand began to shake, they kept it quiet, and paid
to have one placed behind his eyes: a digistruct lattice, threaded through the brain, built to
hold him still.

Walk off into the wasteland, slip into the reverie

- His own action skill, **Reverie**, with build-up, slow-motion, clones, and a jump that swaps
  places with any of them.
- Three skill trees, **Melancholia**, **Fury** and **Jealousy**, built around precision, Jakobs
  guns, and the other Samuels he calls up.
- His own class mods: nine designs at every rarity, plus two legendaries (the **Legendary
  Gunslinger** and the **Legendary Dreamer**). Each one gives Reverie its own colour world.
- Quiet-time hallucinations, which grow stranger as he levels.
- Jakobs revolvers drop the way a gunslinger wants them: iron sights, Jakobs barrel, Jakobs grip.

## Requirements

- Borderlands 2 on PC (Steam).
- The **Python SDK** (the willow2 mod manager, version 3.8 or newer), installed as its own
  instructions describe.
- Recommended: the **Psycho Pack** and **Mechromancer Pack** DLC. A few of Samuel's skill icons
  are drawn from them; without them those skills fall back to a stock icon.

## Install

1. Install the Python SDK if you haven't.
2. Put `seventh_slot.sdkmod` in the game's `sdk_mods` folder (next to `mods_base.sdkmod`).
3. Start the game. **Samuel** appears as a seventh character at character select.

The mod turns itself on whenever the game starts. That's deliberate: see below.

## Controls

- **Reverie**: your action skill button, as for any character.
- **Jump to a clone** (needs Dissociation): hold the pick key through Reverie's wind-up, then press
  jump. The marked clone (a double diamond) is the one you'll swap with.
- **Jump back** to where your last jump left from: hold the pick key and press jump back.

| | Keyboard (default) | Controller (default) |
|---|---|---|
| Hold to pick a clone | F | LB |
| Jump to clone | 1 | Y |
| Jump back | 2 | B |

The jump keys only act while you're holding the pick key; otherwise they do what they normally
do. Keyboard keys can be rebound in the SDK's mod menu (Seventh Slot, keybinds). Controller
buttons are set in Seventh Slot's options, since the SDK's keybind menu doesn't take controller
buttons.

## Options

In the SDK's mod menu, under Seventh Slot:

| Option | What it does |
|---|---|
| Reverie volume | How loud Reverie's sounds are (they skip the game's own volume sliders). |
| Screen colour | Full, Soft or Off: how hard the colour shifts and colour worlds hit the screen. |
| Camera shake | 0 to 200%; 0 turns it off. |
| Glitch scenery | Full, Reduced or Off. Reduced or Off is lighter on older PCs. |
| Hallucinations | The quiet-time figures and scenes, on or off. |
| Controller buttons | Pick, jump and jump-back buttons for a controller. |

**Photosensitivity:** Reverie uses fast, strong colour changes and flashes. If that's a problem for
you, set Screen colour to Off and Glitch scenery to Off or Reduced.

## Before you uninstall

**A Samuel save needs this mod to load.** Without it, the game doesn't know who Samuel is.
Before removing the mod:

- back up your saves (`Documents\My Games\Borderlands 2\WillowGame\SaveData`), and
- don't load a Samuel save while the mod is out.

Your other characters' saves aren't touched by the mod.

Jakobs revolvers found while the mod is on keep their iron sights, Jakobs barrel and Jakobs
grip after it's gone. On a purple or legendary revolver the game may tidy the iron sights away,
since without the mod it expects those to roll a scope.

## Notes

- **Single player.** Co-op isn't supported.
- While the mod is on, Jakobs revolvers drop with iron sights, a Jakobs barrel and a Jakobs grip
  for every character, not only Samuel (the game's part lists are shared). On a Jakobs gun those
  are the parts whose bonuses count. Guns you already have don't change, and legendaries and
  uniques keep their own barrels.
- Samuel's class mods drop only for Samuel. The legendaries drop wherever legendary class mods
  can (rarely), and from Terramorphous.
- Reverie's sounds play through Windows, not the game's audio, so the game's volume sliders
  don't change them.
- If the game ever crashes, `sdk_mods\seventh_slot\logs\blackbox.log` (or `blackbox.prev.log`
  after a restart) records what the mod was doing. If the game ever freezes during Reverie,
  `logs\hang_trace.log` records where. Please include both with a bug report.

## Licence

The mod's code is MIT licensed (see `LICENSE`). Borderlands 2 and its art, audio and characters
belong to Gearbox Software and 2K Games; this is a fan mod, not affiliated with either.
