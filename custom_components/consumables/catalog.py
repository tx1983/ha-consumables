"""Product categories: extra entries that only hold products."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant

from .const import CONF_KIND, DOMAIN, KIND_CATALOG, PRODUCT_TYPE
from .products import Product

if TYPE_CHECKING:
    from .runtime import Inventory


def is_catalog(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_KIND) == KIND_CATALOG


def main_entry(hass: HomeAssistant) -> ConfigEntry | None:
    """The entry with the shopping list and the consumables."""
    return next((e for e in hass.config_entries.async_entries(DOMAIN) if not is_catalog(e)), None)


def main_inventory(hass: HomeAssistant) -> Inventory | None:
    entry = main_entry(hass)
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        return None
    return entry.runtime_data


def product_subentries(hass: HomeAssistant) -> list[tuple[ConfigEntry, ConfigSubentry]]:
    """Products of every category, the main entry's own included."""
    return [
        (entry, sub)
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.disabled_by is None
        for sub in entry.get_subentries_of_type(PRODUCT_TYPE)
    ]


def all_products(hass: HomeAssistant) -> dict[str, Product]:
    return {sub.subentry_id: Product.load(sub.subentry_id, sub.data) for _, sub in product_subentries(hass)}
