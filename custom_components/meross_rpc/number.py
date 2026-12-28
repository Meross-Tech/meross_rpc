"""Calibration number entities for Meross MS120."""

from __future__ import annotations

import asyncio
from abc import abstractmethod

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .ble.const import (
    DOMAIN,
    HUMIDITY_CALIBRATION_MAX,
    HUMIDITY_CALIBRATION_MIN,
    HUMIDITY_CALIBRATION_STEP,
    LOGGER,
    TEMP_CALIBRATION_MAX,
    TEMP_CALIBRATION_MIN,
    TEMP_CALIBRATION_STEP,
)
from .ble.coordinator import MerossBLEConfigEntry, MerossBLEDataUpdateCoordinator
from .ble.device import MerossBLEError
from .ble.entity import MS120Entity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MerossBLEConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up MS120 calibration entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            MerossTemperatureCalibrationNumber(coordinator),
            MerossHumidityCalibrationNumber(coordinator),
        ]
    )


class MerossCalibrationNumber(MS120Entity, NumberEntity):
    """Base class for a device calibration offset."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _kind: str
    _precision: int

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        """Initialize the calibration number."""
        super().__init__(coordinator)
        self._calibration_lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        """Query the initial calibration without delaying other entities."""
        await super().async_added_to_hass()
        self._start_initial_read(
            self._async_read_initial_value(), f"read_{self._kind}_calibration"
        )

    @abstractmethod
    async def _read_value(self) -> float:
        """Read this calibration offset from the MS120."""

    @abstractmethod
    async def _write_value(self, value: float) -> float:
        """Write the offset and return the device's reported value."""

    async def _async_read_initial_value(self) -> None:
        await self.coordinator.device.async_wait_for_connect_window(
            reason=f"Read {self._kind} calibration"
        )
        await self.async_update()
        self.async_write_ha_state()

    async def async_update(self) -> None:
        """Read the current device calibration."""
        async with self._calibration_lock:
            try:
                self._attr_native_value = await self._read_value()
            except MerossBLEError as err:
                LOGGER.debug("Could not read %s calibration: %s", self._kind, err)

    async def async_set_native_value(self, value: float) -> None:
        """Set the offset and use the device's reported value."""
        async with self._calibration_lock:
            try:
                current = await self._write_value(value)
            except MerossBLEError as err:
                LOGGER.warning("Could not set %s calibration: %s", self._kind, err)
                self._attr_native_value = None
                self.async_write_ha_state()
                raise _write_error(self._kind) from err
            self._attr_native_value = current
            self.async_write_ha_state()
            if current != round(value, self._precision):
                raise _write_error(self._kind)


class MerossTemperatureCalibrationNumber(MerossCalibrationNumber):
    """Temperature calibration offset."""

    _attr_translation_key = "temperature_calibration"
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = TEMP_CALIBRATION_MIN
    _attr_native_max_value = TEMP_CALIBRATION_MAX
    _attr_native_step = TEMP_CALIBRATION_STEP
    _kind = "temperature"
    _precision = 2

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.base_unique_id}-temperature_calibration"

    async def _read_value(self) -> float:
        return await self.coordinator.device.async_read_temperature_calibration()

    async def _write_value(self, value: float) -> float:
        return await self.coordinator.device.async_set_temperature_calibration(value)


class MerossHumidityCalibrationNumber(MerossCalibrationNumber):
    """Humidity calibration offset."""

    _attr_translation_key = "humidity_calibration"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = HUMIDITY_CALIBRATION_MIN
    _attr_native_max_value = HUMIDITY_CALIBRATION_MAX
    _attr_native_step = HUMIDITY_CALIBRATION_STEP
    _kind = "humidity"
    _precision = 1

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.base_unique_id}-humidity_calibration"

    async def _read_value(self) -> float:
        return await self.coordinator.device.async_read_humidity_calibration()

    async def _write_value(self, value: float) -> float:
        return await self.coordinator.device.async_set_humidity_calibration(value)


def _write_error(kind: str) -> HomeAssistantError:
    return HomeAssistantError(
        f"Could not confirm the device {kind} calibration. Wake the device "
        "with its physical button and try again.",
        translation_domain=DOMAIN,
        translation_key="calibration_failed",
    )
