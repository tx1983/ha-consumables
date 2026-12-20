"""View and correct the count of unopened units."""

from datetime import timedelta

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import ASK, MAX_STOCK, USES
from .entity import ConsumableEntity
from .runtime import Consumable, Inventory


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[Inventory], add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for item in entry.runtime_data.items.values():
        add_entities(
            [StockNumber(entry.runtime_data, item), TransitNumber(entry.runtime_data, item)],
            config_subentry_id=item.id,
        )


class CountNumber(ConsumableEntity, NumberEntity):
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = MAX_STOCK
    _attr_native_step = 1


class StockNumber(CountNumber):
    _attr_icon = "mdi:package-variant-closed"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "stock")

    @property
    def native_value(self) -> int:
        return self.item.stock.count

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """Expose the next shopping-list step without changing purchase rules."""
        item = self.item
        stock = item.stock
        if stock.count != 0:
            return {}
        purchase = stock.purchase
        if stock.on_the_way:
            return {"purchase_state": "ordered"}
        if purchase.uid is not None:
            return {"purchase_state": "listed"}
        if purchase.dismissed:
            return {"purchase_state": "dismissed"}
        if item.needs_purchase or purchase.existing_ids is not None:
            return {"purchase_state": "pending"}
        due = item.replace_by
        if item.mode == ASK:
            # Predicted depletion asks for confirmation; it cannot add a purchase.
            return {"purchase_state": "confirmation"}
        attrs: dict[str, object] = {}
        if due is not None:
            attrs["purchase_due_date"] = (due - timedelta(days=item.lead_days)).isoformat()
        if item.source and stock.pending_reset is None:
            attrs["purchase_threshold"] = item.low
            source = self.hass.states.get(item.source)
            if source is not None and item.attribute is None and item.mode != USES:
                unit = source.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
                if unit:
                    attrs["purchase_unit"] = unit
        return {"purchase_state": "waiting", **attrs} if attrs else {}

    async def async_set_native_value(self, value: float) -> None:
        if not 0 <= value <= MAX_STOCK or value % 1:
            raise HomeAssistantError("Stock must be a whole, non-negative number")
        await self.inventory.async_set_stock(self.item, int(value))


class TransitNumber(CountNumber):
    """Ordered but not received yet."""

    _attr_icon = "mdi:truck-delivery-outline"

    def __init__(self, inventory: Inventory, item: Consumable) -> None:
        super().__init__(inventory, item, "on_the_way")

    @property
    def native_value(self) -> int:
        return self.item.stock.on_the_way

    @property
    def extra_state_attributes(self) -> dict[str, object]:
        """What the store says, for a dashboard: "Ready for pickup" and the like."""
        return {"status": self.item.stock.store_status, "ready": self.item.stock.ready}

    async def async_set_native_value(self, value: float) -> None:
        if not 0 <= value <= MAX_STOCK or value % 1:
            raise HomeAssistantError("It must be a whole, non-negative number")
        await self.inventory.async_set_on_the_way(self.item, int(value))
