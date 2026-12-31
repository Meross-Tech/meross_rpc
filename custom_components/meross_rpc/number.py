"""Calibration number entities for Meross MS120."""

from __future__ import annotations

import asyncio
from abc import abstractmethod

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .ble.const import (
    DOMAIN,
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    HUMIDITY_CALIBRATION_MAX,
    HUMIDITY_CALIBRATION_MIN,
    HUMIDITY_CALIBRATION_STEP,
    LOGGER,
    TEMP_CALIBRATION_MAX,
    TEMP_CALIBRATION_MIN,
    TEMP_CALIBRATION_STEP,
    MerossModel,
)
from .ble.coordinator import MerossBLEConfigEntry, MerossBLEDataUpdateCoordinator
from .ble.device import MerossBLEError
from .ble.entity import MerossBLEConfigEntity, MS120Entity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MerossBLEConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up model-specific number entities."""
    coordinator = entry.runtime_data
    entities = []
    if coordinator.model is MerossModel.MS120:
        entities = [
            MerossTemperatureCalibrationNumber(coordinator),
            MerossHumidityCalibrationNumber(coordinator),
        ]
    elif coordinator.model is MerossModel.MS420:
        entities = [MerossDetectionDelayNumber(coordinator)]
    async_add_entities(entities)


class MerossDetectionDelayNumber(MerossBLEConfigEntity, NumberEntity):
    """Configure one MS420 alarm detection delay."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = 60
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator)
        self._function = 0
        self._kind = "detection"
        self._attr_translation_key = "detection_delay"
        self._attr_unique_id = f"{coordinator.base_unique_id}-detection-delay"
        self._delay_lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._start_initial_read(
            self._async_read_initial_value(), f"read_{self._kind}_delay"
        )

    async def _async_read_initial_value(self) -> None:
        connected = await self.coordinator.device.async_wait_for_connect_window(
            reason=f"Read MS420 {self._kind} detection delay",
            timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        if connected is False:
            return
        await self.async_update()
        self.async_write_ha_state()

    async def async_update(self) -> None:
        async with self._delay_lock:
            try:
                delays = await self.coordinator.device.async_read_detection_delays()
                self._attr_native_value = delays[self._function]
            except MerossBLEError as err:
                LOGGER.debug(
                    "Could not read MS420 %s detection delay: %s", self._kind, err
                )

    async def async_set_native_value(self, value: float) -> None:
        requested = int(value)
        async with self._delay_lock:
            try:
                current = await self.coordinator.device.async_set_detection_delay(
                    self._function, requested
                )
            except MerossBLEError as err:
                LOGGER.warning(
                    "Could not set MS420 %s detection delay: %s", self._kind, err
                )
                self._attr_native_value = None
                self.async_write_ha_state()
                raise HomeAssistantError(
                    "Could not confirm the MS420 detection delay. Wake the device and try again.",
                    translation_domain=DOMAIN,
                    translation_key="detection_delay_failed",
                ) from err
            self._attr_native_value = current
            self.async_write_ha_state()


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
        connected = await self.coordinator.device.async_wait_for_connect_window(
            reason=f"Read {self._kind} calibration",
            timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        if connected is False:
            return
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
