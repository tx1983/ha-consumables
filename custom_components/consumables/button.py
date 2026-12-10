"""Report that a unit was replaced by hand or is running low."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ASK, UNSENSED
from .entity import ConsumableEntity
from .runtime import Consumable, Inventory


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[Inventory], add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for item in entry.runtime_data.items.values():
        if item.mode in UNSENSED:
            add_entities([OpenedButton(entry.runtime_data, item)], config_subentry_id=item.id)
        if item.mode == ASK:
            add_entities([LowButton(entry.runtime_data, item)], config_subentry_id=item.id)


class OpenedButton(ConsumableEntity, ButtonEntity):
    _attr_icon = "mdi:package-variant"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "opened")

    async def async_press(self) -> None:
        await self.inventory.async_replace_manually(self.item)


class LowButton(ConsumableEntity, ButtonEntity):
    _attr_icon = "mdi:bottle-tonic-outline"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "low")

    async def async_press(self) -> None:
        await self.inventory.async_report_low(self.item)
