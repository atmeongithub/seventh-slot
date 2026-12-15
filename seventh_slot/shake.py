"""
A tiny camera shake for Reverie, borrowed from Lilith phasing Sanctuary back in (Outwash).

There it's a rumble that grows (offset 4, then 8, at rate 100, with a slow roll of 250 at rate 15),
then one hard jolt (offset 100, rotation 20). Here it's the same shape at a fraction of the size:

- the rumble runs through the build-up, and grows halfway (the second layer joins);
- it stops at the impact, because time all but freezes there and a shake runs on game time
  (it would hang the view off-centre for the whole wind-up);
- the jolt lands on the release, when time snaps back and the shooting starts.

SCALE scales everything; 0 turns it off.
"""

from __future__ import annotations

from typing import Any

import unrealsdk
from unrealsdk import logging

ENABLED = True
SCALE = 1.0

# BL2's own view shake (GearboxViewShakeInfo, played with ClientShakeView), the same thing the
# Sanctuary scene uses. Rotation is in Unreal units (65536 a turn: Sanctuary's roll of 250 is 1.4 deg).
# Each new one replaces the last, and fades out over its time.
# (offset, offset rate, offset seconds, roll, pitch, rotation rate, rotation seconds)
RUMBLE_1 = (0.8, 100.0, 3.0, 50.0, 0.0, 15.0, 3.0)  # Sanctuary's first: offset 4 at 100, roll 250 at 15
RUMBLE_2 = (1.6, 100.0, 3.0, 70.0, 0.0, 15.0, 3.0)  # its second: offset 8
JOLT = (12.0, 100.0, 0.35, 0.0, 20.0, 15.0, 0.35)  # its hit: offset 100, rotation 20; here an eighth of the offset


def _vector(x: float, y: float, z: float) -> Any:
    return unrealsdk.make_struct("Vector", X=x, Y=y, Z=z)


def _info(spec: tuple[float, ...], scale: float) -> Any:
    offset, offset_rate, offset_time, roll, pitch, rot_rate, rot_time = spec
    o = offset * scale
    return unrealsdk.make_struct(
        "GearboxViewShakeInfo",
        OffsetMag=_vector(o * 0.5, o * 0.5, o),
        OffsetRate=_vector(offset_rate, offset_rate, offset_rate),
        OffsetTime=offset_time,
        RotMag=_vector(pitch * scale, 0.0, roll * scale),
        RotRate=_vector(rot_rate, rot_rate, rot_rate),
        RotTime=rot_time,
        FOVMag=0.0,
        FOVRate=0.0,
        FOVTime=0.0,
    )


def _play(pc: Any, name: str, spec: tuple[float, ...]) -> None:
    try:
        from . import settings  # noqa: PLC0415

        scale = SCALE * settings.shake()
    except Exception:  # noqa: BLE001
        scale = SCALE
    if not ENABLED or scale <= 0 or pc is None:
        return
    try:
        pc.ClientShakeView(_info(spec, scale))
    except Exception:  # noqa: BLE001
        logging.dev_warning(f"[Seventh Slot] shake {name} failed")


def rumble(pc: Any, layer: int) -> None:
    """The build-up rumble: layer 1 at the start, layer 2 halfway."""
    _play(pc, f"Rumble{layer}", RUMBLE_1 if layer == 1 else RUMBLE_2)


def jolt(pc: Any) -> None:
    """The one small hit, on the release (replaces any rumble still going)."""
    _play(pc, "Jolt", JOLT)


def stop(pc: Any) -> None:
    """Ends any shake still going."""
    if pc is None:
        return
    try:
        pc.ClientShakeView(_info((0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), 1.0))
    except Exception:  # noqa: BLE001
        pass
