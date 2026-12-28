"""Create the Meross BLE device for a discovered or configured model."""

from __future__ import annotations

from bleak.backends.device import BLEDevice

from .const import DEFAULT_RETRY_COUNT, MerossModel
from .devices.base import MerossBLEDevice, MerossBLEError
from .devices.ms120 import MS120Device
from .devices.ms220 import MS220Device
from .devices.ms420 import MS420Device
from .devices.ms700 import MS700Device

__all__ = ["DEVICE_CLASS_BY_MODEL", "MerossBLEDevice", "MerossBLEError", "create_device"]

DEVICE_CLASS_BY_MODEL: dict[MerossModel, type[MerossBLEDevice]] = {
    MerossModel.MS120: MS120Device,
    MerossModel.MS220: MS220Device,
    MerossModel.MS420: MS420Device,
    MerossModel.MS700: MS700Device,
}


def create_device(
    device: BLEDevice,
    model: MerossModel,
    retry_count: int = DEFAULT_RETRY_COUNT,
) -> MerossBLEDevice:
    """Factory for model-specific wrappers."""
    cls = DEVICE_CLASS_BY_MODEL.get(model, MerossBLEDevice)
    return cls(device, model, retry_count)
