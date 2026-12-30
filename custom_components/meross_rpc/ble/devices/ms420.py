"""Meross MS420 Bluetooth device."""

from homeassistant.const import Platform

from ..const import (
    ACK_SUCCESS,
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    TAG_ALARM_CONTROL,
    TAG_MS420_SENSITIVITY,
    MS420Sensitivity,
)
from ..protocol import (
    build_ms420_buzzer_query,
    build_ms420_buzzer_write,
    build_ms420_detection_delay_write,
    build_ms420_sensitivity_query,
    build_ms420_sensitivity_write,
    parse_ack_code,
    parse_ms420_buzzer,
    parse_ms420_detection_delays,
    parse_ms420_sensitivity,
)
from . import DEVICE_LOGGER as _LOGGER
from .base import MerossBLEError
from .mute import AlarmMuteDevice


class MS420Device(AlarmMuteDevice):
    """Water leak sensor."""

    platforms = (
        Platform.BINARY_SENSOR,
        Platform.SENSOR,
        Platform.BUTTON,
        Platform.NUMBER,
        Platform.SELECT,
    )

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

    async def async_read_buzzer_settings(self) -> int:
        """Read the MS420 alarm sound byte."""
        _LOGGER.debug("%s: Read MS420 buzzer settings", self.address)
        query = build_ms420_buzzer_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            query,
            response_tag=TAG_ALARM_CONTROL,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        return self._decode_buzzer(raw)

    async def async_set_buzzer_settings(self, value: int) -> int:
        """Write and read back the MS420 alarm sound byte."""
        try:
            frame = build_ms420_buzzer_write(
                self.subdev_type, self._next_msg_id(), value
            )
        except ValueError as err:
            raise MerossBLEError(f"Invalid MS420 buzzer value: {value}") from err
        query = build_ms420_buzzer_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame,
            response_tag=TAG_ALARM_CONTROL,
            readback_frame=query,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
        return self._decode_buzzer(raw)

    async def async_read_detection_delays(self) -> tuple[int, int]:
        """Read the MS420 with-detection and without-detection delays."""
        query = build_ms420_buzzer_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            query,
            response_tag=TAG_ALARM_CONTROL,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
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
        query = build_ms420_buzzer_query(self.subdev_type, self._next_msg_id())
        raw = await self._request_raw(
            frame,
            response_tag=TAG_ALARM_CONTROL,
            readback_frame=query,
            retry_wait_for_new_advertisement=False,
            retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
        )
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
