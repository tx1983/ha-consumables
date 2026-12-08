"""View and correct the count of unopened units."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import MAX_STOCK
from .entity import ConsumableEntity
from .runtime import Consumable, Inventory


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[Inventory], add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for item in entry.runtime_data.items.values():
        add_entities([StockNumber(entry.runtime_data, item)], config_subentry_id=item.id)


class StockNumber(ConsumableEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:package-variant-closed"
    _attr_native_min_value = 0
    _attr_native_max_value = MAX_STOCK
    _attr_native_step = 1

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "stock")

    @property
    def native_value(self) -> int:
        return self.item.stock.count

    async def async_set_native_value(self, value: float) -> None:
        if not 0 <= value <= MAX_STOCK or value % 1:
            raise HomeAssistantError("Stock must be a whole, non-negative number")
        await self.inventory.async_set_stock(self.item, int(value))
