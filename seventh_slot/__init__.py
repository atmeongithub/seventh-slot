"""
Seventh Slot - adds a seventh playable character to Borderlands 2.

Samuel Jakobs, the Gunslinger: a Jakobs heir who slips into Reverie, a waking dream where time
slows and other Samuels join him to empty their guns into every head in sight. Three skill
trees, his own class mods (with two legendaries) and colour worlds. Single player.
See `slot.py` for how the slot is built.
"""

from __future__ import annotations

import time
import traceback
from typing import Any

from mods_base import build_mod
from unrealsdk import logging
from unrealsdk.hooks import Type, add_hook, remove_hook

from . import dev_bridge, fan_the_hammer, keys, revolvers, settings, slot

__version__ = "1.0.0"
__author__ = "atmeongithub"

HOOK_ID = "seventh_slot"

BRIDGE_INTERVAL = 0.2
REGISTER_INTERVAL = 1.0

# Per-frame functions to piggyback on. All of them stay hooked: PlayerTick stops while the game
# is paused (which it is whenever the window loses focus mid-game), so the render and menu ones
# are there to keep things running through a pause.
TICK_CANDIDATES = (
    "WillowGame.WillowPlayerController:PlayerTick",
    "Engine.PlayerController:PlayerTick",
    "WillowGame.WillowGameViewportClient:PostRender",
    "Engine.GameViewportClient:PostRender",
    "WillowGame.WillowGameViewportClient:Tick",
    "Engine.GameViewportClient:Tick",
    "WillowGame.WillowHUD:PostRender",
    "Engine.HUD:PostRender",
    "WillowGame.PauseGFxMovie:OnTick",
    "WillowGame.WillowGFxMovie:OnTick",
    "WillowGame.FrontendGFxMovie:OnTick",
)

# The game's own character lookups. Hooking these means we're always registered by the time
# anything asks, even right after a map load made a fresh WillowGlobals.
GLOBALS_LOOKUPS = (
    "WillowGame.WillowGlobals:GetUISortedValidPlayerNameIdentifiers",
    "WillowGame.WillowGlobals:GetPlayerNameIdentifierDefinition",
    "WillowGame.WillowGlobals:GetPlayerClassIdentifierDefinition",
    "WillowGame.WillowGlobals:GetDefaultPlayerSaveGame",
)

_seen_ticks: set[str] = set()
_last_bridge = 0.0
_last_register = 0.0


def _make_tick(func_name: str) -> Any:
    def _tick(*_: Any) -> None:
        global _last_bridge, _last_register  # noqa: PLW0603

        now = time.monotonic()
        if now - _last_bridge < BRIDGE_INTERVAL and now - _last_register < REGISTER_INTERVAL:
            return

        if func_name not in _seen_ticks:
            _seen_ticks.add(func_name)
            logging.info(f"[Seventh Slot] tick source seen: {func_name}")

        if now - _last_register >= REGISTER_INTERVAL:
            _last_register = now
            try:
                slot.register_everywhere()
            except Exception:  # noqa: BLE001
                logging.error("[Seventh Slot] registration failed:\n" + traceback.format_exc())

        if now - _last_bridge >= BRIDGE_INTERVAL:
            _last_bridge = now
            dev_bridge.poll()

    return _tick


def on_enable() -> None:
    on_disable()
    for name in TICK_CANDIDATES:
        add_hook(name, Type.PRE, HOOK_ID, _make_tick(name))
    for name in GLOBALS_LOOKUPS:
        add_hook(name, Type.PRE, HOOK_ID, slot.on_globals_lookup)
    fan_the_hammer.enable()
    # Before any save loads, so the game's own part check already sees iron sights as allowed
    # on the rarer revolvers (it's re-run on each new map for DLC ones; see classmods.tick).
    try:
        revolvers.apply()
    except Exception:  # noqa: BLE001
        pass


def on_disable() -> None:
    for name in (*TICK_CANDIDATES, *GLOBALS_LOOKUPS):
        remove_hook(name, Type.PRE, HOOK_ID)
    fan_the_hammer.disable()
    revolvers.restore()


mod = build_mod(
    name="Seventh Slot",
    description="Adds Samuel Jakobs, the Gunslinger: a seventh playable character with his own skill trees, Reverie action skill and class mods. Single player.",
    keybinds=keys.ALL,
    options=[*settings.OPTIONS, *keys.OPTIONS],
)

# While this is in development, always run it, so saves made with the seventh character can
# never be loaded without it.
if not mod.is_enabled:
    mod.enable()
