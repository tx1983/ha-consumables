"""Actions for reporting by name, such as from a voice assistant or notification."""

from datetime import timedelta
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DOMAIN, MAX_STOCK, PURCHASE_LEAD_DAYS
from .names import find_names
from .products import match_product
from .runtime import Consumable, Inventory


def async_register(hass: HomeAssistant) -> None:
    def find(call: ServiceCall) -> tuple[Inventory, list[Consumable]]:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("Consumables is not loaded")
        inventory: Inventory = entries[0].runtime_data
        wanted = call.data["name"].strip()
        if wanted in inventory.items:
            return inventory, [inventory.items[wanted]]
        names = [
            (item.id, name) for item in inventory.items.values() for name in (item.name, item.label)
        ]
        return inventory, [inventory.items[key] for key in find_names(wanted, names)]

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

    async def postpone(call: ServiceCall) -> dict[str, Any]:
        inventory, items = find(call)
        if len(items) != 1:
            return unclear(call, items)
        # The question returns this many days from now, ahead of the new date.
        days = call.data["days"] + PURCHASE_LEAD_DAYS
        await inventory.async_set_replace_by(items[0], dt_util.now().date() + timedelta(days=days))
        return {"status": "postponed", "name": items[0].name, "days": call.data["days"]}

    async def match_products(call: ServiceCall) -> dict[str, Any]:
        """For store integrations: what the list items are and where to buy them."""
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("Consumables is not loaded")
        inventory: Inventory = entries[0].runtime_data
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
            }
        return {"matches": matches}

    async def set_purchase_units(call: ServiceCall) -> dict[str, Any]:
        """For store integrations: the pack actually ordered for a list item."""
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("Consumables is not loaded")
        inventory: Inventory = entries[0].runtime_data
        name = await inventory.async_set_purchase_units(call.data["uid"], call.data["units"])
        return {"status": "updated" if name else "not_found", "name": name}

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
        DOMAIN, "postpone", postpone,
        vol.Schema(name | {vol.Optional("days", default=14): vol.All(vol.Coerce(int), vol.Range(min=1, max=365))}),
        supports_response=SupportsResponse.OPTIONAL,
    )
