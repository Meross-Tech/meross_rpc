"""MS700 number platform."""

from .ble.ms700_entities import async_add_ms700_entities


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up MS700 number entities."""
    async_add_ms700_entities(entry, async_add_entities, "number")
