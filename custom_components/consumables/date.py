"""Show and correct the date by which the unit in use should be replaced."""

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ConsumableEntity
from .runtime import Consumable, Inventory


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[Inventory], add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for item in entry.runtime_data.items.values():
        add_entities([ReplaceByDate(entry.runtime_data, item)], config_subentry_id=item.id)


class ReplaceByDate(ConsumableEntity, DateEntity):
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "replace_by")

    @property
    def native_value(self) -> date | None:
        return self.item.replace_by

    async def async_set_value(self, value: date) -> None:
        await self.inventory.async_set_replace_by(self.item, value)
