"""Shared alarm mute actions for Meross BLE devices."""

from __future__ import annotations

from ..const import (
    ACK_SUCCESS,
    GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
    TAG_ALARM_CONTROL,
    TAG_BUTTON_SETTINGS,
    AlarmMuteDuration,
    MerossModel,
)
from ..protocol import (
    build_alarm_mute_frame,
    build_mute_duration_query,
    build_mute_duration_write,
    parse_ack_code,
    parse_ack_success,
    parse_mute_duration,
)
from . import DEVICE_LOGGER as _LOGGER
from .base import MerossBLEError
from .buzzer import BuzzerDevice


class AlarmMuteDevice(BuzzerDevice):
    """Provide the Button action shared by alarm-capable BLE devices."""

    @property
    def alarm_active(self) -> bool:
        """Use the advertised alarm bitmap to gate the mute action."""
        status = self._data.get("alarm_status")
        return isinstance(status, int) and 0 < status < 0xFF

    def _can_send_frame(self, frame: bytes) -> bool:
        """Avoid sending a mute action after the alarm has cleared."""
        if frame[7:12] == bytes([TAG_ALARM_CONTROL, 0x00, 0x02, 0x82, 0x02]):
            return self.alarm_active
        return True

    async def async_mute_alarm(self) -> None:
        """Send the mute action without changing the configured duration."""
        if not self.alarm_active:
            raise MerossBLEError(f"No active {self.model.name} alarm")
        frame = build_alarm_mute_frame(self.subdev_type, self._next_msg_id())
        _LOGGER.debug(
            "%s: %s alarm mute starting frame=%s",
            self.address,
            self.model.name,
            frame.hex(),
        )
        raw = await self._request_raw(frame)
        if not parse_ack_success(raw):
            raise MerossBLEError(
                f"{self.model.name} alarm mute unconfirmed "
                f"(ACK={parse_ack_code(raw)}, notify={raw.hex() or '<empty>'})"
            )
        _LOGGER.debug("%s: %s alarm mute acknowledged", self.address, self.model.name)

    async def async_read_mute_duration(self) -> AlarmMuteDuration:
        """Read the duration shared by the app and the physical button."""
        query = build_mute_duration_query(self.subdev_type, self._next_msg_id())
        if self.model is MerossModel.MS420:
            raw = await self._request_raw(
                query,
                response_tag=TAG_BUTTON_SETTINGS,
                retry_wait_for_new_advertisement=False,
                retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
        else:
            raw = await self._request_raw(
                query,
                response_tag=TAG_BUTTON_SETTINGS,
                retry_wait_for_new_advertisement=False,
                retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
        return self._decode_mute_duration(raw)

    async def async_set_mute_duration(
        self, duration: AlarmMuteDuration
    ) -> AlarmMuteDuration:
        """Save the duration and verify the device's reported value."""
        frame = build_mute_duration_write(
            self.subdev_type, self._next_msg_id(), duration
        )
        query = build_mute_duration_query(self.subdev_type, self._next_msg_id())
        if self.model is MerossModel.MS420:
            raw = await self._request_raw(
                frame,
                response_tag=TAG_BUTTON_SETTINGS,
                readback_frame=query,
                retry_wait_for_new_advertisement=False,
                retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
        else:
            raw = await self._request_raw(
                frame,
                response_tag=TAG_BUTTON_SETTINGS,
                readback_frame=query,
                retry_wait_for_new_advertisement=False,
                retry_advertisement_timeout=GATT_MANUAL_RETRY_ADV_WAIT_TIMEOUT,
            )
        reported = self._decode_mute_duration(raw)
        if reported != duration:
            raise MerossBLEError(
                f"{self.model.name} mute duration mismatch: "
                f"{duration.name} vs {reported.name}"
            )
        _LOGGER.debug(
            "%s: %s mute duration confirmed: %s",
            self.address,
            self.model.name,
            reported.name,
        )
        return reported

    def _decode_mute_duration(self, raw: bytes) -> AlarmMuteDuration:
        """Require a supported duration from the firmware."""
        duration = parse_mute_duration(raw)
        _LOGGER.debug(
            "%s: %s mute duration response=%s",
            self.address,
            self.model.name,
            raw.hex() or "<empty>",
        )
        if parse_ack_code(raw) not in (None, ACK_SUCCESS) or duration is None:
            raise MerossBLEError(
                f"No supported {self.model.name} mute duration reported"
            )
        return duration
