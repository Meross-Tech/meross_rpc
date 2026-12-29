"""Meross MS420 Bluetooth device."""

from homeassistant.const import Platform

from ..const import (
    ACK_SUCCESS,
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    TAG_MS420_SENSITIVITY,
    MS420Sensitivity,
)
from ..protocol import (
    build_ms420_sensitivity_query,
    build_ms420_sensitivity_write,
    parse_ack_code,
    parse_ms420_sensitivity,
)
from . import DEVICE_LOGGER as _LOGGER
from .base import MerossBLEDevice, MerossBLEError


class MS420Device(MerossBLEDevice):
    """Water leak sensor."""

    platforms = (
        Platform.BINARY_SENSOR,
        Platform.SENSOR,
        Platform.BUTTON,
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
