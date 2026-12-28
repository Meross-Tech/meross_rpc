"""MS120 display, calibration, alarms, buzzer, and device history."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable

from bleak.backends.device import BLEDevice
from homeassistant.const import Platform

from ..alarms import AlarmRule, build_alarm_write, parse_alarm_rules
from ..const import (
    ACK_SUCCESS,
    BUZZER_TEST_MASK,
    DEFAULT_RETRY_COUNT,
    GATT_INPROGRESS_COOLDOWN,
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    GATT_NOTIFY_TIMEOUT,
    HISTORY_PAGE_SIZE,
    MEROSS_CHAR_NOTIFY,
    SUBTAG_HUMIDITY_CALIBRATION,
    SUBTAG_TEMPERATURE_CALIBRATION,
    TAG_ALARM_CONTROL,
    TAG_BUTTON_SETTINGS,
    TAG_BUZZER,
    TAG_DISPLAY_TEMPERATURE_UNIT,
    TAG_HUMI_HISTORY_COUNT,
    TAG_HUMI_HISTORY_DATA,
    TAG_PRIVATE_SETTINGS,
    TAG_SUB_PROTOCOL,
    TAG_TEMP_HISTORY_COUNT,
    TAG_TEMP_HISTORY_DATA,
    AlarmMuteDuration,
    DisplayParameter,
    DisplayTemperatureUnit,
    MerossModel,
)
from ..parser import MerossAdvertisement
from ..protocol import (
    HistorySample,
    build_alarm_mute_frame,
    build_buzzer_query,
    build_buzzer_write,
    build_calibration_write,
    build_display_parameter_query,
    build_display_parameter_write,
    build_display_temperature_unit_query,
    build_display_temperature_unit_write,
    build_humi_history_count_frame,
    build_humi_history_data_frame,
    build_mute_duration_query,
    build_mute_duration_write,
    build_subprotocol_query,
    build_temp_history_count_frame,
    build_temp_history_data_frame,
    iter_tlvs,
    parse_ack_code,
    parse_ack_success,
    parse_buzzer,
    parse_calibration,
    parse_display_parameter,
    parse_display_temperature_unit,
    parse_history_count,
    parse_history_samples,
    parse_mute_duration,
)
from . import DEVICE_LOGGER as _LOGGER
from .base import MerossBLEDevice, MerossBLEError


class MS120Device(MerossBLEDevice):
    """Temperature and humidity sensor."""

    platforms = (
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
        Platform.BUTTON,
        Platform.SELECT,
        Platform.NUMBER,
    )

    def __init__(
        self,
        device: BLEDevice,
        model: MerossModel,
        retry_count: int = DEFAULT_RETRY_COUNT,
    ) -> None:
        super().__init__(device, model, retry_count)
        self._buzzer_pending_value: int | None = None

    def update_from_advertisement(
        self, adv: MerossAdvertisement
    ) -> list[tuple[int, int]]:
        """Log changes to the alarm bitmap before updating the cached state."""
        if (
            self.model is MerossModel.MS120
            and "alarm_status" in adv.data
            and adv.data["alarm_status"] != self._data.get("alarm_status")
        ):
            _LOGGER.debug(
                "%s: MS120 mute button alarm_status=%#04x",
                adv.device.address,
                adv.data["alarm_status"],
            )
        return super().update_from_advertisement(adv)

    def _can_send_frame(self, frame: bytes) -> bool:
        # The alarm may clear while waiting for the shared BLE slot.
        return frame[7] != TAG_ALARM_CONTROL or self.alarm_active

    async def async_read_display_temperature_unit(self) -> DisplayTemperatureUnit:
        """Read the temperature unit shown on the device screen."""
        query = build_display_temperature_unit_query(
            self.subdev_type, self._next_msg_id()
        )
        raw = await self._request_raw(query, response_tag=TAG_DISPLAY_TEMPERATURE_UNIT)
        return self._decode_display_temperature_unit(raw)

    async def async_set_display_temperature_unit(
        self, unit: DisplayTemperatureUnit
    ) -> DisplayTemperatureUnit:
        """Set the screen unit and read the actual setting on the same connection."""
        frame = build_display_temperature_unit_write(
            self.subdev_type, self._next_msg_id(), unit
        )
        query = build_display_temperature_unit_query(
            self.subdev_type, self._next_msg_id()
        )
        raw = await self._request_raw(
            frame, response_tag=TAG_DISPLAY_TEMPERATURE_UNIT, readback_frame=query
        )
        return self._decode_display_temperature_unit(raw)

    def _decode_display_temperature_unit(self, raw: bytes) -> DisplayTemperatureUnit:
        """Require a valid reported unit, even if the device acknowledged the request."""
        ack = parse_ack_code(raw)
        unit = parse_display_temperature_unit(raw)
        if ack not in (None, ACK_SUCCESS) or unit is None:
            raise MerossBLEError(
                f"Display temperature unit was not confirmed (ACK={ack}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug(
            "%s: Display temperature unit confirmed: %s", self.address, unit.name
        )
        return unit

    @property
    def alarm_active(self) -> bool:
        """Use the advertised alarm bitmap only to gate the mute action."""
        status = self._data.get("alarm_status")
        return (
            self.model is MerossModel.MS120
            and isinstance(status, int)
            and 0 < status < 0xFF
        )

    async def async_mute_alarm(self) -> None:
        """Send a single action, independently of the configured duration."""
        if not self.alarm_active:
            raise MerossBLEError("No active MS120 alarm")
        frame = build_alarm_mute_frame(self.subdev_type, self._next_msg_id())
        _LOGGER.debug(
            "%s: MS120 alarm mute starting frame=%s", self.address, frame.hex()
        )
        raw = await self._request_raw(frame)
        if not parse_ack_success(raw):
            raise MerossBLEError(
                f"MS120 alarm mute unconfirmed (ACK={parse_ack_code(raw)}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug("%s: MS120 alarm mute acknowledged", self.address)

    async def async_read_mute_duration(self) -> AlarmMuteDuration:
        """Read MS120 button setting 0 in minutes."""
        if self.model is not MerossModel.MS120:
            raise MerossBLEError("Mute duration requires MS120")
        query = build_mute_duration_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(query, response_tag=TAG_BUTTON_SETTINGS)
        return self._decode_mute_duration(raw)

    async def async_set_mute_duration(
        self, duration: AlarmMuteDuration
    ) -> AlarmMuteDuration:
        """Save a local preference, then read it back in the same session."""
        if self.model is not MerossModel.MS120:
            raise MerossBLEError("Mute duration requires MS120")
        frame = build_mute_duration_write(
            self.subdev_type, self._next_msg_id(), duration
        )
        query = build_mute_duration_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame, response_tag=TAG_BUTTON_SETTINGS, readback_frame=query
        )
        reported = self._decode_mute_duration(raw)
        if reported != duration:
            raise MerossBLEError(
                f"MS120 mute duration mismatch: {duration.name} vs {reported.name}"
            )
        _LOGGER.debug(
            "%s: MS120 mute duration confirmed: %s", self.address, reported.name
        )
        return reported

    def _decode_mute_duration(self, raw: bytes) -> AlarmMuteDuration:
        duration = parse_mute_duration(raw)
        _LOGGER.debug(
            "%s: MS120 mute duration response=%s", self.address, raw.hex() or "<empty>"
        )
        if parse_ack_code(raw) not in (None, ACK_SUCCESS) or duration is None:
            raise MerossBLEError("No supported MS120 mute duration reported")
        return duration

    async def async_read_buzzer_settings(self) -> int:
        """Read the MS120 alarm sound byte."""
        query = build_buzzer_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(query, response_tag=TAG_BUZZER)
        return self._decode_buzzer(raw)

    def set_buzzer_pending_value(self, value: int) -> None:
        """Keep a locally selected buzzer value until the user saves it."""
        self._buzzer_pending_value = value

    async def async_save_buzzer_settings(self) -> int:
        """Save the locally selected buzzer value to the device."""
        value = self._buzzer_pending_value
        if value is None:
            value = await self.async_read_buzzer_settings()
        expected = value & ~BUZZER_TEST_MASK
        reported = await self.async_set_buzzer_settings(expected)
        if reported & ~BUZZER_TEST_MASK != expected:
            raise MerossBLEError(
                f"Buzzer setting was not saved (expected {expected:#x}, "
                f"got {reported:#x})"
            )
        self._buzzer_pending_value = expected
        return reported

    async def async_set_buzzer_settings(self, value: int) -> int:
        """Set the MS120 alarm sound byte and read it back."""
        if not 0 <= value <= 0xFF:
            raise MerossBLEError(f"Invalid buzzer value: {value}")
        frame = build_buzzer_write(self.subdev_type, self._next_msg_id(), value)
        query = build_buzzer_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame, response_tag=TAG_BUZZER, readback_frame=query
        )
        return self._decode_buzzer(raw)

    async def async_test_buzzer(self) -> None:
        """Play the selected alarm sound once without saving it."""
        saved = await self.async_read_buzzer_settings()
        selected = self._buzzer_pending_value
        test_value = (saved if selected is None else selected) & ~BUZZER_TEST_MASK
        reported = await self.async_set_buzzer_settings(test_value | BUZZER_TEST_MASK)
        if reported != saved:
            restored = await self.async_set_buzzer_settings(saved)
            if restored != saved:
                raise MerossBLEError(
                    f"Buzzer setting changed during test (expected {saved:#x}, "
                    f"got {restored:#x})"
                )
        _LOGGER.debug(
            "%s: buzzer test completed value=%#x saved=%#x",
            self.address,
            reported,
            saved,
        )

    def _decode_buzzer(self, raw: bytes) -> int:
        """Require a valid reported buzzer setting."""
        ack = parse_ack_code(raw)
        value = parse_buzzer(raw)
        if ack not in (None, ACK_SUCCESS) or value is None:
            raise MerossBLEError(
                f"Buzzer setting was not confirmed (ACK={ack}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug("%s: buzzer setting confirmed value=%#x", self.address, value)
        return value

    async def async_read_display_parameter(self) -> DisplayParameter:
        """Read the measurement shown on the MS120 device screen."""
        query = build_display_parameter_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(query, response_tag=TAG_PRIVATE_SETTINGS)
        return self._decode_display_parameter(raw)

    async def async_set_display_parameter(
        self, parameter: DisplayParameter
    ) -> DisplayParameter:
        """Set the screen display parameter and read the actual setting back."""
        frame = build_display_parameter_write(
            self.subdev_type, self._next_msg_id(), parameter
        )
        query = build_display_parameter_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame, response_tag=TAG_PRIVATE_SETTINGS, readback_frame=query
        )
        return self._decode_display_parameter(raw)

    def _decode_display_parameter(self, raw: bytes) -> DisplayParameter:
        """Require a valid private setting response."""
        ack = parse_ack_code(raw)
        parameter = parse_display_parameter(raw)
        if ack not in (None, ACK_SUCCESS) or parameter is None:
            raise MerossBLEError(
                f"Display parameter was not confirmed (ACK={ack}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug(
            "%s: Display parameter confirmed: %s", self.address, parameter.name
        )
        return parameter

    async def async_read_alarm_rules(self) -> list[AlarmRule]:
        """Discover the alarm rules actually reported by the MS120."""
        _LOGGER.debug("%s: Read alarm conditions — connecting directly", self.address)
        query = build_subprotocol_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            query,
            response_tag=TAG_SUB_PROTOCOL,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        rules = self._decode_alarm_rules(raw)
        _LOGGER.debug("%s: MS120 alarm conditions reported: %s", self.address, rules)
        return rules

    async def async_set_alarm_rules(self, rules: list[AlarmRule]) -> None:
        """Write the changed rules and check the readback on the same link."""
        if not rules:
            return
        _LOGGER.debug("%s: Set alarm conditions — connecting directly", self.address)
        frame = build_alarm_write(self.subdev_type, self._next_msg_id(), rules)
        query = build_subprotocol_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame,
            response_tag=TAG_SUB_PROTOCOL,
            readback_frame=query,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        reported = self._decode_alarm_rules(raw)
        if not all(rule in reported for rule in rules):
            raise MerossBLEError(
                f"Alarm rule mismatch: expected {rules}, reported {reported}"
            )
        _LOGGER.debug("%s: MS120 alarm conditions confirmed: %s", self.address, rules)

    def _decode_alarm_rules(self, raw: bytes) -> list[AlarmRule]:
        """Distinguish an unreadable reply from firmware reporting no rules."""
        if parse_ack_code(raw) not in (None, ACK_SUCCESS) or not any(
            tag == TAG_SUB_PROTOCOL for tag, _ in iter_tlvs(raw)
        ):
            raise MerossBLEError(f"Missing alarm settings (notify={raw.hex()})")
        try:
            return parse_alarm_rules(raw)
        except ValueError as err:
            raise MerossBLEError(
                f"Invalid alarm settings: {err} (notify={raw.hex()})"
            ) from err

    async def async_read_temperature_calibration(self) -> float:
        """Read the temperature calibration offset in degrees Celsius."""
        return await self._async_read_calibration(
            SUBTAG_TEMPERATURE_CALIBRATION, 100.0, "temperature calibration"
        )

    async def async_set_temperature_calibration(self, value: float) -> float:
        """Set and read back the temperature calibration offset."""
        return await self._async_set_calibration(
            SUBTAG_TEMPERATURE_CALIBRATION, value, 100.0, "temperature calibration"
        )

    async def async_read_humidity_calibration(self) -> float:
        """Read the humidity calibration offset in percentage points."""
        return await self._async_read_calibration(
            SUBTAG_HUMIDITY_CALIBRATION, 10.0, "humidity calibration"
        )

    async def async_set_humidity_calibration(self, value: float) -> float:
        """Set and read back the humidity calibration offset."""
        return await self._async_set_calibration(
            SUBTAG_HUMIDITY_CALIBRATION, value, 10.0, "humidity calibration"
        )

    async def _async_read_calibration(
        self, subtag: int, scale: float, label: str
    ) -> float:
        query = build_subprotocol_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(query, response_tag=TAG_SUB_PROTOCOL)
        return self._decode_calibration(raw, subtag, scale, label)

    async def _async_set_calibration(
        self, subtag: int, value: float, scale: float, label: str
    ) -> float:
        frame = build_calibration_write(
            self.subdev_type, self._next_msg_id(), subtag, value, scale
        )
        query = build_subprotocol_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame, response_tag=TAG_SUB_PROTOCOL, readback_frame=query
        )
        return self._decode_calibration(raw, subtag, scale, label)

    def _decode_calibration(
        self, raw: bytes, subtag: int, scale: float, label: str
    ) -> float:
        ack = parse_ack_code(raw)
        value = parse_calibration(raw, subtag, scale)
        if ack not in (None, ACK_SUCCESS) or value is None:
            raise MerossBLEError(
                f"{label.capitalize()} was not confirmed (ACK={ack}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug("%s: %s confirmed: %s", self.address, label, value)
        return value

    async def fetch_temperature_history(
        self, start_idx: int = 0
    ) -> list[HistorySample]:
        """Fetch temperature history from start_idx to end of device buffer."""
        return await self._fetch_history(
            count_builder=build_temp_history_count_frame,
            data_builder=build_temp_history_data_frame,
            count_tag=TAG_TEMP_HISTORY_COUNT,
            data_tag=TAG_TEMP_HISTORY_DATA,
            scale=100.0,
            start_idx=start_idx,
        )

    async def fetch_humidity_history(self, start_idx: int = 0) -> list[HistorySample]:
        """Fetch humidity history from start_idx to end of device buffer."""
        return await self._fetch_history(
            count_builder=build_humi_history_count_frame,
            data_builder=build_humi_history_data_frame,
            count_tag=TAG_HUMI_HISTORY_COUNT,
            data_tag=TAG_HUMI_HISTORY_DATA,
            scale=10.0,
            start_idx=start_idx,
        )

    async def _fetch_history(
        self,
        *,
        count_builder: Callable[[int, int], bytes],
        data_builder: Callable[[int, int, int, int], bytes],
        count_tag: int,
        data_tag: int,
        scale: float,
        start_idx: int,
    ) -> list[HistorySample]:
        self._bluez_remove_done = False
        last_error: Exception | None = None
        for attempt in range(1, self.retry_count + 1):
            try:
                await self._async_prepare_gatt_attempt(attempt)
                if self._gatt_lock is not None:
                    async with self._gatt_lock:
                        return await self._fetch_history_once(
                            count_builder=count_builder,
                            data_builder=data_builder,
                            count_tag=count_tag,
                            data_tag=data_tag,
                            scale=scale,
                            start_idx=start_idx,
                        )
                return await self._fetch_history_once(
                    count_builder=count_builder,
                    data_builder=data_builder,
                    count_tag=count_tag,
                    data_tag=data_tag,
                    scale=scale,
                    start_idx=start_idx,
                )
            except Exception as err:  # noqa: BLE001
                last_error = err
                log = _LOGGER.warning if attempt == self.retry_count else _LOGGER.debug
                log(
                    "%s history fetch failed (%s/%s): %s",
                    self.address,
                    attempt,
                    self.retry_count,
                    err,
                )
                if attempt < self.retry_count:
                    await asyncio.sleep(GATT_INPROGRESS_COOLDOWN)
        if last_error:
            raise MerossBLEError(str(last_error)) from last_error
        return []

    async def _fetch_history_once(
        self,
        *,
        count_builder: Callable[[int, int], bytes],
        data_builder: Callable[[int, int, int, int], bytes],
        count_tag: int,
        data_tag: int,
        scale: float,
        start_idx: int,
    ) -> list[HistorySample]:
        client = await self._async_establish_connection()
        notify = asyncio.Event()
        payload_box: dict[str, bytes] = {}

        def _on_notify(_handle: object, data: bytearray) -> None:
            payload_box["data"] = bytes(data)
            notify.set()

        samples: list[HistorySample] = []
        try:
            await self._async_start_notify(client, _on_notify)
            # Give CCCD enable time before first write (CoreBluetooth often needs this).
            await asyncio.sleep(0.5)

            count_frame = count_builder(self.subdev_type, self._next_msg_id())
            _LOGGER.debug(
                "%s: history COUNT request tag=%#x write=%s",
                self.address,
                count_tag,
                count_frame.hex(),
            )
            count_raw = await self._exchange(
                client,
                notify,
                payload_box,
                count_frame,
                write_with_response=False,
                timeout=GATT_NOTIFY_TIMEOUT,
            )
            _LOGGER.debug(
                "%s: history COUNT notify tag=%#x raw=%s",
                self.address,
                count_tag,
                count_raw.hex() if count_raw else "<empty>",
            )
            total = parse_history_count(count_raw, count_tag)
            if total is None:
                if not count_raw:
                    raise MerossBLEError(
                        f"No history count notify for tag {count_tag:#x} "
                        f"(timeout/empty); write={count_frame.hex()}"
                    )
                tags = [(tag, value.hex()) for tag, value in iter_tlvs(count_raw)]
                raise MerossBLEError(
                    f"Invalid history count response for tag {count_tag:#x}; "
                    f"tlvs={tags} raw={count_raw.hex()}"
                )
            _LOGGER.debug(
                "%s: history COUNT ok tag=%#x total=%s start_idx=%s",
                self.address,
                count_tag,
                total,
                start_idx,
            )
            if total <= start_idx:
                _LOGGER.debug(
                    "%s: history nothing new tag=%#x (total=%s <= start_idx=%s)",
                    self.address,
                    count_tag,
                    total,
                    start_idx,
                )
                return []

            cursor = start_idx
            end_exclusive = total
            while cursor < end_exclusive:
                page_end = min(cursor + HISTORY_PAGE_SIZE, end_exclusive) - 1
                start = cursor
                end = page_end
                data_frame = data_builder(
                    self.subdev_type, start, end, self._next_msg_id()
                )
                _LOGGER.debug(
                    "%s: history DATA request tag=%#x idx=%s-%s write=%s",
                    self.address,
                    data_tag,
                    start,
                    end,
                    data_frame.hex(),
                )
                page_raw = await self._exchange(
                    client,
                    notify,
                    payload_box,
                    data_frame,
                    write_with_response=False,
                    timeout=GATT_NOTIFY_TIMEOUT,
                )
                _LOGGER.debug(
                    "%s: history DATA notify tag=%#x idx=%s-%s raw_len=%s",
                    self.address,
                    data_tag,
                    start,
                    end,
                    len(page_raw) if page_raw else 0,
                )
                page = parse_history_samples(page_raw, data_tag, scale=scale)
                if not page:
                    _LOGGER.warning(
                        "%s: empty history page %s-%s tag=%#x",
                        self.address,
                        cursor,
                        page_end,
                        data_tag,
                    )
                    break
                _LOGGER.debug(
                    "%s: history DATA parsed %s samples tag=%#x first=%s last=%s",
                    self.address,
                    len(page),
                    data_tag,
                    (page[0].timestamp.isoformat(), page[0].value),
                    (page[-1].timestamp.isoformat(), page[-1].value),
                )
                samples.extend(page)
                cursor = page_end + 1
            return samples
        finally:
            with contextlib.suppress(Exception):
                await client.stop_notify(MEROSS_CHAR_NOTIFY)
            await client.disconnect()
