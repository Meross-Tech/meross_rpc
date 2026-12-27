"""MS700 configuration actions."""

import asyncio

import voluptuous as vol
from bleak import BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .ble import _async_ble_gatt_lock
from .ble.const import CONF_MODEL, MerossModel
from .ble.ms700_config import NOTIFY_UUID, configure_button, refresh_buttons, settings
from .ble.ms700_state import CONFIG_STATE, config_signal
from .ble.ms700_symbols import SYMBOLS
from .const import DOMAIN


async def async_setup_services(hass: HomeAssistant) -> None:
    """Register actions for existing MS700 config entries."""
    state_store = Store(hass, 1, DOMAIN + ".ms700_config_state")
    states = await state_store.async_load() or {}
    hass.data[CONFIG_STATE] = states

    async def publish(entry_id, values):
        states.setdefault(entry_id, {}).update(values)
        async_dispatcher_send(hass, config_signal(entry_id))
        await state_store.async_save(states)

    symbol_store = Store(hass, 1, DOMAIN + ".ms700_symbols")
    saved_symbols = await symbol_store.async_load() or {}
    legacy_symbols = await Store(hass, 1, "ms700_ble_test.symbols").async_load() or {}

    async def handle(call):
        if call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized()
        entries = [
            entry for entry in hass.config_entries.async_entries(DOMAIN)
            if entry.data.get(CONF_MODEL) == MerossModel.MS700.value
            and entry.data.get(CONF_ADDRESS)
        ]
        requested = call.data.get("device_id")
        if requested:
            target = dr.async_get(hass).async_get(requested)
            entries = [entry for entry in entries if target and entry.entry_id in target.config_entries]
        if len(entries) != 1:
            raise HomeAssistantError("Select exactly one configured Meross MS700.")
        entry = entries[0]
        if entry.state is not ConfigEntryState.LOADED:
            raise HomeAssistantError("Der ausgewählte MS700 ist nicht geladen.")
        address = entry.data[CONF_ADDRESS].upper()
        async with _async_ble_gatt_lock(hass):
            device = bluetooth.async_ble_device_from_address(hass, address, connectable=True)
            if device is None:
                raise HomeAssistantError("Der MS700 ist über keinen aktiv verbindungsfähigen Bluetooth-Adapter sichtbar.")
            notifications = asyncio.Queue()
            try:
                client = await establish_connection(BleakClientWithServiceCache, device, "Meross MS700", max_attempts=1)
                try:
                    await client.start_notify(NOTIFY_UUID, lambda _, data: notifications.put_nowait(bytes(data)))
                    if call.service == "ms700_taste":
                        page, button = call.data["seite"], call.data["taste"]
                        slot = f"{page}.{button}"
                        device_symbols = saved_symbols.get(entry.entry_id, {})
                        previous = device_symbols.get(slot)
                        known_entries = hass.config_entries.async_entries(DOMAIN)
                        if previous is None and sum(
                            candidate.data.get(CONF_MODEL) == MerossModel.MS700.value
                            for candidate in known_entries
                        ) == 1:
                            previous = legacy_symbols.get(slot)
                        result = await configure_button(
                            client, notifications, page, button, call.data.get("text"),
                            call.data.get("symbolnummer"), call.data.get("symbol"),
                            previous,
                        )
                        if result["bild_uebertragen"]:
                            saved_symbols.setdefault(entry.entry_id, {})[slot] = result["symbol"]
                            await symbol_store.async_save(saved_symbols)
                        await publish(entry.entry_id, {
                            f"text.{slot}": result["text"],
                            f"symbol.{slot}": result["symbol"],
                        })
                        return result
                    before = await settings(client, notifications, 9)
                    patch = {}
                    pages = before[4]
                    for field, bit in (("seite2", 2), ("seite3", 4)):
                        value = call.data.get(field)
                        if value is not None:
                            pages = pages | bit if value else pages & ~bit
                    if pages != before[4]:
                        patch[4] = pages

                    # The app sends all three display values together.
                    display = {
                        1: call.data.get("anzeigedauer", before[1]),
                        2: call.data.get("helligkeit", before[2]),
                        3: int(call.data["aufwecken"]) if "aufwecken" in call.data else before[3],
                    }
                    if any(before[key] != value for key, value in display.items()):
                        patch.update(display)
                    after = await settings(client, notifications, 11, patch) if patch else before
                    if any(after.get(key) != value for key, value in patch.items()):
                        raise HomeAssistantError("Der MS700 hat die Änderung nicht bestätigt.")
                    button_values = {}
                    if call.service == "ms700_aktualisieren":
                        previous_symbols = saved_symbols.get(entry.entry_id, {})
                        if len(entries) == 1 and sum(
                            candidate.data.get(CONF_MODEL) == MerossModel.MS700.value
                            for candidate in hass.config_entries.async_entries(DOMAIN)
                        ) == 1:
                            previous_symbols = legacy_symbols | previous_symbols
                        button_values = await refresh_buttons(client, notifications, previous_symbols)
                    result = {
                        "seite2": bool(after[4] & 2),
                        "seite3": bool(after[4] & 4),
                        "anzeigedauer": after[1],
                        "helligkeit": after[2],
                        "aufwecken": bool(after[3]),
                    }
                    await publish(entry.entry_id, result | button_values)
                finally:
                    await client.disconnect()
            except (TimeoutError, BleakError, ValueError, KeyError) as error:
                raise HomeAssistantError(f"MS700-Bluetooth-Test fehlgeschlagen: {error or type(error).__name__}") from error
        return result | {"geaendert": before != after}

    hass.services.async_register(
        DOMAIN, "ms700_display", handle,
        schema=vol.Schema({
            vol.Optional("device_id"): str,
            vol.Optional("seite2"): bool,
            vol.Optional("seite3"): bool,
            vol.Optional("anzeigedauer"): vol.All(vol.In(range(5, 21)), vol.Coerce(int)),
            vol.Optional("helligkeit"): vol.All(vol.In([1, 2, 3]), vol.Coerce(int)),
            vol.Optional("aufwecken"): bool,
        }),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "ms700_taste", handle,
        schema=vol.Schema({
            vol.Optional("device_id"): str,
            vol.Required("seite"): vol.All(vol.In([1, 2, 3]), vol.Coerce(int)),
            vol.Required("taste"): vol.All(vol.In([1, 2, 3]), vol.Coerce(int)),
            vol.Optional("text"): str,
            vol.Exclusive("symbolnummer", "symbolauswahl"): vol.All(vol.In([1, 2]), vol.Coerce(int)),
            vol.Exclusive("symbol", "symbolauswahl"): vol.In(SYMBOLS),
        }),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "ms700_aktualisieren", handle,
        schema=vol.Schema({vol.Optional("device_id"): str}),
        supports_response=SupportsResponse.ONLY,
    )
