"""Report a replaced or low unit, and add products to the shopping list."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .catalog import is_catalog, main_inventory
from .const import ASK, OPENED_BY_HAND, PRODUCT_TYPE
from .entity import ConsumableEntity, ProductEntity
from .products import Product
from .runtime import Consumable, Inventory


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[Inventory], add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    if not is_catalog(entry):
        for item in entry.runtime_data.items.values():
            add_entities(
                [OrderedButton(entry.runtime_data, item), ReceivedButton(entry.runtime_data, item)],
                config_subentry_id=item.id,
            )
            if item.mode in OPENED_BY_HAND:
                add_entities([OpenedButton(entry.runtime_data, item)], config_subentry_id=item.id)
            if item.mode == ASK:
                add_entities([LowButton(entry.runtime_data, item)], config_subentry_id=item.id)
    # Only this entry's own products: entities belong to the entry of their subentry.
    for sub in entry.get_subentries_of_type(PRODUCT_TYPE):
        product = Product.load(sub.subentry_id, sub.data)
        add_entities([AddToListButton(product)], config_subentry_id=product.id)


class OpenedButton(ConsumableEntity, ButtonEntity):
    _attr_icon = "mdi:package-variant"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "opened")

    async def async_press(self) -> None:
        await self.inventory.async_replace_manually(self.item)


class OrderedButton(ConsumableEntity, ButtonEntity):
    _attr_icon = "mdi:truck-delivery-outline"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "ordered")

    async def async_press(self) -> None:
        await self.inventory.async_report_ordered(self.item)


class ReceivedButton(ConsumableEntity, ButtonEntity):
    _attr_icon = "mdi:package-down"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "received")

    async def async_press(self) -> None:
        await self.inventory.async_report_received(self.item)


class LowButton(ConsumableEntity, ButtonEntity):
    _attr_icon = "mdi:bottle-tonic-outline"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "low")

    async def async_press(self) -> None:
        await self.inventory.async_report_low(self.item)


class AddToListButton(ProductEntity, ButtonEntity):
    _attr_icon = "mdi:cart-plus"

    def __init__(self, product: Product) -> None:
        super().__init__(product, "add_to_list")

    async def async_press(self) -> None:
        inventory = main_inventory(self.hass)
        if inventory is None:
            raise HomeAssistantError("Consumables: the entry with the shopping list is not loaded")
        await inventory.async_add_product(self.product)
