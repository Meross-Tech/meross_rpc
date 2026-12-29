"""Shared alarm sound selection for Meross BLE devices."""

import asyncio
from abc import ABC, abstractmethod

from bleak.backends.device import BLEDevice

from ..const import (
    BUZZER_ENABLE_MASK,
    BUZZER_SOUND_MASK,
    BUZZER_TEST_MASK,
    DEFAULT_RETRY_COUNT,
    MerossModel,
)
from . import DEVICE_LOGGER as _LOGGER
from .base import MerossBLEDevice, MerossBLEError


class BuzzerDevice(MerossBLEDevice, ABC):
    """Handle sound selection independently of the model's GATT command."""

    def __init__(
        self,
        device: BLEDevice,
        model: MerossModel,
        retry_count: int = DEFAULT_RETRY_COUNT,
    ) -> None:
        super().__init__(device, model, retry_count)
        self._buzzer_pending_value: int | None = None
        self._buzzer_action_lock = asyncio.Lock()

    @abstractmethod
    async def async_read_buzzer_settings(self) -> int:
        """Read the device's alarm sound byte."""

    @abstractmethod
    async def async_set_buzzer_settings(self, value: int) -> int:
        """Write the sound byte and return the device's readback."""

    def set_buzzer_pending_value(self, value: int) -> None:
        """Stage a choice locally. No sound leaves the device's sound ID intact."""
        self._buzzer_pending_value = value & ~BUZZER_TEST_MASK

    async def async_save_buzzer_settings(self) -> int:
        """Save the selection and verify both the enable bit and the sound ID."""
        selected = self._buzzer_pending_value
        async with self._buzzer_action_lock:
            if selected is None:
                return await self.async_read_buzzer_settings()
            expected = selected
            if not selected & BUZZER_ENABLE_MASK:
                # The app may have changed the saved sound since HA last read it.
                saved = await self.async_read_buzzer_settings()
                if not saved & BUZZER_ENABLE_MASK:
                    return saved
                expected = saved & BUZZER_SOUND_MASK
                if not expected:
                    raise MerossBLEError("Enabled buzzer has no sound ID to preserve")
            reported = await self.async_set_buzzer_settings(expected)
            if reported & ~BUZZER_TEST_MASK != expected:
                raise MerossBLEError(
                    f"{self.model.name} buzzer setting mismatch: expected {expected:#x}, "
                    f"reported {reported:#x}"
                )
            return reported

    async def async_test_buzzer(self) -> None:
        """Preview a sound and restore the saved ID and enable bit if necessary."""
        selected = self._buzzer_pending_value
        async with self._buzzer_action_lock:
            saved = (await self.async_read_buzzer_settings()) & ~BUZZER_TEST_MASK
            value = saved if selected is None else selected
            if not value & BUZZER_ENABLE_MASK:
                raise MerossBLEError("No sound selected for preview")
            reported = await self.async_set_buzzer_settings(value | BUZZER_TEST_MASK)
            if reported & ~BUZZER_TEST_MASK != saved:
                restored = await self.async_set_buzzer_settings(saved)
                if restored & ~BUZZER_TEST_MASK != saved:
                    raise MerossBLEError(
                        f"Buzzer setting changed during test (expected {saved:#x}, "
                        f"got {restored:#x})"
                    )
            _LOGGER.debug(
                "%s: %s buzzer test completed value=%#x saved=%#x",
                self.address,
                self.model.name,
                reported,
                saved,
            )
