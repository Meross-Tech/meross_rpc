"""Config flow for Meross (Wi-Fi RPC and Bluetooth)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from aiorefoss.common import (
    ConnectionOptions,
    fmt_macaddress,
    get_info,
    get_info_auth,
    mac_address_from_name,
)
from aiorefoss.exceptions import (
    DeviceConnectionError,
    InvalidAuthError,
    MacAddressMismatchError,
)
from aiorefoss.rpc_device import RpcDevice
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
    async_process_advertisements,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_HOST,
    CONF_MAC,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .ble.alarm_form import AlarmForm, InvalidRange
from .ble.const import (
    CONF_BOUND_IDENTIFY_DONE,
    CONF_MODEL,
    CONF_RETRY_COUNT,
    DEFAULT_RETRY_COUNT,
    MODEL_FRIENDLY_NAME,
    MerossModel,
)
from .ble.device import MerossBLEError, create_device
from .ble.parser import MerossAdvertisement, parse_advertisement_data
from .ble.protocol import MS420AlarmMode, MS420BasicAlarms
from .const import (
    CONF_CONNECTION,
    CONNECTION_BLUETOOTH,
    CONNECTION_WIFI,
    DOMAIN,
    LOGGER,
    USER_SETUP_MODELS,
    connection_for_setup_model,
    is_bluetooth_connection,
)
from .coordinator import async_reconnect_soon

INTERNAL_WIFI_AP_IP = "10.10.10.1"
MANUAL_SCAN_DURATION = 15


def _format_ble_unique_id(address: str) -> str:
    return address.replace(":", "").replace("-", "").lower()


def _name_from_discovery(discovery: MerossAdvertisement) -> str:
    """Config entry title (no MAC suffix)."""
    return discovery.friendly_name


def _label_from_discovery(discovery: MerossAdvertisement) -> str:
    """Picker / confirm label: model name plus full MAC."""
    return f"{discovery.friendly_name} ({discovery.address})"


def _discovery_title_placeholders(discovery: MerossAdvertisement) -> dict[str, str]:
    return {
        "name": discovery.friendly_name,
        "address": discovery.address,
    }


def _collect_discovered_service_info(
    hass: HomeAssistant,
) -> list[BluetoothServiceInfoBleak]:
    seen: set[str] = set()
    results: list[BluetoothServiceInfoBleak] = []
    for connectable in (True, False):
        for info in async_discovered_service_info(hass, connectable):
            if info.address in seen:
                continue
            seen.add(info.address)
            results.append(info)
    return results


def _parse_bind_advertisement(
    service_info: BluetoothServiceInfoBleak, model: MerossModel
) -> MerossAdvertisement | None:
    adv = parse_advertisement_data(
        service_info.device, service_info.advertisement, model
    )
    if adv and "status" in adv.data:
        return adv
    return None


async def _async_wait_bind_advertisement(
    hass: HomeAssistant, discovery: MerossAdvertisement, timeout: float
) -> BluetoothServiceInfoBleak | None:
    """Wait for a live parseable advertisement before the bind GATT connect."""
    try:
        return await async_process_advertisements(
            hass,
            lambda info: _parse_bind_advertisement(info, discovery.model) is not None,
            {"address": discovery.address},
            BluetoothScanningMode.ACTIVE,
            int(timeout),
        )
    except TimeoutError:
        return None


async def async_validate_input(
    hass: HomeAssistant,
    host: str,
    info: dict[str, Any],
    data: dict[str, Any],
) -> dict[str, Any]:
    """Validate the user input allows us to connect."""
    options = ConnectionOptions(
        ip_address=host,
        username=data.get(CONF_USERNAME),
        password=data.get(CONF_PASSWORD),
        device_mac=info[CONF_MAC],
    )

    device = await RpcDevice.create(
        async_get_clientsession(hass),
        options,
    )
    try:
        await device.initialize()
    finally:
        await device.shutdown()

    return {
        "name": device.name,
        "model": device.model,
    }


class RefossConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Meross (Wi-Fi / Bluetooth)."""

    VERSION = 1
    MINOR_VERSION = 1

    host: str = ""
    info: dict[str, Any] = {}
    device_info: dict[str, Any] = {}

    def __init__(self) -> None:
        """Initialize flow state used by Bluetooth setup."""
        self._discovered: MerossAdvertisement | None = None
        self._discovered_devices: dict[str, MerossAdvertisement] = {}
        # Model chosen on the user menu (drives wifi vs ble path).
        self._setup_model: str | None = None
        self._setup_ble_model: MerossModel | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for product model; route to Wi-Fi or Bluetooth setup."""
        return self.async_show_menu(
            step_id="user",
            menu_options=list(USER_SETUP_MODELS),
        )

    async def async_step_em01p(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """User selected Wi-Fi model EM01P."""
        return await self._async_start_model_setup("em01p")

    async def async_step_em06p(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """User selected Wi-Fi model EM06P."""
        return await self._async_start_model_setup("em06p")

    async def async_step_em16p(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """User selected Wi-Fi model EM16P."""
        return await self._async_start_model_setup("em16p")

    async def async_step_ms120(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """User selected Bluetooth model MS120."""
        return await self._async_start_model_setup("ms120")

    async def async_step_ms220(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """User selected Bluetooth model MS220."""
        return await self._async_start_model_setup("ms220")

    async def async_step_ms420(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """User selected Bluetooth model MS420."""
        return await self._async_start_model_setup("ms420")

    async def async_step_ms700(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """User selected Bluetooth model MS700."""
        return await self._async_start_model_setup("ms700")

    async def _async_start_model_setup(self, model: str) -> ConfigFlowResult:
        """Store selected model and continue on the matching transport."""
        self._setup_model = model
        connection = connection_for_setup_model(model)
        if connection == CONNECTION_WIFI:
            return await self.async_step_wifi()
        self._setup_ble_model = MerossModel(model)
        return await self.async_step_bluetooth_setup()

    async def async_step_wifi(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle Wi-Fi / local network setup."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST]
            try:
                self.info = await self._async_get_info(host)
            except DeviceConnectionError:
                errors["base"] = "cannot_connect"
            else:
                mac = fmt_macaddress(self.info[CONF_MAC])
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_configured({CONF_HOST: host})
                self.host = host
                if get_info_auth(self.info):
                    return await self.async_step_credentials()

                try:
                    device_info = await async_validate_input(
                        self.hass, host, self.info, {}
                    )
                except DeviceConnectionError:
                    errors["base"] = "cannot_connect"
                except MacAddressMismatchError:
                    errors["base"] = "mac_address_mismatch"
                else:
                    if device_info["model"]:
                        return self.async_create_entry(
                            title=device_info["name"],
                            data={
                                CONF_CONNECTION: CONNECTION_WIFI,
                                CONF_MAC: self.info[CONF_MAC],
                                CONF_HOST: self.host,
                                "model": device_info["model"],
                            },
                        )
                    errors["base"] = "firmware_not_fully_supported"

        placeholders = {
            "model": (self._setup_model or "Wi-Fi").upper(),
        }
        return self.async_show_form(
            step_id="wifi",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the credentials step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_USERNAME] = "admin"
            try:
                device_info = await async_validate_input(
                    self.hass, self.host, self.info, user_input
                )
            except InvalidAuthError:
                errors["base"] = "invalid_auth"
            except DeviceConnectionError:
                errors["base"] = "cannot_connect"
            except MacAddressMismatchError:
                errors["base"] = "mac_address_mismatch"
            else:
                if device_info["model"]:
                    return self.async_create_entry(
                        title=device_info["name"],
                        data={
                            **user_input,
                            CONF_CONNECTION: CONNECTION_WIFI,
                            CONF_MAC: self.info[CONF_MAC],
                            CONF_HOST: self.host,
                            "model": device_info["model"],
                        },
                    )
                errors["base"] = "firmware_not_fully_supported"
        else:
            user_input = {}

        schema = {
            vol.Required(CONF_PASSWORD, default=user_input.get(CONF_PASSWORD, "")): str,
        }
        return self.async_show_form(
            step_id="credentials", data_schema=vol.Schema(schema), errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle configuration by re-auth."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Dialog that informs the user that reauth is required."""

        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        host = reauth_entry.data[CONF_HOST]

        if user_input is not None:
            try:
                info = await self._async_get_info(host)
            except (DeviceConnectionError, InvalidAuthError):
                return self.async_abort(reason="reauth_unsuccessful")

            user_input[CONF_USERNAME] = "admin"
            try:
                await async_validate_input(self.hass, host, info, user_input)
            except (DeviceConnectionError, InvalidAuthError):
                return self.async_abort(reason="reauth_unsuccessful")
            except MacAddressMismatchError:
                return self.async_abort(reason="mac_address_mismatch")

            return self.async_update_reload_and_abort(
                reauth_entry, data_updates=user_input
            )

        schema = {
            vol.Required(CONF_PASSWORD): str,
        }

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle a flow initialized by zeroconf discovery."""
        host = discovery_info.host
        if mac := mac_address_from_name(discovery_info.name):
            await self._async_discovered_mac(mac, host)
        try:
            self.info = await self._async_get_info(host)
        except DeviceConnectionError:
            return self.async_abort(reason="cannot_connect")
        if not mac:
            mac = fmt_macaddress(self.info[CONF_MAC])
            await self._async_discovered_mac(mac, host)

        self.host = host
        self.context.update(
            {
                "title_placeholders": {
                    "name": self.info["name"],
                    "address": mac,
                },
                "configuration_url": f"http://{host}",
            }
        )

        if get_info_auth(self.info):
            return await self.async_step_credentials()
        try:
            self.device_info = await async_validate_input(
                self.hass, self.host, self.info, {}
            )
        except DeviceConnectionError:
            return self.async_abort(reason="cannot_connect")

        return await self.async_step_confirm_discovery()

    async def async_step_confirm_discovery(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle discovery confirm."""
        errors: dict[str, str] = {}

        if not self.device_info["model"]:
            errors["base"] = "firmware_not_fully_supported"
            model = "Refoss"
        else:
            model = self.device_info["model"]
            if user_input is not None:
                return self.async_create_entry(
                    title=self.device_info["name"],
                    data={
                        CONF_CONNECTION: CONNECTION_WIFI,
                        CONF_MAC: self.info[CONF_MAC],
                        CONF_HOST: self.host,
                        "model": model,
                    },
                )
            self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm_discovery",
            description_placeholders={
                "model": model,
                "host": self.host,
            },
            errors=errors,
        )

    async def _async_discovered_mac(self, mac: str, host: str) -> None:
        """Abort and reconnect soon if the device with the mac address is already configured."""
        if (
            current_entry := await self.async_set_unique_id(mac)
        ) and current_entry.data.get(CONF_HOST) == host:
            LOGGER.debug("async_reconnect_soon: host: %s, mac: %s", host, mac)
            await async_reconnect_soon(self.hass, current_entry)
        if host == INTERNAL_WIFI_AP_IP:
            self._abort_if_unique_id_configured()
        else:
            self._abort_if_unique_id_configured({CONF_HOST: host})

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a reconfiguration flow initialized by the user."""
        errors = {}
        reconfigure_entry = self._get_reconfigure_entry()
        self.host = reconfigure_entry.data[CONF_HOST]
        if user_input is not None:
            host = user_input[CONF_HOST]
            try:
                info = await self._async_get_info(host)
            except DeviceConnectionError:
                errors["base"] = "cannot_connect"
            else:
                mac = fmt_macaddress(info[CONF_MAC])
                await self.async_set_unique_id(mac)
                self._abort_if_unique_id_mismatch(reason="another_device")

                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data_updates={CONF_HOST: host},
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema({vol.Required(CONF_HOST, default=self.host): str}),
            description_placeholders={"device_name": reconfigure_entry.title},
            errors=errors,
        )

    async def _async_get_info(self, host: str) -> dict[str, Any]:
        """Get info from refoss device."""
        return await get_info(async_get_clientsession(self.hass), host)

    # --- Bluetooth path ---

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """HA bluetooth matched manifest rules."""
        await self.async_set_unique_id(_format_ble_unique_id(discovery_info.address))
        self._abort_if_unique_id_configured()

        parsed = parse_advertisement_data(
            discovery_info.device, discovery_info.advertisement
        )
        if not parsed:
            return self.async_abort(reason="not_supported")

        self._discovered = parsed
        self.context["title_placeholders"] = _discovery_title_placeholders(parsed)
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_setup(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manual Bluetooth add after choosing a BLE product model."""
        model_label = (
            MODEL_FRIENDLY_NAME.get(self._setup_ble_model, self._setup_model or "BLE")
            if self._setup_ble_model is not None
            else (self._setup_model or "Meross BLE")
        )

        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            discovery = self._discovered_devices[address]
            await self.async_set_unique_id(
                _format_ble_unique_id(address), raise_on_progress=False
            )
            self._abort_if_unique_id_configured()
            self._discovered = discovery
            self.context["title_placeholders"] = _discovery_title_placeholders(
                discovery
            )
            return await self.async_step_bluetooth_confirm()

        await bluetooth.async_request_active_scan(self.hass, MANUAL_SCAN_DURATION)

        if bluetooth.async_scanner_count(self.hass, connectable=False) == 0:
            return self.async_abort(reason="no_bluetooth_adapter")

        current = self._async_current_ids(include_ignore=False)
        for info in _collect_discovered_service_info(self.hass):
            address = info.address
            uid = _format_ble_unique_id(address)
            if uid in current or address in self._discovered_devices:
                continue
            parsed = parse_advertisement_data(info.device, info.advertisement)
            if not parsed:
                continue
            if (
                self._setup_ble_model is not None
                and parsed.model is not self._setup_ble_model
            ):
                continue
            self._discovered_devices[address] = parsed

        if not self._discovered_devices:
            return self.async_abort(
                reason="no_devices_found",
                description_placeholders={"model": model_label},
            )

        if len(self._discovered_devices) == 1:
            discovery = next(iter(self._discovered_devices.values()))
            await self.async_set_unique_id(
                _format_ble_unique_id(discovery.address), raise_on_progress=False
            )
            self._abort_if_unique_id_configured()
            self._discovered = discovery
            self.context["title_placeholders"] = _discovery_title_placeholders(
                discovery
            )
            return await self.async_step_bluetooth_confirm()

        return self.async_show_form(
            step_id="bluetooth_setup",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ADDRESS): vol.In(
                        {
                            address: _label_from_discovery(parsed)
                            for address, parsed in self._discovered_devices.items()
                        }
                    ),
                }
            ),
            description_placeholders={"model": model_label},
        )

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm Bluetooth setup; Identify only after the user accepts."""
        assert self._discovered is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._async_bind_identify(self._discovered)
            except MerossBLEError as err:
                LOGGER.warning(
                    "%s: Identify on bind failed: %s",
                    self._discovered.address,
                    err,
                )
                errors["base"] = "identify_failed"
            else:
                return self._async_create_ble_entry(self._discovered)

        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders=_discovery_title_placeholders(self._discovered),
            errors=errors,
        )

    async def _async_bind_identify(self, discovery: MerossAdvertisement) -> None:
        """GATT Identify once when the user confirms adding the device."""
        ble_device = bluetooth.async_ble_device_from_address(
            self.hass, discovery.address.upper(), connectable=True
        )
        if not ble_device:
            raise MerossBLEError(
                f"Could not find Meross BLE device with address {discovery.address}"
            )
        device = create_device(ble_device, discovery.model)
        identify_success = await device.identify()
        if not identify_success:
            raise MerossBLEError("Identify was not acknowledged by the device")
        LOGGER.info("%s: Identify sent on HA bind (user confirmed)", discovery.address)

    def _async_create_ble_entry(
        self, discovery: MerossAdvertisement
    ) -> ConfigFlowResult:
        return self.async_create_entry(
            title=_name_from_discovery(discovery),
            data={
                CONF_CONNECTION: CONNECTION_BLUETOOTH,
                CONF_ADDRESS: discovery.address,
                CONF_MODEL: discovery.model.value,
                CONF_BOUND_IDENTIFY_DONE: True,
            },
            options={CONF_RETRY_COUNT: DEFAULT_RETRY_COUNT},
        )

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        """Only Bluetooth entries expose an options flow."""
        return is_bluetooth_connection(config_entry.data)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return options flow for BLE entries."""
        return MerossBluetoothOptionsFlow()


class MerossBluetoothOptionsFlow(OptionsFlow):
    """Bluetooth connection options and device alarm conditions."""

    _alarm_form: AlarmForm
    _basic_alarms: MS420BasicAlarms
    _custom_alarms: tuple[MS420BasicAlarms, ...]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        model = self.config_entry.data.get(CONF_MODEL)
        if model in (MerossModel.MS120, MerossModel.MS420):
            alarm_step = "basic_alarms" if model == MerossModel.MS420 else "alarms"
            menu_options = [alarm_step]
            if model == MerossModel.MS420:
                menu_options.append("custom_alarms")
            menu_options.append("connection")
            return self.async_show_menu(
                step_id="init", menu_options=menu_options
            )
        return await self.async_step_connection(user_input)

    async def async_step_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure GATT retries independently of device settings."""
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )

        model = self.config_entry.data.get(CONF_MODEL, MerossModel.MS120)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="connection",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_RETRY_COUNT,
                        default=options.get(CONF_RETRY_COUNT, DEFAULT_RETRY_COUNT),
                    ): vol.All(vol.Coerce(int), vol.Range(min=1, max=10)),
                }
            ),
            description_placeholders={
                "model": MODEL_FRIENDLY_NAME.get(MerossModel(model), str(model)),
            },
        )

    async def async_step_basic_alarms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the MS420 basic conditions together because they share one byte."""
        entry = self.config_entry
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="alarm_unavailable")
        device = entry.runtime_data.device
        if user_input is None:
            try:
                self._basic_alarms = await device.async_read_basic_alarms()
            except MerossBLEError as err:
                LOGGER.warning("Could not read MS420 basic alarms: %s", err)
                return self.async_abort(reason="alarm_read_failed")
            modes = vol.In(
                {"off": "Off", "detected": "Detected", "not_detected": "Not detected"}
            )
            return self.async_show_form(
                step_id="basic_alarms",
                data_schema=vol.Schema(
                    {
                        vol.Required(key, default=mode.name.lower()): modes
                        for key, mode in (
                            ("rain", self._basic_alarms.rain),
                            ("water_leak", self._basic_alarms.water_leak),
                            ("freeze", self._basic_alarms.freeze),
                        )
                    }
                ),
                last_step=True,
            )

        alarms = MS420BasicAlarms(
            rain=MS420AlarmMode[user_input["rain"].upper()],
            water_leak=MS420AlarmMode[user_input["water_leak"].upper()],
            freeze=MS420AlarmMode[user_input["freeze"].upper()],
            reserved=self._basic_alarms.reserved,
        )
        if alarms != self._basic_alarms:
            try:
                await device.async_set_basic_alarms(alarms)
            except MerossBLEError as err:
                LOGGER.warning("Could not confirm MS420 basic alarms: %s", err)
                return self.async_abort(reason="alarm_write_failed")
        return self.async_create_entry(title="", data=entry.options)

    async def async_step_custom_alarms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the three MS420 device-side custom alarm conditions."""
        entry = self.config_entry
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="alarm_unavailable")
        device = entry.runtime_data.device
        if user_input is None:
            try:
                self._custom_alarms = await device.async_read_custom_alarms()
            except MerossBLEError as err:
                LOGGER.warning("Could not read MS420 custom alarms: %s", err)
                return self.async_abort(reason="alarm_read_failed")
            saved_names = entry.options.get("ms420_custom_alarm_names", [])
            if not isinstance(saved_names, list) or len(saved_names) != 3:
                saved_names = [f"Alert {index}" for index in range(1, 4)]
            modes = vol.In(
                {"off": "Off", "detected": "Detected", "not_detected": "Not detected"}
            )
            schema: dict[Any, Any] = {}
            for index, alarm in enumerate(self._custom_alarms, 1):
                prefix = f"custom_{index}"
                enabled = alarm.value & 0x3F != 0
                schema[vol.Required(f"{prefix}_enabled", default=enabled)] = bool
                schema[vol.Required(f"{prefix}_name", default=saved_names[index - 1])] = vol.All(
                    vol.Coerce(str), vol.Length(min=1, max=32)
                )
                for key, mode in (
                    ("rain", alarm.rain),
                    ("water_leak", alarm.water_leak),
                    ("freeze", alarm.freeze),
                ):
                    schema[vol.Required(f"{prefix}_{key}", default=mode.name.lower())] = modes
            return self.async_show_form(
                step_id="custom_alarms", data_schema=vol.Schema(schema), last_step=True
            )

        alarms: list[MS420BasicAlarms] = []
        errors: dict[str, str] = {}
        for index in range(1, 4):
            prefix = f"custom_{index}"
            enabled = bool(user_input[f"{prefix}_enabled"])
            values = {
                key: MS420AlarmMode[user_input[f"{prefix}_{key}"].upper()]
                for key in ("rain", "water_leak", "freeze")
            }
            if enabled and not any(value is not MS420AlarmMode.OFF for value in values.values()):
                errors[f"{prefix}_enabled"] = "custom_alarm_condition_required"
            alarms.append(
                MS420BasicAlarms(
                    rain=values["rain"] if enabled else MS420AlarmMode.OFF,
                    water_leak=values["water_leak"] if enabled else MS420AlarmMode.OFF,
                    freeze=values["freeze"] if enabled else MS420AlarmMode.OFF,
                    reserved=self._custom_alarms[index - 1].reserved,
                )
            )
        if errors:
            modes = vol.In(
                {"off": "Off", "detected": "Detected", "not_detected": "Not detected"}
            )
            schema: dict[Any, Any] = {}
            for index in range(1, 4):
                prefix = f"custom_{index}"
                schema[vol.Required(f"{prefix}_enabled", default=user_input[f"{prefix}_enabled"])] = bool
                schema[vol.Required(f"{prefix}_name", default=user_input[f"{prefix}_name"])] = vol.All(
                    vol.Coerce(str), vol.Length(min=1, max=32)
                )
                for key in ("rain", "water_leak", "freeze"):
                    field = f"{prefix}_{key}"
                    schema[vol.Required(field, default=user_input[field])] = modes
            return self.async_show_form(
                step_id="custom_alarms",
                data_schema=vol.Schema(schema),
                errors=errors,
                last_step=True,
            )
        if tuple(alarms) != self._custom_alarms:
            try:
                await device.async_set_custom_alarms(tuple(alarms))
            except MerossBLEError as err:
                LOGGER.warning("Could not confirm MS420 custom alarms: %s", err)
                return self.async_abort(reason="alarm_write_failed")
        options = {
            **entry.options,
            "ms420_custom_alarm_names": [
                user_input[f"custom_{index}_name"] for index in range(1, 4)
            ],
        }
        return self.async_create_entry(title="", data=options)

    async def async_step_alarms(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit all MS120 alarms in one form without storing them in HA options."""
        entry = self.config_entry
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="alarm_unavailable")
        device = entry.runtime_data.device
        errors = {}
        if user_input is None:
            try:
                rules = await device.async_read_alarm_rules()
            except MerossBLEError as err:
                LOGGER.warning("Could not read MS120 alarm conditions: %s", err)
                return self.async_abort(reason="alarm_read_failed")
            self._alarm_form = AlarmForm(rules)
        else:
            try:
                changes = self._alarm_form.changes(user_input)
            except InvalidRange:
                errors["base"] = "invalid_range"
            except KeyError:
                errors["base"] = "missing_limits"
            except ValueError:
                errors["base"] = "invalid_precision"
            else:
                try:
                    await device.async_set_alarm_rules(changes)
                except MerossBLEError as err:
                    LOGGER.warning("Could not confirm MS120 alarm conditions: %s", err)
                    return self.async_abort(reason="alarm_write_failed")
                return self.async_create_entry(title="", data=entry.options)

        return self.async_show_form(
            step_id="alarms",
            data_schema=self.add_suggested_values_to_schema(
                self._alarm_form.schema, user_input
            ),
            errors=errors,
            last_step=True,
        )
