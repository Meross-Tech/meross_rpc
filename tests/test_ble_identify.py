"""Identify协议与实体回归测试；HA/蓝牙接口用替身，无需真实硬件。

运行：python -m unittest discover -s tests -v
替身仅隔离框架依赖；协议、设备方法、按钮及旧实体清理均执行项目实际代码。
"""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "meross_rpc"
PREFIX = "_meross_identify_test"


def module(name, **attributes):
    result = ModuleType(name)
    result.__dict__.update(attributes)
    return result


def load_modules():
    """单独加载BLE代码，不执行集成顶层初始化，不污染真实HA模块。"""
    class Entity:
        def __init__(self, coordinator):
            self.coordinator = coordinator

    class HAError(Exception):
        def __init__(self, message, **kwargs):
            super().__init__(message)
            self.translation_domain = kwargs.get("translation_domain")
            self.translation_key = kwargs.get("translation_key")

    package = module(PREFIX)
    package.__path__ = [str(ROOT)]
    ble = module(PREFIX + ".ble")
    ble.__path__ = [str(ROOT / "ble")]
    platform = SimpleNamespace(BUTTON="button", SENSOR="sensor", BINARY_SENSOR="binary_sensor", EVENT="event")
    bluetooth = module("homeassistant.components.bluetooth", async_last_service_info=Mock(return_value=None))
    components = module("homeassistant.components", bluetooth=bluetooth)
    registry = module("homeassistant.helpers.entity_registry", async_get=Mock())
    replacements = {
        PREFIX: package, PREFIX + ".ble": ble,
        "homeassistant": module("homeassistant"),
        "homeassistant.components": components,
        "homeassistant.components.bluetooth": bluetooth,
        "homeassistant.components.button": module("homeassistant.components.button", ButtonEntity=type("Button", (), {}), ButtonDeviceClass=SimpleNamespace(IDENTIFY="identify")),
        "homeassistant.const": module("homeassistant.const", CONF_ADDRESS="address", EntityCategory=SimpleNamespace(CONFIG="config"), Platform=platform),
        "homeassistant.core": module("homeassistant.core", HomeAssistant=object),
        "homeassistant.config_entries": module("homeassistant.config_entries", ConfigEntry=object),
        "homeassistant.exceptions": module("homeassistant.exceptions", HomeAssistantError=HAError, ConfigEntryNotReady=HAError),
        "homeassistant.helpers": module("homeassistant.helpers", entity_registry=registry),
        "homeassistant.helpers.entity_registry": registry,
        "homeassistant.helpers.entity_platform": module("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=object),
        "bleak": module("bleak"),
        "bleak.backends": module("bleak.backends"),
        "bleak.backends.device": module("bleak.backends.device", BLEDevice=object),
        "bleak.backends.scanner": module("bleak.backends.scanner", AdvertisementData=object),
        "bleak_retry_connector": module("bleak_retry_connector", BleakClientWithServiceCache=object, clear_cache=AsyncMock(), establish_connection=AsyncMock()),
        PREFIX + ".ble.entity": module(PREFIX + ".ble.entity", MerossBLEEntity=Entity),
        PREFIX + ".ble.coordinator": module(PREFIX + ".ble.coordinator", MerossBLEConfigEntry=object, MerossBLEDataUpdateCoordinator=object),
    }
    with patch.dict(sys.modules, replacements):
        const = importlib.import_module(PREFIX + ".ble.const")
        protocol = importlib.import_module(PREFIX + ".ble.protocol")
        device = importlib.import_module(PREFIX + ".ble.device")
        button = importlib.import_module(PREFIX + ".ble.button")
        # 使用同级包名加载实际启动文件，其相对导入仍指向ble目录。
        spec = importlib.util.spec_from_file_location(PREFIX + ".ble.lifecycle", ROOT / "ble" / "__init__.py")
        lifecycle = importlib.util.module_from_spec(spec)
        lifecycle.__package__ = PREFIX + ".ble"
        spec.loader.exec_module(lifecycle)
    return SimpleNamespace(const=const, protocol=protocol, device=device, button=button, lifecycle=lifecycle, registry=registry, bluetooth=bluetooth, HAError=HAError)


M = load_modules()
P, C = M.protocol, M.const


def ack(value=b"\x00\x00", msg_id=1, subdev=C.SUBDEV_MS120):
    return P.build_meross_frame(subdev, msg_id, P.build_tlv(C.TAG_ACK, value))


class ProtocolTests(unittest.TestCase):
    def test_identify_wire_format(self):
        request = P.build_identify_frame(C.SUBDEV_MS120, 7)
        self.assertEqual(request[7:-4], bytes.fromhex("01 00 01 05"))
        self.assertTrue(P.response_matches(request, C.SUBDEV_MS120, 7))
        self.assertEqual(P.crc16_ccitt_false(b"123456789"), 0x29B1)

    def test_ack_compatibility_and_rejections(self):
        for value in (b"\x00", b"\x00\x00"):
            with self.subTest(value=value):
                self.assertTrue(P.parse_ack_success(ack(value)))
        for value in (b"", b"\x01", b"\x00\x02", b"\x01\x00", b"\x00\x00\x00"):
            with self.subTest(value=value):
                self.assertFalse(P.parse_ack_success(ack(value)))
        self.assertFalse(P.parse_ack_success(b""))

    def test_filter_bad_crc_length_device_and_message(self):
        raw = ack()
        bad_crc = bytearray(raw)
        bad_crc[-3] ^= 1
        bad_length = bytearray(raw)
        bad_length[4] += 1
        for value in (bytes(bad_crc), bytes(bad_length), raw[:-1], ack(msg_id=2), ack(subdev=C.SUBDEV_MS220)):
            self.assertFalse(P.response_matches(value, C.SUBDEV_MS120, 1))

    def test_reject_malformed_tlv_with_valid_crc(self):
        raw = P.build_meross_frame(C.SUBDEV_MS120, 1, bytes.fromhex("03 00 03 00"))
        self.assertFalse(P.response_matches(raw, C.SUBDEV_MS120, 1))

    def test_notify_fragmentation_and_multiple_frames(self):
        buffer = P.MerossFrameBuffer()
        raw = ack()
        self.assertEqual(buffer.feed(b"noise" + raw[:1]), [])
        self.assertEqual(buffer.feed(raw[1:8]), [])
        self.assertEqual(buffer.feed(raw[8:] + ack(msg_id=2)), [raw, ack(msg_id=2)])


class DeviceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.device = M.device.MerossBLEDevice(SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS120"), C.MerossModel.MS120, retry_count=1)

    async def test_identify_accepts_both_success_formats(self):
        for value in (b"\x00", b"\x00\x00"):
            self.device._request_raw = AsyncMock(return_value=ack(value))
            self.assertTrue(await self.device.identify())

    async def test_identify_missing_and_error_ack_fail(self):
        for raw in (b"", ack(b"\x00\x02")):
            self.device._request_raw = AsyncMock(return_value=raw)
            self.assertFalse(await self.device.identify())

    async def test_wake_window_uses_cache_without_missing_method(self):
        self.device._hass = object()
        self.device._wait_advertisement = AsyncMock(return_value=True)
        with patch.object(M.bluetooth, "async_last_service_info", return_value=SimpleNamespace(time=M.device.time.monotonic())):
            await self.device._async_wait_for_connect_window(reason="Identify")
        self.device._wait_advertisement.assert_not_awaited()

    async def test_stale_broadcast_waits_for_wakeup(self):
        self.device._wait_advertisement = AsyncMock(return_value=True)
        await self.device._async_wait_for_connect_window(reason="Identify")
        self.device._wait_advertisement.assert_awaited_once()

    async def test_request_filters_notifications_and_cleans_up(self):
        client = SimpleNamespace(stop_notify=AsyncMock(), disconnect=AsyncMock())
        notify_callback = None

        async def subscribe(_client, callback):
            nonlocal notify_callback
            notify_callback = callback

        async def write(_char, _frame, **kwargs):
            notify_callback(0, bytearray(ack(msg_id=9)))
            corrupted = bytearray(ack())
            corrupted[-3] ^= 1
            notify_callback(0, corrupted)
            # 即使消息号相同，其他数据Tag也不能替代Identify的ACK。
            notify_callback(0, bytearray(P.build_meross_frame(
                C.SUBDEV_MS120, 1, P.build_tlv(0x17, b"\x64")
            )))
            notify_callback(0, bytearray(ack()[:8]))
            notify_callback(0, bytearray(ack()[8:]))

        client.write_gatt_char = AsyncMock(side_effect=write)
        self.device._async_establish_connection = AsyncMock(return_value=client)
        self.device._async_start_notify = AsyncMock(side_effect=subscribe)
        self.assertEqual(await self.device._execute_once(P.build_identify_frame(C.SUBDEV_MS120, 1)), ack())
        client.stop_notify.assert_awaited_once()
        client.disconnect.assert_awaited_once()

    async def test_request_timeout_and_cleanup(self):
        client = SimpleNamespace(write_gatt_char=AsyncMock(), stop_notify=AsyncMock(), disconnect=AsyncMock())
        self.device._async_establish_connection = AsyncMock(return_value=client)
        self.device._async_start_notify = AsyncMock()
        exchange = self.device._exchange

        async def short_exchange(*args):
            return await exchange(*args, timeout=0.001)

        self.device._exchange = short_exchange
        self.assertEqual(await self.device._execute_once(P.build_identify_frame(C.SUBDEV_MS120, 1)), b"")
        client.disconnect.assert_awaited_once()

    async def test_connection_failure_surfaces(self):
        self.device._async_prepare_gatt_attempt = AsyncMock()
        self.device._execute_once = AsyncMock(side_effect=OSError("adapter unavailable"))
        with self.assertRaisesRegex(M.device.MerossBLEError, "adapter unavailable"):
            await self.device.identify()


class ButtonTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.coordinator = SimpleNamespace(
            model=C.MerossModel.MS120, base_unique_id="aabbccddeeff",
            device=SimpleNamespace(identify=AsyncMock(return_value=True)),
            async_update_listeners=Mock(),
        )
        self.button = M.button.MerossBLEIdentifyButton(self.coordinator)

    async def test_press_sends_identify(self):
        await self.button.async_press()
        self.coordinator.device.identify.assert_awaited_once()

    async def test_failure_reaches_ha(self):
        for failure in (False, M.device.MerossBLEError("no connection")):
            self.coordinator.device.identify = AsyncMock(
                return_value=failure if failure is False else None,
                side_effect=failure if isinstance(failure, Exception) else None,
            )
            with self.assertRaisesRegex(M.HAError, "wake") as caught:
                await self.button.async_press()
            self.assertEqual(caught.exception.translation_domain, "meross_rpc")
            self.assertEqual(caught.exception.translation_key, "identify_failed")

    async def test_setup_reload_keeps_same_id(self):
        entities = []
        for _ in range(2):
            await M.button.async_setup_entry(None, SimpleNamespace(runtime_data=self.coordinator), entities.extend)
        self.assertEqual(len(entities), 2)
        self.assertEqual([b._attr_unique_id for b in entities], ["aabbccddeeff-identify"] * 2)

    async def test_all_models_get_button(self):
        for model in C.MerossModel:
            with self.subTest(model=model):
                self.coordinator.model = model
                entities = []
                await M.button.async_setup_entry(None, SimpleNamespace(runtime_data=self.coordinator), entities.extend)
                self.assertEqual(len(entities), 1)
                self.assertEqual(entities[0]._attr_unique_id, "aabbccddeeff-identify")

    def test_legacy_cleanup_preserves_all_models_identify(self):
        for model in C.MerossModel:
            with self.subTest(model=model):
                registry = SimpleNamespace(async_get_entity_id=Mock(return_value="existing"), async_remove=Mock())
                M.registry.async_get.return_value = registry
                entry = SimpleNamespace(unique_id="aabbccddeeff", domain="meross_rpc", data={"model": model.value})
                M.lifecycle._async_remove_legacy_ble_entities(None, entry)
                looked_up = [call.args[2] for call in registry.async_get_entity_id.call_args_list]
                self.assertNotIn("aabbccddeeff-identify", looked_up)
                self.assertIn("aabbccddeeff-rssi", looked_up)
                self.assertIn("aabbccddeeff-vibration", looked_up)
                self.assertEqual(registry.async_remove.call_count, 2)
                self.assertIn("button", M.lifecycle.PLATFORMS_BY_MODEL[model])


if __name__ == "__main__":
    unittest.main()
