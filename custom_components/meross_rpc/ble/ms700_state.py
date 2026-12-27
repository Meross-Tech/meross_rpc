"""Shared state key for MS700 configuration entities."""

CONFIG_STATE = "meross_rpc.ms700_config_state"


def config_signal(entry_id: str) -> str:
    """Return the configuration update signal for a device."""
    return f"{CONFIG_STATE}.{entry_id}"
