"""Configuration controls attached to the existing MS700 device."""

from homeassistant.components.button import ButtonEntity
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from ..const import DOMAIN
from .const import CONF_MODEL, MerossModel
from .entity import MerossBLEEntity
from .ms700_state import CONFIG_STATE, config_signal

SYMBOL_LABELS = {
    "meross_01": "Schild mit Haken",
    "meross_02": "Schild mit Haken · Variante",
    "meross_03": "Vorhang",
    "meross_04": "Vorhang · Variante",
    "meross_05": "Luftballons",
    "meross_06": "Luftballons · Variante",
    "meross_07": "Hereinkommen",
    "meross_08": "Hereinkommen · Variante",
    "meross_09": "Hinausgehen",
    "meross_10": "Hinausgehen · Variante",
    "meross_11": "Energiesparen",
    "meross_12": "Energiesparen · Variante",
    "meross_13": "Schlafen",
    "meross_14": "Schlafen · Variante",
    "meross_15": "Nachtlicht",
    "meross_16": "Nachtlicht · Variante",
    "meross_17": "Glühbirne",
    "meross_18": "Glühbirne · Variante",
    "meross_19": "Tischlampe",
    "meross_20": "Tischlampe · Variante",
    "meross_21": "LED-Streifen",
    "meross_22": "LED-Streifen · Variante",
    "meross_23": "Pendelleuchte",
    "meross_24": "Pendelleuchte · Variante",
    "meross_25": "Kamera",
    "meross_26": "Kamera · Variante",
    "meross_27": "Wasserkocher",
    "meross_28": "Wasserkocher · Variante",
    "meross_29": "Rotor",
    "meross_30": "Rotor · Variante",
    "meross_31": "Standventilator",
    "meross_32": "Standventilator · Variante",
    "meross_33": "Tischventilator",
    "meross_34": "Tischventilator · Variante",
    "meross_35": "Lüfter",
    "meross_36": "Lüfter · Variante",
    "meross_37": "Thermometer",
    "meross_38": "Thermometer · Variante",
    "meross_39": "Saugroboter",
    "meross_40": "Saugroboter · Variante",
    "meross_41": "Fenster mit Rollo",
    "meross_42": "Fenster mit Rollo · Variante",
    "meross_43": "Vorhang mit Fenster",
    "meross_44": "Vorhang mit Fenster · Variante",
    "meross_45": "Rollo",
    "meross_46": "Jalousie",
    "meross_47": "Waschmaschine",
    "meross_48": "Waschmaschine · Variante",
    "meross_49": "Sensor mit Standfuß",
    "meross_50": "Sensor mit Standfuß · Variante",
    "meross_51": "Rundsensor",
    "meross_52": "Rundsensor · Variante",
    "meross_53": "Saugroboter mit Station",
    "meross_54": "Saugroboter mit Station · Variante",
    "meross_55": "Mikrowelle",
    "meross_56": "Mikrowelle · Variante",
    "meross_57": "Monitor",
    "meross_58": "Monitor · Variante",
    "meross_59": "Steckdose",
    "meross_60": "Steckdose · Variante",
    "meross_61": "Türklingel",
    "meross_62": "Türklingel · Variante",
    "meross_63": "Schloss",
    "meross_64": "Schloss · Variante",
    "meross_65": "Doppelsteckdose",
    "meross_66": "Doppelsteckdose · Variante",
    "meross_67": "Klimagerät mit Luftstrom",
    "meross_68": "Klimagerät mit Luftstrom · Variante",
    "meross_69": "Heizgerät",
    "meross_70": "Heizgerät · Variante",
    "meross_71": "Standklimagerät",
    "meross_72": "Standklimagerät · Variante",
    "meross_73": "Klimaanlage",
    "meross_74": "Klimaanlage · Variante",
    "meross_75": "Pause",
    "meross_76": "Wiedergabe",
    "meross_77": "Herz",
    "punkt": "Kreis mit Punkt",
    "haken": "Haken",
    "licht": "Licht",
    "glocke": "Glocke",
    "haus": "Haus",
    "mond": "Mond",
    "sonne": "Sonne",
    "herz": "Herz (zusätzlich)",
    "musik": "Musik",
    "tuer": "Tür",
    "fenster": "Fenster (zusätzlich)",
    "steckdose": "Steckdose (zusätzlich)",
    "ventilator": "Ventilator",
    "hoch": "Hoch",
    "runter": "Runter",
    "stopp": "Stopp"
}


@callback
def async_add_ms700_entities(entry, async_add_entities, platform):
    """Add controls for a single MS700 config entry."""
    if entry.data.get(CONF_MODEL) != MerossModel.MS700.value:
        return
    coordinator = entry.runtime_data
    pairs = [(page, button) for page in (1, 2, 3) for button in (1, 2, 3)]
    if platform == "switch":
        entities = [
            MS700Switch(coordinator, "seite2", "Bildschirmseite 2"),
            MS700Switch(coordinator, "seite3", "Bildschirmseite 3"),
            MS700Switch(coordinator, "aufwecken", "Aufwecken durch Bewegung"),
        ]
    elif platform == "number":
        entities = [MS700Duration(coordinator, "anzeigedauer", "Anzeigedauer")]
    elif platform == "select":
        entities = [MS700Brightness(coordinator, "helligkeit", "Helligkeit")]
        entities.extend(MS700Symbol(coordinator, page, button) for page, button in pairs)
    elif platform == "text":
        entities = [MS700Text(coordinator, page, button) for page, button in pairs]
    else:
        entities = [MS700Refresh(coordinator, "refresh", "Konfiguration einlesen")]
    async_add_entities(entities)


class MS700ConfigEntity(MerossBLEEntity):
    """Shared state and commands for MS700 controls."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False

    def __init__(self, coordinator, key, name):
        super().__init__(coordinator)
        self._entry_id = coordinator.config_entry.entry_id
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{coordinator.base_unique_id}-config-{key}"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, config_signal(self._entry_id), self.async_write_ha_state
            )
        )

    @property
    def _value(self):
        states = self.hass.data.get(CONFIG_STATE, {}) if self.hass else {}
        return states.get(self._entry_id, {}).get(self._key)

    async def _apply(self, action, **data):
        device = dr.async_get(self.hass).async_get_device(
            identifiers=self.device_info["identifiers"]
        )
        if device is None:
            raise HomeAssistantError("Der MS700 fehlt in der Geräteregistrierung.")
        await self.hass.services.async_call(
            DOMAIN, action, {"device_id": device.id, **data},
            blocking=True, return_response=True, context=self._context,
        )


class MS700Switch(MS700ConfigEntity, SwitchEntity):
    @property
    def is_on(self):
        return self._value

    async def async_turn_on(self, **kwargs):
        await self._apply("ms700_display", **{self._key: True})

    async def async_turn_off(self, **kwargs):
        await self._apply("ms700_display", **{self._key: False})


class MS700Duration(MS700ConfigEntity, NumberEntity):
    _attr_native_min_value = 5
    _attr_native_max_value = 20
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_mode = NumberMode.BOX

    @property
    def native_value(self):
        return self._value

    async def async_set_native_value(self, value):
        await self._apply("ms700_display", anzeigedauer=value)


class MS700Brightness(MS700ConfigEntity, SelectEntity):
    _levels = {"Niedrig": 1, "Mittel": 2, "Hoch": 3}
    _attr_options = list(_levels)

    @property
    def current_option(self):
        return next((name for name, value in self._levels.items() if value == self._value), None)

    async def async_select_option(self, option):
        await self._apply("ms700_display", helligkeit=self._levels[option])


class MS700Text(MS700ConfigEntity, TextEntity):
    _attr_native_max = 32

    def __init__(self, coordinator, page, button):
        super().__init__(coordinator, f"text.{page}.{button}", f"Seite {page} Taste {button} Text")
        self._page = page
        self._button = button

    @property
    def native_value(self):
        return self._value

    async def async_set_value(self, value):
        await self._apply("ms700_taste", seite=self._page, taste=self._button, text=value)


class MS700Symbol(MS700ConfigEntity, SelectEntity):
    _attr_options = list(SYMBOL_LABELS.values())
    _keys_by_label = {label: key for key, label in SYMBOL_LABELS.items()}

    def __init__(self, coordinator, page, button):
        super().__init__(coordinator, f"symbol.{page}.{button}", f"Seite {page} Taste {button} Symbol")
        self._page = page
        self._button = button

    @property
    def current_option(self):
        return SYMBOL_LABELS.get(self._value)

    async def async_select_option(self, option):
        await self._apply(
            "ms700_taste", seite=self._page, taste=self._button, symbol=self._keys_by_label[option]
        )


class MS700Refresh(MS700ConfigEntity, ButtonEntity):
    async def async_press(self):
        await self._apply("ms700_aktualisieren")
