"""Enroll a shopping list and add or reconfigure individual consumables."""

import math
import re
from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .catalog import is_catalog, main_entry, product_subentries

from .const import (
    DEFAULT_WRITE_OFF_DAYS, DEFAULT_WRITE_OFF_TIME, WEEKDAYS,
    ASK, CONF_CATEGORY, CONF_KIND, CONF_NOTIFY, CONF_NOTIFY_PICKUP, CONF_NOTIFY_TIME, CONF_NOTIFY_URL, CONF_TASKS_LIST,
    DEFAULT_NOTIFY_TIME, DOMAIN, ITEM_TYPE, KIND_CATALOG, LIFETIME, MANUAL, MAX_LIFETIME_DAYS,
    MAX_STOCK, OZON, PRODUCT_TYPE, PURCHASE_LEAD_DAYS, RESET, RISE, SCHEDULE, STORE_CODES, UNSENSED, USES,
)
from .recipients import as_list, choices, is_people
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


def _stripped(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value.strip() if isinstance(value, str) else value for key, value in values.items()}


def _weekly_use(raw: str) -> str | None:
    """Read pieces per week, such as "1, 2" for one and two in turn."""
    parts = [part for part in re.split(r"[,;\s]+", raw.strip()) if part]
    if not parts or not all(part.isdigit() for part in parts):
        return None
    weeks = [int(part) for part in parts]
    if not any(weeks) or max(weeks) > MAX_STOCK:
        return None
    return ", ".join(map(str, weeks))


_MODES = [MANUAL, ASK, LIFETIME, SCHEDULE, USES, RESET, RISE]


def _schema(new: bool, products: dict[str, str]) -> vol.Schema:
    """What is bought and how a replacement is noticed."""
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
        vol.Required("pack_size", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STOCK)),
        vol.Required("per_use", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STOCK)),
        vol.Required("reorder_at", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_STOCK)),
        vol.Required("lead_days", default=PURCHASE_LEAD_DAYS): vol.All(vol.Coerce(int), vol.Range(min=0, max=365)),
        vol.Required("mode", default=MANUAL): selector.SelectSelector(
            selector.SelectSelectorConfig(options=_MODES, translation_key="mode")
        ),
    }
    if new:
        fields[vol.Required("initial_stock", default=0)] = vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_STOCK))
    return vol.Schema(fields)


def _details_schema(mode: str, recipients: dict[str, str]) -> vol.Schema:
    """Only the fields that the chosen mode needs."""
    fields = {}
    if mode == SCHEDULE:
        fields[vol.Required("weekly_use")] = str
        fields[vol.Optional("weekly_from")] = selector.DateSelector()
        fields[vol.Required("write_off_days", default=list(DEFAULT_WRITE_OFF_DAYS))] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(WEEKDAYS), multiple=True, translation_key="weekday",
                mode=selector.SelectSelectorMode.LIST,
            )
        )
        fields[vol.Required("write_off_time", default=DEFAULT_WRITE_OFF_TIME)] = selector.TimeSelector()
    if mode not in UNSENSED:
        fields[vol.Required("source")] = selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor"))
        fields[vol.Optional("attribute")] = str
    if mode == RESET:
        fields[vol.Required("reset_button")] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain="button")
        )
    if mode == USES:
        fields[vol.Optional("use_minimum")] = vol.Coerce(float)
        fields[vol.Required("uses_per_unit")] = vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STOCK))
    if mode not in UNSENSED:
        fields[vol.Required("depleted_below")] = vol.Coerce(float)
        fields[vol.Optional("replace_below")] = vol.Coerce(float)
    if mode in (RESET, RISE):
        fields[vol.Required("new_at_least")] = vol.Coerce(float)
        fields[vol.Required("minimum_gain", default=1.0)] = vol.Coerce(float)
    if mode != SCHEDULE:
        lifetime = vol.Required if mode == LIFETIME else vol.Optional
        fields[lifetime("lifetime_days")] = vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_LIFETIME_DAYS))
    if mode in (ASK, LIFETIME) or mode not in UNSENSED:
        # Only these modes send questions and reminders.
        fields[vol.Optional("people")] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(value=key, label=name) for key, name in recipients.items()
                ],
                multiple=True, mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
    return vol.Schema(fields)


class ConsumablesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the integration once, with the built-in shopping list."""

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        if is_catalog(config_entry):
            return {PRODUCT_TYPE: ProductFlow}
        return {PRODUCT_TYPE: ProductFlow, ITEM_TYPE: ConsumableFlow}

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        return not is_catalog(config_entry)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return NotifyOptionsFlow()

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


class NotifyOptionsFlow(OptionsFlow):
    """Where to send questions and reminders."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            data = _stripped(user_input)
            if any(
                not is_people(key) and not re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", key)
                for key in as_list(data.get(CONF_NOTIFY))
            ):
                errors[CONF_NOTIFY] = "invalid_notify"
            if not errors:
                return self.async_create_entry(data=data)
        services = self.hass.services.async_services()
        targets = [f"notify.{name}" for name in services.get("notify", {}) if name.startswith("mobile_app_")]
        suggested = dict(user_input or self.config_entry.options)
        chosen = suggested[CONF_NOTIFY] = as_list(suggested.get(CONF_NOTIFY))
        # People and labels first, then phones; a script can be typed in.
        options = choices(self.hass, [key for key in chosen if is_people(key)])
        options |= {target: target for target in sorted(targets)}
        schema = vol.Schema({
            vol.Optional(CONF_NOTIFY): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[selector.SelectOptionDict(value=key, label=label) for key, label in options.items()],
                    multiple=True, custom_value=True, mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(CONF_NOTIFY_TIME, default=DEFAULT_NOTIFY_TIME): selector.TimeSelector(),
            vol.Optional(CONF_NOTIFY_URL): str,
            vol.Optional(CONF_NOTIFY_PICKUP, default=False): selector.BooleanSelector(),
            # Empty: no tasks.
            vol.Optional(CONF_TASKS_LIST): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="todo")
            ),
        })
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )


class ConsumableFlow(ConfigSubentryFlow):
    """Configure the stock and the replacement signal for one item."""

    _basics: dict[str, Any]

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._basics_step(user_input, None)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._basics_step(user_input, self._get_reconfigure_subentry())

    def _basics_step(
        self, user_input: dict[str, Any] | None, current: ConfigSubentry | None,
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        errors = {}
        products = {sub.subentry_id: sub.data["name"] for _, sub in product_subentries(self.hass)}
        if user_input is not None:
            data = _stripped(user_input)
            # A linked product gives its name to the shopping list item.
            data["shopping_label"] = products.get(data.get("product")) or data.get("shopping_label", "")
            for key in ("name", "shopping_label"):
                if not data[key]:
                    errors[key] = "required"
            if any(sub != current and (products.get(sub.data.get("product")) or sub.data["shopping_label"]).casefold()
                   == data["shopping_label"].casefold()
                   for sub in entry.get_subentries_of_type(ITEM_TYPE)):
                errors["shopping_label"] = "duplicate_label"
            if not errors:
                if current is not None:
                    data["initial_stock"] = current.data.get("initial_stock", 0)
                self._basics = data
                return self._details_form(dict(current.data) if current else {}, {})
        return self.async_show_form(
            step_id="user" if current is None else "reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _schema(current is None, self._labels()), user_input or self._suggested(current, products)
            ),
            errors=errors,
            last_step=False,
        )

    async def async_step_details(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        data = _stripped(user_input or {})
        mode = self._basics["mode"]
        errors = {}
        if mode == SCHEDULE:
            weekly = _weekly_use(data["weekly_use"])
            if weekly is None:
                errors["weekly_use"] = "invalid_weekly_use"
            else:
                data["weekly_use"] = weekly
                data.setdefault("weekly_from", dt_util.now().date().isoformat())
            if not data.get("write_off_days"):
                errors["write_off_days"] = "required"
        if mode not in UNSENSED:
            low = data["depleted_below"]
            full = data["uses_per_unit"] if mode == USES else data["new_at_least"]
            gain = data.get("minimum_gain", 1.0)
            if not all(map(math.isfinite, (low, full, gain))) or not 0 < low < full or gain <= 0:
                errors["base"] = "invalid_resource"
            replace_below = data.get("replace_below")
            if replace_below is not None and not 0 < replace_below < full:
                errors["replace_below"] = "invalid_replace_below"
        if mode == USES and "use_minimum" in data and not data.get("attribute"):
            errors["attribute"] = "required"
        if errors:
            return self._details_form(user_input or {}, errors)
        data = self._basics | data
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_and_abort(
                self._get_entry(), self._get_reconfigure_subentry(), title=data["name"], data=data,
            )
        return self.async_create_entry(title=data["name"], data=data)

    def _details_form(self, suggested: dict[str, Any], errors: dict[str, str]) -> SubentryFlowResult:
        return self.async_show_form(
            step_id="details",
            data_schema=self.add_suggested_values_to_schema(
                _details_schema(
                    self._basics["mode"], choices(self.hass, suggested.get("people") or [])
                ),
                suggested,
            ),
            errors=errors,
            description_placeholders={"name": self._basics["name"]},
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
    # No store at all: the product only stays on the shopping list.
    vol.Optional("stores"): selector.SelectSelector(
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
            data["stores"] = list(user_input.get("stores") or [])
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

        suggested = user_input or (dict(current.data) if current else {"stores": [OZON]})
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
