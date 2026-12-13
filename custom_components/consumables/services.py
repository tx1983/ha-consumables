"""Actions for reporting by name, such as from a voice assistant or notification."""

from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import CANCELLED, DOMAIN, MAX_STOCK, ORDERED, POSTPONE_DAYS, RECEIVED
from .names import find_names
from .catalog import main_inventory
from .products import match_product
from .runtime import Consumable, Inventory


def find_items(inventory: Inventory, spoken: str) -> list[Consumable]:
    """The consumables a person may mean: one when it is clear."""
    wanted = spoken.strip()
    if wanted in inventory.items:
        return [inventory.items[wanted]]
    names = [
        (item.id, name) for item in inventory.items.values() for name in (item.name, item.label)
    ]
    return [inventory.items[key] for key in find_names(wanted, names)]


def async_register(hass: HomeAssistant) -> None:
    def find(call: ServiceCall) -> tuple[Inventory, list[Consumable]]:
        inventory: Inventory | None = main_inventory(hass)
        if inventory is None:
            raise ServiceValidationError("Consumables is not loaded")
        return inventory, find_items(inventory, call.data["name"])

    def unclear(call: ServiceCall, items: list[Consumable]) -> dict[str, Any]:
        return {
            "status": "ambiguous" if items else "not_found",
            "name": call.data["name"],
            "matches": [item.name for item in items],
        }

    async def report_low(call: ServiceCall) -> dict[str, Any]:
        inventory, items = find(call)
        if len(items) != 1:
            return unclear(call, items)
        status = await inventory.async_report_low(items[0])
        return {"status": status, "name": items[0].name, "stock": items[0].stock.count}

    async def report_opened(call: ServiceCall) -> dict[str, Any]:
        inventory, items = find(call)
        if len(items) != 1:
            return unclear(call, items)
        status = await inventory.async_report_opened(items[0])
        return {"status": status, "name": items[0].name, "stock": items[0].stock.count}

    async def postpone(call: ServiceCall) -> dict[str, Any]:
        inventory, items = find(call)
        if len(items) != 1:
            return unclear(call, items)
        await inventory.async_postpone(items[0], call.data["days"])
        return {"status": "postponed", "name": items[0].name, "days": call.data["days"]}

    async def match_products(call: ServiceCall) -> dict[str, Any]:
        """For store integrations: what the list items are and where to buy them."""
        inventory: Inventory | None = main_inventory(hass)
        if inventory is None:
            raise ServiceValidationError("Consumables is not loaded")
        matches = {}
        for title in call.data["items"]:
            product, stores = match_product(title, inventory.products.values())
            if stores is None:
                continue
            pack = 1
            if product is not None:
                pack = next((item.pack for item in inventory.items.values() if item.product == product), 1)
            matches[title] = {
                "product": product.name if product else None,
                "stores": list(stores),
                "codes": product.codes if product else {},
                "pack": pack,
                "list_only": bool(product and product.list_only),
            }
        return {"matches": matches}

    async def set_purchase_units(call: ServiceCall) -> dict[str, Any]:
        """For store integrations: the pack actually ordered for a list item."""
        inventory: Inventory | None = main_inventory(hass)
        if inventory is None:
            raise ServiceValidationError("Consumables is not loaded")
        name = await inventory.async_set_purchase_units(call.data["uid"], call.data["units"])
        return {"status": "updated" if name else "not_found", "name": name}

    async def report_order(call: ServiceCall) -> dict[str, Any]:
        """For store integrations: an order was placed, received or cancelled."""
        inventory: Inventory | None = main_inventory(hass)
        if inventory is None:
            raise ServiceValidationError("Consumables is not loaded")
        data = dict(call.data)
        status, name = await inventory.async_report_order(data.pop("order"), data.pop("status"), **data)
        return {"status": status, "name": name}

    hass.services.async_register(
        DOMAIN, "report_order", report_order,
        vol.Schema({
            vol.Required("order"): cv.string,
            vol.Required("status"): vol.In((ORDERED, RECEIVED, CANCELLED)),
            vol.Optional("uid"): cv.string,
            vol.Optional("title"): cv.string,
            vol.Optional("store"): cv.string,
            vol.Optional("code"): cv.string,
            vol.Optional("store_status"): cv.string,
            vol.Optional("ready", default=False): cv.boolean,
            vol.Optional("units"): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STOCK)),
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, "set_purchase_units", set_purchase_units,
        vol.Schema({
            vol.Required("uid"): cv.string,
            vol.Required("units"): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STOCK)),
        }),
        supports_response=SupportsResponse.OPTIONAL,
    )

    name = {vol.Required("name"): cv.string}
    hass.services.async_register(
        DOMAIN, "match_products", match_products,
        vol.Schema({vol.Required("items"): vol.All(cv.ensure_list, [cv.string])}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN, "report_low", report_low, vol.Schema(name), supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, "report_opened", report_opened, vol.Schema(name), supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, "postpone", postpone,
        vol.Schema(name | {vol.Optional("days", default=POSTPONE_DAYS): vol.All(vol.Coerce(int), vol.Range(min=1, max=365))}),
        supports_response=SupportsResponse.OPTIONAL,
    )
