"""Meross MS420 Bluetooth device."""

from homeassistant.const import Platform

from .base import MerossBLEDevice


class MS420Device(MerossBLEDevice):
    """Water leak sensor."""

    platforms = (
        Platform.BINARY_SENSOR,
        Platform.SENSOR,
        Platform.BUTTON,
    )
