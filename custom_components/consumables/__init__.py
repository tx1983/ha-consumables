"""Set up Consumables and its device entities."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from . import services
from .const import DOMAIN
from .runtime import Inventory

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.DATE, Platform.NUMBER, Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    services.async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> bool:
    inventory = Inventory(hass, entry)
    await inventory.async_load()
    entry.runtime_data = inventory
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    inventory.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_close()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> None:
    await Store(hass, 1, f"consumables.{entry.entry_id}").async_remove()
