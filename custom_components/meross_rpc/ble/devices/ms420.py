"""Meross MS420 Bluetooth device."""

import asyncio
import time

from bleak.backends.device import BLEDevice
from homeassistant.const import Platform

from ..const import (
    ACK_SUCCESS,
    DEFAULT_RETRY_COUNT,
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    TAG_ALARM_CONTROL,
    TAG_MS420_SENSITIVITY,
    MerossModel,
    MS420Sensitivity,
)
from ..protocol import (
    MS420BasicAlarms,
    build_ms420_alarm_query,
    build_ms420_basic_alarms_write,
    build_ms420_buzzer_write,
    build_ms420_custom_alarm_write,
    build_ms420_detection_delay_write,
    build_ms420_sensitivity_query,
    build_ms420_sensitivity_write,
    iter_tlvs,
    parse_ack_code,
    parse_ms420_basic_alarms,
    parse_ms420_buzzer,
    parse_ms420_custom_alarm,
    parse_ms420_detection_delays,
    parse_ms420_sensitivity,
)
from . import DEVICE_LOGGER as _LOGGER
from .base import MerossBLEError
from .mute import AlarmMuteDevice

_ALARM_SETTINGS_CACHE_TTL = 15.0


class MS420Device(AlarmMuteDevice):
    """Water leak sensor."""

    platforms = (
        Platform.BINARY_SENSOR,
        Platform.SENSOR,
        Platform.BUTTON,
        Platform.NUMBER,
        Platform.SELECT,
    )

    def __init__(
        self,
        device: BLEDevice,
        model: MerossModel,
        retry_count: int = DEFAULT_RETRY_COUNT,
    ) -> None:
        super().__init__(device, model, retry_count)
        self._alarm_settings_lock = asyncio.Lock()
        self._alarm_settings_cache: bytes | None = None
        self._alarm_settings_cache_time = 0.0

    async def async_read_rain_drip_sensitivity(self) -> MS420Sensitivity:
        """Read the MS420 rain and drip sensitivity."""
        _LOGGER.debug(
            "%s: Read MS420 rain/drip sensitivity — connecting directly",
            self.address,
        )
        query = build_ms420_sensitivity_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            query,
            response_tag=TAG_MS420_SENSITIVITY,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        return self._decode_sensitivity(raw)

    async def async_set_rain_drip_sensitivity(
        self, sensitivity: MS420Sensitivity
    ) -> MS420Sensitivity:
        """Set the sensitivity and confirm the value reported by the device."""
        _LOGGER.debug(
            "%s: Set MS420 rain/drip sensitivity — connecting directly value=%s",
            self.address,
            sensitivity.name,
        )
        frame = build_ms420_sensitivity_write(
            self.subdev_type, self._next_msg_id(), sensitivity
        )
        query = build_ms420_sensitivity_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame,
            response_tag=TAG_MS420_SENSITIVITY,
            readback_frame=query,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        reported = self._decode_sensitivity(raw)
        if reported is not sensitivity:
            raise MerossBLEError(
                f"MS420 sensitivity mismatch: expected {sensitivity.name}, "
                f"reported {reported.name}"
            )
        return reported

    def _decode_sensitivity(self, raw: bytes) -> MS420Sensitivity:
        """Require a valid sensitivity response from the device."""
        ack = parse_ack_code(raw)
        sensitivity = parse_ms420_sensitivity(raw)
        if ack not in (None, ACK_SUCCESS) or sensitivity is None:
            raise MerossBLEError(
                f"MS420 sensitivity was not confirmed (ACK={ack}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug(
            "%s: MS420 rain/drip sensitivity confirmed: %s",
            self.address,
            sensitivity.name,
        )
        return sensitivity

    async def _async_alarm_settings(
        self, write: bytes | None = None, *, force_refresh: bool = False
    ) -> bytes:
        """Read 0x27, optionally after a single-function write on the same connection."""
        async with self._alarm_settings_lock:
            if (
                not force_refresh
                and write is None
                and self._alarm_settings_cache is not None
                and time.monotonic() - self._alarm_settings_cache_time
                <= _ALARM_SETTINGS_CACHE_TTL
            ):
                _LOGGER.debug("%s: Reusing cached MS420 alarm settings", self.address)
                return self._alarm_settings_cache

            query = build_ms420_alarm_query(self.subdev_type, self._next_msg_id())
            raw = await self._request_raw(
                write if write is not None else query,
                response_tag=TAG_ALARM_CONTROL,
                readback_frame=query if write is not None else None,
                retry_wait_for_new_advertisement=False,
                retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
            if self._valid_alarm_settings(raw):
                self._alarm_settings_cache = raw
                self._alarm_settings_cache_time = time.monotonic()
            else:
                self._alarm_settings_cache = None
            return raw

    @staticmethod
    def _valid_alarm_settings(raw: bytes) -> bool:
        """Cache only a complete 0x27 report shared by all configuration entities."""
        return (
            any(tag == TAG_ALARM_CONTROL for tag, _ in iter_tlvs(raw))
            and parse_ms420_basic_alarms(raw) is not None
            and parse_ms420_detection_delays(raw) is not None
            and parse_ms420_buzzer(raw) is not None
        )

    async def async_read_basic_alarms(self) -> MS420BasicAlarms:
        """Read the three basic trigger conditions when opening the editor."""
        if (
            await self.async_wait_for_connect_window(
                reason="Read MS420 basic alarms",
                timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
        ) is False:
            raise MerossBLEError("MS420 did not advertise after the wake-up window")
        alarms = self._decode_basic_alarms(
            await self._async_alarm_settings(force_refresh=True)
        )
        _LOGGER.debug(
            "%s: MS420 basic alarms reported: %#04x", self.address, alarms.value
        )
        return alarms

    async def async_set_basic_alarms(self, alarms: MS420BasicAlarms) -> None:
        """Require matching function 2 readback before reporting success."""
        if (
            await self.async_wait_for_connect_window(
                reason="Set MS420 basic alarms",
                timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
        ) is False:
            raise MerossBLEError("MS420 did not advertise after the wake-up window")
        frame = build_ms420_basic_alarms_write(
            self.subdev_type, self._next_msg_id(), alarms
        )
        reported = self._decode_basic_alarms(await self._async_alarm_settings(frame))
        if reported != alarms:
            raise MerossBLEError(
                f"MS420 basic alarms mismatch: expected {alarms.value:#04x}, "
                f"reported {reported.value:#04x}"
            )
        _LOGGER.debug(
            "%s: MS420 basic alarms confirmed: %#04x", self.address, reported.value
        )

    async def async_read_custom_alarms(self) -> tuple[MS420BasicAlarms, ...]:
        """Read the three custom alarm condition bitmaps."""
        if (
            await self.async_wait_for_connect_window(
                reason="Read MS420 custom alarms",
                timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
        ) is False:
            raise MerossBLEError("MS420 did not advertise after the wake-up window")
        raw = await self._async_alarm_settings(force_refresh=True)
        alarms = tuple(parse_ms420_custom_alarm(raw, function) for function in (5, 6, 7))
        if any(alarm is None for alarm in alarms):
            raise MerossBLEError(
                f"MS420 custom alarms were not reported (notify={raw.hex() or '<empty>'})"
            )
        return alarms  # type: ignore[return-value]

    async def async_set_custom_alarms(
        self, alarms: tuple[MS420BasicAlarms, ...]
    ) -> None:
        """Write and confirm each custom alarm condition bitmap."""
        if len(alarms) != 3:
            raise MerossBLEError("MS420 requires exactly three custom alarms")
        for function, alarm in zip((5, 6, 7), alarms, strict=True):
            frame = build_ms420_custom_alarm_write(
                self.subdev_type, self._next_msg_id(), function, alarm
            )
            raw = await self._async_alarm_settings(frame)
            reported = parse_ms420_custom_alarm(raw, function)
            if reported != alarm:
                detail = f"{reported.value:#04x}" if reported else "missing"
                raise MerossBLEError(
                    f"MS420 custom alarm {function - 4} mismatch: "
                    f"expected {alarm.value:#04x}, reported {detail}"
                )

    @staticmethod
    def _decode_basic_alarms(raw: bytes) -> MS420BasicAlarms:
        ack = parse_ack_code(raw)
        alarms = parse_ms420_basic_alarms(raw)
        if ack not in (None, ACK_SUCCESS) or alarms is None:
            raise MerossBLEError(
                f"Invalid MS420 basic alarms (ACK={ack}, notify={raw.hex() or '<empty>'})"
            )
        return alarms

    async def async_read_buzzer_settings(self) -> int:
        """Read the MS420 alarm sound byte."""
        _LOGGER.debug("%s: Read MS420 buzzer settings", self.address)
        raw = await self._async_alarm_settings()
        return self._decode_buzzer(raw)

    async def async_set_buzzer_settings(self, value: int) -> int:
        """Write and read back the MS420 alarm sound byte."""
        try:
            frame = build_ms420_buzzer_write(
                self.subdev_type, self._next_msg_id(), value
            )
        except ValueError as err:
            raise MerossBLEError(f"Invalid MS420 buzzer value: {value}") from err
        raw = await self._async_alarm_settings(frame)
        return self._decode_buzzer(raw)

    async def async_read_detection_delays(self) -> tuple[int, int]:
        """Read the MS420 with-detection and without-detection delays."""
        raw = await self._async_alarm_settings()
        delays = parse_ms420_detection_delays(raw)
        if parse_ack_code(raw) not in (None, ACK_SUCCESS) or delays is None:
            raise MerossBLEError(
                f"MS420 detection delays were not confirmed (ACK={parse_ack_code(raw)}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug("%s: MS420 detection delays confirmed: %s", self.address, delays)
        return delays

    async def async_set_detection_delay(self, function: int, value: int) -> int:
        """Set one MS420 detection delay and verify the reported value."""
        try:
            frame = build_ms420_detection_delay_write(
                self.subdev_type, self._next_msg_id(), function, value
            )
        except ValueError as err:
            raise MerossBLEError(str(err)) from err
        raw = await self._async_alarm_settings(frame)
        delays = parse_ms420_detection_delays(raw)
        if parse_ack_code(raw) not in (None, ACK_SUCCESS) or delays is None:
            raise MerossBLEError(
                f"MS420 detection delays were not confirmed (ACK={parse_ack_code(raw)}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        reported = delays[function]
        if reported != value:
            raise MerossBLEError(
                f"MS420 detection delay mismatch: expected {value}, reported {reported}"
            )
        _LOGGER.debug(
            "%s: MS420 detection delay confirmed function=%s value=%s",
            self.address,
            function,
            reported,
        )
        return reported

    def _decode_buzzer(self, raw: bytes) -> int:
        """Require a valid MS420 function 3 response."""
        ack = parse_ack_code(raw)
        value = parse_ms420_buzzer(raw)
        if ack not in (None, ACK_SUCCESS) or value is None:
            raise MerossBLEError(
                f"MS420 buzzer setting was not confirmed (ACK={ack}, "
                f"notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug(
            "%s: MS420 buzzer setting confirmed value=%#x", self.address, value
        )
        return value
