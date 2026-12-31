"""Shared advertisement state, events, and GATT communication for Meross BLE devices."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from typing import Any, ClassVar

from bleak.backends.device import BLEDevice
from bleak_retry_connector import (
    BleakClientWithServiceCache,
    clear_cache,
    establish_connection,
)
from homeassistant.components import bluetooth
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from ..const import (
    ACK_SUCCESS,
    DEFAULT_RETRY_COUNT,
    GATT_ADV_WAIT_TIMEOUT,
    GATT_FRESH_ADV_SECONDS,
    GATT_INPROGRESS_COOLDOWN,
    GATT_NOTIFY_TIMEOUT,
    GATT_OPTIONAL_ACK_TIMEOUT,
    GATT_POST_CONNECT_SETTLE,
    GATT_REDISCOVER_SETTLE,
    MEROSS_CHAR_NOTIFY,
    MEROSS_CHAR_WRITE,
    MEROSS_GATT_SERVICE,
    MODEL_TO_SUBDEV,
    TAG_ACK,
    MerossModel,
)
from ..parser import MerossAdvertisement
from ..protocol import (
    MerossFrameBuffer,
    build_heartbeat_frame,
    build_identify_frame,
    iter_tlvs,
    parse_ack_code,
    parse_ack_success,
    response_matches,
)
from . import DEVICE_LOGGER as _LOGGER

_LOG_SVC = "[SVC-DISCOVER]"
_LOG_SVC_FAIL = "[SVC-DISCOVER-FAIL]"
_LOG_NOTIFY = "[START-NOTIFY]"
_LOG_CACHE = "[CACHE]"
_LOG_TIMEOUT = "[超时----]"
_LOG_SETTLE = "[连接稳定]"
_LOG_CLEAR = "[清缓存]"
_LOG_REDISCOVER = "[补发现]"


def _short_repr(value: Any, limit: int = 400) -> str:
    text = repr(value)
    if len(text) > limit:
        return text[:limit] + "..."
    return text


def _uuid_key(value: object) -> str:
    return str(value).lower().replace("-", "")


def _char_matches(char: Any, expected: str) -> bool:
    return _uuid_key(getattr(char, "uuid", char)) == _uuid_key(expected)


class MerossBLEError(Exception):
    """Device-layer error."""


class MerossBLEDevice:
    """Base device updated from advertisements."""

    platforms: ClassVar[tuple[Platform, ...]] = ()

    def __init__(
        self,
        device: BLEDevice,
        model: MerossModel,
        retry_count: int = DEFAULT_RETRY_COUNT,
    ) -> None:
        self._device = device
        self.model = model
        self.retry_count = retry_count
        self._data: dict[str, Any] = {}
        self._last_adv: MerossAdvertisement | None = None
        self._msg_id = 0
        # Instantaneous report_reqId: accept each id once (rebroadcasts keep same id).
        # Do not clear on idle ads — firmware may briefly idle then rebroadcast the
        # same press, which previously caused duplicate HA events / "stuck" presses.
        self._last_accepted_req_id: int | None = None
        self._last_seen_req_id: int | None = None
        self._stale_event_logged_for: int | None = None
        # First event-carrying adv after process start is often a sticky
        # rebroadcast from before HA restarted — sync req_id, do not fire.
        self._event_req_id_bootstrapped = False
        self._hass: HomeAssistant | None = None
        self._connectable = True
        self._gatt_lock: asyncio.Lock | None = None
        self._wait_advertisement: Callable[[float], Awaitable[bool]] | None = None
        self._last_adv_monotonic: float | None = None
        # BlueZ RemoveDevice at most once per GATT operation (identify/history).
        self._bluez_remove_done = False

    def bind_runtime(
        self,
        hass: HomeAssistant,
        *,
        connectable: bool,
        gatt_lock: asyncio.Lock,
        wait_advertisement: Callable[[float], Awaitable[bool]],
    ) -> None:
        """Attach HA runtime helpers used for GATT (shared slot + adv window)."""
        self._hass = hass
        self._connectable = connectable
        self._gatt_lock = gatt_lock
        self._wait_advertisement = wait_advertisement

    @property
    def address(self) -> str:
        return self._device.address

    @property
    def name(self) -> str:
        return self._device.name or self.address

    @property
    def data(self) -> dict[str, Any]:
        return self._data

    @property
    def parsed_data(self) -> dict[str, Any]:
        return self._data

    @property
    def subdev_type(self) -> int:
        return MODEL_TO_SUBDEV.get(self.model, 0)

    def update_ble_device(self, device: BLEDevice) -> None:
        self._device = device

    def _async_refresh_ble_device(self) -> None:
        """Prefer the freshest connectable BLEDevice from HA's bluetooth cache."""
        if self._hass is None:
            return
        ble_device = bluetooth.async_ble_device_from_address(
            self._hass, self.address.upper(), self._connectable
        )
        if ble_device is not None:
            self._device = ble_device

    @staticmethod
    def _is_slot_or_inprogress_error(err: BaseException) -> bool:
        text = str(err)
        return (
            "InProgress" in text
            or "connection slot" in text.lower()
            or "out of connection slots" in text.lower()
        )

    def _log_ha_ble_cache(self, reason: str) -> None:
        """Dump HA bluetooth-manager cache and the BLEDevice about to be used."""
        device = self._device
        _LOGGER.debug(
            "%s %s %s using BLEDevice name=%r rssi=%s details=%s",
            self.address,
            _LOG_CACHE,
            reason,
            device.name,
            getattr(device, "rssi", None),
            _short_repr(getattr(device, "details", None)),
        )
        if self._hass is None:
            _LOGGER.debug(
                "%s %s HA manager unavailable (no hass; bind path)",
                self.address,
                _LOG_CACHE,
            )
            return
        for connectable in (True, False):
            info = bluetooth.async_last_service_info(
                self._hass, self.address, connectable=connectable
            )
            ble = bluetooth.async_ble_device_from_address(
                self._hass, self.address.upper(), connectable
            )
            if info is None:
                _LOGGER.debug(
                    "%s %s HA last_service_info connectable=%s empty ble_device=%s",
                    self.address,
                    _LOG_CACHE,
                    connectable,
                    _short_repr(ble),
                )
                continue
            age = time.monotonic() - info.time
            adv = info.advertisement
            service_data = {
                str(key): bytes(value).hex()
                for key, value in (adv.service_data or {}).items()
            }
            _LOGGER.debug(
                "%s %s HA last_service_info connectable=%s age=%.1fs "
                "name=%r rssi=%s adv_connectable=%s service_uuids=%s "
                "service_data=%s ble_device_name=%r",
                self.address,
                _LOG_CACHE,
                connectable,
                age,
                info.name,
                info.rssi,
                info.connectable,
                list(adv.service_uuids or []),
                service_data or "(none)",
                None if ble is None else ble.name,
            )

    def _log_gatt_discovery(self, client: BleakClientWithServiceCache) -> bool:
        """Log GATT services after connect; return True if Meross chars are present."""
        cached = getattr(client, "_cached_services", None)
        try:
            services = client.services
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "%s %s cannot read services cached=%s: %s",
                self.address,
                _LOG_SVC_FAIL,
                cached is not None,
                err,
            )
            return False
        if not services:
            _LOGGER.debug(
                "%s %s empty services (cache_hit=%s client=%s)",
                self.address,
                _LOG_SVC_FAIL,
                cached is not None,
                type(client).__name__,
            )
            return False

        has_service = False
        has_write = False
        has_notify = False
        chars: list[str] = []
        service_count = 0
        for service in services:
            service_count += 1
            if _uuid_key(service.uuid) == _uuid_key(MEROSS_GATT_SERVICE):
                has_service = True
            for char in service.characteristics:
                props = ",".join(char.properties)
                chars.append(f"{char.uuid}[{props}]")
                if _char_matches(char, MEROSS_CHAR_WRITE):
                    has_write = True
                if _char_matches(char, MEROSS_CHAR_NOTIFY):
                    has_notify = True

        _LOGGER.debug(
            "%s %s cache_hit=%s meross_svc=%s write=%s notify=%s "
            "service_count=%s chars=%s",
            self.address,
            _LOG_SVC,
            cached is not None,
            has_service,
            has_write,
            has_notify,
            service_count,
            chars,
        )
        if not has_service or not has_write or not has_notify:
            _LOGGER.debug(
                "%s %s missing meross_svc=%s write=%s notify=%s "
                "expected svc=%s write=%s notify=%s",
                self.address,
                _LOG_SVC_FAIL,
                has_service,
                has_write,
                has_notify,
                MEROSS_GATT_SERVICE,
                MEROSS_CHAR_WRITE,
                MEROSS_CHAR_NOTIFY,
            )
            return False
        return True

    async def _async_connect_and_settle(self) -> BleakClientWithServiceCache:
        """Connect once, then wait for BlueZ connection-param retune to settle."""
        self._async_refresh_ble_device()
        try:
            client = await establish_connection(
                BleakClientWithServiceCache,
                self._device,
                self.name,
                max_attempts=1,
            )
        except Exception as err:
            _LOGGER.debug(
                "%s %s establish_connection failed: %s",
                self.address,
                _LOG_SVC_FAIL,
                err,
            )
            raise
        _LOGGER.debug(
            "%s %s 连接成功，等待 %.1fs 再使用 GATT / 订阅 Notify",
            self.address,
            _LOG_SETTLE,
            GATT_POST_CONNECT_SETTLE,
        )
        await asyncio.sleep(GATT_POST_CONNECT_SETTLE)
        return client

    async def _async_rediscover_services(
        self, client: BleakClientWithServiceCache
    ) -> None:
        """Re-read GATT from BlueZ on the current connection (not RemoveDevice).

        Bleak returns the in-memory table if ``services`` is already set, so a
        plain ``get_services()`` is a no-op after an incomplete connect.
        """
        _LOGGER.debug(
            "%s %s 同连接重新拉取 GATT 服务（不 RemoveDevice）",
            self.address,
            _LOG_REDISCOVER,
        )
        await asyncio.sleep(GATT_REDISCOVER_SETTLE)
        backend: Any = getattr(client, "_backend", client)
        with contextlib.suppress(Exception):
            backend.services = None
        try:
            get_services = getattr(backend, "_get_services", None)
            if get_services is not None:
                await get_services(dangerous_use_bleak_cache=False)
            else:
                public_get = getattr(client, "get_services", None)
                if public_get is not None:
                    await public_get()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "%s %s get_services failed: %s",
                self.address,
                _LOG_REDISCOVER,
                err,
            )

    async def _async_meross_gatt_ready(
        self, client: BleakClientWithServiceCache
    ) -> bool:
        if self._log_gatt_discovery(client):
            return True
        await self._async_rediscover_services(client)
        return self._log_gatt_discovery(client)

    async def _async_clear_gatt_cache_and_reconnect(
        self,
        client: BleakClientWithServiceCache,
    ) -> BleakClientWithServiceCache:
        """Disconnect, best-effort BlueZ RemoveDevice, then reconnect once."""
        with contextlib.suppress(Exception):
            await client.disconnect()

        cleared = False
        try:
            cleared = await clear_cache(self.address)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "%s %s clear_cache raised (non-BlueZ or D-Bus): %s",
                self.address,
                _LOG_CLEAR,
                err,
            )

        # Advertisement heard before RemoveDevice still points at a dead path.
        self._last_adv_monotonic = None
        _LOGGER.debug(
            "%s %s 补发现仍不完整，已断开并 clear_cache=%s；"
            "等待新广告后再连一次（Linux/BlueZ 有效）",
            self.address,
            _LOG_CLEAR,
            cleared,
        )
        await asyncio.sleep(GATT_INPROGRESS_COOLDOWN)
        await self.async_wait_for_connect_window(reason="GATT cache recovery")
        self._async_refresh_ble_device()
        self._log_ha_ble_cache("after clear_cache, before GATT reconnect")
        return await self._async_connect_and_settle()

    async def _async_establish_connection(self) -> BleakClientWithServiceCache:
        self._log_ha_ble_cache("before GATT connect")
        client = await self._async_connect_and_settle()
        if await self._async_meross_gatt_ready(client):
            return client
        if not self._bluez_remove_done:
            client = await self._async_clear_gatt_cache_and_reconnect(client)
            self._bluez_remove_done = True
            if await self._async_meross_gatt_ready(client):
                return client
        raise MerossBLEError(
            f"{self.address} incomplete GATT after rediscover/"
            "clear_cache; skip start_notify"
        )

    async def _async_start_notify(
        self,
        client: BleakClientWithServiceCache,
        callback: Callable[[object, bytearray], None],
    ) -> None:
        _LOGGER.debug(
            "%s %s subscribing char=%s",
            self.address,
            _LOG_NOTIFY,
            MEROSS_CHAR_NOTIFY,
        )
        try:
            await client.start_notify(MEROSS_CHAR_NOTIFY, callback)
        except Exception as err:
            _LOGGER.debug(
                "%s %s FAIL char=%s: %s",
                self.address,
                _LOG_NOTIFY,
                MEROSS_CHAR_NOTIFY,
                err,
            )
            raise
        _LOGGER.debug(
            "%s %s OK char=%s",
            self.address,
            _LOG_NOTIFY,
            MEROSS_CHAR_NOTIFY,
        )

    def _last_service_info(self) -> bluetooth.BluetoothServiceInfoBleak | None:
        """从HA缓存取最近的可连接广播，未绑定HA或无缓存时返回None。"""
        if self._hass is None:
            return None
        return bluetooth.async_last_service_info(
            self._hass, self.address, connectable=True
        )

    def _adv_is_fresh(self) -> bool:
        info = self._last_service_info()
        if info is not None:
            return (time.monotonic() - info.time) <= GATT_FRESH_ADV_SECONDS
        if self._last_adv_monotonic is None:
            return False
        return (time.monotonic() - self._last_adv_monotonic) <= GATT_FRESH_ADV_SECONDS

    async def async_wait_for_connect_window(
        self,
        *,
        reason: str,
        require_new: bool = False,
        timeout: float = GATT_ADV_WAIT_TIMEOUT,
    ) -> bool:
        """Wait for a live advertisement; macOS cache is not a connect window."""
        if self._wait_advertisement is None:
            return True
        if not require_new and self._adv_is_fresh():
            _LOGGER.debug(
                "%s: %s — heard advertisement ≤%.0fs ago, connecting",
                self.address,
                reason,
                GATT_FRESH_ADV_SECONDS,
            )
            return True
        _LOGGER.debug(
            "%s: %s — waiting up to %.0fs for next advertisement",
            self.address,
            reason,
            timeout,
        )
        if await self._wait_advertisement(timeout):
            return True
        _LOGGER.debug(
            "%s: %s — no advertisement within %.0fs; skipping this operation",
            self.address,
            reason,
            timeout,
        )
        return False

    async def _async_prepare_gatt_attempt(
        self,
        attempt: int,
        *,
        require_new: bool = False,
        wait_timeout: float = GATT_ADV_WAIT_TIMEOUT,
    ) -> None:
        """Connect immediately first; after a failure wait for a live advertisement."""
        if attempt > 1:
            await self.async_wait_for_connect_window(
                reason=f"GATT retry {attempt}/{self.retry_count}",
                require_new=require_new,
                timeout=wait_timeout,
            )
        self._async_refresh_ble_device()

    def advertisement_changed(self, adv: MerossAdvertisement) -> bool:
        if self._last_adv is None:
            return True
        ignore = {"rssi", "address", "product_data"}
        old = {k: v for k, v in self._last_adv.data.items() if k not in ignore}
        new = {k: v for k, v in adv.data.items() if k not in ignore}
        # Events are handled via update_from_advertisement return value; do not
        # treat sticky/rebroadcast presses as a data change by themselves.
        return old != new

    def update_from_advertisement(
        self, adv: MerossAdvertisement
    ) -> list[tuple[int, int]]:
        """Apply ad state; return new (non-duplicate) instantaneous events."""
        self._device = adv.device
        self._last_adv = adv
        self._last_adv_monotonic = time.monotonic()
        if "status" in adv.data or "alarm_status" in adv.data:
            self._data.update(adv.data)
        self._data["rssi"] = adv.rssi

        if not adv.events:
            return []

        if not self._event_req_id_bootstrapped:
            self._event_req_id_bootstrapped = True
            req_id, event_code = adv.events[0]
            self._last_accepted_req_id = req_id
            self._last_seen_req_id = req_id
            self._log_bootstrap(req_id, event_code)
            return []

        new_events: list[tuple[int, int]] = []
        for req_id, event_code in adv.events:
            prev_seen = self._last_seen_req_id
            if prev_seen is not None:
                seen_gap = (req_id - prev_seen) & 0xFF
                if 1 < seen_gap <= 128:
                    # Firmware may advance req_id for local-only long-press UI
                    # without HA needing those ads; gaps are not hard errors.
                    _LOGGER.debug(
                        "%s: BLE req_id jumped %s → %s (gap=%s); "
                        "intermediate ads not seen (ok if local-only events)",
                        self.address,
                        prev_seen,
                        req_id,
                        seen_gap - 1,
                    )
            self._last_seen_req_id = req_id

            if self._accept_event(req_id, event_code):
                self._last_accepted_req_id = req_id
                self._stale_event_logged_for = None
                new_events.append((req_id, event_code))
        return new_events

    def _log_bootstrap(self, req_id: int, event_code: int) -> None:
        _LOGGER.debug(
            "%s: bootstrap event req_id=%s event=%#x — ignore sticky "
            "press from before HA start; wait for newer req_id",
            self.address,
            req_id,
            event_code,
        )

    def _accept_event(self, req_id: int, event_code: int) -> bool:
        if not self._event_is_new(req_id, event_code):
            return False
        _LOGGER.debug(
            "%s: ACCEPT event req_id=%s event=%#x logical=%s",
            self.address,
            req_id,
            event_code,
            None,
        )
        return True

    def _event_is_new(self, req_id: int, event_code: int) -> bool:
        if self._last_accepted_req_id is None:
            return True
        # The 8-bit counter wraps. Zero is a repeat and gaps over 128 are stale.
        gap = (req_id - self._last_accepted_req_id) & 0xFF
        if 0 < gap <= 128:
            return True
        if gap == 0:
            if self._stale_event_logged_for == req_id:
                return False
            self._stale_event_logged_for = req_id
        self._log_rejected_event(req_id, event_code, gap)
        return False

    def _log_rejected_event(self, req_id: int, event_code: int, gap: int) -> None:
        if gap == 0:
            _LOGGER.debug(
                "%s: sticky/rebroadcast req_id=%s event=%#x "
                "— ignoring until req_id advances",
                self.address,
                req_id,
                event_code,
            )

    def poll_needed(self, seconds_since_last_poll: float | None) -> bool:
        return False

    async def update(self) -> None:
        return None

    def _next_msg_id(self) -> int:
        self._msg_id = (self._msg_id + 1) & 0xFF
        if self._msg_id == 0:
            self._msg_id = 1
        return self._msg_id

    async def async_send_heartbeat(self) -> bool:
        """Send GATT heartbeat to wake firmware and refresh advertisements."""
        frame = build_heartbeat_frame(self.subdev_type, self._next_msg_id())
        _LOGGER.debug(
            "%s: heartbeat GATT write starting frame=%s",
            self.address,
            frame.hex(),
        )
        raw = await self._request_raw(frame)
        if not raw:
            _LOGGER.debug("%s: heartbeat write done (no notify ACK)", self.address)
            return True
        ok = parse_ack_success(raw)
        _LOGGER.debug(
            "%s: heartbeat write done ack_ok=%s notify=%s",
            self.address,
            ok,
            raw.hex(),
        )
        return ok

    async def identify(self) -> bool:
        """Send Identify (beep/flash) over GATT."""
        if self.model is not MerossModel.MS120:
            await self.async_wait_for_connect_window(reason="Identify")
        frame = build_identify_frame(self.subdev_type, self._next_msg_id())
        _LOGGER.debug(
            "%s: Identify GATT write starting frame=%s",
            self.address,
            frame.hex(),
        )
        raw = await self._request_raw(frame)
        # 未收到业务ACK不能确认执行成功；上层按钮/添加向导据此提示重试。
        if not raw:
            _LOGGER.debug("%s: Identify write done (no notify ACK)", self.address)
            return False
        ok = parse_ack_success(raw)
        _LOGGER.debug(
            "%s: Identify write done ack_ok=%s notify=%s",
            self.address,
            ok,
            raw.hex(),
        )
        return ok

    def _can_send_frame(self, frame: bytes) -> bool:
        """Check model-specific preconditions after acquiring the connection."""
        return True

    async def _request_raw(
        self,
        frame: bytes,
        *,
        response_tag: int = TAG_ACK,
        readback_frame: bytes | None = None,
        retry_wait_for_new_advertisement: bool | None = None,
        retry_advertisement_timeout: float = GATT_ADV_WAIT_TIMEOUT,
    ) -> bytes:
        self._bluez_remove_done = False
        last_error: Exception | None = None
        for attempt in range(1, self.retry_count + 1):
            try:
                await self._async_prepare_gatt_attempt(
                    attempt,
                    require_new=(
                        self.model is MerossModel.MS120
                        if retry_wait_for_new_advertisement is None
                        else retry_wait_for_new_advertisement
                    ),
                    wait_timeout=retry_advertisement_timeout,
                )
                if self._gatt_lock is not None:
                    async with self._gatt_lock:
                        return await self._execute_once(
                            frame,
                            response_tag=response_tag,
                            readback_frame=readback_frame,
                        )
                return await self._execute_once(
                    frame, response_tag=response_tag, readback_frame=readback_frame
                )
            except Exception as err:  # noqa: BLE001
                last_error = err
                log = _LOGGER.warning if attempt == self.retry_count else _LOGGER.debug
                log(
                    "%s frame failed (%s/%s): %s",
                    self.address,
                    attempt,
                    self.retry_count,
                    err,
                )
                if self._is_slot_or_inprogress_error(err):
                    await asyncio.sleep(GATT_INPROGRESS_COOLDOWN)
        if last_error:
            raise MerossBLEError(str(last_error)) from last_error
        return b""

    async def _execute_once(
        self,
        frame: bytes,
        *,
        response_tag: int = TAG_ACK,
        readback_frame: bytes | None = None,
    ) -> bytes:
        client = await self._async_establish_connection()
        notify = asyncio.Event()
        payload_box: dict[str, bytes] = {}
        frames = MerossFrameBuffer()
        expected_frame = frame
        expected_tag = TAG_ACK if readback_frame is not None else response_tag

        def _on_notify(_handle: object, data: bytearray) -> None:
            for response in frames.feed(data):
                if notify.is_set() or not response_matches(
                    response, expected_frame[2], expected_frame[6]
                ):
                    continue
                ack = parse_ack_code(response)
                if expected_tag == TAG_ACK:
                    accepted = ack is not None
                else:
                    accepted = ack not in (None, ACK_SUCCESS) or any(
                        tag == expected_tag for tag, _ in iter_tlvs(response)
                    )
                if accepted:
                    payload_box["data"] = response
                    notify.set()

        try:
            await self._async_start_notify(client, _on_notify)
            if readback_frame is None:
                if not self._can_send_frame(frame):
                    return b""
                return await self._exchange(client, notify, payload_box, frame)
            raw = await self._exchange(
                client,
                notify,
                payload_box,
                frame,
                timeout=GATT_OPTIONAL_ACK_TIMEOUT,
            )
            if raw and not parse_ack_success(raw):
                return raw
            if not raw:
                _LOGGER.debug(
                    "%s: No write ACK; querying the setting on the same connection",
                    self.address,
                )
            expected_frame = readback_frame
            expected_tag = response_tag
            return await self._exchange(client, notify, payload_box, expected_frame)
        finally:
            with contextlib.suppress(Exception):
                await client.stop_notify(MEROSS_CHAR_NOTIFY)
            with contextlib.suppress(Exception):
                await client.disconnect()

    async def _exchange(
        self,
        client: BleakClientWithServiceCache,
        notify: asyncio.Event,
        payload_box: dict[str, bytes],
        frame: bytes,
        *,
        write_with_response: bool = True,
        timeout: float = GATT_NOTIFY_TIMEOUT,
    ) -> bytes:
        notify.clear()
        payload_box.pop("data", None)
        _LOGGER.debug(
            "%s %s 等待Notify应答 timeout=%.1fs frame=%s",
            self.address,
            _LOG_TIMEOUT,
            timeout,
            frame.hex(),
        )
        await client.write_gatt_char(
            MEROSS_CHAR_WRITE, frame, response=write_with_response
        )
        try:
            async with asyncio.timeout(timeout):
                await notify.wait()
        except TimeoutError:
            _LOGGER.debug(
                "%s %s Notify应答超时 timeout=%.1fs frame=%s",
                self.address,
                _LOG_TIMEOUT,
                timeout,
                frame.hex(),
            )
            return b""
        _LOGGER.debug(
            "%s %s Notify应答成功 timeout=%.1fs",
            self.address,
            _LOG_TIMEOUT,
            timeout,
        )
        return payload_box.get("data", b"")
