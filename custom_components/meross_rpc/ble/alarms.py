"""MS120 alarm settings carried in the common F7 subprotocol."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from struct import Struct

from .const import TAG_SUB_PROTOCOL
from .protocol import build_meross_frame, build_subtag, build_tlv, parse_subtags

_ENABLED = 0x80
_SEGMENT = Struct(">Bhh")


class AlarmType(IntEnum):
    """Alarm subtags."""

    RANGE = 0x0001
    CHANGE = 0x0002


class Measurement(IntEnum):
    """Measurement IDs in both alarm formats."""

    HUMIDITY = 0
    TEMPERATURE = 1
    ABSOLUTE_HUMIDITY = 2
    DEW_POINT = 3
    VPD = 4

    @property
    def scale(self) -> int:
        return 100 if self is Measurement.TEMPERATURE else 10


def set_enabled(flags: int, enabled: bool) -> int:
    """Preserve the firmware's other control bits."""
    return flags | _ENABLED if enabled else flags & ~_ENABLED


@dataclass(frozen=True, slots=True)
class Segment:
    """One interval that triggers an alarm, in wire units."""

    flags: int
    lower: int
    upper: int

    @property
    def enabled(self) -> bool:
        return bool(self.flags & _ENABLED)


@dataclass(frozen=True, slots=True)
class AlarmRule:
    """One measurement's range or change rule, in wire units."""

    kind: AlarmType
    measurement: Measurement
    flags: int
    seconds: int
    segments: tuple[Segment, ...] = ()
    threshold: int = 0

    @property
    def enabled(self) -> bool:
        return bool(self.flags & _ENABLED)

    def encode(self) -> bytes:
        """Encode one complete subtag including its length."""
        data = bytes([self.flags, self.seconds, self.measurement])
        if self.kind is AlarmType.RANGE:
            data += bytes([len(self.segments)]) + b"".join(
                _SEGMENT.pack(item.flags, item.lower, item.upper)
                for item in self.segments
            )
        else:
            data += self.threshold.to_bytes(2, "big")
        return build_subtag(self.kind, data)


def build_alarm_write(subdev_type: int, msg_id: int, rules: list[AlarmRule]) -> bytes:
    """Submit only changed conditions in one F7 request."""
    data = b"".join(rule.encode() for rule in rules)
    return build_meross_frame(subdev_type, msg_id, build_tlv(TAG_SUB_PROTOCOL, data))


def parse_alarm_rules(payload: bytes) -> list[AlarmRule]:
    """Return editable rules only when their layouts are unambiguous."""
    rules: dict[tuple[AlarmType, Measurement | None], AlarmRule] = {}
    for tag, data in parse_subtags(payload):
        if tag not in AlarmType:
            continue
        if len(data) < 4:
            raise ValueError("Truncated alarm rule")
        flags, seconds, metric = data[:3]
        if metric not in Measurement:
            raise ValueError("Unknown alarm measurement")
        kind, measurement = AlarmType(tag), Measurement(metric)
        key = (kind, measurement if kind is AlarmType.RANGE else None)
        if key in rules:
            raise ValueError("Duplicate alarm rule")
        if kind is AlarmType.RANGE:
            if len(data) != 4 + data[3] * _SEGMENT.size:
                raise ValueError("Incorrect alarm segment count")
            segments = tuple(
                Segment(*fields) for fields in _SEGMENT.iter_unpack(data[4:])
            )
            rule = AlarmRule(kind, measurement, flags, seconds, segments)
        else:
            if len(data) != 5 or (flags & _ENABLED and not 10 <= seconds <= 60):
                raise ValueError("Invalid change alarm length or window")
            rule = AlarmRule(
                kind,
                measurement,
                flags,
                seconds,
                threshold=int.from_bytes(data[3:], "big"),
            )
        rules[key] = rule
    return list(rules.values())
