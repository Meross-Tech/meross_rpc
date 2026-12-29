"""Base entity for Meross Bluetooth."""

from __future__ import annotations

from collections.abc import Coroutine
from typing import Any

from homeassistant.components.bluetooth.passive_update_coordinator import (
    PassiveBluetoothCoordinatorEntity,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN, LOGGER, MANUFACTURER, MODEL_FRIENDLY_NAME
from .coordinator import MerossBLEDataUpdateCoordinator
from .device import MerossBLEDevice
from .devices.ms120 import MS120Device


class MerossBLEEntity(
    PassiveBluetoothCoordinatorEntity[MerossBLEDataUpdateCoordinator[MerossBLEDevice]]
):
    """Base Meross BLE entity."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._address = coordinator.ble_device.address
        # Prefer config entry domain so BLE under meross_rpc registers correctly
        domain = coordinator.config_entry.domain if coordinator.config_entry else DOMAIN
        self._attr_device_info = DeviceInfo(
            connections={(dr.CONNECTION_BLUETOOTH, self._address)},
            identifiers={(domain, coordinator.base_unique_id)},
            manufacturer=MANUFACTURER,
            model=MODEL_FRIENDLY_NAME.get(coordinator.model, coordinator.model.value),
            name=coordinator.device_name,
        )
        self._last_logged_available: bool | None = None
        self._last_logged_value: Any = object()

    @property
    def parsed_data(self) -> dict[str, Any]:
        return self.coordinator.device.parsed_data

    def _entity_log_key(self) -> str:
        desc = getattr(self, "entity_description", None)
        if desc is not None and getattr(desc, "key", None):
            return str(desc.key)
        sensor = getattr(self, "_sensor", None)
        if sensor:
            return str(sensor)
        return type(self).__name__

    def _entity_log_value(self) -> Any:
        for name in ("native_value", "is_on"):
            if isinstance(getattr(type(self), name, None), property):
                return getattr(self, name)
        return None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write HA state; INFO only when availability changes, DEBUG for value."""
        available = self.available
        value = self._entity_log_value()
        if available != self._last_logged_available:
            LOGGER.info(
                "%s: %s HA entity %s available=%s value=%r",
                self._address,
                self.coordinator.model.value.upper(),
                self._entity_log_key(),
                available,
                value,
            )
            self._last_logged_available = available
            self._last_logged_value = value
        elif value != self._last_logged_value:
            LOGGER.debug(
                "%s: %s HA entity %s available=%s value=%r",
                self._address,
                self.coordinator.model.value.upper(),
                self._entity_log_key(),
                available,
                value,
            )
            self._last_logged_value = value
        super()._handle_coordinator_update()


class MerossBLEConfigEntity(MerossBLEEntity):
    """Base for configuration entities with a cancellable initial read."""

    coordinator: MerossBLEDataUpdateCoordinator[MerossBLEDevice]

    @callback
    def _start_initial_read(self, read: Coroutine[Any, Any, None], name: str) -> None:
        """Run the initial device query for the lifetime of this entity."""
        task = self.coordinator.config_entry.async_create_background_task(
            self.hass, read, name
        )

        @callback
        def cancel_read() -> None:
            task.cancel()

        self.async_on_remove(cancel_read)


class MS120Entity(MerossBLEConfigEntity):
    """Base for entities registered only on the MS120 platform set."""

    coordinator: MerossBLEDataUpdateCoordinator[MS120Device]
