"""MS120 device-wide alarm condition form."""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

import voluptuous as vol
from homeassistant import data_entry_flow
from homeassistant.helpers.selector import NumberSelector, NumberSelectorMode

from .alarms import AlarmRule, AlarmType, Measurement, Segment, set_enabled


@dataclass(frozen=True, slots=True)
class Limits:
    """Display units, allowed interval and input step."""

    label: str
    unit: str
    low: float
    high: float
    step: float

    @property
    def max_change(self) -> float:
        return round(self.high - self.low, 1)


_LIMITS = {
    Measurement.TEMPERATURE: Limits("Temperature", "°C", -20, 50, 0.1),
    Measurement.HUMIDITY: Limits("Relative humidity", "%", 0, 100, 1),
    Measurement.ABSOLUTE_HUMIDITY: Limits("Absolute humidity", "g/m³", 0, 3276.7, 0.1),
    Measurement.DEW_POINT: Limits("Dew point", "°C", -3276.8, 3276.7, 0.1),
    Measurement.VPD: Limits("VPD", "kPa", 0, 3276.7, 0.1),
}


def _number(low: float, high: float, step: float, unit: str) -> NumberSelector:
    return NumberSelector(
        {
            "mode": NumberSelectorMode.BOX,
            "min": low,
            "max": high,
            "step": step,
            "unit_of_measurement": unit,
        }
    )


def _field(
    name: str, default: Any = vol.UNDEFINED, metric: str | None = None
) -> vol.Marker:
    """Reveal details only while enabled on HA versions with conditional fields."""
    if not hasattr(data_entry_flow, "Required"):
        return vol.Optional(name, default=default)
    visible = [{"field": "enabled", "value": True}]
    if metric is not None:
        visible.append({"field": "monitored_item", "value": metric})
    return data_entry_flow.Required(name, default=default, visible=visible)


def _segment_index(segments: tuple[Segment, ...]) -> int:
    """Edit the first active interval, keeping other intervals intact."""
    return next((i for i, segment in enumerate(segments) if segment.enabled), 0)


def _range_section(
    metric: Measurement, rule: AlarmRule | None
) -> data_entry_flow.section:
    limits = _LIMITS[metric]
    segments = rule.segments if rule else ()
    segment = segments[_segment_index(segments)] if segments else None
    if segment and not segment.enabled and segment.lower == segment.upper == 0:
        segment = None
    fields = {
        vol.Required(
            "enabled",
            default=bool(rule and rule.enabled and segment and segment.enabled),
        ): bool,
        _field("delay", rule.seconds if rule else 0): _number(0, 60, 1, "s"),
    }
    for key in ("lower", "upper"):
        default = getattr(segment, key) / metric.scale if segment else vol.UNDEFINED
        fields[_field(key, default)] = _number(
            limits.low, limits.high, limits.step, limits.unit
        )
    return data_entry_flow.section(vol.Schema(fields))


def _change_section(rule: AlarmRule | None) -> data_entry_flow.section:
    if rule and not rule.enabled and rule.seconds == rule.threshold == 0:
        rule = None
    selected = rule.measurement if rule else Measurement.TEMPERATURE
    window = rule.seconds if rule and 10 <= rule.seconds <= 60 else 30
    fields = {
        vol.Required("enabled", default=bool(rule and rule.enabled)): bool,
        _field("monitored_item", selected.name.lower()): vol.In(
            {m.name.lower(): item.label for m, item in _LIMITS.items()}
        ),
        _field("window", window): _number(10, 60, 1, "s"),
    }
    for metric, limits in _LIMITS.items():
        key = metric.name.lower()
        default = (
            rule.threshold / metric.scale
            if rule and selected is metric
            else vol.UNDEFINED
        )
        fields[_field(f"threshold_{key}", default, key)] = _number(
            0, limits.max_change, limits.step, limits.unit
        )
    return data_entry_flow.section(vol.Schema(fields))


def _raw(
    value: float, scale: int = 1, step: float = 1, previous: int | None = None
) -> int:
    # The firmware may report more precision than the app accepts for new values.
    if previous is not None and value == previous / scale:
        return previous
    number = Decimal(str(value))
    if not number.is_finite() or number % Decimal(str(step)):
        raise ValueError("Invalid precision")
    return int(number * scale)


class InvalidRange(ValueError):
    """The alarm interval is reversed."""


class AlarmForm:
    """Keep device settings separate from the user's edits until submission."""

    def __init__(self, rules: list[AlarmRule]) -> None:
        self.ranges = {r.measurement: r for r in rules if r.kind is AlarmType.RANGE}
        self.change = next((r for r in rules if r.kind is AlarmType.CHANGE), None)

    @property
    def schema(self) -> vol.Schema:
        fields = {
            vol.Required(metric.name.lower()): _range_section(
                metric, self.ranges.get(metric)
            )
            for metric in _LIMITS
        }
        fields[vol.Required("change_rate")] = _change_section(self.change)
        return vol.Schema(fields)

    def changes(self, data: dict[str, Any]) -> list[AlarmRule]:
        """Validate all enabled sections before sending any changes."""
        changes = []
        for metric, limits in _LIMITS.items():
            fields = data[metric.name.lower()]
            old = self.ranges.get(metric)
            segments = old.segments if old else ()
            index = _segment_index(segments)
            segment = segments[index] if segments else None
            if not fields["enabled"]:
                if old and old.enabled and segment and segment.enabled:
                    changes.append(replace(old, flags=set_enabled(old.flags, False)))
                continue
            lower = _raw(
                fields["lower"],
                metric.scale,
                limits.step,
                segment.lower if segment else None,
            )
            upper = _raw(
                fields["upper"],
                metric.scale,
                limits.step,
                segment.upper if segment else None,
            )
            if lower > upper:
                raise InvalidRange
            flags = segment.flags if segment else 0
            segment = Segment(set_enabled(flags, True), lower, upper)
            updated = AlarmRule(
                AlarmType.RANGE,
                metric,
                set_enabled(old.flags if old else 0, True),
                _raw(fields["delay"]),
                (*segments[:index], segment, *segments[index + 1 :]),
            )
            if updated != old:
                changes.append(updated)

        fields = data["change_rate"]
        old = self.change
        if fields["enabled"]:
            key = fields["monitored_item"]
            metric = Measurement[key.upper()]
            threshold = _raw(
                fields[f"threshold_{key}"],
                metric.scale,
                _LIMITS[metric].step,
                old.threshold if old and old.measurement is metric else None,
            )
            updated = AlarmRule(
                AlarmType.CHANGE,
                metric,
                set_enabled(old.flags if old else 0, True),
                _raw(fields["window"]),
                threshold=threshold,
            )
            if updated != old:
                changes.append(updated)
        elif old and old.enabled:
            changes.append(replace(old, flags=set_enabled(old.flags, False)))
        return changes
