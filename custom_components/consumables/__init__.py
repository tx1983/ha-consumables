"""Set up Consumables and its device entities."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from . import services
from .ask import Asker
from .tasks import Tasks
from .catalog import is_catalog, main_entry
from .const import DOMAIN
from .runtime import Inventory
from .voice import async_listen

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
_PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.DATE, Platform.NUMBER, Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    services.async_register(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> bool:
    if is_catalog(entry):
        # A category only holds products: each gets an "add to list" button.
        entry.runtime_data = None
        await hass.config_entries.async_forward_entry_setups(entry, [Platform.BUTTON])
        entry.async_on_unload(entry.add_update_listener(_async_catalog_changed))
        return True
    inventory = Inventory(hass, entry)
    await inventory.async_load()
    entry.runtime_data = inventory
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    inventory.async_start()
    for unsubscribe in Asker(hass, entry, inventory).async_start():
        entry.async_on_unload(unsubscribe)
    for unsubscribe in Tasks(hass, entry, inventory).async_start():
        entry.async_on_unload(unsubscribe)
    entry.async_on_unload(async_listen(hass, inventory))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_catalog_changed(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
    _async_reload_main(hass)


def _async_reload_main(hass: HomeAssistant) -> None:
    """Consumables read product names and codes, so they follow product changes."""
    main = main_entry(hass)
    if main is not None:
        hass.config_entries.async_schedule_reload(main.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> bool:
    if is_catalog(entry):
        return await hass.config_entries.async_unload_platforms(entry, [Platform.BUTTON])
    unloaded = await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_close()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry[Inventory]) -> None:
    if is_catalog(entry):
        _async_reload_main(hass)
        return
    await Store(hass, 1, f"consumables.{entry.entry_id}").async_remove()
