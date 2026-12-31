"""Meross HA BLE frame helpers (ble_ha.md section 3 + tem_hum_query.md)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum

from .const import (
    ACK_SUCCESS,
    BUZZER_SOUND_MASK,
    BUZZER_SOUNDS_BY_MODEL,
    FRAME_HEAD,
    FRAME_TAIL,
    HISTORY_RECORD_LEN,
    SPECIAL_HEARTBEAT,
    SPECIAL_IDENTIFY,
    TAG_ACK,
    TAG_ALARM_CONTROL,
    TAG_BUTTON_SETTINGS,
    TAG_BUZZER,
    TAG_DISPLAY_TEMPERATURE_UNIT,
    TAG_HISTORY_DELETE,
    TAG_HUMI_HISTORY_COUNT,
    TAG_HUMI_HISTORY_DATA,
    TAG_MS420_SENSITIVITY,
    TAG_PRIVATE_SETTINGS,
    TAG_QUERY,
    TAG_SPECIAL,
    TAG_SUB_PROTOCOL,
    TAG_TEMP_HISTORY_COUNT,
    TAG_TEMP_HISTORY_DATA,
    TRIGGER_SRC_HA_BLE,
    AlarmMuteDuration,
    DisplayParameter,
    DisplayTemperatureUnit,
    MerossModel,
    MS420Sensitivity,
)


@dataclass(slots=True, frozen=True)
class HistorySample:
    """One local history sample from MS120."""

    index: int
    timestamp: datetime
    value: float


def crc16_ccitt_false(data: bytes) -> int:
    """CRC-16/CCITT-FALSE: poly=0x1021, init=0xFFFF, xorout=0."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def build_tlv(tag: int, value: bytes) -> bytes:
    """Build one TLV: [tag:1][length:2 BE][value]."""
    return bytes([tag]) + len(value).to_bytes(2, "big") + value


def build_meross_frame(subdev_type: int, msg_id: int, tlvs: bytes) -> bytes:
    """Build a full Meross request/response frame."""
    inner = bytes([TRIGGER_SRC_HA_BLE, msg_id & 0xFF]) + tlvs
    payload_len = len(inner)
    body = (
        FRAME_HEAD
        + bytes([subdev_type & 0xFF])
        + payload_len.to_bytes(2, "big")
        + inner
    )
    crc = crc16_ccitt_false(inner)
    return body + crc.to_bytes(2, "big") + FRAME_TAIL


def build_identify_frame(subdev_type: int, msg_id: int = 1) -> bytes:
    """HA -> device Identify (TAG_SPECIAL, 0x05)."""
    tlv = build_tlv(TAG_SPECIAL, bytes([SPECIAL_IDENTIFY]))
    return build_meross_frame(subdev_type, msg_id, tlv)


def build_heartbeat_frame(subdev_type: int, msg_id: int = 1) -> bytes:
    """HA -> device Heartbeat (TAG_SPECIAL, 0x06)."""
    tlv = build_tlv(TAG_SPECIAL, bytes([SPECIAL_HEARTBEAT]))
    return build_meross_frame(subdev_type, msg_id, tlv)


def build_display_temperature_unit_query(subdev_type: int, msg_id: int) -> bytes:
    """Query the device screen temperature unit."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_QUERY, bytes([TAG_DISPLAY_TEMPERATURE_UNIT]))
    )


def build_display_temperature_unit_write(
    subdev_type: int, msg_id: int, unit: DisplayTemperatureUnit
) -> bytes:
    """Set the device screen temperature unit."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_DISPLAY_TEMPERATURE_UNIT, bytes([unit]))
    )


def build_alarm_mute_frame(subdev_type: int, msg_id: int) -> bytes:
    """Request silence. The device decides whether and for how long to mute."""
    controls = bytes([0x82, 0x02])
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_ALARM_CONTROL, controls)
    )


def build_mute_duration_query(subdev_type: int, msg_id: int) -> bytes:
    """Read the mute duration shared by the app and physical button."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_QUERY, bytes([TAG_BUTTON_SETTINGS]))
    )


def build_mute_duration_write(
    subdev_type: int, msg_id: int, duration: AlarmMuteDuration
) -> bytes:
    """Set only function 0, leaving button enablement unchanged."""
    fields = bytes([0x00, AlarmMuteDuration(duration)])
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_BUTTON_SETTINGS, fields)
    )


def parse_mute_duration(payload: bytes) -> AlarmMuteDuration | None:
    """Require a complete, unambiguous duration from the firmware."""
    minutes = None
    for tag, data in iter_tlvs(payload):
        if tag != TAG_BUTTON_SETTINGS:
            continue
        if len(data) % 2:
            return None
        for key, value in zip(data[::2], data[1::2], strict=True):
            if key == 0:
                if minutes is not None:
                    return None
                minutes = value
    return AlarmMuteDuration(minutes) if minutes in AlarmMuteDuration else None


def _valid_buzzer_sound(value: int, model: MerossModel) -> bool:
    return (value & BUZZER_SOUND_MASK) in BUZZER_SOUNDS_BY_MODEL[model]


def build_buzzer_query(subdev_type: int, msg_id: int) -> bytes:
    """Query the MS120 alarm sound setting."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_QUERY, bytes([TAG_BUZZER]))
    )


def build_buzzer_write(subdev_type: int, msg_id: int, value: int) -> bytes:
    """Set the MS120 alarm sound byte."""
    if not _valid_buzzer_sound(value, MerossModel.MS120):
        raise ValueError(f"Invalid MS120 buzzer value: {value:#x}")
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_BUZZER, bytes([value]))
    )


def build_display_parameter_query(subdev_type: int, msg_id: int) -> bytes:
    """Query the measurement shown on the MS120 device screen."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_QUERY, bytes([TAG_PRIVATE_SETTINGS]))
    )


def build_display_parameter_write(
    subdev_type: int, msg_id: int, parameter: DisplayParameter
) -> bytes:
    """Set the MS120 screen display parameter (private function 0)."""
    return build_meross_frame(
        subdev_type,
        msg_id,
        build_tlv(TAG_PRIVATE_SETTINGS, bytes([0x00, parameter])),
    )


def build_history_count_frame(subdev_type: int, tag: int, msg_id: int = 1) -> bytes:
    """Query history count (0x46 temperature / 0x48 humidity)."""
    return build_meross_frame(subdev_type, msg_id, build_tlv(tag, b""))


def build_history_data_frame(
    subdev_type: int,
    tag: int,
    start_idx: int,
    end_idx: int,
    msg_id: int = 1,
) -> bytes:
    """Query history page (0x47 temperature / 0x49 humidity), max 50 records."""
    value = start_idx.to_bytes(2, "big") + end_idx.to_bytes(2, "big")
    return build_meross_frame(subdev_type, msg_id, build_tlv(tag, value))


def build_history_delete_frame(
    subdev_type: int, history_tag: int, msg_id: int = 1
) -> bytes:
    """Delete history for tag 0x47 (temp) or 0x49 (humidity)."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_HISTORY_DELETE, bytes([history_tag]))
    )


def iter_tlvs(payload: bytes) -> list[tuple[int, bytes]]:
    """Parse TLVs from a full Meross frame body (excluding CRC/tail)."""
    if len(payload) < 11 or payload[:2] != FRAME_HEAD or payload[-2:] != FRAME_TAIL:
        return []
    results: list[tuple[int, bytes]] = []
    idx = 7
    end = len(payload) - 4
    while idx + 3 <= end:
        tag = payload[idx]
        length = int.from_bytes(payload[idx + 1 : idx + 3], "big")
        if idx + 3 + length > end:
            break
        value = payload[idx + 3 : idx + 3 + length]
        results.append((tag, value))
        idx += 3 + length
    return results


def parse_ack_code(payload: bytes) -> int | None:
    """读取ACK错误码；兼容旧固件1字节及文档规定的2字节大端编码。"""
    for tag, value in iter_tlvs(payload):
        if tag == TAG_ACK and len(value) in (1, 2):
            return int.from_bytes(value, "big")
    return None


def parse_ack_success(payload: bytes) -> bool:
    """只有明确收到成功码才返回True；空响应、非法长度均不算成功。"""
    return parse_ack_code(payload) == ACK_SUCCESS


def parse_display_temperature_unit(payload: bytes) -> DisplayTemperatureUnit | None:
    """Decode a valid device screen temperature unit."""
    for tag, value in iter_tlvs(payload):
        if (
            tag == TAG_DISPLAY_TEMPERATURE_UNIT
            and len(value) == 1
            and value[0] in DisplayTemperatureUnit
        ):
            return DisplayTemperatureUnit(value[0])
    return None


def parse_buzzer(payload: bytes) -> int | None:
    """Decode the one-byte MS120 alarm sound setting."""
    for tag, value in iter_tlvs(payload):
        if tag == TAG_BUZZER and len(value) == 1:
            if not _valid_buzzer_sound(value[0], MerossModel.MS120):
                return None
            return value[0]
    return None


def build_ms420_sensitivity_query(subdev_type: int, msg_id: int) -> bytes:
    """Query the MS420 rain and drip sensitivity."""
    return build_meross_frame(
        subdev_type,
        msg_id,
        build_tlv(TAG_QUERY, bytes([TAG_MS420_SENSITIVITY])),
    )


def build_ms420_sensitivity_write(
    subdev_type: int, msg_id: int, sensitivity: MS420Sensitivity
) -> bytes:
    """Set the MS420 rain and drip sensitivity."""
    return build_meross_frame(
        subdev_type,
        msg_id,
        build_tlv(TAG_MS420_SENSITIVITY, bytes([sensitivity])),
    )


def parse_ms420_sensitivity(payload: bytes) -> MS420Sensitivity | None:
    """Decode a valid MS420 rain and drip sensitivity response."""
    for tag, value in iter_tlvs(payload):
        if tag == TAG_MS420_SENSITIVITY and len(value) == 1:
            try:
                return MS420Sensitivity(value[0])
            except ValueError:
                return None
    return None


def build_ms420_alarm_query(subdev_type: int, msg_id: int) -> bytes:
    """Query all MS420 alarm settings, including delays and sound."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_QUERY, bytes([TAG_ALARM_CONTROL]))
    )


class MS420AlarmMode(IntEnum):
    """Trigger condition for one MS420 sensor."""

    OFF = 0
    DETECTED = 1
    NOT_DETECTED = 2


@dataclass(frozen=True, slots=True)
class MS420BasicAlarms:
    """MS420 function 2 packs three conditions and two reserved bits."""

    rain: MS420AlarmMode
    water_leak: MS420AlarmMode
    freeze: MS420AlarmMode
    reserved: int

    @property
    def value(self) -> int:
        return self.reserved | self.rain | (self.water_leak << 2) | (self.freeze << 4)


MS420CustomAlarm = MS420BasicAlarms


def build_ms420_basic_alarms_write(
    subdev_type: int, msg_id: int, alarms: MS420BasicAlarms
) -> bytes:
    """Write just the basic alarm conditions."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_ALARM_CONTROL, bytes([2, alarms.value]))
    )


def parse_ms420_basic_alarms(payload: bytes) -> MS420BasicAlarms | None:
    """Reject missing, ambiguous or unsupported sensor modes."""
    value = _ms420_alarm_function(payload, 2)
    if value is None:
        return None
    try:
        return MS420BasicAlarms(
            rain=MS420AlarmMode(value & 3),
            water_leak=MS420AlarmMode((value >> 2) & 3),
            freeze=MS420AlarmMode((value >> 4) & 3),
            reserved=value & 0xC0,
        )
    except ValueError:
        return None


def build_ms420_custom_alarm_write(
    subdev_type: int, msg_id: int, function: int, alarm: MS420CustomAlarm
) -> bytes:
    """Write one MS420 custom alarm condition bitmap (functions 5 to 7)."""
    if function not in (5, 6, 7):
        raise ValueError(f"Invalid MS420 custom alarm function: {function}")
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_ALARM_CONTROL, bytes([function, alarm.value]))
    )


def parse_ms420_custom_alarm(
    payload: bytes, function: int
) -> MS420CustomAlarm | None:
    """Decode one MS420 custom alarm condition bitmap."""
    if function not in (5, 6, 7):
        return None
    value = _ms420_alarm_function(payload, function)
    if value is None:
        return None
    try:
        return MS420CustomAlarm(
            rain=MS420AlarmMode(value & 3),
            water_leak=MS420AlarmMode((value >> 2) & 3),
            freeze=MS420AlarmMode((value >> 4) & 3),
            reserved=value & 0xC0,
        )
    except ValueError:
        return None


def build_ms420_detection_delay_write(
    subdev_type: int, msg_id: int, function: int, value: int
) -> bytes:
    """Set one MS420 alarm detection delay in seconds."""
    if function not in (0, 1) or not 0 <= value <= 60:
        raise ValueError(
            f"Invalid MS420 detection delay: function={function}, value={value}"
        )
    return build_meross_frame(
        subdev_type,
        msg_id,
        build_tlv(TAG_ALARM_CONTROL, bytes([function, value])),
    )


def parse_ms420_detection_delays(payload: bytes) -> tuple[int, int] | None:
    """Decode both MS420 detection delays from a 0x27 function/value list."""
    values: dict[int, int] = {}
    for tag, data in iter_tlvs(payload):
        if tag != TAG_ALARM_CONTROL or len(data) % 2:
            continue
        for function, value in zip(data[::2], data[1::2], strict=True):
            if function in (0, 1):
                if function in values or value > 60:
                    return None
                values[function] = value
    if 0 not in values or 1 not in values:
        return None
    return values[0], values[1]


def build_ms420_buzzer_write(subdev_type: int, msg_id: int, value: int) -> bytes:
    """Set MS420 alarm sound function 3."""
    if not _valid_buzzer_sound(value, MerossModel.MS420):
        raise ValueError(f"Invalid MS420 buzzer value: {value:#x}")
    return build_meross_frame(
        subdev_type,
        msg_id,
        build_tlv(TAG_ALARM_CONTROL, bytes([0x03, value])),
    )


def _ms420_alarm_function(payload: bytes, key: int) -> int | None:
    """Extract a single unambiguous value from the 0x27 function list."""
    found: int | None = None
    for tag, data in iter_tlvs(payload):
        if tag != TAG_ALARM_CONTROL:
            continue
        if len(data) % 2:
            return None
        for function, value in zip(data[::2], data[1::2], strict=True):
            if function == key:
                if found is not None:
                    return None
                found = value
    return found


def parse_ms420_buzzer(payload: bytes) -> int | None:
    """Decode the MS420 alarm sound byte from a 0x27 function/value list."""
    found = _ms420_alarm_function(payload, 3)
    if found is None:
        return None
    if not _valid_buzzer_sound(found, MerossModel.MS420):
        return None
    return found


def parse_display_parameter(payload: bytes) -> DisplayParameter | None:
    """Decode the MS120 screen display parameter (private function 0)."""
    for tag, value in iter_tlvs(payload):
        if tag != TAG_PRIVATE_SETTINGS or len(value) < 2:
            continue
        for offset in range(0, len(value) - 1, 2):
            if value[offset] != 0x00:
                continue
            try:
                return DisplayParameter(value[offset + 1])
            except ValueError:
                continue
    return None


def build_subtag(subtag: int, value: bytes) -> bytes:
    """Build one F7 subtag: [subtag:2][length:2][value]."""
    return subtag.to_bytes(2, "big") + len(value).to_bytes(2, "big") + value


def build_subprotocol_query(subdev_type: int, msg_id: int) -> bytes:
    """Query the device's F7 settings, including calibration and alarms."""
    return build_meross_frame(
        subdev_type, msg_id, build_tlv(TAG_QUERY, bytes([TAG_SUB_PROTOCOL]))
    )


def build_calibration_write(
    subdev_type: int, msg_id: int, subtag: int, value: float, scale: float
) -> bytes:
    """Set a signed MS120 calibration offset."""
    raw = round(value * scale)
    return build_meross_frame(
        subdev_type,
        msg_id,
        build_tlv(
            TAG_SUB_PROTOCOL,
            build_subtag(subtag, raw.to_bytes(2, "big", signed=True)),
        ),
    )


def parse_subtags(payload: bytes) -> list[tuple[int, bytes]]:
    """Decode complete F7 records, rejecting truncated settings."""
    records = []
    for tag, value in iter_tlvs(payload):
        if tag != TAG_SUB_PROTOCOL:
            continue
        offset = 0
        while offset < len(value):
            if offset + 4 > len(value):
                raise ValueError("Truncated F7 subtag header")
            subtag = int.from_bytes(value[offset : offset + 2], "big")
            length = int.from_bytes(value[offset + 2 : offset + 4], "big")
            offset += 4
            if offset + length > len(value):
                raise ValueError("Truncated F7 subtag value")
            records.append((subtag, value[offset : offset + length]))
            offset += length
    return records


def parse_calibration(
    payload: bytes, expected_subtag: int, scale: float
) -> float | None:
    """Read one signed calibration value from an F7 response."""
    try:
        records = parse_subtags(payload)
    except ValueError:
        return None
    for subtag, subvalue in records:
        if subtag == expected_subtag and len(subvalue) == 2:
            return int.from_bytes(subvalue, "big", signed=True) / scale
    return None


def response_matches(payload: bytes, subdev_type: int, msg_id: int) -> bool:
    """校验完整响应的帧长度、CRC、设备类型及消息号，过滤无关Notify。"""
    if len(payload) < 11 or payload[:2] != FRAME_HEAD or payload[-2:] != FRAME_TAIL:
        return False
    if len(payload) != int.from_bytes(payload[3:5], "big") + 9:
        return False
    if payload[2] != subdev_type or payload[6] != msg_id:
        return False
    if crc16_ccitt_false(payload[5:-4]) != int.from_bytes(payload[-4:-2], "big"):
        return False
    # 不接受被截断的TLV，即使它前面的某项恰好是成功ACK。
    offset = 7
    end = len(payload) - 4
    while offset + 3 <= end:
        offset += 3 + int.from_bytes(payload[offset + 1 : offset + 3], "big")
    return offset == end


class MerossFrameBuffer:
    """拼接GATT分片并拆出完整帧；每条连接使用独立实例。"""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def feed(self, data: bytes | bytearray) -> list[bytes]:
        """一次Notify可能是半帧或多帧；保留未收完的部分供下次拼接。"""
        self._buffer.extend(data)
        frames: list[bytes] = []
        while self._buffer:
            start = self._buffer.find(FRAME_HEAD)
            if start < 0:
                self._buffer[:] = self._buffer[-1:] if self._buffer[-1] == 0x55 else b""
                break
            del self._buffer[:start]
            if len(self._buffer) < 5:
                break
            size = int.from_bytes(self._buffer[3:5], "big") + 9
            if size < 11:
                del self._buffer[0]
                continue
            if len(self._buffer) < size:
                break
            frame = bytes(self._buffer[:size])
            if frame[-2:] != FRAME_TAIL:
                del self._buffer[0]
                continue
            del self._buffer[:size]
            frames.append(frame)
        return frames


def parse_history_count(payload: bytes, expected_tag: int) -> int | None:
    """Parse his_num (uint16 BE) from count response."""
    for tag, value in iter_tlvs(payload):
        if tag == expected_tag and len(value) >= 2:
            return int.from_bytes(value[0:2], "big")
    return None


def parse_history_samples(
    payload: bytes, expected_tag: int, *, scale: float
) -> list[HistorySample]:
    """Parse history data TLV into samples.

    Temperature history: int16 BE / 100.
    Humidity history: int16 BE / 10.
    Timestamp: Unix seconds UTC, big-endian.
    """
    samples: list[HistorySample] = []
    for tag, value in iter_tlvs(payload):
        if tag != expected_tag:
            continue
        if len(value) % HISTORY_RECORD_LEN != 0:
            continue
        for offset in range(0, len(value), HISTORY_RECORD_LEN):
            chunk = value[offset : offset + HISTORY_RECORD_LEN]
            index = int.from_bytes(chunk[0:2], "big")
            ts = int.from_bytes(chunk[2:6], "big")
            raw = int.from_bytes(chunk[6:8], "big", signed=True)
            samples.append(
                HistorySample(
                    index=index,
                    timestamp=datetime.fromtimestamp(ts, tz=UTC),
                    value=round(raw / scale, 2 if scale == 100 else 1),
                )
            )
    return samples


def build_temp_history_count_frame(subdev_type: int, msg_id: int = 1) -> bytes:
    return build_history_count_frame(subdev_type, TAG_TEMP_HISTORY_COUNT, msg_id)


def build_temp_history_data_frame(
    subdev_type: int, start_idx: int, end_idx: int, msg_id: int = 1
) -> bytes:
    return build_history_data_frame(
        subdev_type, TAG_TEMP_HISTORY_DATA, start_idx, end_idx, msg_id
    )


def build_humi_history_count_frame(subdev_type: int, msg_id: int = 1) -> bytes:
    return build_history_count_frame(subdev_type, TAG_HUMI_HISTORY_COUNT, msg_id)


def build_humi_history_data_frame(
    subdev_type: int, start_idx: int, end_idx: int, msg_id: int = 1
) -> bytes:
    return build_history_data_frame(
        subdev_type, TAG_HUMI_HISTORY_DATA, start_idx, end_idx, msg_id
    )
