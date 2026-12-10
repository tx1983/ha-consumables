"""Enroll a shopping list and add or reconfigure individual consumables."""

import math
import re
from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .catalog import is_catalog, main_entry, product_subentries

from .const import (
    ASK, CONF_CATEGORY, CONF_KIND, DOMAIN, KIND_CATALOG, ITEM_TYPE, MANUAL, MAX_LIFETIME_DAYS, MAX_STOCK, OZON, PRODUCT_TYPE, RESET, RISE,
    STORE_CODES, UNSENSED,
)
from .products import normalize, split_aliases


def _ozon_sku(raw: str) -> str | None:
    """Read Ozon SKUs, most wanted first, from numbers or product links separated by commas."""
    skus = []
    for part in re.split(r"[,;\s]+", raw.strip()):
        if not part:
            continue
        if part.isdigit():
            skus.append(part)
            continue
        match = re.search(r"/product/(?:[^/?#]*-)?(\d{5,})(?:[/?#]|$)", part)
        if match is None:
            return None
        skus.append(match.group(1))
    return ",".join(dict.fromkeys(skus)) or None


def _perekrestok_plu(raw: str) -> str | None:
    """Read Perekrestok PLUs, most wanted first, separated by commas."""
    parts = [part for part in re.split(r"[,;\s]+", raw.strip()) if part]
    if not parts or not all(part.isdigit() for part in parts):
        return None
    return ",".join(dict.fromkeys(parts))


def _schema(new: bool, products: dict[str, str]) -> vol.Schema:
    fields = {
        vol.Required("name"): str,
        vol.Optional("product"): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=key, label=name) for key, name in products.items()
                ],
                mode=selector.SelectSelectorMode.DROPDOWN, sort=True,
            )
        ),
        vol.Optional("shopping_label"): str,
        vol.Optional("ozon_sku"): str,
        vol.Required("pack_size", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STOCK)),
        vol.Required("per_use", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STOCK)),
        vol.Required("mode", default=MANUAL): selector.SelectSelector(
            selector.SelectSelectorConfig(options=[MANUAL, ASK, RESET, RISE], translation_key="mode")
        ),
        vol.Optional("source"): selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
        vol.Optional("attribute"): str,
        vol.Optional("reset_button"): selector.EntitySelector(selector.EntitySelectorConfig(domain="button")),
        vol.Optional("depleted_below"): vol.Coerce(float),
        vol.Optional("new_at_least"): vol.Coerce(float),
        vol.Optional("minimum_gain", default=1.0): vol.Coerce(float),
        vol.Optional("lifetime_days"): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_LIFETIME_DAYS)),
    }
    if new:
        fields[vol.Required("initial_stock", default=0)] = vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_STOCK))
    return vol.Schema(fields)


class ConsumablesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the integration once, with the built-in shopping list."""

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        if is_catalog(config_entry):
            return {PRODUCT_TYPE: ProductFlow}
        return {PRODUCT_TYPE: ProductFlow, ITEM_TYPE: ConsumableFlow}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        # The shopping list and consumables are set up once; categories any number of times.
        if main_entry(self.hass) is not None:
            return await self.async_step_catalog()
        return self.async_show_menu(step_id="user", menu_options=["consumables", "catalog"])

    async def async_step_catalog(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            name = user_input["name"].strip()
            taken = {e.title.casefold() for e in self.hass.config_entries.async_entries(DOMAIN)}
            if not name:
                errors["name"] = "required"
            elif name.casefold() in taken:
                errors["name"] = "duplicate_category"
            else:
                return self.async_create_entry(title=name, data={CONF_KIND: KIND_CATALOG})
        return self.async_show_form(
            step_id="catalog", data_schema=vol.Schema({vol.Required("name"): str}), errors=errors,
        )

    async def async_step_consumables(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if main_entry(self.hass) is not None:
            return self.async_abort(reason="already_configured")
        schema = vol.Schema({
            vol.Required("shopping_list"): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="todo", integration="shopping_list")
            ),
        })
        if user_input is not None:
            return self.async_create_entry(title="Consumables", data=user_input)
        return self.async_show_form(step_id="consumables", data_schema=schema)


class ConsumableFlow(ConfigSubentryFlow):
    """Configure the stock and the replacement signal for one item."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._show_or_save(user_input, new=True)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._show_or_save(user_input, new=False)

    def _show_or_save(self, user_input: dict[str, Any] | None, *, new: bool) -> SubentryFlowResult:
        entry = self._get_entry()
        current = None if new else self._get_reconfigure_subentry()
        errors = {}
        products = {sub.subentry_id: sub.data["name"] for _, sub in product_subentries(self.hass)}
        if user_input is not None:
            data = {key: value.strip() if isinstance(value, str) else value for key, value in user_input.items()}
            # A linked product gives its name to the shopping list item.
            data["shopping_label"] = products.get(data.get("product")) or data.get("shopping_label", "")
            for key in ("name", "shopping_label"):
                if not data[key]:
                    errors[key] = "required"
            if data.get("ozon_sku"):
                sku = _ozon_sku(data["ozon_sku"])
                if sku is None:
                    errors["ozon_sku"] = "invalid_ozon_sku"
                else:
                    data["ozon_sku"] = sku
            else:
                data.pop("ozon_sku", None)
            if any(sub != current and (products.get(sub.data.get("product")) or sub.data["shopping_label"]).casefold()
                   == data["shopping_label"].casefold()
                   for sub in entry.get_subentries_of_type(ITEM_TYPE)):
                errors["shopping_label"] = "duplicate_label"
            if data["mode"] not in UNSENSED:
                if not data.get("source"):
                    errors["source"] = "required"
                if data["mode"] == RESET and not data.get("reset_button"):
                    errors["reset_button"] = "required"
                low = data.get("depleted_below", -1.0)
                full = data.get("new_at_least", 0.0)
                gain = data["minimum_gain"]
                if not all(map(math.isfinite, (low, full, gain))) or not 0 < low < full or gain <= 0:
                    errors["base"] = "invalid_resource"
            if not errors:
                if current is None:
                    return self.async_create_entry(title=data["name"], data=data)
                data["initial_stock"] = current.data.get("initial_stock", 0)
                return self.async_update_and_abort(entry, current, title=data["name"], data=data)

        return self.async_show_form(
            step_id="user" if new else "reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema(new, self._labels()), user_input or self._suggested(current, products)
            ),
            errors=errors,
        )

    def _labels(self) -> dict[str, str]:
        """Products for the selector, with their category."""
        return {
            sub.subentry_id: f"{sub.data['name']} — {owner.title}" if is_catalog(owner) else sub.data["name"]
            for owner, sub in product_subentries(self.hass)
        }

    @staticmethod
    def _suggested(current: ConfigSubentry | None, products: dict[str, str]) -> dict[str, Any]:
        data = dict(current.data) if current else {}
        if data.get("product") not in products:
            data.pop("product", None)  # the product was deleted
        return data


_PRODUCT_FIELDS = {
    vol.Required("name"): str,
    vol.Optional("aliases"): str,
    vol.Required("stores", default=[OZON]): selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=list(STORE_CODES), multiple=True, translation_key="store",
            mode=selector.SelectSelectorMode.LIST,
        )
    ),
    vol.Optional("ozon_sku"): str,
    vol.Optional("perekrestok_plu"): str,
}


def _product_schema(categories: dict[str, str] | None) -> vol.Schema:
    if not categories:
        return vol.Schema(_PRODUCT_FIELDS)
    return vol.Schema(_PRODUCT_FIELDS | {
        vol.Required(CONF_CATEGORY): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[selector.SelectOptionDict(value=key, label=name) for key, name in categories.items()],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    })


class ProductFlow(ConfigSubentryFlow):
    """Describe a product and the only stores where it may be bought."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._show_or_save(user_input, None)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._show_or_save(user_input, self._get_reconfigure_subentry())

    def _show_or_save(
        self, user_input: dict[str, Any] | None, current: ConfigSubentry | None,
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        # Moving is offered only when editing and there is somewhere to move to.
        categories = None
        if current is not None:
            categories = {
                e.entry_id: e.title for e in self.hass.config_entries.async_entries(DOMAIN)
                if e.entry_id == entry.entry_id or e.disabled_by is None and is_catalog(e)
            }
            if len(categories) < 2:
                categories = None
        errors = {}
        if user_input is not None:
            data = {
                key: stripped for key, value in user_input.items()
                if (stripped := value.strip() if isinstance(value, str) else value)
            }
            target = data.pop(CONF_CATEGORY, entry.entry_id)
            if not data.get("name"):
                errors["name"] = "required"
            if not data.get("stores"):
                errors["stores"] = "required"
            if data.get("ozon_sku"):
                data["ozon_sku"] = _ozon_sku(data["ozon_sku"])
                if data["ozon_sku"] is None:
                    errors["ozon_sku"] = "invalid_ozon_sku"
            if data.get("perekrestok_plu"):
                data["perekrestok_plu"] = _perekrestok_plu(data["perekrestok_plu"])
                if data["perekrestok_plu"] is None:
                    errors["perekrestok_plu"] = "invalid_plu"
            for store, field in STORE_CODES.items():
                if data.get(field) and store not in data.get("stores", ()):
                    errors[field] = "store_not_selected"
            # Names must be unique across all categories: a list item means one product.
            taken = {
                normalize(name) for _, sub in product_subentries(self.hass)
                if current is None or sub.subentry_id != current.subentry_id
                for name in (sub.data["name"], *split_aliases(sub.data.get("aliases")))
            }
            if normalize(data.get("name", "")) in taken:
                errors["name"] = "duplicate_product"
            elif any(normalize(alias) in taken for alias in split_aliases(data.get("aliases"))):
                errors["aliases"] = "duplicate_product"
            if not errors:
                if current is None:
                    return self.async_create_entry(title=data["name"], data=data)
                if target != entry.entry_id:
                    destination = self.hass.config_entries.async_get_entry(target)
                    if destination is not None:
                        _move_product(self.hass, entry, current, destination, data)
                        return self.async_abort(reason="product_moved")
                return self.async_update_and_abort(entry, current, title=data["name"], data=data)

        suggested = user_input or (dict(current.data) if current else {})
        if categories and CONF_CATEGORY not in suggested:
            suggested = suggested | {CONF_CATEGORY: entry.entry_id}
        return self.async_show_form(
            step_id="user" if current is None else "reconfigure",
            data_schema=self.add_suggested_values_to_schema(_product_schema(categories), suggested),
            errors=errors,
        )


def _move_product(
    hass, source: ConfigEntry, current: ConfigSubentry, destination: ConfigEntry, data: dict[str, Any],
) -> None:
    """Recreate a product in another category and relink the consumables that use it."""
    hass.config_entries.async_remove_subentry(source, current.subentry_id)
    moved = ConfigSubentry(data=MappingProxyType(data), subentry_type=PRODUCT_TYPE, title=data["name"], unique_id=None)
    hass.config_entries.async_add_subentry(destination, moved)
    main = main_entry(hass)
    if main is None:
        return
    for sub in main.get_subentries_of_type(ITEM_TYPE):
        if sub.data.get("product") == current.subentry_id:
            hass.config_entries.async_update_subentry(
                main, sub, data=dict(sub.data) | {"product": moved.subentry_id},
            )
