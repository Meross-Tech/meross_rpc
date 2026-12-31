"""MS420 basic alarm options with simulated GATT notifications."""

from __future__ import annotations

import unittest
from itertools import product
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.config_validation import custom_serializer
from probatio import Invalid, to_field_list

from custom_components.meross_rpc.ble.const import SUBDEV_MS420, MerossModel
from custom_components.meross_rpc.ble.devices import base
from custom_components.meross_rpc.ble.devices.ms420 import MS420Device
from custom_components.meross_rpc.ble.protocol import (
    MS420AlarmMode,
    MS420BasicAlarms,
    build_meross_frame,
    build_ms420_basic_alarms_write,
    build_ms420_custom_alarm_write,
    build_tlv,
    parse_ms420_basic_alarms,
    parse_ms420_custom_alarm,
)
from custom_components.meross_rpc.config_flow import MerossBluetoothOptionsFlow

QUERY = bytes.fromhex("02 0001 27")
ACK = bytes.fromhex("03 0001 00")
REJECT = bytes.fromhex("03 0001 01")


def settings(value: int) -> bytes:
    """Include delays, sound and three custom rules in the same response."""
    return build_tlv(0x27, bytes([0, 30, 1, 0, 2, value, 3, 0x87, 5, 1, 6, 4, 7, 0]))


class MS420AlarmTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = MS420Device(
            SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS420"),
            MerossModel.MS420,
            retry_count=1,
        )
        self.entry = SimpleNamespace(
            data={"model": "ms420"},
            options={"retry_count": 4},
            state=ConfigEntryState.LOADED,
            runtime_data=SimpleNamespace(device=self.device),
        )
        self.flow = MerossBluetoothOptionsFlow()
        self.flow.hass = SimpleNamespace(
            config_entries=SimpleNamespace(
                async_get_known_entry=Mock(return_value=self.entry)
            )
        )
        self.flow.handler = "entry"
        self.flow.flow_id = "test"
        self.flow.context = {"source": "init"}
        self.sent: list[bytes] = []
        self.replies: list[bytes | None] = []
        client = AsyncMock()

        async def write(_char: str, frame: bytes, *, response: bool) -> None:
            self.assertEqual(frame[2], SUBDEV_MS420)
            self.sent.append(frame[7:-4])
            reply = self.replies.pop(0)
            if reply is not None:
                notify = client.start_notify.await_args.args[1]
                notify(0, bytearray(build_meross_frame(SUBDEV_MS420, frame[6], reply)))

        client.write_gatt_char.side_effect = write
        self.device._async_establish_connection = AsyncMock(return_value=client)

    def test_round_trip_all_modes(self) -> None:
        for rain, water, freeze in product(range(3), repeat=3):
            value = rain + 4 * water + 16 * freeze
            with self.subTest(value=value):
                frame = build_meross_frame(SUBDEV_MS420, 1, settings(value))
                alarms = parse_ms420_basic_alarms(frame)
                self.assertEqual(
                    (alarms.rain, alarms.water_leak, alarms.freeze),
                    (rain, water, freeze),
                )
                write = build_ms420_basic_alarms_write(SUBDEV_MS420, 2, alarms)
                self.assertEqual(write[7:-4], bytes([0x27, 0, 2, 2, value]))

    def test_custom_alarm_function_round_trip(self) -> None:
        alarm = MS420BasicAlarms(
            rain=MS420AlarmMode.DETECTED,
            water_leak=MS420AlarmMode.NOT_DETECTED,
            freeze=MS420AlarmMode.OFF,
            reserved=0xC0,
        )
        write = build_ms420_custom_alarm_write(SUBDEV_MS420, 1, 5, alarm)
        self.assertEqual(write[7:-4], bytes([0x27, 0, 2, 5, alarm.value]))
        report = build_meross_frame(
            SUBDEV_MS420, 1, build_tlv(0x27, bytes([5, alarm.value]))
        )
        self.assertEqual(parse_ms420_custom_alarm(report, 5), alarm)

    async def test_custom_alarm_flow_uses_local_names(self) -> None:
        self.replies = [settings(0x09)]
        editor = await self.flow.async_step_custom_alarms()
        self.assertEqual(editor["step_id"], "custom_alarms")
        fields = to_field_list(editor["data_schema"], custom_serializer=custom_serializer)
        defaults = {field["name"]: field["default"] for field in fields}
        result = await self.flow.async_step_custom_alarms(editor["data_schema"](defaults))
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(
            result["data"]["ms420_custom_alarm_names"],
            ["Alert 1", "Alert 2", "Alert 3"],
        )

    async def test_protocol_example_and_unchanged_form(self) -> None:
        self.replies = [settings(0x09)]
        menu = await self.flow.async_step_init()
        self.assertEqual(
            menu["menu_options"], ["basic_alarms", "custom_alarms", "connection"]
        )
        self.assertEqual(self.sent, [])
        editor = await self.flow.async_step_basic_alarms()
        self.assertEqual(editor["step_id"], "basic_alarms")
        schema = editor["data_schema"]
        fields = to_field_list(schema, custom_serializer=custom_serializer)
        defaults = {field["name"]: field["default"] for field in fields}
        self.assertEqual(
            defaults,
            {"rain": "detected", "water_leak": "not_detected", "freeze": "off"},
        )
        for field in fields:
            self.assertEqual(field["type"], "select")
            self.assertEqual(
                dict(field["options"]),
                {"off": "Off", "detected": "Detected", "not_detected": "Not detected"},
            )
        with self.assertRaises(Invalid):
            schema({"rain": "invalid"})
        result = await self.flow.async_step_basic_alarms(schema(defaults))
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"], self.entry.options)
        self.assertEqual(self.sent, [QUERY])

    async def test_write_only_function_two_and_keep_reserved_bits(self) -> None:
        self.replies = [settings(0xC9), None, settings(0xD9)]
        editor = await self.flow.async_step_basic_alarms()
        data = editor["data_schema"]({"freeze": "detected"})
        with patch.object(base, "GATT_OPTIONAL_ACK_TIMEOUT", 0):
            result = await self.flow.async_step_basic_alarms(data)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"], {"retry_count": 4})
        self.assertEqual(self.sent, [QUERY, bytes.fromhex("27 0002 02 d9"), QUERY])
        self.assertEqual(self.device._async_establish_connection.await_count, 2)

    async def test_all_off_is_valid(self) -> None:
        self.replies = [settings(1), ACK, settings(0)]
        editor = await self.flow.async_step_basic_alarms()
        result = await self.flow.async_step_basic_alarms(
            editor["data_schema"]({"rain": "off"})
        )
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(self.sent, [QUERY, bytes.fromhex("27 0002 02 00"), QUERY])

    async def test_invalid_report_prevents_editing(self) -> None:
        for raw in ("03 87", "02 01 02 00", "02 01 05", "02 03", "02 0c", "02 30"):
            with self.subTest(raw=raw):
                self.sent.clear()
                self.replies = [build_tlv(0x27, bytes.fromhex(raw))]
                result = await self.flow.async_step_basic_alarms()
                self.assertEqual(result["reason"], "alarm_read_failed")
                self.assertEqual(self.sent, [QUERY])

    async def test_rejected_write_or_invalid_readback(self) -> None:
        write = bytes.fromhex("27 0002 02 04")
        for replies, expected in (
            ([REJECT], [QUERY, write]),
            ([ACK, settings(0)], [QUERY, write, QUERY]),
            ([ACK, build_tlv(0x27, bytes.fromhex("03 87"))], [QUERY, write, QUERY]),
        ):
            with self.subTest(replies=replies):
                self.sent.clear()
                self.replies = [settings(0), *replies]
                editor = await self.flow.async_step_basic_alarms()
                data = editor["data_schema"]({"water_leak": "detected"})
                result = await self.flow.async_step_basic_alarms(data)
                self.assertEqual(result["reason"], "alarm_write_failed")
                self.assertEqual(self.sent, expected)

    async def test_unloaded_device(self) -> None:
        self.entry.state = ConfigEntryState.NOT_LOADED
        result = await self.flow.async_step_basic_alarms()
        self.assertEqual(result["reason"], "alarm_unavailable")
        self.assertEqual(self.sent, [])
