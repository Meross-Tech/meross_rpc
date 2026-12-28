"""Model-specific Meross Bluetooth devices."""

from ..const import LOGGER

# Keep existing HA log filters for ble.device working after the module split.
DEVICE_LOGGER = LOGGER.getChild("device")
