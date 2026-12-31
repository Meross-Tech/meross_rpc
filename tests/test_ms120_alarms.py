"""MS120 options flow with real HA schemas and simulated Bluetooth notifications."""

from __future__ import annotations

import unittest
from collections.abc import Callable
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from homeassistant import data_entry_flow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.config_validation import custom_serializer
from probatio import Invalid, Schema, to_field_list

from custom_components.meross_rpc.ble import device
from custom_components.meross_rpc.ble.alarm_form import AlarmForm
from custom_components.meross_rpc.ble.alarms import (
    Measurement,
    build_alarm_write,
    parse_alarm_rules,
)
from custom_components.meross_rpc.ble.const import (
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    SUBDEV_MS120,
    MerossModel,
)
from custom_components.meross_rpc.ble.devices import base
from custom_components.meross_rpc.ble.protocol import (
    build_meross_frame,
    build_tlv,
    parse_calibration,
)
from custom_components.meross_rpc.config_flow import MerossBluetoothOptionsFlow

CALIBRATION = bytes.fromhex("0011 0002 0008")
TEMPERATURE = bytes.fromhex("0001 000e 81 05 01 02 82 ff88 0064 80 09c4 0bb8")
NEW_TEMPERATURE = bytes.fromhex("0001 0009 80 00 01 01 80 0000 07d0")
VPD = bytes.fromhex("0002 0005 80 1e 04 000f")
QUERY = bytes.fromhex("02 0001 f7")


def report(subtags: bytes) -> bytes:
    return build_meross_frame(SUBDEV_MS120, 1, build_tlv(0xF7, subtags))


SECTIONS = (
    "temperature",
    "humidity",
    "absolute_humidity",
    "dew_point",
    "vpd",
    "change_rate",
)


def validate(schema: Schema, **edits: dict[str, str | float | bool]) -> dict:
    """Apply the same nested visibility and defaults as HA's flow manager."""
    data = {key: edits.get(key, {}) for key in SECTIONS}
    visible, stripped = data_entry_flow._strip_hidden_fields(schema, data)
    return visible(stripped)


class AlarmProtocolTests(unittest.TestCase):
    def test_new_form(self) -> None:
        schema = AlarmForm([]).schema
        fields = to_field_list(schema, custom_serializer=custom_serializer)
        data_entry_flow.add_visible_conditions_to_serialized_schema(schema, fields)
        self.assertEqual(tuple(field["name"] for field in fields), SECTIONS)
        self.assertEqual(
            validate(schema), {key: {"enabled": False} for key in SECTIONS}
        )
        for section in fields[:-1]:
            _, delay, lower, upper = section["schema"]
            self.assertEqual(delay["default"], 0)
            self.assertNotIn("default", lower)
            self.assertNotIn("default", upper)
            self.assertEqual(lower["visible"], [{"field": "enabled", "value": True}])
        _, item, window, *thresholds = fields[-1]["schema"]
        self.assertEqual(item["default"], "temperature")
        self.assertEqual(window["default"], 30)
        for key, threshold in zip(SECTIONS[:-1], thresholds, strict=True):
            self.assertNotIn("default", threshold)
            self.assertEqual(
                threshold["visible"][-1], {"field": "monitored_item", "value": key}
            )

    def test_mixed_settings_preserve_both_segments_and_calibration(self) -> None:
        raw = report(CALIBRATION + TEMPERATURE + VPD)
        rules = parse_alarm_rules(raw)
        self.assertEqual(parse_calibration(raw, 0x11, 10), 0.8)
        self.assertEqual(len(rules), 2)
        form = AlarmForm(rules)
        original = validate(form.schema)
        self.assertEqual(original["temperature"]["lower"], -1.2)
        self.assertEqual(original["change_rate"]["threshold_vpd"], 1.5)
        self.assertEqual(form.changes(original), [])
        (updated,) = form.changes(validate(form.schema, temperature={"lower": -2.5}))
        self.assertEqual(
            updated.encode(),
            bytes.fromhex("0001 000e 81 05 01 02 82 ff06 0064 80 09c4 0bb8"),
        )
        (disabled,) = form.changes(
            validate(form.schema, temperature={"enabled": False})
        )
        self.assertEqual(disabled.flags, 1)
        self.assertEqual(disabled.segments, rules[0].segments)

    def test_disabled_first_segment_is_not_activated(self) -> None:
        raw = bytes.fromhex("0001 000e 81 05 01 02 02 ff85 0064 80 09c4 0bb8")
        form = AlarmForm(parse_alarm_rules(report(raw)))
        self.assertEqual(form.changes(validate(form.schema)), [])
        (updated,) = form.changes(validate(form.schema, temperature={"upper": 31}))
        self.assertEqual(updated.encode(), raw[:-2] + (3100).to_bytes(2, "big"))

    def test_all_measurement_boundaries(self) -> None:
        form = AlarmForm([])
        for metric, low, high, scale in (
            (Measurement.TEMPERATURE, -20, 50, 100),
            (Measurement.HUMIDITY, 0, 100, 10),
            (Measurement.ABSOLUTE_HUMIDITY, 0, 3276.7, 10),
            (Measurement.DEW_POINT, -3276.8, 3276.7, 10),
            (Measurement.VPD, 0, 3276.7, 10),
        ):
            with self.subTest(metric=metric):
                key = metric.name.lower()
                data = validate(
                    form.schema,
                    **{
                        key: {
                            "enabled": True,
                            "lower": low,
                            "upper": high,
                            "delay": 60,
                        },
                        "change_rate": {
                            "enabled": True,
                            "window": 10,
                            "monitored_item": key,
                            f"threshold_{key}": round(high - low, 1),
                        },
                    },
                )
                rules = form.changes(data)
                interval, change = rules
                self.assertEqual(interval.measurement, metric)
                self.assertEqual(interval.segments[0].lower, round(low * scale))
                self.assertEqual(interval.segments[0].upper, round(high * scale))
                self.assertEqual(change.measurement, metric)
                self.assertEqual(change.threshold, round((high - low) * scale))
                self.assertEqual(
                    parse_alarm_rules(build_alarm_write(SUBDEV_MS120, 1, rules)), rules
                )

    def test_switch_change_measurement_discards_hidden_value(self) -> None:
        form = AlarmForm(parse_alarm_rules(report(VPD)))
        (change,) = form.changes(
            validate(
                form.schema,
                change_rate={
                    "monitored_item": "humidity",
                    "threshold_humidity": 12,
                    "threshold_vpd": 99,
                },
            )
        )
        self.assertEqual(change.encode(), bytes.fromhex("0002 0005 80 1e 00 0078"))

    def test_missing_limits_on_device_placeholders(self) -> None:
        raw = bytes.fromhex(
            "0001 0009 00 00 01 01 00 0000 0000 0002 0005 00 00 00 0000"
        )
        form = AlarmForm(parse_alarm_rules(report(raw)))
        self.assertEqual(form.changes(validate(form.schema)), [])
        with self.assertRaises(Invalid):
            validate(form.schema, temperature={"enabled": True})
        with self.assertRaises(Invalid):
            validate(form.schema, change_rate={"enabled": True})
        data = validate(
            form.schema, change_rate={"enabled": True, "threshold_temperature": 0}
        )
        self.assertEqual(data["change_rate"]["monitored_item"], "temperature")
        self.assertEqual(data["change_rate"]["window"], 30)

    def test_zero_threshold_and_existing_precision_are_preserved(self) -> None:
        raw = bytes.fromhex(
            "0001 0009 80 00 01 01 80 ff85 07d0 0002 0005 00 1e 04 0000"
        )
        form = AlarmForm(parse_alarm_rules(report(raw)))
        data = validate(
            form.schema, temperature={"delay": 1}, change_rate={"enabled": True}
        )
        interval, change = form.changes(data)
        self.assertEqual(interval.segments[0].lower, -123)
        self.assertEqual(change.encode(), bytes.fromhex("0002 0005 80 1e 04 0000"))

    def test_reject_invalid_settings(self) -> None:
        for data in (
            VPD[:-1],
            VPD + VPD,
            TEMPERATURE + b"\x00",
            bytes.fromhex("0001 0004 80000101"),
            bytes.fromhex("0002 0005 8009010001"),
            bytes.fromhex("0002 0005 801eff0001"),
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_alarm_rules(report(data))

    def test_reject_invalid_field_limits(self) -> None:
        schema = AlarmForm([]).schema
        for section, edits in (
            ("temperature", {"lower": -20.1, "upper": 20}),
            ("temperature", {"lower": 0, "upper": 50.1}),
            ("temperature", {"lower": 0, "upper": 1, "delay": 61}),
            ("humidity", {"lower": 10, "upper": 101}),
            ("change_rate", {"window": 9, "threshold_temperature": 1}),
            ("change_rate", {"window": 61, "threshold_temperature": 1}),
            ("change_rate", {"threshold_temperature": 70.1}),
            ("change_rate", {"monitored_item": "humidity", "threshold_temperature": 1}),
        ):
            with self.subTest(section=section, edits=edits), self.assertRaises(Invalid):
                validate(schema, **{section: {"enabled": True, **edits}})


class AlarmOptionsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.device = device.create_device(
            SimpleNamespace(address="AA:BB:CC:DD:EE:FF", name="MS120"),
            MerossModel.MS120,
            retry_count=1,
        )
        self.entry = SimpleNamespace(
            data={"model": "ms120"},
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
        self.responses: list[bytes | None] = []

        async def start_notify(
            client: SimpleNamespace, callback: Callable[[int, bytearray], None]
        ) -> None:
            client.notify = callback

        async def write(_char: str, frame: bytes, *, response: bool) -> None:
            self.sent.append(frame[7:-4])
            reply = self.responses.pop(0)
            if reply is not None:
                client.notify(
                    0, bytearray(build_meross_frame(SUBDEV_MS120, frame[6], reply))
                )

        client = SimpleNamespace(
            write_gatt_char=write, stop_notify=AsyncMock(), disconnect=AsyncMock()
        )
        self.device._async_establish_connection = AsyncMock(return_value=client)
        self.device._async_start_notify = start_notify

    async def test_two_rules_with_no_write_ack_and_matching_readback(self) -> None:
        self.device._wait_advertisement = AsyncMock(return_value=True)
        self.responses = [
            build_tlv(0xF7, CALIBRATION),
            None,
            build_tlv(0xF7, CALIBRATION + NEW_TEMPERATURE + VPD),
        ]
        menu = await self.flow.async_step_init()
        self.assertEqual(menu["menu_options"], ["alarms", "connection"])
        self.assertEqual(self.sent, [])
        editor = await self.flow.async_step_alarms()
        data = validate(
            editor["data_schema"],
            temperature={"enabled": True, "lower": 0, "upper": 20},
            change_rate={
                "enabled": True,
                "monitored_item": "vpd",
                "threshold_vpd": 1.5,
            },
        )
        self.assertEqual(self.sent, [QUERY])
        with patch.object(base, "GATT_OPTIONAL_ACK_TIMEOUT", 0):
            result = await self.flow.async_step_alarms(data)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(result["data"], {"retry_count": 4})
        self.assertEqual(
            self.sent, [QUERY, build_tlv(0xF7, NEW_TEMPERATURE + VPD), QUERY]
        )
        self.assertEqual(self.device._async_establish_connection.await_count, 2)
        self.assertEqual(self.device._wait_advertisement.await_count, 2)

    async def test_failed_read_waits_for_new_advertisement_before_retry(self) -> None:
        self.device.retry_count = 2
        self.device._adv_is_fresh = Mock(return_value=False)
        connect = self.device._async_establish_connection
        connect.side_effect = [TimeoutError(), connect.return_value]
        self.responses = [build_tlv(0xF7, TEMPERATURE)]

        async def wait_for_advertisement(timeout: float) -> bool:
            self.assertEqual(timeout, GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT)
            self.assertEqual(self.sent, [])
            if connect.await_count:
                self.assertEqual(connect.await_count, 1)
            return True

        self.device._wait_advertisement = AsyncMock(side_effect=wait_for_advertisement)
        editor = await self.flow.async_step_alarms()
        self.assertEqual(editor["type"], FlowResultType.FORM)
        self.assertEqual(self.device._wait_advertisement.await_count, 2)
        self.assertEqual(connect.await_count, 2)
        self.assertEqual(self.sent, [QUERY])

    async def test_failed_read_reuses_fresh_advertisement_on_retry(self) -> None:
        self.device.retry_count = 2
        self.device._adv_is_fresh = Mock(return_value=True)
        connect = self.device._async_establish_connection
        connect.side_effect = [TimeoutError(), connect.return_value]
        self.responses = [build_tlv(0xF7, TEMPERATURE)]
        self.device._wait_advertisement = AsyncMock()

        editor = await self.flow.async_step_alarms()

        self.assertEqual(editor["type"], FlowResultType.FORM)
        self.device._wait_advertisement.assert_not_awaited()
        self.assertEqual(connect.await_count, 2)
        self.assertEqual(self.sent, [QUERY])

    async def test_failed_save_retries_connection_then_confirms_write(self) -> None:
        self.responses = [
            build_tlv(0xF7, CALIBRATION),
            bytes.fromhex("03 0001 00"),
            build_tlv(0xF7, NEW_TEMPERATURE),
        ]
        editor = await self.flow.async_step_alarms()
        data = validate(
            editor["data_schema"],
            temperature={"enabled": True, "lower": 0, "upper": 20},
        )
        self.device.retry_count = 2
        self.device._wait_advertisement = AsyncMock(return_value=True)
        connect = self.device._async_establish_connection
        connect.side_effect = [TimeoutError(), connect.return_value]
        result = await self.flow.async_step_alarms(data)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(self.device._wait_advertisement.await_count, 2)
        self.device._wait_advertisement.assert_awaited_with(
            GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT
        )
        self.assertEqual(self.sent, [QUERY, build_tlv(0xF7, NEW_TEMPERATURE), QUERY])

    async def test_no_changes_do_not_write(self) -> None:
        self.responses = [build_tlv(0xF7, TEMPERATURE + VPD)]
        editor = await self.flow.async_step_alarms()
        result = await self.flow.async_step_alarms(validate(editor["data_schema"]))
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(self.sent, [QUERY])

    async def test_invalid_input_does_not_write(self) -> None:
        self.responses = [build_tlv(0xF7, TEMPERATURE)]
        editor = await self.flow.async_step_alarms()
        for edits, error in (
            ({"temperature": {"lower": 2}}, "invalid_range"),
            ({"temperature": {"upper": 1.01}}, "invalid_precision"),
            ({"temperature": {"delay": 1.5}}, "invalid_precision"),
            (
                {"humidity": {"enabled": True, "lower": 0, "upper": 1.5}},
                "invalid_precision",
            ),
        ):
            with self.subTest(edits=edits):
                result = await self.flow.async_step_alarms(
                    validate(editor["data_schema"], **edits)
                )
                self.assertEqual(result["errors"], {"base": error})
        self.assertEqual(self.sent, [QUERY])

    async def test_rejected_write_stops_before_query(self) -> None:
        self.responses = [build_tlv(0xF7, VPD), bytes.fromhex("03 0001 01")]
        editor = await self.flow.async_step_alarms()
        result = await self.flow.async_step_alarms(
            validate(editor["data_schema"], change_rate={"enabled": False})
        )
        self.assertEqual(result["reason"], "alarm_write_failed")
        self.assertEqual(
            self.sent, [QUERY, bytes.fromhex("f7 0009 0002 0005 00 1e 04 000f")]
        )

    async def test_mismatched_readback_is_not_success(self) -> None:
        self.responses = [
            build_tlv(0xF7, VPD),
            bytes.fromhex("03 0001 00"),
            build_tlv(0xF7, VPD),
        ]
        editor = await self.flow.async_step_alarms()
        result = await self.flow.async_step_alarms(
            validate(editor["data_schema"], change_rate={"window": 60})
        )
        self.assertEqual(result["reason"], "alarm_write_failed")
        self.assertEqual(self.sent[-1], QUERY)

    async def test_malformed_read_prevents_edit(self) -> None:
        self.responses = [build_tlv(0xF7, TEMPERATURE[:-1])]
        result = await self.flow.async_step_alarms()
        self.assertEqual(result["reason"], "alarm_read_failed")
        self.assertEqual(self.sent, [QUERY])

    async def test_unloaded_entry(self) -> None:
        self.entry.state = ConfigEntryState.NOT_LOADED
        result = await self.flow.async_step_alarms()
        self.assertEqual(result["reason"], "alarm_unavailable")
        self.assertEqual(self.sent, [])

    async def test_other_device_keeps_connection_options(self) -> None:
        self.entry.data["model"] = "ms220"
        result = await self.flow.async_step_init()
        self.assertEqual(result["step_id"], "connection")
        self.assertEqual(result["data_schema"]({}), {"retry_count": 4})
        self.assertEqual(self.sent, [])
