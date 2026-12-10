"""Shared attributes for the entities of a consumable."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .products import Product
from .runtime import Consumable, Inventory


class ConsumableEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, inventory: Inventory, item: Consumable, key: str) -> None:
        self.inventory = inventory
        self.item = item
        self._attr_unique_id = f"{item.id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, item.id)}, name=item.name,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self.item.signal, self.async_write_ha_state)
        )


class ProductEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, inventory: Inventory, product: Product, key: str) -> None:
        self.inventory = inventory
        self.product = product
        self._attr_unique_id = f"{product.id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, product.id)}, name=product.name,
            entry_type=DeviceEntryType.SERVICE,
        )
