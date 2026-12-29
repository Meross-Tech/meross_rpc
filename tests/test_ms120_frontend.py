"""Test automatic registration of the MS120 frontend modules."""

from __future__ import annotations

import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.components import frontend

from custom_components import meross_rpc


class MS120FrontendTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.register = AsyncMock()
        self.hass = SimpleNamespace(
            config=SimpleNamespace(components={"frontend"}),
            data={},
            http=SimpleNamespace(async_register_static_paths=self.register),
        )
        self.entry = SimpleNamespace(data={"connection": "bluetooth", "model": "ms120"})
        self.enterContext(
            patch.object(meross_rpc, "async_setup_bluetooth_entry", return_value=True)
        )
        self.add_url = self.enterContext(patch.object(frontend, "add_extra_js_url"))

    async def test_register_once_across_devices_and_reloads(self) -> None:
        ms420_entry = SimpleNamespace(
            data={"connection": "bluetooth", "model": "ms420"}
        )
        await asyncio.gather(
            meross_rpc.async_setup_entry(self.hass, self.entry),
            meross_rpc.async_setup_entry(self.hass, ms420_entry),
        )
        self.assertTrue(await meross_rpc.async_setup_entry(self.hass, self.entry))
        self.register.assert_awaited_once()
        (asset,) = self.register.await_args.args[0]
        self.assertEqual(asset.url_path, "/meross_rpc/frontend")
        directory = Path(asset.path)
        self.assertEqual(directory, Path(meross_rpc.__file__).with_name("frontend"))
        for module in ("ms120.js", "alarm.js", "button-action.js", "sound.js", "styles.js"):
            with self.subTest(module=module):
                self.assertTrue((directory / module).is_file())
        self.assertFalse(asset.cache_headers)
        self.add_url.assert_called_once_with(self.hass, "/meross_rpc/frontend/ms120.js")

    async def test_other_models_and_headless_ha_skip_frontend(self) -> None:
        other = SimpleNamespace(data={"connection": "bluetooth", "model": "ms220"})
        self.assertTrue(await meross_rpc.async_setup_entry(self.hass, other))
        self.hass.config.components.clear()
        self.assertTrue(await meross_rpc.async_setup_entry(self.hass, self.entry))
        self.register.assert_not_awaited()
        self.add_url.assert_not_called()

    async def test_registration_failure_does_not_break_device_setup(self) -> None:
        self.register.side_effect = OSError("asset unavailable")
        with self.assertLogs(meross_rpc.LOGGER, level="ERROR"):
            self.assertTrue(await meross_rpc.async_setup_entry(self.hass, self.entry))
        self.add_url.assert_not_called()
