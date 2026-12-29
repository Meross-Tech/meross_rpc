"""The Meross integration (Wi-Fi RPC / Bluetooth)."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from aiorefoss.common import ConnectionOptions
from aiorefoss.exceptions import (
    DeviceConnectionError,
    InvalidAuthError,
    MacAddressMismatchError,
)
from aiorefoss.rpc_device import RpcDevice
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_HOST,
    CONF_MAC,
    CONF_PASSWORD,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryError,
    ConfigEntryNotReady,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.singleton import singleton

from .ble import async_setup_bluetooth_entry, async_unload_bluetooth_entry
from .ble.const import CONF_MODEL, MerossModel
from .const import DOMAIN, LOGGER, is_bluetooth_connection
from .coordinator import RefossConfigEntry, RefossCoordinator, RefossEntryData

PLATFORMS: Final = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.COVER,
    Platform.EVENT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]


@singleton(f"{DOMAIN}_ms120_frontend")
async def _async_register_ms120_frontend(hass: HomeAssistant) -> None:
    """Serve the shared MS120 and MS420 device settings frontend."""
    url = f"/{DOMAIN}/frontend"
    path = Path(__file__).with_name("frontend")
    await hass.http.async_register_static_paths(
        [StaticPathConfig(url, str(path), cache_headers=False)]
    )
    frontend.add_extra_js_url(hass, f"{url}/ms120.js")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Meross from a config entry (Wi-Fi or Bluetooth)."""
    if is_bluetooth_connection(entry.data):
        loaded = await async_setup_bluetooth_entry(hass, entry)
        if (
            loaded
            and entry.data[CONF_MODEL] in (MerossModel.MS120, MerossModel.MS420)
            and "frontend" in hass.config.components
        ):
            try:
                await _async_register_ms120_frontend(hass)
            except (OSError, RuntimeError, ValueError):
                LOGGER.exception("Could not register the MS120 frontend")
        return loaded
    return await _async_setup_wifi_entry(hass, entry)


async def _async_setup_wifi_entry(hass: HomeAssistant, entry: RefossConfigEntry) -> bool:
    """Set up Meross Wi-Fi RPC from a config entry."""
    if not entry.data.get(CONF_HOST):
        raise ConfigEntryError("Invalid Host, please try again")

    options = ConnectionOptions(
        entry.data.get(CONF_HOST),
        entry.data.get(CONF_USERNAME),
        entry.data.get(CONF_PASSWORD),
        entry.data.get(CONF_MAC),
    )

    device = await RpcDevice.create(
        async_get_clientsession(hass),
        options,
    )
    runtime_data = entry.runtime_data = RefossEntryData(PLATFORMS)

    try:
        await device.initialize()
    except (DeviceConnectionError, MacAddressMismatchError) as err:
        await device.shutdown()
        raise ConfigEntryNotReady(repr(err)) from err
    except InvalidAuthError as err:
        await device.shutdown()
        raise ConfigEntryAuthFailed(repr(err)) from err

    runtime_data.coordinator = RefossCoordinator(hass, entry, device)
    runtime_data.coordinator.async_setup()
    await hass.config_entries.async_forward_entry_setups(entry, runtime_data.platforms)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if is_bluetooth_connection(entry.data):
        return await async_unload_bluetooth_entry(hass, entry)

    runtime_data = entry.runtime_data
    if runtime_data.coordinator:
        await runtime_data.coordinator.shutdown()

    return await hass.config_entries.async_unload_platforms(
        entry, runtime_data.platforms
    )
