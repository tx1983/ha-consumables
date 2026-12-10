"""Show that the unit in use is about to run out and it is time to ask."""

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ASK
from .entity import ConsumableEntity
from .runtime import Consumable, Inventory


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[Inventory], add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for item in entry.runtime_data.items.values():
        if item.mode == ASK:
            add_entities([AskSensor(entry.runtime_data, item)], config_subentry_id=item.id)


class AskSensor(ConsumableEntity, BinarySensorEntity):
    _attr_icon = "mdi:bottle-tonic-outline"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "ask")

    @property
    def is_on(self) -> bool:
        return self.item.should_ask

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"consumable_id": self.item.id, "consumable": self.item.name}
