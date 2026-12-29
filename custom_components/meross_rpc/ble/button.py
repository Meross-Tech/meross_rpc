"""Identify and MS120 alarm sound actions for Meross Bluetooth devices."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, LOGGER, MerossModel
from .coordinator import MerossBLEConfigEntry, MerossBLEDataUpdateCoordinator
from .device import MerossBLEError
from .entity import MerossBLEEntity, MS120Entity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MerossBLEConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Register BLE buttons for this model."""
    coordinator = entry.runtime_data
    entities: list[MerossBLEEntity] = [MerossBLEIdentifyButton(coordinator)]
    if coordinator.model is MerossModel.MS120:
        entities.extend(
            [MerossBuzzerTestButton(coordinator), MerossBuzzerSaveButton(coordinator)]
        )
        entities.append(MerossAlarmMuteButton(coordinator))
    elif coordinator.model is MerossModel.MS420:
        entities.extend(
            [MerossBuzzerTestButton(coordinator), MerossBuzzerSaveButton(coordinator)]
        )
    async_add_entities(entities)


class MerossBLEIdentifyButton(MerossBLEEntity, ButtonEntity):
    """点击时通过设备层建立连接并发送Identify。"""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = ButtonDeviceClass.IDENTIFY
    _attr_translation_key = "identify"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        """绑定动作和稳定ID；沿用旧Identify ID，保留用户已有实体关联。"""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.base_unique_id}-identify"

    async def async_press(self) -> None:
        """发送识别指令；错误反馈给HA，不把失败操作显示为成功。"""
        try:
            if not await self.coordinator.device.identify():
                raise MerossBLEError("Identify was rejected or not acknowledged")
        except (MerossBLEError, OSError, TimeoutError) as err:
            # 技术细节留在日志，界面提示下一步操作，不断言一定是设备未唤醒。
            LOGGER.warning("%s: Identify failed: %s", self.coordinator.base_unique_id, err)
            raise HomeAssistantError(
                "Could not confirm Identify. Press the device's physical button "
                "to wake it, then click Identify again. If it still fails, "
                "check the Bluetooth connection.",
                translation_domain=DOMAIN,
                translation_key="identify_failed",
            ) from err
        finally:
            self.coordinator.async_update_listeners()


class MerossAlarmMuteButton(MS120Entity, ButtonEntity):
    """Silence an alarm without changing the sound selection."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:volume-off"
    _attr_translation_key = "mute_alarm"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.base_unique_id}-mute-alarm"

    @property
    def extra_state_attributes(self) -> dict[str, bool]:
        """Allow the device page to show the action only during an alarm."""
        return {"alarm_active": self.coordinator.device.alarm_active}

    async def async_press(self) -> None:
        """Send only the mute action."""
        try:
            await self.coordinator.device.async_mute_alarm()
        except (MerossBLEError, OSError, TimeoutError) as err:
            LOGGER.warning(
                "%s: Alarm mute failed: %s", self.coordinator.base_unique_id, err
            )
            raise HomeAssistantError(
                "Could not confirm alarm mute. Check the MS120 before retrying.",
                translation_domain=DOMAIN,
                translation_key="alarm_mute_failed",
            ) from err


class MerossBuzzerTestButton(MerossBLEEntity, ButtonEntity):
    """Play the selected alarm sound once."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "test_buzzer"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        """Bind the test action to a stable entity ID."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.base_unique_id}-test-buzzer"

    async def async_press(self) -> None:
        """Ask the device to play its configured alarm sound once."""
        try:
            await self.coordinator.device.async_test_buzzer()
        except (MerossBLEError, OSError, TimeoutError) as err:
            LOGGER.warning(
                "%s: Buzzer test failed: %s", self.coordinator.base_unique_id, err
            )
            raise HomeAssistantError(
                "Could not test the device sound. Wake the device with its "
                "physical button and try again.",
                translation_domain=DOMAIN,
                translation_key="buzzer_test_failed",
            ) from err


class MerossBuzzerSaveButton(MerossBLEEntity, ButtonEntity):
    """Save the selected alarm sound."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "save_buzzer"

    def __init__(self, coordinator: MerossBLEDataUpdateCoordinator) -> None:
        """Bind the save action to a stable entity ID."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.base_unique_id}-save-buzzer"

    async def async_press(self) -> None:
        """Save the sound selected in the configuration selector."""
        try:
            await self.coordinator.device.async_save_buzzer_settings()
        except (MerossBLEError, OSError, TimeoutError) as err:
            LOGGER.warning(
                "%s: Buzzer save failed: %s", self.coordinator.base_unique_id, err
            )
            raise HomeAssistantError(
                "Could not save the device sound. Wake the device with its "
                "physical button and try again.",
                translation_domain=DOMAIN,
                translation_key="buzzer_save_failed",
            ) from err
