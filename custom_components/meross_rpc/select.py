"""Configuration selectors for Meross devices."""

from __future__ import annotations

import asyncio

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .ble.const import (
    BUZZER_ENABLE_MASK,
    BUZZER_SOUND_MASK,
    BUZZER_SOUNDS_BY_MODEL,
    DOMAIN,
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    LOGGER,
    AlarmMuteDuration,
    BuzzerSound,
    DisplayParameter,
    DisplayTemperatureUnit,
    MerossModel,
    MS420Sensitivity,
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
    """Set up model-specific configuration selectors."""
    coordinator = entry.runtime_data
    if coordinator.model is MerossModel.MS120:
        entities = [
            MerossDisplayTemperatureUnitSelect(coordinator),
            MerossDisplayParameterSelect(coordinator),
            MerossBuzzerSoundSelect(coordinator),
            MerossMuteDurationSelect(coordinator),
        ]
    elif coordinator.model is MerossModel.MS420:
        entities = [
            MerossRainDripSensitivitySelect(coordinator),
            MerossBuzzerSoundSelect(coordinator),
            MerossMuteDurationSelect(coordinator),
        ]
    else:
        entities = []
    async_add_entities(entities)


class MerossRainDripSensitivitySelect(MerossBLEConfigEntity, SelectEntity):
    """Configure the MS420 rain and drip sensitivity."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "rain_drip_sensitivity"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_options = [
            sensitivity.name.lower() for sensitivity in MS420Sensitivity
        ]
        self._attr_unique_id = f"{coordinator.base_unique_id}-rain-drip-sensitivity"
        self._sensitivity_lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._start_initial_read(
            self._async_read_initial_sensitivity(), "read_rain_drip_sensitivity"
        )

    async def _async_read_initial_sensitivity(self) -> None:
        connected = await self.coordinator.device.async_wait_for_connect_window(
            reason="Read MS420 rain/drip sensitivity",
            timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        if connected is False:
            return
        await self.async_update()
        self.async_write_ha_state()

    async def async_update(self) -> None:
        async with self._sensitivity_lock:
            try:
                sensitivity = (
                    await self.coordinator.device.async_read_rain_drip_sensitivity()
                )
            except MerossBLEError as err:
                LOGGER.debug("Could not read MS420 rain/drip sensitivity: %s", err)
            else:
                self._attr_current_option = sensitivity.name.lower()

    async def async_select_option(self, option: str) -> None:
        requested = MS420Sensitivity[option.upper()]
        async with self._sensitivity_lock:
            try:
                sensitivity = (
                    await self.coordinator.device.async_set_rain_drip_sensitivity(
                        requested
                    )
                )
            except MerossBLEError as err:
                LOGGER.warning("Could not set MS420 rain/drip sensitivity: %s", err)
                self._attr_current_option = None
                self.async_write_ha_state()
                raise _sensitivity_write_error() from err
            self._attr_current_option = sensitivity.name.lower()
            self.async_write_ha_state()
            if sensitivity is not requested:
                raise _sensitivity_write_error()


class MerossDisplayTemperatureUnitSelect(MS120Entity, SelectEntity):
    """Configure the temperature unit on the device screen."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "display_temperature_unit"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        """Initialize the selector with no confirmed setting."""
        super().__init__(coordinator)
        self._attr_options = [unit.name.lower() for unit in DisplayTemperatureUnit]
        self._attr_unique_id = f"{coordinator.base_unique_id}-display_temperature_unit"
        self._unit_lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        """Query the initial setting without delaying other entities."""
        await super().async_added_to_hass()
        self._start_initial_read(
            self._async_read_initial_unit(), "read_display_temperature_unit"
        )

    async def _async_read_initial_unit(self) -> None:
        connected = await self.coordinator.device.async_wait_for_connect_window(
            reason="Read display temperature unit",
            timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        if connected is False:
            return
        await self.async_update()
        self.async_write_ha_state()

    async def async_update(self) -> None:
        """Read the current setting at setup or on a manual refresh."""
        device = self.coordinator.device
        async with self._unit_lock:
            try:
                unit = await device.async_read_display_temperature_unit()
            except MerossBLEError as err:
                LOGGER.debug("Could not read the display temperature unit: %s", err)
            else:
                self._attr_current_option = unit.name.lower()

    async def async_select_option(self, option: str) -> None:
        """Change the setting and show the reported value."""
        requested = DisplayTemperatureUnit[option.upper()]
        device = self.coordinator.device
        async with self._unit_lock:
            try:
                current = await device.async_set_display_temperature_unit(requested)
            except MerossBLEError as err:
                LOGGER.warning("Could not set the display temperature unit: %s", err)
                self._attr_current_option = None
                self.async_write_ha_state()
                raise _write_error() from err
            self._attr_current_option = current.name.lower()
            self.async_write_ha_state()
            if current != requested:
                raise _write_error()


class MerossDisplayParameterSelect(MS120Entity, SelectEntity):
    """Configure the measurement shown on the device screen."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "display_parameter"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        """Initialize the selector with no confirmed setting."""
        super().__init__(coordinator)
        self._attr_options = [parameter.name.lower() for parameter in DisplayParameter]
        self._attr_unique_id = f"{coordinator.base_unique_id}-display_parameter"
        self._parameter_lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        """Query the initial setting without delaying other entities."""
        await super().async_added_to_hass()
        self._start_initial_read(
            self._async_read_initial_parameter(), "read_display_parameter"
        )

    async def _async_read_initial_parameter(self) -> None:
        connected = await self.coordinator.device.async_wait_for_connect_window(
            reason="Read display parameter",
            timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        if connected is False:
            return
        await self.async_update()
        self.async_write_ha_state()

    async def async_update(self) -> None:
        """Read the current screen parameter at setup or on manual refresh."""
        device = self.coordinator.device
        async with self._parameter_lock:
            try:
                parameter = await device.async_read_display_parameter()
            except MerossBLEError as err:
                LOGGER.debug("Could not read the display parameter: %s", err)
            else:
                self._attr_current_option = parameter.name.lower()

    async def async_select_option(self, option: str) -> None:
        """Change the screen parameter and show the reported value."""
        requested = DisplayParameter[option.upper()]
        device = self.coordinator.device
        async with self._parameter_lock:
            try:
                current = await device.async_set_display_parameter(requested)
            except MerossBLEError as err:
                LOGGER.warning("Could not set the display parameter: %s", err)
                self._attr_current_option = None
                self.async_write_ha_state()
                raise _parameter_write_error() from err
            self._attr_current_option = current.name.lower()
            self.async_write_ha_state()
            if current != requested:
                raise _parameter_write_error()


class MerossMuteDurationSelect(MerossBLEConfigEntity, SelectEntity):
    """Set the duration used by the firmware when a mute action arrives."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "mute_duration"
    _attr_icon = "mdi:timer-outline"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_options = [duration.name.lower() for duration in AlarmMuteDuration]
        self._attr_unique_id = f"{coordinator.base_unique_id}-mute-duration"
        self._lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        """Start the read without blocking other entities."""
        await super().async_added_to_hass()
        self._start_initial_read(
            self._async_read_initial_duration(), "read_mute_duration"
        )

    async def _async_read_initial_duration(self) -> None:
        connected = await self.coordinator.device.async_wait_for_connect_window(
            reason="Read mute duration",
            timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        if connected is False:
            return
        if self._attr_current_option is None:
            await self.async_update()
            self.async_write_ha_state()

    async def async_update(self) -> None:
        """Show only a value reported by this device."""
        async with self._lock:
            try:
                duration = await self.coordinator.device.async_read_mute_duration()
            except MerossBLEError as err:
                self._attr_current_option = None
                LOGGER.debug("Could not read MS120 mute duration: %s", err)
            else:
                self._attr_current_option = duration.name.lower()

    async def async_select_option(self, option: str) -> None:
        """Changing this setting must never silence an alarm."""
        requested = AlarmMuteDuration[option.upper()]
        async with self._lock:
            try:
                duration = await self.coordinator.device.async_set_mute_duration(
                    requested
                )
            except MerossBLEError as err:
                LOGGER.warning("Could not set MS120 mute duration: %s", err)
                self._attr_current_option = None
                self.async_write_ha_state()
                raise HomeAssistantError(
                    "Could not confirm the mute duration on the MS120.",
                    translation_domain=DOMAIN,
                    translation_key="mute_duration_failed",
                ) from err
            self._attr_current_option = duration.name.lower()
            self.async_write_ha_state()


class MerossBuzzerSoundSelect(MerossBLEConfigEntity, SelectEntity):
    """Select an alarm sound for MS120 or MS420."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "buzzer_sound"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        """Initialize the alarm sound selector."""
        super().__init__(coordinator)
        self._sounds = {
            sound.name.lower(): sound
            for sound in BUZZER_SOUNDS_BY_MODEL[coordinator.model]
        }
        self._attr_options = list(self._sounds)
        self._attr_unique_id = f"{coordinator.base_unique_id}-buzzer_sound"
        self._buzzer_lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        """Query the initial alarm sound without delaying other entities."""
        await super().async_added_to_hass()
        self._start_initial_read(self._async_read_initial_sound(), "read_buzzer_sound")

    async def _async_read_initial_sound(self) -> None:
        connected = await self.coordinator.device.async_wait_for_connect_window(
            reason="Read buzzer settings",
            timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        if connected is False:
            return
        # A selection made while waiting must not be replaced by the startup read.
        if self._attr_current_option is not None:
            return
        await self.async_update()
        self.async_write_ha_state()

    async def async_update(self) -> None:
        """Read the current alarm sound."""
        async with self._buzzer_lock:
            try:
                value = await self.coordinator.device.async_read_buzzer_settings()
                self._attr_current_option = _buzzer_option(
                    value, self.coordinator.model
                )
                self.coordinator.device.set_buzzer_pending_value(value)
            except MerossBLEError as err:
                LOGGER.debug("Could not read the buzzer setting: %s", err)

    async def async_select_option(self, option: str) -> None:
        """Select an alarm sound locally until the Save button is pressed."""
        requested = self._sounds[option]
        value = int(requested)
        if requested is not BuzzerSound.NO_SOUND:
            value |= BUZZER_ENABLE_MASK
        async with self._buzzer_lock:
            self.coordinator.device.set_buzzer_pending_value(value)
            self._attr_current_option = option
            self.async_write_ha_state()


def _buzzer_option(value: int, model: MerossModel) -> str:
    if not value & BUZZER_ENABLE_MASK:
        return BuzzerSound.NO_SOUND.name.lower()
    sound_id = value & BUZZER_SOUND_MASK
    if not sound_id:
        raise MerossBLEError("Enabled buzzer has no sound ID")
    if sound_id not in BUZZER_SOUNDS_BY_MODEL[model]:
        raise MerossBLEError(f"Unknown {model.name} buzzer sound value: {value:#x}")
    return BuzzerSound(sound_id).name.lower()


def _write_error() -> HomeAssistantError:
    return HomeAssistantError(
        "Could not confirm the device screen temperature unit. Wake the device "
        "with its physical button and try again.",
        translation_domain=DOMAIN,
        translation_key="display_temperature_unit_failed",
    )


def _parameter_write_error() -> HomeAssistantError:
    return HomeAssistantError(
        "Could not confirm the device screen display parameter. Wake the device "
        "with its physical button and try again.",
        translation_domain=DOMAIN,
        translation_key="display_parameter_failed",
    )


def _buzzer_write_error() -> HomeAssistantError:
    return HomeAssistantError(
        "Could not confirm the device alarm sound. Wake the device with its physical "
        "button and try again.",
        translation_domain=DOMAIN,
        translation_key="buzzer_sound_failed",
    )


def _sensitivity_write_error() -> HomeAssistantError:
    return HomeAssistantError(
        "Could not confirm the MS420 rain/drip sensitivity. Wake the device "
        "with its physical button and try again.",
        translation_domain=DOMAIN,
        translation_key="rain_drip_sensitivity_failed",
    )
