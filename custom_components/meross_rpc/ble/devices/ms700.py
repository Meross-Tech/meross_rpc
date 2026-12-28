"""Meross MS700 Bluetooth device."""

from homeassistant.const import Platform

from ..const import ms700_logical_button
from . import DEVICE_LOGGER as _LOGGER
from .base import MerossBLEDevice


class MS700Device(MerossBLEDevice):
    """Smart button."""

    platforms = (
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
        Platform.EVENT,
        Platform.BUTTON,
    )

    def _log_bootstrap(self, req_id: int, event_code: int) -> None:
        _LOGGER.info(
            "%s: [ms700-btn] bootstrap req_id=%s event=%#x — "
            "sync only, do not fire (wait for newer req_id)",
            self.address,
            req_id,
            event_code,
        )

    def _accept_event(self, req_id: int, event_code: int) -> bool:
        button_id = event_code & 0x03
        screen_id = (event_code >> 2) & 0x03
        logical = ms700_logical_button(event_code)
        _LOGGER.info(
            "%s: [ms700-btn] seen req_id=%s event=%#x "
            "screen=%s button=%s logical=%s last_accepted=%s",
            self.address,
            req_id,
            event_code,
            screen_id,
            button_id,
            logical,
            self._last_accepted_req_id,
        )
        if logical is None:
            # Long-press / reserved-bit events are not HA button presses.
            # Do not advance last_accepted or they can block a later short
            # press that reuses or follows this req_id.
            _LOGGER.info(
                "%s: [ms700-btn] IGNORE unmapped/non-short-press "
                "event=%#x req_id=%s (screen=%s button=%s) — "
                "not a HA button; leave last_accepted=%s",
                self.address,
                event_code,
                req_id,
                screen_id,
                button_id,
                self._last_accepted_req_id,
            )
            return False
        if not self._event_is_new(req_id, event_code):
            return False
        _LOGGER.info(
            "%s: [ms700-btn] ACCEPT req_id=%s event=%#x logical=%s",
            self.address,
            req_id,
            event_code,
            logical,
        )
        return True

    def _log_rejected_event(self, req_id: int, event_code: int, gap: int) -> None:
        if gap == 0:
            _LOGGER.info(
                "%s: [ms700-btn] sticky/rebroadcast req_id=%s "
                "event=%#x logical=%s — ignore (same req_id; "
                "short press must use a new req_id)",
                self.address,
                req_id,
                event_code,
                ms700_logical_button(event_code),
            )
        else:
            _LOGGER.info(
                "%s: [ms700-btn] stale/older req_id=%s "
                "event=%#x last_accepted=%s gap=%s — ignore",
                self.address,
                req_id,
                event_code,
                self._last_accepted_req_id,
                gap,
            )
