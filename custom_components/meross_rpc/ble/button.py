"""BLE各型号的Identify按钮，复用设备层的蓝牙识别命令。"""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, LOGGER
from .coordinator import MerossBLEConfigEntry, MerossBLEDataUpdateCoordinator
from .device import MerossBLEError
from .entity import MerossBLEEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MerossBLEConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """为BLE设备注册Identify按钮，不改变Wi-Fi按钮。"""
    async_add_entities([MerossBLEIdentifyButton(entry.runtime_data)])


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
