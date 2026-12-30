"""Check model selection and compatibility of BLE entities and operations."""

from __future__ import annotations

import asyncio
import unittest
from collections.abc import Coroutine
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

from bleak.backends.device import BLEDevice
from homeassistant.const import Platform
from homeassistant.helpers import entity_registry as er

from custom_components.meross_rpc import number, select
from custom_components.meross_rpc.ble import (
    PLATFORMS_BY_MODEL,
    binary_sensor,
    button,
    event,
    sensor,
)
from custom_components.meross_rpc.ble.const import MerossModel
from custom_components.meross_rpc.ble.device import (
    DEVICE_CLASS_BY_MODEL,
    MerossBLEDevice,
    create_device,
)
from custom_components.meross_rpc.ble.devices.ms120 import MS120Device
from custom_components.meross_rpc.ble.devices.ms220 import MS220Device
from custom_components.meross_rpc.ble.devices.ms420 import MS420Device
from custom_components.meross_rpc.ble.devices.ms700 import MS700Device
from custom_components.meross_rpc.ble.parser import MerossAdvertisement
from custom_components.meross_rpc.ble.protocol import build_meross_frame, build_tlv

PLATFORMS = {
    Platform.SENSOR: sensor,
    Platform.BINARY_SENSOR: binary_sensor,
    Platform.EVENT: event,
    Platform.BUTTON: button,
    Platform.SELECT: select,
    Platform.NUMBER: number,
}
COMMON = {"battery", "battery_low", "connectivity", "identify"}
CLIMATE = {"temperature", "humidity", "absolute_humidity", "dew_point", "vpd"}


class DeviceModelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.ble = BLEDevice("AA:BB:CC:DD:EE:FF", "Meross", None)

    def test_factory_and_subdevice_types(self) -> None:
        self.assertEqual(set(DEVICE_CLASS_BY_MODEL), set(MerossModel))
        for model, device_type, subdev in (
            (MerossModel.MS120, MS120Device, 0xD1),
            (MerossModel.MS220, MS220Device, 0xD0),
            (MerossModel.MS420, MS420Device, 0xE0),
            (MerossModel.MS700, MS700Device, 0xF0),
        ):
            with self.subTest(model=model):
                device = create_device(self.ble, model, retry_count=5)
                self.assertIsInstance(device, MerossBLEDevice)
                self.assertIs(type(device), device_type)
                self.assertIs(device.model, model)
                self.assertEqual(device.subdev_type, subdev)
                self.assertEqual(device.retry_count, 5)
                self.assertEqual(device.address, self.ble.address)
                self.assertEqual(device.name, self.ble.name)

    async def test_platform_entity_ids(self) -> None:
        registry = Mock()
        registry.async_get_entity_id.return_value = None
        self.enterContext(patch.object(er, "async_get", return_value=registry))
        for model, expected in (
            (
                MerossModel.MS120,
                COMMON
                | CLIMATE
                | {
                    "display_temperature_unit",
                    "display_parameter",
                    "buzzer_sound",
                    "temperature_calibration",
                    "humidity_calibration",
                    "mute-duration",
                    "test-buzzer",
                    "save-buzzer",
                    "mute-alarm",
                },
            ),
            (MerossModel.MS220, COMMON | {"opening", "button", "doorbell"}),
            (
                MerossModel.MS420,
                COMMON
                | {
                    "water_leak",
                    "rain_detected",
                    "freeze_alarm",
                    "rain-drip-sensitivity",
                    "detection-delay",
                    "buzzer_sound",
                    "test-buzzer",
                    "save-buzzer",
                    "mute-duration",
                    "mute-alarm",
                },
            ),
            (
                MerossModel.MS700,
                COMMON | CLIMATE | {"button-1", "button-2", "button-3"},
            ),
        ):
            with self.subTest(model=model):
                device = create_device(self.ble, model)
                entry = SimpleNamespace(domain="meross_rpc", async_on_unload=Mock())
                entry.runtime_data = SimpleNamespace(
                    ble_device=self.ble,
                    base_unique_id="test",
                    device_name=model.value,
                    device=device,
                    model=model,
                    config_entry=entry,
                    async_add_listener=Mock(),
                )
                entities = []
                for platform in PLATFORMS_BY_MODEL[model]:
                    await PLATFORMS[platform].async_setup_entry(
                        Mock(), entry, entities.extend
                    )
                self.assertCountEqual(
                    [entity.unique_id for entity in entities],
                    [f"test-{suffix}" for suffix in expected],
                )

    async def test_ms120_initial_reads_cancel_on_removal(self) -> None:
        tasks: list[asyncio.Task[None]] = []

        def start_read(
            hass: object, read: Coroutine[Any, Any, None], name: str
        ) -> asyncio.Task[None]:
            task = asyncio.create_task(read, name=name)
            tasks.append(task)
            return task

        model = MerossModel.MS120
        device = create_device(self.ble, model)
        entry = Mock(domain="meross_rpc")
        entry.async_create_background_task = start_read
        entry.runtime_data = SimpleNamespace(
            ble_device=self.ble,
            base_unique_id="test",
            device_name=model.value,
            device=device,
            model=model,
            config_entry=entry,
            async_add_listener=Mock(),
        )
        entities = []
        for platform in (select, number):
            await platform.async_setup_entry(Mock(), entry, entities.extend)
        self.assertEqual(len(entities), 6)
        for entity in entities:
            with self.subTest(entity=entity.unique_id):
                entity.hass = Mock()
                await entity.async_added_to_hass()
                self.assertEqual(len(tasks), 1)
                task = tasks.pop()
                self.assertFalse(task.cancelling())
                entity.add_to_platform_abort()
                with self.assertRaises(asyncio.CancelledError):
                    await task

    def test_model_specific_methods_and_state_are_isolated(self) -> None:
        first = create_device(self.ble, MerossModel.MS120)
        second = create_device(self.ble, MerossModel.MS120)
        self.assertIsInstance(first, MS120Device)
        self.assertIsInstance(second, MS120Device)
        first.set_buzzer_pending_value(0x84)
        first.data["alarm_status"] = 1
        self.assertIsNone(second._buzzer_pending_value)
        self.assertFalse(second.alarm_active)
        for model in (MerossModel.MS220, MerossModel.MS700):
            with self.subTest(model=model):
                other = create_device(self.ble, model)
                self.assertFalse(hasattr(other, "async_set_display_parameter"))
                self.assertFalse(hasattr(other, "async_mute_alarm"))
                self.assertFalse(hasattr(other, "fetch_temperature_history"))

    def test_event_bootstrap_repeat_stale_and_rollover(self) -> None:
        for model, code in ((MerossModel.MS220, 7), (MerossModel.MS700, 5)):
            with self.subTest(model=model):
                device = create_device(self.ble, model)
                adv = MerossAdvertisement(
                    self.ble.address, self.ble, -50, model, {"status": 0}, [(254, code)]
                )
                self.assertEqual(device.update_from_advertisement(adv), [])
                adv.events = [(255, code), (255, code), (254, code), (0, code)]
                self.assertEqual(
                    device.update_from_advertisement(adv), [(255, code), (0, code)]
                )
                adv.events = []
                self.assertEqual(device.update_from_advertisement(adv), [])
                adv.events = [(0, code)]
                self.assertEqual(device.update_from_advertisement(adv), [])

    def test_ms700_unmapped_event_does_not_consume_short_press(self) -> None:
        device = create_device(self.ble, MerossModel.MS700)
        adv = MerossAdvertisement(
            self.ble.address, self.ble, -40, MerossModel.MS700, {"status": 0}, [(1, 5)]
        )
        device.update_from_advertisement(adv)
        adv.events = [(2, 0x15), (2, 5)]
        self.assertEqual(device.update_from_advertisement(adv), [(2, 5)])

    async def test_history_paging_and_scaling(self) -> None:
        device = MS120Device(self.ble, MerossModel.MS120, retry_count=1)
        client = AsyncMock()
        device._async_establish_connection = AsyncMock(return_value=client)
        self.enterContext(patch.object(asyncio, "sleep", new=AsyncMock()))
        sent: list[bytes] = []

        async def write(_char: str, frame: bytes, *, response: bool) -> None:
            self.assertFalse(response)
            sent.append(frame[7:-4])
            value = replies.pop(0)
            payload = build_meross_frame(0xD1, frame[6], build_tlv(frame[7], value))
            client.start_notify.await_args.args[1](0, bytearray(payload))

        client.write_gatt_char.side_effect = write
        for fetch, count_tag, page_tag, raw, expected in (
            (device.fetch_temperature_history, "46", "47", -1234, -12.34),
            (device.fetch_humidity_history, "48", "49", 456, 45.6),
        ):
            with self.subTest(tag=page_tag):
                sent.clear()
                record = bytes.fromhex("6553f100") + raw.to_bytes(2, "big", signed=True)
                records = [i.to_bytes(2, "big") + record for i in range(2, 53)]
                replies = [bytes.fromhex("0035"), b"".join(records[:50]), records[-1]]
                samples = await fetch(start_idx=2)
                self.assertEqual(
                    [sample.index for sample in samples], list(range(2, 53))
                )
                self.assertEqual([sample.value for sample in samples], [expected] * 51)
                self.assertEqual(
                    sent,
                    [
                        bytes.fromhex(f"{count_tag} 0000"),
                        bytes.fromhex(f"{page_tag} 0004 0002 0033"),
                        bytes.fromhex(f"{page_tag} 0004 0034 0034"),
                    ],
                )
        self.assertEqual(client.disconnect.await_count, 2)
