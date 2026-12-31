"""BLE协议与实体回归测试；HA/蓝牙接口用替身，无需真实硬件。

运行：python -m unittest discover -s tests -v
替身仅隔离框架依赖；协议、设备方法、按钮及旧实体清理均执行项目实际代码。
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
import unittest
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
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
    platform = SimpleNamespace(
        BUTTON="button",
        SENSOR="sensor",
        BINARY_SENSOR="binary_sensor",
        EVENT="event",
        SELECT="select",
        NUMBER="number",
    )
    bluetooth = module("homeassistant.components.bluetooth", async_last_service_info=Mock(return_value=None))
    components = module("homeassistant.components", bluetooth=bluetooth)
    registry = module("homeassistant.helpers.entity_registry", async_get=Mock())
    replacements = {
        PREFIX: package, PREFIX + ".ble": ble,
        "homeassistant": module("homeassistant"),
        "homeassistant.components": components,
        "homeassistant.components.bluetooth": bluetooth,
        "homeassistant.components.button": module("homeassistant.components.button", ButtonEntity=type("Button", (), {}), ButtonDeviceClass=SimpleNamespace(IDENTIFY="identify")),
        "homeassistant.components.select": module(
            "homeassistant.components.select",
            SelectEntity=type("Select", (), {"_attr_current_option": None}),
        ),
        "homeassistant.components.number": module(
            "homeassistant.components.number",
            NumberEntity=type("Number", (), {}),
            NumberMode=SimpleNamespace(BOX="box"),
        ),
        "homeassistant.const": module(
            "homeassistant.const",
            CONF_ADDRESS="address",
            EntityCategory=SimpleNamespace(CONFIG="config"),
            PERCENTAGE="%",
            UnitOfTemperature=SimpleNamespace(CELSIUS="°C"),
            UnitOfTime=SimpleNamespace(SECONDS="s"),
            Platform=platform,
        ),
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
        PREFIX + ".ble.entity": module(
            PREFIX + ".ble.entity",
            MerossBLEEntity=Entity,
            MerossBLEConfigEntity=Entity,
            MS120Entity=Entity,
        ),
        PREFIX + ".ble.coordinator": module(PREFIX + ".ble.coordinator", MerossBLEConfigEntry=object, MerossBLEDataUpdateCoordinator=object),
    }
    with patch.dict(sys.modules, replacements):
        const = importlib.import_module(PREFIX + ".ble.const")
        protocol = importlib.import_module(PREFIX + ".ble.protocol")
        device = importlib.import_module(PREFIX + ".ble.device")
        base = importlib.import_module(PREFIX + ".ble.devices.base")
        button = importlib.import_module(PREFIX + ".ble.button")
        select = importlib.import_module(PREFIX + ".select")
        number = importlib.import_module(PREFIX + ".number")
        # 使用同级包名加载实际启动文件，其相对导入仍指向ble目录。
        spec = importlib.util.spec_from_file_location(PREFIX + ".ble.lifecycle", ROOT / "ble" / "__init__.py")
        lifecycle = importlib.util.module_from_spec(spec)
        lifecycle.__package__ = PREFIX + ".ble"
        spec.loader.exec_module(lifecycle)
    return SimpleNamespace(
        const=const,
        protocol=protocol,
        device=device,
        base=base,
        button=button,
        select=select,
        number=number,
        lifecycle=lifecycle,
        registry=registry,
        bluetooth=bluetooth,
        HAError=HAError,
    )


M = load_modules()
P, C = M.protocol, M.const


def ack(value=b"\x00\x00", msg_id=1, subdev=C.SUBDEV_MS120):
    return P.build_meross_frame(subdev, msg_id, P.build_tlv(C.TAG_ACK, value))


class ProtocolTests(unittest.TestCase):
    def test_mute_action_has_no_duration(self) -> None:
        frame = P.build_alarm_mute_frame(C.SUBDEV_MS120, 9)
        self.assertEqual(frame[5:-4], bytes.fromhex("13 09 27 0002 82 02"))
        self.assertTrue(P.response_matches(frame, C.SUBDEV_MS120, 9))

    def test_mute_duration_has_no_action(self) -> None:
        query = P.build_mute_duration_query(C.SUBDEV_MS120, 1)
        self.assertEqual(query[7:-4], bytes.fromhex("02 0001 41"))
        for duration, fields in (
            (C.AlarmMuteDuration.CURRENT_ALARM, "00 00"),
            (C.AlarmMuteDuration.MINUTES_10, "00 0a"),
            (C.AlarmMuteDuration.MINUTES_30, "00 1e"),
            (C.AlarmMuteDuration.MINUTES_60, "00 3c"),
        ):
            with self.subTest(duration=duration):
                frame = P.build_mute_duration_write(C.SUBDEV_MS120, 9, duration)
                self.assertEqual(frame[7:-4], bytes.fromhex("41 0002 " + fields))
                self.assertTrue(P.response_matches(frame, C.SUBDEV_MS120, 9))
                self.assertEqual(P.parse_mute_duration(frame), duration)

    def test_invalid_mute_settings_are_unknown(self) -> None:
        for fields in ("", "01 01", "00", "00 0a 01", "00 00 00 0a", "00 ff"):
            with self.subTest(fields=fields):
                frame = P.build_meross_frame(
                    C.SUBDEV_MS120, 1, P.build_tlv(0x41, bytes.fromhex(fields))
                )
                self.assertIsNone(P.parse_mute_duration(frame))

    def test_mute_duration_ignores_alarm_controls_and_other_button_fields(self) -> None:
        alarm = P.build_tlv(0x27, bytes.fromhex("83 02 84 58"))
        self.assertIsNone(P.parse_mute_duration(P.build_meross_frame(C.SUBDEV_MS120, 1, alarm)))
        settings = P.build_tlv(0x41, bytes.fromhex("01 01 00 00"))
        frame = P.build_meross_frame(C.SUBDEV_MS120, 1, alarm + settings)
        self.assertIs(P.parse_mute_duration(frame), C.AlarmMuteDuration.CURRENT_ALARM)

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

    def test_buzzer_wire_format_and_parser(self):
        request = P.build_buzzer_write(C.SUBDEV_MS120, 7, 0x82)
        self.assertEqual(request[7:-4], bytes.fromhex("61 00 01 82"))
        query = P.build_buzzer_query(C.SUBDEV_MS120, 8)
        self.assertEqual(query[7:-4], bytes.fromhex("02 00 01 61"))
        report = P.build_meross_frame(
            C.SUBDEV_MS120, 1, P.build_tlv(C.TAG_BUZZER, b"\x82")
        )
        self.assertEqual(P.parse_buzzer(report), 0x82)
        self.assertIsNone(P.parse_buzzer(P.build_meross_frame(C.SUBDEV_MS120, 1, b"")))

    def test_ms420_sensitivity_wire_format_and_parser(self):
        request = P.build_ms420_sensitivity_write(
            C.SUBDEV_MS420, 7, C.MS420Sensitivity.HIGH
        )
        self.assertEqual(request[7:-4], bytes.fromhex("3d 00 01 03"))
        query = P.build_ms420_sensitivity_query(C.SUBDEV_MS420, 8)
        self.assertEqual(query[7:-4], bytes.fromhex("02 00 01 3d"))
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            1,
            P.build_tlv(C.TAG_MS420_SENSITIVITY, b"\x02"),
        )
        self.assertIs(P.parse_ms420_sensitivity(report), C.MS420Sensitivity.MEDIUM)
        invalid = P.build_meross_frame(
            C.SUBDEV_MS420,
            1,
            P.build_tlv(C.TAG_MS420_SENSITIVITY, b"\x04"),
        )
        self.assertIsNone(P.parse_ms420_sensitivity(invalid))

    def test_ms420_buzzer_wire_format_and_parser(self) -> None:
        request = P.build_ms420_buzzer_write(C.SUBDEV_MS420, 7, 0xC6)
        self.assertEqual(request[7:-4], bytes.fromhex("27 0002 03 c6"))
        query = P.build_ms420_alarm_query(C.SUBDEV_MS420, 8)
        self.assertEqual(query[7:-4], bytes.fromhex("02 0001 27"))
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            1,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("00 0a 03 86 05 01")),
        )
        self.assertEqual(P.parse_ms420_buzzer(report), 0x86)
        for value in (b"\x03", bytes.fromhex("03 82 03 81"), bytes.fromhex("03 88")):
            invalid = P.build_meross_frame(
                C.SUBDEV_MS420, 1, P.build_tlv(C.TAG_ALARM_CONTROL, value)
            )
            self.assertIsNone(P.parse_ms420_buzzer(invalid))

    def test_ms420_detection_delay_wire_format_and_parser(self) -> None:
        request = P.build_ms420_detection_delay_write(C.SUBDEV_MS420, 7, 0, 12)
        self.assertEqual(request[7:-4], bytes.fromhex("27 0002 00 0c"))
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            1,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("00 0c 01 1e 03 86")),
        )
        self.assertEqual(P.parse_ms420_detection_delays(report), (12, 30))
        for value in (
            bytes.fromhex("00 3d 01 1e"),
            bytes.fromhex("00 0c 00 1e"),
            bytes.fromhex("00 0c"),
        ):
            invalid = P.build_meross_frame(
                C.SUBDEV_MS420, 1, P.build_tlv(C.TAG_ALARM_CONTROL, value)
            )
            self.assertIsNone(P.parse_ms420_detection_delays(invalid))


class DeviceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.device = M.device.create_device(SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS120"), C.MerossModel.MS120, retry_count=1)

    async def test_alarm_mute_direct_single_write(self) -> None:
        self.device._wait_advertisement = AsyncMock()
        self.device._execute_once = AsyncMock(return_value=ack())
        self.device.set_buzzer_pending_value(0x84)
        self.device.data["alarm_status"] = 1
        await self.device.async_mute_alarm()
        self.device._wait_advertisement.assert_not_awaited()
        self.device._execute_once.assert_awaited_once_with(
            P.build_alarm_mute_frame(C.SUBDEV_MS120, 1),
            response_tag=C.TAG_ACK,
            readback_frame=None,
        )
        self.assertEqual(self.device._buzzer_pending_value, 0x84)

    async def test_alarm_mute_requires_success_ack(self) -> None:
        self.device.data["alarm_status"] = 2
        for raw in (b"", ack(b"\x00\x02"), ack(b"\x00\x00\x00")):
            self.device._request_raw = AsyncMock(return_value=raw)
            with self.subTest(raw=raw), self.assertRaises(M.device.MerossBLEError):
                await self.device.async_mute_alarm()
            self.device._request_raw.assert_awaited_once()

    async def test_other_models_cannot_send_alarm_mute(self) -> None:
        self.device.model = C.MerossModel.MS220
        self.device._request_raw = AsyncMock()
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_mute_alarm()
        self.device._request_raw.assert_not_awaited()

    async def test_alarm_appears_and_clears_from_bluetooth(self) -> None:
        self.device._request_raw = AsyncMock(return_value=ack())
        self.assertFalse(self.device.alarm_active)
        for status, active in ((0, False), (4, True), (0, False), (255, False)):
            with self.subTest(status=status):
                adv = SimpleNamespace(
                    device=self.device._device, events=[], rssi=-45,
                    data={"alarm_status": status},
                )
                self.device.update_from_advertisement(adv)
                self.assertIs(self.device.alarm_active, active)
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_mute_alarm()
        self.device._request_raw.assert_not_awaited()

    async def test_alarm_clears_while_waiting_for_connection(self) -> None:
        client = SimpleNamespace(
            write_gatt_char=AsyncMock(), stop_notify=AsyncMock(), disconnect=AsyncMock()
        )
        self.device._async_establish_connection = AsyncMock(return_value=client)
        self.device._async_start_notify = AsyncMock()
        self.device.data["alarm_status"] = 0
        self.assertEqual(
            await self.device._execute_once(P.build_alarm_mute_frame(C.SUBDEV_MS120, 1)),
            b"",
        )
        client.write_gatt_char.assert_not_awaited()
        client.disconnect.assert_awaited_once()

    async def test_duration_requires_device_report_after_write(self) -> None:
        self.device._request_raw = AsyncMock(return_value=ack())
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_set_mute_duration(C.AlarmMuteDuration.MINUTES_30)
        self.device._request_raw.assert_awaited_once_with(
            P.build_mute_duration_write(C.SUBDEV_MS120, 1, C.AlarmMuteDuration.MINUTES_30),
            response_tag=0x41,
            readback_frame=P.build_mute_duration_query(C.SUBDEV_MS120, 2),
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=C.GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )

    async def test_change_duration_requires_matching_readback(self) -> None:
        old = C.AlarmMuteDuration.MINUTES_10
        new = C.AlarmMuteDuration.MINUTES_30
        report = P.build_mute_duration_write(C.SUBDEV_MS120, 1, old)
        self.device._request_raw = AsyncMock(side_effect=[report, report])
        self.assertEqual(await self.device.async_read_mute_duration(), old)
        with self.assertRaisesRegex(M.device.MerossBLEError, "mismatch"):
            await self.device.async_set_mute_duration(new)
        self.device._request_raw.assert_awaited_with(
            P.build_mute_duration_write(C.SUBDEV_MS120, 2, new),
            response_tag=0x41,
            readback_frame=P.build_mute_duration_query(C.SUBDEV_MS120, 3),
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=C.GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )

    async def test_duration_does_not_affect_mute_command(self) -> None:
        duration = C.AlarmMuteDuration.MINUTES_60
        report = P.build_mute_duration_write(C.SUBDEV_MS120, 1, duration)
        self.device._request_raw = AsyncMock(side_effect=[report, ack()])
        self.assertEqual(await self.device.async_set_mute_duration(duration), duration)
        self.device.data["alarm_status"] = 4
        await self.device.async_mute_alarm()
        self.device._request_raw.assert_awaited_with(
            P.build_alarm_mute_frame(C.SUBDEV_MS120, 3)
        )

    async def test_identify_accepts_both_success_formats(self):
        for value in (b"\x00", b"\x00\x00"):
            self.device._request_raw = AsyncMock(return_value=ack(value))
            self.assertTrue(await self.device.identify())

    async def test_identify_missing_and_error_ack_fail(self):
        for raw in (b"", ack(b"\x00\x02")):
            self.device._request_raw = AsyncMock(return_value=raw)
            self.assertFalse(await self.device.identify())

    async def test_ms120_identify_does_not_wait_for_advertisement(self) -> None:
        self.device._wait_advertisement = AsyncMock(return_value=True)
        self.device._execute_once = AsyncMock(return_value=ack())
        self.assertTrue(await self.device.identify())
        self.device._wait_advertisement.assert_not_awaited()

    async def test_other_models_keep_identify_wake_window(self) -> None:
        for model in (C.MerossModel.MS220, C.MerossModel.MS420, C.MerossModel.MS700):
            with self.subTest(model=model):
                device = M.device.create_device(self.device._device, model, retry_count=1)
                device._wait_advertisement = AsyncMock(return_value=True)
                device._execute_once = AsyncMock(return_value=ack(subdev=device.subdev_type))
                self.assertTrue(await device.identify())
                device._wait_advertisement.assert_awaited_once_with(C.GATT_ADV_WAIT_TIMEOUT)

    async def test_wake_window_uses_cache_without_missing_method(self) -> None:
        self.device._hass = object()
        self.device._wait_advertisement = AsyncMock(return_value=True)
        with patch.object(M.bluetooth, "async_last_service_info", return_value=SimpleNamespace(time=M.base.time.monotonic())):
            await self.device.async_wait_for_connect_window(reason="Initial read")
        self.device._wait_advertisement.assert_not_awaited()

    async def test_stale_broadcast_waits_for_wakeup(self) -> None:
        self.device._wait_advertisement = AsyncMock(return_value=True)
        await self.device.async_wait_for_connect_window(reason="Initial read")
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


class MS420SensitivityDeviceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = M.device.create_device(
            SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS420"),
            C.MerossModel.MS420,
            retry_count=1,
        )

    async def test_read_sensitivity(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            1,
            P.build_tlv(C.TAG_MS420_SENSITIVITY, b"\x01"),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        self.assertIs(
            await self.device.async_read_rain_drip_sensitivity(),
            C.MS420Sensitivity.LOW,
        )
        self.device._request_raw.assert_awaited_once_with(
            P.build_ms420_sensitivity_query(C.SUBDEV_MS420, 1),
            response_tag=C.TAG_MS420_SENSITIVITY,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=C.GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )

    async def test_write_sensitivity_requires_matching_readback(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_MS420_SENSITIVITY, b"\x03"),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        self.assertIs(
            await self.device.async_set_rain_drip_sensitivity(
                C.MS420Sensitivity.HIGH
            ),
            C.MS420Sensitivity.HIGH,
        )
        self.device._request_raw.assert_awaited_once_with(
            P.build_ms420_sensitivity_write(
                C.SUBDEV_MS420, 1, C.MS420Sensitivity.HIGH
            ),
            response_tag=C.TAG_MS420_SENSITIVITY,
            readback_frame=P.build_ms420_sensitivity_query(C.SUBDEV_MS420, 2),
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=C.GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )

    async def test_write_sensitivity_rejects_mismatched_readback(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_MS420_SENSITIVITY, b"\x01"),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        with self.assertRaisesRegex(M.device.MerossBLEError, "mismatch"):
            await self.device.async_set_rain_drip_sensitivity(
                C.MS420Sensitivity.HIGH
            )


class BuzzerMuteTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_sound_keeps_saved_id_on_both_models(self) -> None:
        for model, subdev, response, write in (
            (C.MerossModel.MS120, C.SUBDEV_MS120, "61 0001", "61 0001 03"),
            (C.MerossModel.MS420, C.SUBDEV_MS420, "27 0002 03", "27 0002 03 03"),
        ):
            with self.subTest(model=model):
                device = M.device.create_device(
                    SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name=model.name),
                    model,
                    retry_count=1,
                )
                coordinator = SimpleNamespace(
                    base_unique_id="test", device=device, model=model
                )
                select = M.select.MerossBuzzerSoundSelect(coordinator)
                select.async_write_ha_state = Mock()
                device._request_raw = AsyncMock(
                    side_effect=[
                        P.build_meross_frame(subdev, i, bytes.fromhex(response + value))
                        for i, value in ((1, "83"), (3, "03"), (4, "03"), (6, "85"))
                    ]
                )
                await select.async_select_option("sound_5")
                await select.async_select_option("no_sound")
                device._request_raw.assert_not_awaited()
                await M.button.MerossBuzzerSaveButton(coordinator).async_press()
                calls = device._request_raw.await_args_list
                self.assertEqual(calls[1].args[0][7:-4], bytes.fromhex(write))
                self.assertEqual(
                    calls[1].kwargs["readback_frame"][7:-4], calls[0].args[0][7:-4]
                )
                await select.async_update()
                self.assertEqual(select._attr_current_option, "no_sound")
                await select.async_select_option("sound_5")
                await M.button.MerossBuzzerSaveButton(coordinator).async_press()
                self.assertEqual(calls[3].args[0][7:-4], bytes.fromhex(response + "85"))


class MS420BuzzerDeviceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = M.device.create_device(
            SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS420"),
            C.MerossModel.MS420,
            retry_count=1,
        )

    async def test_read_sound(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            1,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("03 85")),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        self.assertEqual(await self.device.async_read_buzzer_settings(), 0x85)

    async def test_detection_delay_read_and_write(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("00 0c 01 1e 03 86")),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        self.assertEqual(await self.device.async_read_detection_delays(), (12, 30))
        self.assertEqual(await self.device.async_set_detection_delay(1, 30), 30)
        self.assertEqual(self.device._request_raw.await_count, 2)
        write = self.device._request_raw.await_args_list[1]
        self.assertEqual(write.args[0][7:-4], bytes.fromhex("27 0002 01 1e"))

    async def test_detection_delay_rejects_invalid_value_and_mismatch(self) -> None:
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_set_detection_delay(0, 61)
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("00 0c 01 1d")),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        with self.assertRaisesRegex(M.device.MerossBLEError, "mismatch"):
            await self.device.async_set_detection_delay(1, 30)

    async def test_mute_duration_read_and_write(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_BUTTON_SETTINGS, bytes([0, 30])),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        self.assertEqual(
            await self.device.async_read_mute_duration(), C.AlarmMuteDuration.MINUTES_30
        )
        self.assertEqual(
            await self.device.async_set_mute_duration(C.AlarmMuteDuration.MINUTES_30),
            C.AlarmMuteDuration.MINUTES_30,
        )
        self.assertEqual(self.device._request_raw.await_count, 2)
        write = self.device._request_raw.await_args_list[1]
        self.assertEqual(write.args[0][7:-4], bytes.fromhex("41 0002 00 1e"))

    async def test_mute_alarm_requires_advertised_alarm_and_sends_action(self) -> None:
        self.device._request_raw = AsyncMock(return_value=ack())
        with self.assertRaisesRegex(M.device.MerossBLEError, "No active"):
            await self.device.async_mute_alarm()
        self.device._request_raw.assert_not_awaited()
        self.device.data["alarm_status"] = 1
        await self.device.async_mute_alarm()
        self.assertEqual(
            self.device._request_raw.await_args.args[0][7:-4],
            bytes.fromhex("27 0002 82 02"),
        )

    async def test_unsupported_sound_is_not_sent(self) -> None:
        self.device._request_raw = AsyncMock()
        for value in (0x88, 0xC8):
            with self.subTest(value=value), self.assertRaises(M.device.MerossBLEError):
                await self.device.async_set_buzzer_settings(value)
        self.device._request_raw.assert_not_awaited()

    async def test_sound_seven_preview_save_and_disable(self) -> None:
        coordinator = SimpleNamespace(
            base_unique_id="test", device=self.device, model=C.MerossModel.MS420
        )
        select = M.select.MerossBuzzerSoundSelect(coordinator)
        select.async_write_ha_state = Mock()
        self.device._request_raw = AsyncMock(
            side_effect=[
                P.build_meross_frame(
                    C.SUBDEV_MS420,
                    msg_id,
                    P.build_tlv(C.TAG_ALARM_CONTROL, bytes([3, value])),
                )
                for msg_id, value in (
                    (1, 0x83),
                    (3, 0x83),
                    (5, 0x87),
                    (6, 0x87),
                    (7, 0x87),
                    (9, 0x07),
                    (10, 0x07),
                )
            ]
        )
        await select.async_select_option("sound_7")
        await self.device.async_test_buzzer()
        await self.device.async_save_buzzer_settings()
        await select.async_update()
        self.assertEqual(select._attr_current_option, "sound_7")
        await select.async_select_option("no_sound")
        await self.device.async_save_buzzer_settings()
        await select.async_update()
        self.assertEqual(select._attr_current_option, "no_sound")
        writes = [
            call.args[0][7:-4]
            for call in self.device._request_raw.await_args_list
            if call.kwargs.get("readback_frame") is not None
        ]
        self.assertEqual(
            writes,
            [
                bytes.fromhex("27 0002 03 c7"),
                bytes.fromhex("27 0002 03 87"),
                bytes.fromhex("27 0002 03 07"),
            ],
        )

    async def test_no_sound_read_failure_does_not_write(self) -> None:
        self.device.set_buzzer_pending_value(0)
        self.device._request_raw = AsyncMock(return_value=b"")
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_save_buzzer_settings()
        self.device._request_raw.assert_awaited_once()
        self.assertEqual(
            self.device._request_raw.await_args.args[0][7:-4],
            bytes.fromhex("02 0001 27"),
        )

    async def test_missing_enabled_sound_id_does_not_write_zero(self) -> None:
        self.device.set_buzzer_pending_value(0)
        self.device.async_read_buzzer_settings = AsyncMock(return_value=0x80)
        self.device.async_set_buzzer_settings = AsyncMock()
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_save_buzzer_settings()
        self.device.async_set_buzzer_settings.assert_not_awaited()

    async def test_no_sound_preserves_disabled_id_without_writing(self) -> None:
        self.device.set_buzzer_pending_value(0)
        self.device.async_read_buzzer_settings = AsyncMock(return_value=0x06)
        self.device.async_set_buzzer_settings = AsyncMock()
        self.assertEqual(await self.device.async_save_buzzer_settings(), 0x06)
        self.device.async_set_buzzer_settings.assert_not_awaited()

    async def test_no_sound_rejects_lost_id_or_enabled_readback(self) -> None:
        self.device.set_buzzer_pending_value(0)
        self.device.async_read_buzzer_settings = AsyncMock(return_value=0xC3)
        for reported in (0x00, 0x83):
            with self.subTest(reported=reported):
                self.device.async_set_buzzer_settings = AsyncMock(return_value=reported)
                with self.assertRaisesRegex(M.device.MerossBLEError, "mismatch"):
                    await self.device.async_save_buzzer_settings()
                self.device.async_set_buzzer_settings.assert_awaited_once_with(0x03)

    async def test_preview_restores_disabled_sound(self) -> None:
        self.device.set_buzzer_pending_value(0x85)
        self.device.async_read_buzzer_settings = AsyncMock(return_value=0x03)
        self.device.async_set_buzzer_settings = AsyncMock(side_effect=[0xC5, 0x03])
        await self.device.async_test_buzzer()
        self.assertEqual(
            [
                call.args[0]
                for call in self.device.async_set_buzzer_settings.await_args_list
            ],
            [0xC5, 0x03],
        )

    async def test_save_selected_sound(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("03 86")),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        self.device.set_buzzer_pending_value(0x86)
        self.assertEqual(await self.device.async_save_buzzer_settings(), 0x86)
        self.device._request_raw.assert_awaited_once_with(
            P.build_ms420_buzzer_write(C.SUBDEV_MS420, 1, 0x86),
            response_tag=C.TAG_ALARM_CONTROL,
            readback_frame=P.build_ms420_alarm_query(C.SUBDEV_MS420, 2),
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=C.GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )

    async def test_test_sound_restores_saved_value(self) -> None:
        saved = P.build_meross_frame(
            C.SUBDEV_MS420,
            1,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("03 81")),
        )
        tested = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("03 c2")),
        )
        restored = P.build_meross_frame(
            C.SUBDEV_MS420,
            4,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("03 81")),
        )
        self.device._request_raw = AsyncMock(side_effect=[saved, tested, restored])
        self.device.set_buzzer_pending_value(0x82)
        await self.device.async_test_buzzer()
        written = [
            call.args[0]
            for call in self.device._request_raw.await_args_list
        ]
        self.assertEqual(
            [frame[7:-4] for frame in written],
            [
                bytes.fromhex("02 0001 27"),
                bytes.fromhex("27 0002 03 c2"),
                bytes.fromhex("27 0002 03 81"),
            ],
        )

    async def test_rejects_mismatched_sound_readback(self) -> None:
        report = P.build_meross_frame(
            C.SUBDEV_MS420,
            2,
            P.build_tlv(C.TAG_ALARM_CONTROL, bytes.fromhex("03 81")),
        )
        self.device._request_raw = AsyncMock(return_value=report)
        self.device.set_buzzer_pending_value(0x86)
        with self.assertRaisesRegex(M.device.MerossBLEError, "mismatch"):
            await self.device.async_save_buzzer_settings()


class CalibrationProtocolTests(unittest.TestCase):
    def test_calibration_wire_encoding_and_decoding(self) -> None:
        temperature = P.build_calibration_write(
            C.SUBDEV_MS120, 7, C.SUBTAG_TEMPERATURE_CALIBRATION, 1.23, 100.0
        )
        humidity = P.build_calibration_write(
            C.SUBDEV_MS120, 8, C.SUBTAG_HUMIDITY_CALIBRATION, -1.2, 10.0
        )
        self.assertEqual(
            temperature[7:-4], bytes.fromhex("f7 00 06 00 10 00 02 00 7b")
        )
        self.assertEqual(
            humidity[7:-4], bytes.fromhex("f7 00 06 00 11 00 02 ff f4")
        )
        temp_report = P.build_meross_frame(
            C.SUBDEV_MS120,
            1,
            P.build_tlv(C.TAG_SUB_PROTOCOL, bytes.fromhex("00 10 00 02 ff 85")),
        )
        self.assertEqual(
            P.parse_calibration(temp_report, C.SUBTAG_TEMPERATURE_CALIBRATION, 100.0),
            -1.23,
        )

    def test_calibration_parser_ignores_unknown_and_malformed_subtags(self) -> None:
        payload = P.build_meross_frame(
            C.SUBDEV_MS120,
            1,
            P.build_tlv(
                C.TAG_SUB_PROTOCOL,
                bytes.fromhex("00 12 00 02 00 01 00 10 00 03 00 01"),
            ),
        )
        self.assertIsNone(
            P.parse_calibration(payload, C.SUBTAG_TEMPERATURE_CALIBRATION, 100.0)
        )


class GattSettingsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = M.device.create_device(
            SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS120"),
            C.MerossModel.MS120,
            retry_count=1,
        )

    def mock_gatt(
        self, responses: dict[bytes, tuple[tuple[int, bytes], ...]]
    ) -> SimpleNamespace:
        notify = Mock()

        async def subscribe(
            _client: SimpleNamespace, callback: Callable[[int, bytearray], None]
        ) -> None:
            notify.side_effect = callback

        async def write(_char: str, frame: bytes, *, response: bool) -> None:
            for msg_offset, tlvs in responses[frame[7:-4]]:
                reply = P.build_meross_frame(
                    C.SUBDEV_MS120, frame[6] + msg_offset, tlvs
                )
                notify(0, bytearray(reply))

        client = SimpleNamespace(
            write_gatt_char=AsyncMock(side_effect=write),
            stop_notify=AsyncMock(),
            disconnect=AsyncMock(),
        )
        self.device._async_start_notify = AsyncMock(side_effect=subscribe)
        self.device._async_establish_connection = AsyncMock(return_value=client)
        return client

    async def test_mute_duration_round_trip_without_active_alarm(self) -> None:
        query = bytes.fromhex("02 0001 41")
        write = bytes.fromhex("41 0002 00 1e")
        client = self.mock_gatt({
            query: ((0, bytes.fromhex("41 0004 01 01 00 1e")),),
            write: ((0, bytes.fromhex("03 0001 00")),),
        })
        duration = C.AlarmMuteDuration.MINUTES_30
        self.assertIs(await self.device.async_read_mute_duration(), duration)
        self.assertIs(await self.device.async_set_mute_duration(duration), duration)
        self.assertEqual(
            [call.args[1][7:-4] for call in client.write_gatt_char.await_args_list],
            [query, write, query],
        )
        self.assertEqual(client.disconnect.await_count, 2)

    async def test_read_temperature_calibration(self) -> None:
        self.mock_gatt(
            {
                b"\x02\x00\x01\xf7": (
                    (0, b"\xf7\x00\x06\x00\x10\x00\x02\xff\x85"),
                )
            }
        )
        self.assertEqual(await self.device.async_read_temperature_calibration(), -1.23)

    async def test_write_humidity_calibration_reads_back_device_value(self) -> None:
        self.device._wait_advertisement = AsyncMock(return_value=True)
        client = self.mock_gatt(
            {
                b"\xf7\x00\x06\x00\x11\x00\x02\x00\x0c": (
                    (0, b"\x03\x00\x02\x00\x00"),
                ),
                b"\x02\x00\x01\xf7": (
                    (0, b"\xf7\x00\x06\x00\x11\x00\x02\x00\x0a"),
                ),
            }
        )
        self.assertEqual(
            await self.device.async_set_humidity_calibration(1.2), 1.0
        )
        self.assertEqual(client.write_gatt_char.await_count, 2)
        self.device._wait_advertisement.assert_not_awaited()

    async def test_calibration_write_rejection_does_not_query(self) -> None:
        client = self.mock_gatt(
            {
                b"\xf7\x00\x06\x00\x10\x00\x02\x00\x64": (
                    (0, b"\x03\x00\x02\x00\x01"),
                )
            }
        )
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_set_temperature_calibration(1.0)
        client.write_gatt_char.assert_awaited_once()


class CalibrationNumberTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = SimpleNamespace(
            async_read_temperature_calibration=AsyncMock(return_value=-1.25),
            async_set_temperature_calibration=AsyncMock(return_value=1.0),
            async_read_humidity_calibration=AsyncMock(return_value=0.5),
            async_set_humidity_calibration=AsyncMock(return_value=1.0),
        )
        self.coordinator = SimpleNamespace(
            base_unique_id="aabbccddeeff", device=self.device
        )
        self.temperature = M.number.MerossTemperatureCalibrationNumber(self.coordinator)
        self.humidity = M.number.MerossHumidityCalibrationNumber(self.coordinator)
        self.temperature.async_write_ha_state = Mock()
        self.humidity.async_write_ha_state = Mock()

    async def test_numbers_read_and_write_report_device_values(self) -> None:
        await self.temperature.async_update()
        await self.humidity.async_update()
        self.assertEqual(self.temperature._attr_native_value, -1.25)
        self.assertEqual(self.humidity._attr_native_value, 0.5)
        await self.temperature.async_set_native_value(1.0)
        await self.humidity.async_set_native_value(1.0)
        self.assertEqual(self.temperature._attr_native_value, 1.0)
        self.assertEqual(self.humidity._attr_native_value, 1.0)
        self.device.async_set_temperature_calibration.assert_awaited_once_with(1.0)
        self.device.async_set_humidity_calibration.assert_awaited_once_with(1.0)

    async def test_number_clears_state_when_write_is_not_confirmed(self) -> None:
        self.device.async_set_temperature_calibration.side_effect = M.device.MerossBLEError(
            "no response"
        )
        with self.assertRaises(M.HAError) as caught:
            await self.temperature.async_set_native_value(1.0)
        self.assertIsNone(self.temperature._attr_native_value)
        self.assertEqual(caught.exception.translation_key, "calibration_failed")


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

    async def test_buzzer_test_button(self):
        self.coordinator.device.async_test_buzzer = AsyncMock()
        buzzer = M.button.MerossBuzzerTestButton(self.coordinator)
        await buzzer.async_press()
        self.coordinator.device.async_test_buzzer.assert_awaited_once()

    async def test_buzzer_test_failure_reaches_ha(self):
        self.coordinator.device.async_test_buzzer = AsyncMock(
            side_effect=M.device.MerossBLEError("no connection")
        )
        buzzer = M.button.MerossBuzzerTestButton(self.coordinator)
        with self.assertRaises(M.HAError) as caught:
            await buzzer.async_press()
        self.assertEqual(caught.exception.translation_key, "buzzer_test_failed")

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

    async def test_mute_button_reports_activity_and_sends_no_duration(self) -> None:
        self.coordinator.device.async_mute_alarm = mute = AsyncMock()
        self.coordinator.device.alarm_active = False
        button = M.button.MerossAlarmMuteButton(self.coordinator)
        self.assertEqual(button.extra_state_attributes, {"alarm_active": False})
        self.coordinator.device.alarm_active = True
        self.assertEqual(button.extra_state_attributes, {"alarm_active": True})
        await button.async_press()
        mute.assert_awaited_once_with()
        mute.side_effect = M.device.MerossBLEError("no ACK")
        with self.assertRaises(M.HAError) as caught:
            await button.async_press()
        self.assertEqual(caught.exception.translation_key, "alarm_mute_failed")

    async def test_setup_reload_keeps_same_id(self) -> None:
        entities = []
        for _ in range(2):
            await M.button.async_setup_entry(None, SimpleNamespace(runtime_data=self.coordinator), entities.extend)
        self.assertEqual(
            [b._attr_unique_id for b in entities],
            [
                "aabbccddeeff-identify",
                "aabbccddeeff-test-buzzer",
                "aabbccddeeff-save-buzzer",
                "aabbccddeeff-mute-alarm",
            ] * 2,
        )

    async def test_all_models_get_button(self) -> None:
        for model in C.MerossModel:
            with self.subTest(model=model):
                self.coordinator.model = model
                entities = []
                await M.button.async_setup_entry(None, SimpleNamespace(runtime_data=self.coordinator), entities.extend)
                expected_count = (
                    4
                    if model is C.MerossModel.MS420
                    else 4
                    if model is C.MerossModel.MS120
                    else 1
                )
                self.assertEqual(len(entities), expected_count)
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
                self.assertIn("aabbccddeeff-detection-delay-detection", looked_up)
                self.assertIn("aabbccddeeff-detection-delay-no_detection", looked_up)
                self.assertEqual(registry.async_remove.call_count, 4)
                self.assertIn("button", M.lifecycle.PLATFORMS_BY_MODEL[model])


class DisplayTemperatureUnitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = M.device.create_device(
            SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS120"),
            C.MerossModel.MS120,
            retry_count=1,
        )

    def mock_gatt(
        self, responses: dict[bytes, tuple[tuple[int, bytes], ...]]
    ) -> SimpleNamespace:
        notify = Mock()

        async def subscribe(
            _client: SimpleNamespace, callback: Callable[[int, bytearray], None]
        ) -> None:
            notify.side_effect = callback

        async def write(_char: str, frame: bytes, *, response: bool) -> None:
            for msg_offset, tlvs in responses[frame[7:-4]]:
                reply = P.build_meross_frame(
                    C.SUBDEV_MS120, frame[6] + msg_offset, tlvs
                )
                notify(0, bytearray(reply))

        client = SimpleNamespace(
            write_gatt_char=AsyncMock(side_effect=write),
            stop_notify=AsyncMock(),
            disconnect=AsyncMock(),
        )
        self.device._async_start_notify = AsyncMock(side_effect=subscribe)
        self.device._async_establish_connection = AsyncMock(return_value=client)
        return client

    async def test_query_waits_for_matching_unit_report(self) -> None:
        client = self.mock_gatt(
            {
                b"\x02\x00\x01\x60": (
                    (0, b"\x03\x00\x01\x00"),
                    (1, b"\x60\x00\x01\x01"),
                    (0, b"\x60\x00\x01\x00"),
                )
            }
        )
        self.assertEqual(
            await self.device.async_read_display_temperature_unit(),
            C.DisplayTemperatureUnit.CELSIUS,
        )
        client.disconnect.assert_awaited_once()

    async def test_write_and_read_back_on_same_connection(self) -> None:
        self.device._wait_advertisement = AsyncMock(return_value=True)
        client = self.mock_gatt(
            {
                b"\x60\x00\x01\x01": ((0, b"\x03\x00\x02\x00\x00"),),
                b"\x02\x00\x01\x60": ((0, b"\x60\x00\x01\x01"),),
            }
        )
        unit = C.DisplayTemperatureUnit.FAHRENHEIT
        self.assertEqual(
            await self.device.async_set_display_temperature_unit(unit), unit
        )
        self.assertEqual(
            [call.args[1][7:-4] for call in client.write_gatt_char.await_args_list],
            [b"\x60\x00\x01\x01", b"\x02\x00\x01\x60"],
        )
        self.device._async_establish_connection.assert_awaited_once()
        self.device._wait_advertisement.assert_not_awaited()
        client.disconnect.assert_awaited_once()

    async def test_write_rejection_skips_query(self) -> None:
        client = self.mock_gatt({b"\x60\x00\x01\x00": ((0, b"\x03\x00\x01\x01"),)})
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_set_display_temperature_unit(
                C.DisplayTemperatureUnit.CELSIUS
            )
        client.write_gatt_char.assert_awaited_once()

    async def test_write_without_ack_still_checks_reported_unit(self) -> None:
        client = self.mock_gatt(
            {
                b"\x60\x00\x01\x01": (),
                b"\x02\x00\x01\x60": ((0, b"\x60\x00\x01\x01"),),
            }
        )
        unit = C.DisplayTemperatureUnit.FAHRENHEIT
        with patch.object(M.base, "GATT_OPTIONAL_ACK_TIMEOUT", 0):
            reported = await self.device.async_set_display_temperature_unit(unit)
        self.assertEqual(reported, unit)
        self.assertEqual(client.write_gatt_char.await_count, 2)
        self.device._async_establish_connection.assert_awaited_once()

    async def test_write_without_ack_or_valid_report_is_unconfirmed(self) -> None:
        self.mock_gatt(
            {
                b"\x60\x00\x01\x01": (),
                b"\x02\x00\x01\x60": ((0, b"\x60\x00\x01\xff"),),
            }
        )
        with (
            patch.object(M.base, "GATT_OPTIONAL_ACK_TIMEOUT", 0),
            self.assertRaises(M.device.MerossBLEError),
        ):
            await self.device.async_set_display_temperature_unit(
                C.DisplayTemperatureUnit.FAHRENHEIT
            )

    async def test_query_rejects_missing_or_invalid_unit(self) -> None:
        for tlvs in (b"", b"\x60\x00\x01\x02", b"\x60\x00\x02\x00\x01"):
            with self.subTest(tlvs=tlvs):
                reply = P.build_meross_frame(C.SUBDEV_MS120, 1, tlvs) if tlvs else b""
                self.device._request_raw = AsyncMock(return_value=reply)
                with self.assertRaises(M.device.MerossBLEError):
                    await self.device.async_read_display_temperature_unit()

    async def test_display_parameter_query_reads_private_function_zero(self) -> None:
        client = self.mock_gatt(
            {b"\x02\x00\x01\xf6": ((0, b"\xf6\x00\x02\x00\x02"),)}
        )
        self.assertEqual(
            await self.device.async_read_display_parameter(),
            C.DisplayParameter.ABSOLUTE_HUMIDITY,
        )
        client.disconnect.assert_awaited_once()

    async def test_display_parameter_write_and_read_back(self) -> None:
        client = self.mock_gatt(
            {
                b"\xf6\x00\x02\x00\x04": ((0, b"\x03\x00\x02\x00\x00"),),
                b"\x02\x00\x01\xf6": ((0, b"\xf6\x00\x02\x00\x04"),),
            }
        )
        parameter = C.DisplayParameter.VPD
        self.assertEqual(
            await self.device.async_set_display_parameter(parameter), parameter
        )
        self.assertEqual(
            [call.args[1][7:-4] for call in client.write_gatt_char.await_args_list],
            [b"\xf6\x00\x02\x00\x04", b"\x02\x00\x01\xf6"],
        )

    async def test_display_parameter_query_rejects_unknown_value(self) -> None:
        self.device._request_raw = AsyncMock(
            return_value=P.build_meross_frame(
                C.SUBDEV_MS120, 1, b"\xf6\x00\x02\x00\x05"
            )
        )
        with self.assertRaises(M.device.MerossBLEError):
            await self.device.async_read_display_parameter()


class BuzzerDeviceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = M.device.create_device(
            SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS120"),
            C.MerossModel.MS120,
            retry_count=1,
        )

    def mock_gatt(
        self, responses: dict[bytes, tuple[tuple[int, bytes], ...]]
    ) -> SimpleNamespace:
        notify = Mock()

        async def subscribe(
            _client: SimpleNamespace, callback: Callable[[int, bytearray], None]
        ) -> None:
            notify.side_effect = callback

        async def write(_char: str, frame: bytes, *, response: bool) -> None:
            for msg_offset, tlvs in responses[frame[7:-4]]:
                reply = P.build_meross_frame(
                    C.SUBDEV_MS120, frame[6] + msg_offset, tlvs
                )
                notify(0, bytearray(reply))

        client = SimpleNamespace(
            write_gatt_char=AsyncMock(side_effect=write),
            stop_notify=AsyncMock(),
            disconnect=AsyncMock(),
        )
        self.device._async_start_notify = AsyncMock(side_effect=subscribe)
        self.device._async_establish_connection = AsyncMock(return_value=client)
        return client

    async def test_ms120_rejects_sound_seven(self) -> None:
        self.device._request_raw = AsyncMock()
        for value in (0x07, 0x87, 0xC7):
            with self.subTest(value=value), self.assertRaises(M.device.MerossBLEError):
                await self.device.async_set_buzzer_settings(value)
        self.device._request_raw.assert_not_awaited()
        report = P.build_meross_frame(C.SUBDEV_MS120, 1, bytes.fromhex("61 0001 87"))
        self.assertIsNone(P.parse_buzzer(report))

    async def test_read_and_write_buzzer_settings(self) -> None:
        client = self.mock_gatt(
            {
                b"\x02\x00\x01\x61": ((0, b"\x61\x00\x01\x82"),),
                b"\x61\x00\x01\x83": ((0, b"\x03\x00\x02\x00\x00"),),
            }
        )
        self.assertEqual(await self.device.async_read_buzzer_settings(), 0x82)
        self.assertEqual(await self.device.async_set_buzzer_settings(0x83), 0x82)
        self.assertEqual(client.write_gatt_char.await_count, 3)

    async def test_buzzer_test_sets_test_bit_and_keeps_setting(self) -> None:
        self.device.async_read_buzzer_settings = AsyncMock(return_value=0x82)
        self.device.async_set_buzzer_settings = AsyncMock(return_value=0x82)
        await self.device.async_test_buzzer()
        self.device.async_set_buzzer_settings.assert_awaited_once_with(0xC2)

    async def test_buzzer_test_and_save_connect_directly(self) -> None:
        self.device._wait_advertisement = AsyncMock(return_value=True)
        self.mock_gatt(
            {
                bytes.fromhex("02 0001 61"): ((0, bytes.fromhex("61 0001 82")),),
                bytes.fromhex("61 0001 c2"): ((0, bytes.fromhex("03 0001 00")),),
                bytes.fromhex("61 0001 82"): ((0, bytes.fromhex("03 0001 00")),),
            }
        )
        self.device.set_buzzer_pending_value(0x82)
        await self.device.async_test_buzzer()
        self.assertEqual(await self.device.async_save_buzzer_settings(), 0x82)
        self.device._wait_advertisement.assert_not_awaited()


class DisplayTemperatureUnitSelectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = SimpleNamespace(
            async_read_display_temperature_unit=AsyncMock(),
            async_set_display_temperature_unit=AsyncMock(),
        )
        self.coordinator = SimpleNamespace(
            base_unique_id="aabbccddeeff",
            device=self.device,
            model=C.MerossModel.MS120,
        )
        self.select = M.select.MerossDisplayTemperatureUnitSelect(self.coordinator)
        self.select.async_write_ha_state = Mock()

    def test_select_platform_is_ms120_only(self) -> None:
        self.assertEqual(
            {
                model
                for model, platforms in M.lifecycle.PLATFORMS_BY_MODEL.items()
                if "select" in platforms
            },
            {C.MerossModel.MS120, C.MerossModel.MS420},
        )

    async def test_initial_state_comes_from_device(self) -> None:
        self.assertIsNone(self.select._attr_current_option)
        self.device.async_read_display_temperature_unit.return_value = (
            C.DisplayTemperatureUnit.FAHRENHEIT
        )
        await self.select.async_update()
        self.assertEqual(self.select._attr_current_option, "fahrenheit")

    async def test_select_updates_after_confirmation(self) -> None:
        self.device.async_set_display_temperature_unit.return_value = (
            C.DisplayTemperatureUnit.FAHRENHEIT
        )
        await self.select.async_select_option("fahrenheit")
        self.device.async_set_display_temperature_unit.assert_awaited_once_with(
            C.DisplayTemperatureUnit.FAHRENHEIT
        )
        self.assertEqual(self.select._attr_current_option, "fahrenheit")
        self.select.async_write_ha_state.assert_called_once()

    async def test_mismatch_keeps_reported_value_and_reports_failure(self) -> None:
        self.device.async_set_display_temperature_unit.return_value = (
            C.DisplayTemperatureUnit.CELSIUS
        )
        with self.assertRaises(M.HAError) as caught:
            await self.select.async_select_option("fahrenheit")
        self.assertEqual(
            caught.exception.translation_key, "display_temperature_unit_failed"
        )
        self.assertEqual(self.select._attr_current_option, "celsius")

    async def test_unconfirmed_write_clears_state(self) -> None:
        self.select._attr_current_option = "celsius"
        self.device.async_set_display_temperature_unit.side_effect = (
            M.device.MerossBLEError("no response")
        )
        with self.assertRaises(M.HAError):
            await self.select.async_select_option("fahrenheit")
        self.assertIsNone(self.select._attr_current_option)


class DisplayParameterSelectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = SimpleNamespace(
            async_read_display_parameter=AsyncMock(),
            async_set_display_parameter=AsyncMock(),
        )
        self.coordinator = SimpleNamespace(
            base_unique_id="aabbccddeeff", device=self.device
        )
        self.select = M.select.MerossDisplayParameterSelect(self.coordinator)
        self.select.async_write_ha_state = Mock()

    async def test_initial_state_comes_from_device(self) -> None:
        self.device.async_read_display_parameter.return_value = (
            C.DisplayParameter.DEW_POINT
        )
        await self.select.async_update()
        self.assertEqual(self.select._attr_current_option, "dew_point")

    async def test_select_updates_after_confirmation(self) -> None:
        self.device.async_set_display_parameter.return_value = C.DisplayParameter.VPD
        await self.select.async_select_option("vpd")
        self.device.async_set_display_parameter.assert_awaited_once_with(
            C.DisplayParameter.VPD
        )
        self.assertEqual(self.select._attr_current_option, "vpd")

    async def test_mismatch_reports_failure(self) -> None:
        self.device.async_set_display_parameter.return_value = (
            C.DisplayParameter.TEMPERATURE
        )
        with self.assertRaises(M.HAError) as caught:
            await self.select.async_select_option("vpd")
        self.assertEqual(caught.exception.translation_key, "display_parameter_failed")
        self.assertEqual(self.select._attr_current_option, "temperature")


class MS420SensitivitySelectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = SimpleNamespace(
            async_read_rain_drip_sensitivity=AsyncMock(),
            async_set_rain_drip_sensitivity=AsyncMock(),
        )
        self.coordinator = SimpleNamespace(
            base_unique_id="aabbccddeeff", device=self.device
        )
        self.select = M.select.MerossRainDripSensitivitySelect(self.coordinator)
        self.select.async_write_ha_state = Mock()

    async def test_initial_state_comes_from_device(self) -> None:
        self.device.async_read_rain_drip_sensitivity.return_value = (
            C.MS420Sensitivity.MEDIUM
        )
        await self.select.async_update()
        self.assertEqual(self.select._attr_current_option, "medium")

    async def test_select_updates_after_confirmation(self) -> None:
        self.device.async_set_rain_drip_sensitivity.return_value = (
            C.MS420Sensitivity.HIGH
        )
        await self.select.async_select_option("high")
        self.device.async_set_rain_drip_sensitivity.assert_awaited_once_with(
            C.MS420Sensitivity.HIGH
        )
        self.assertEqual(self.select._attr_current_option, "high")

    async def test_mismatch_reports_failure(self) -> None:
        self.device.async_set_rain_drip_sensitivity.return_value = (
            C.MS420Sensitivity.LOW
        )
        with self.assertRaises(M.HAError) as caught:
            await self.select.async_select_option("high")
        self.assertEqual(
            caught.exception.translation_key, "rain_drip_sensitivity_failed"
        )
        self.assertEqual(self.select._attr_current_option, "low")

    async def test_unconfirmed_write_clears_state(self) -> None:
        self.device.async_set_rain_drip_sensitivity.side_effect = (
            M.device.MerossBLEError("no response")
        )
        with self.assertRaises(M.HAError):
            await self.select.async_select_option("medium")
        self.assertIsNone(self.select._attr_current_option)


class MuteDurationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = SimpleNamespace(
            async_read_mute_duration=AsyncMock(return_value=C.AlarmMuteDuration.CURRENT_ALARM),
            async_set_mute_duration=AsyncMock(return_value=C.AlarmMuteDuration.MINUTES_10),
        )
        self.select = M.select.MerossMuteDurationSelect(
            SimpleNamespace(device=self.device, base_unique_id="ms120")
        )
        self.select.async_write_ha_state = Mock()

    async def test_configure_without_alarm(self) -> None:
        await self.select.async_update()
        self.assertEqual(self.select._attr_current_option, "current_alarm")
        await self.select.async_select_option("minutes_10")
        self.device.async_set_mute_duration.assert_awaited_once_with(
            C.AlarmMuteDuration.MINUTES_10
        )
        self.assertEqual(self.select._attr_current_option, "minutes_10")

    async def test_rejected_setting_is_not_shown_as_saved(self) -> None:
        await self.select.async_update()
        self.device.async_set_mute_duration.side_effect = M.device.MerossBLEError("no ACK")
        with self.assertRaises(M.HAError) as caught:
            await self.select.async_select_option("minutes_30")
        self.assertEqual(caught.exception.translation_key, "mute_duration_failed")
        self.assertIsNone(self.select._attr_current_option)


class BuzzerSoundSelectTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = SimpleNamespace(
            async_read_buzzer_settings=AsyncMock(),
            async_set_buzzer_settings=AsyncMock(),
            set_buzzer_pending_value=Mock(),
        )
        self.coordinator = SimpleNamespace(
            base_unique_id="aabbccddeeff",
            device=self.device,
            model=C.MerossModel.MS120,
        )
        self.select = M.select.MerossBuzzerSoundSelect(self.coordinator)
        self.select.async_write_ha_state = Mock()

    async def test_initial_state_uses_sound_bits(self) -> None:
        self.device.async_wait_for_connect_window = AsyncMock()
        self.device.async_read_buzzer_settings.return_value = 0x82
        await self.select._async_read_initial_sound()
        self.device.async_wait_for_connect_window.assert_awaited_once()
        self.assertEqual(self.select._attr_current_option, "sound_2")

    async def test_disabled_buzzer_displays_no_sound(self) -> None:
        for value in (0x00, 0x01, 0x03, 0x06, 0x43):
            with self.subTest(value=value):
                self.device.async_read_buzzer_settings.return_value = value
                await self.select.async_update()
                self.assertEqual(self.select._attr_current_option, "no_sound")

    async def test_enabled_buzzer_without_sound_id_is_not_no_sound(self) -> None:
        self.device.async_read_buzzer_settings.return_value = 0x80
        await self.select.async_update()
        self.assertIsNone(self.select._attr_current_option)
        self.device.set_buzzer_pending_value.assert_not_called()

    async def test_selection_during_startup_is_not_overwritten(self) -> None:
        async def select_while_waiting(*, reason: str, **kwargs: object) -> None:
            await self.select.async_select_option("sound_3")

        self.device.async_wait_for_connect_window = select_while_waiting
        await self.select._async_read_initial_sound()
        self.device.async_read_buzzer_settings.assert_not_awaited()
        self.assertEqual(self.select._attr_current_option, "sound_3")

    async def test_select_enables_requested_sound(self) -> None:
        await self.select.async_select_option("sound_3")
        self.device.set_buzzer_pending_value.assert_called_once_with(0x83)
        self.device.async_set_buzzer_settings.assert_not_awaited()
        self.assertEqual(self.select._attr_current_option, "sound_3")

    async def test_select_can_disable_alarm_sound(self) -> None:
        await self.select.async_select_option("no_sound")
        self.device.set_buzzer_pending_value.assert_called_once_with(0x00)
        self.device.async_set_buzzer_settings.assert_not_awaited()
        self.assertEqual(self.select._attr_current_option, "no_sound")

    async def test_sound_options_by_model(self) -> None:
        for model, count in ((C.MerossModel.MS120, 6), (C.MerossModel.MS420, 7)):
            with self.subTest(model=model):
                self.coordinator.model = model
                select = M.select.MerossBuzzerSoundSelect(self.coordinator)
                select.async_write_ha_state = Mock()
                expected = ["no_sound", *(f"sound_{i}" for i in range(1, count + 1))]
                self.assertEqual(select._attr_options, expected)
                await select.async_select_option(f"sound_{count}")
                self.device.set_buzzer_pending_value.assert_called_with(0x80 | count)

    async def test_test_button_calls_device_test_action(self) -> None:
        self.device.async_test_buzzer = AsyncMock()
        button = M.button.MerossBuzzerTestButton(self.coordinator)
        await button.async_press()
        self.device.async_test_buzzer.assert_awaited_once_with()

    async def test_save_button_writes_selected_sound(self) -> None:
        self.device.async_save_buzzer_settings = AsyncMock()
        button = M.button.MerossBuzzerSaveButton(self.coordinator)
        await button.async_press()
        self.device.async_save_buzzer_settings.assert_awaited_once()

    async def test_save_button_failure_reaches_ha(self) -> None:
        self.device.async_save_buzzer_settings = AsyncMock(
            side_effect=M.device.MerossBLEError("no connection")
        )
        button = M.button.MerossBuzzerSaveButton(self.coordinator)
        with self.assertRaises(M.HAError) as caught:
            await button.async_press()
        self.assertEqual(caught.exception.translation_key, "buzzer_save_failed")


if __name__ == "__main__":
    unittest.main()
