"""Meross MS220 Bluetooth device."""

from homeassistant.const import Platform

from .base import MerossBLEDevice


class MS220Device(MerossBLEDevice):
    """Door and window sensor."""

    platforms = (
        Platform.BINARY_SENSOR,
        Platform.SENSOR,
        Platform.EVENT,
        Platform.BUTTON,
    )
