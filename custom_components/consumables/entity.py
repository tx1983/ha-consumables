"""Shared attributes for the entities of a consumable."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .catalog import main_inventory
from .const import DOMAIN
from .products import Product
from .runtime import Consumable, Inventory


@callback
def async_link_products(hass: HomeAssistant, inventory: Inventory | None = None) -> None:
    """Show each consumable's product as «Connected via» on its device page.

    The product page has the «Add to shopping list» button. Products live in
    catalog entries that may load after the consumables, so this runs from both.
    """
    # The consumables' own entities pass their inventory: their entry is still loading.
    inventory = inventory or main_inventory(hass)
    if inventory is None:
        return
    registry = dr.async_get(hass)

    def find(key: str) -> dr.DeviceEntry | None:
        return next(iter(registry.async_get_devices(identifiers={(DOMAIN, key)})), None)

    for item in inventory.items.values():
        device = find(item.id)
        if device is None:
            continue
        product = find(item.product.id) if item.product is not None else None
        via = product.id if product is not None else None
        if device.via_device_id != via:
            registry.async_update_device(device.id, via_device_id=via)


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
        async_link_products(self.hass, self.inventory)


class ProductEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, product: Product, key: str) -> None:
        self.product = product
        self._attr_unique_id = f"{product.id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, product.id)}, name=product.name,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        async_link_products(self.hass)
