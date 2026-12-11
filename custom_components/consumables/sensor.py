"""Expose the selected resource reading alongside spare stock."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import USES
from .entity import ConsumableEntity
from .runtime import Consumable, Inventory


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[Inventory], add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for item in entry.runtime_data.items.values():
        if item.source:
            add_entities([ResourceSensor(entry.runtime_data, item)], config_subentry_id=item.id)
        add_entities([DaysLeftSensor(entry.runtime_data, item)], config_subentry_id=item.id)


class ResourceSensor(ConsumableEntity, SensorEntity):
    _attr_icon = "mdi:gauge"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "remaining")

    @property
    def available(self) -> bool:
        return self.item.remaining is not None

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.item.mode == USES or self.item.attribute is not None or self.item.source is None:
            return None
        source = self.hass.states.get(self.item.source)
        return source.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if source else None

    @property
    def native_value(self) -> float | None:
        return self.item.remaining


class DaysLeftSensor(ConsumableEntity, SensorEntity):
    """Days until the replace-by date; negative once it has passed."""

    _attr_icon = "mdi:calendar-clock"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_suggested_display_precision = 0

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "days_left")

    @property
    def native_value(self) -> int | None:
        return self.item.days_left
