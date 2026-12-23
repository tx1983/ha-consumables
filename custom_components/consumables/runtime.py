"""Track replacement signals, durable stock, and shopping list purchases."""

from asyncio import Lock
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, time, timedelta
import logging
from math import isfinite
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    ASK, CANCELLED, ITEM_TYPE, KEEP_ORDERS, LEARN_MIN_DAYS, LEARN_UNITS, LIFETIME, MANUAL, MAX_STOCK,
    ORDERED, PURCHASE_LEAD_DAYS, RECEIVED, RESET, RISE, SAME_USE_SECONDS, SCHEDULE, OPENED_BY_HAND, UNSENSED, USES,
    WEEK_DONE_HOUR, DEFAULT_WRITE_OFF_DAYS, DEFAULT_WRITE_OFF_TIME, WEEKDAYS,
)
from .catalog import all_products
from .products import Product
from .purchase import ListItem, Purchase, Restock, ShoppingList, Transit, bind, find_item

_LOGGER = logging.getLogger(__name__)
_NO_STATE = ("unknown", "unavailable")
_RESET_WAIT = 15 * 60
SCHEDULE_HORIZON_DAYS = 3650
_RESET_EVENT_ORDER_WINDOW = 30


@dataclass(frozen=True)
class Stock:
    count: int
    purchase: Purchase = field(default_factory=Purchase)
    last_reset: float | None = None
    pending_reset: float | None = None
    before_reset: float | None = None
    used_rise: float | None = None
    replace_by: str | None = None
    low: bool = False
    opened_on: str | None = None
    lasted: tuple[int, ...] = ()
    # The last week written off by the schedule, as its Monday.
    charged_week: str | None = None
    # When the schedule was last written off up to.
    charged_at: str | None = None
    # Uses of the unit in place, and the sensor value that gave the last one.
    uses: int = 0
    last_use: str | None = None
    # Orders on their way, oldest first, and the ones that are over.
    transit: dict[str, Transit] = field(default_factory=dict)
    handled: tuple[str, ...] = ()
    # Pieces a store put in the cart for shopping list items that are not this
    # consumable's own purchase (added with the product's button), by list item.
    units: dict[str, int] = field(default_factory=dict)

    @property
    def on_the_way(self) -> int:
        return sum(order.quantity for order in self.transit.values())

    @property
    def store_status(self) -> str | None:
        """What the store says about the order that is furthest along."""
        orders = [order for order in self.transit.values() if order.status]
        ready = [order for order in orders if order.ready]
        return (ready or orders)[-1].status if orders else None

    @property
    def ready(self) -> bool:
        return any(order.ready for order in self.transit.values())

    def without_transit(self, key: str) -> "Stock":
        """The order is over, whatever came of it."""
        return replace(
            self, transit={other: order for other, order in self.transit.items() if other != key},
            handled=(*(other for other in self.handled if other != key), key)[-KEEP_ORDERS:],
        )

    @classmethod
    def load(cls, stored: Mapping[str, Any]) -> "Stock":
        purchase = dict(stored["purchase"])
        purchase["credited"] = tuple(purchase["credited"])
        purchase["restocks"] = {
            uid: Restock(**restock) for uid, restock in purchase.get("restocks", {}).items()
        }
        if purchase["existing_ids"] is not None:
            purchase["existing_ids"] = tuple(purchase["existing_ids"])
        return cls(**(dict(stored) | {
            "purchase": Purchase(**purchase), "lasted": tuple(stored.get("lasted", ())),
            "transit": {key: Transit(**order) for key, order in stored.get("transit", {}).items()},
            "handled": tuple(stored.get("handled", ())),
            "units": dict(stored.get("units", {})),
        }))


def _timestamp(state: State | None) -> float | None:
    parsed = dt_util.parse_datetime(state.state) if state is not None else None
    return parsed.timestamp() if parsed is not None and parsed.tzinfo else None


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


class Consumable:
    """The settings and live resource of one consumable."""

    def __init__(
        self, subentry: ConfigSubentry, saved: Mapping[str, Any] | None, product: Product | None = None,
    ) -> None:
        self.id = subentry.subentry_id
        self.name = subentry.title
        self.product = product
        self.label = product.name if product else subentry.data["shopping_label"]
        self.pack = subentry.data["pack_size"]
        # Stock counts replacements; a pack is counted in pieces.
        self.per_use = max(1, int(subentry.data.get("per_use") or 1))
        # Buy as soon as this few spares are left, instead of waiting for the last one.
        self.reorder_at = max(0, int(subentry.data.get("reorder_at") or 0))
        self.lead_days = max(0, int(subentry.data.get("lead_days", PURCHASE_LEAD_DAYS)))
        self.mode = subentry.data["mode"]
        self.source = subentry.data.get("source") if self.mode not in UNSENSED else None
        self.attribute = subentry.data.get("attribute") or None
        self.button = subentry.data.get("reset_button") if self.mode == RESET else None
        self.low = subentry.data.get("depleted_below", 0.0)
        self.full = subentry.data.get("new_at_least", 0.0)
        # Remind to replace the unit below this, which may be later than buying a spare.
        self.replace_below: float | None = (
            subentry.data.get("replace_below") if self.mode not in UNSENSED else None
        )
        self.minimum_gain = subentry.data.get("minimum_gain", 1.0)
        # The schedule form has no service life; ignore one left from another mode.
        self.lifetime: int | None = (subentry.data.get("lifetime_days") or None) if self.mode != SCHEDULE else None
        # Pieces used week by week, repeating from the given week.
        self.weekly = tuple(
            int(part) for part in subentry.data.get("weekly_use", "").split(",") if part.strip()
        ) if self.mode == SCHEDULE else ()
        start = subentry.data.get("weekly_from")
        self.weekly_from = _monday(date.fromisoformat(start) if start else date(2026, 1, 5))
        # The week's pieces are written off one a day on these days, the rest on the last one.
        days = subentry.data.get("write_off_days") or DEFAULT_WRITE_OFF_DAYS
        self.write_off_days = sorted({WEEKDAYS.index(day) for day in days if day in WEEKDAYS}) or [6]
        self.write_off_time = time.fromisoformat(subentry.data.get("write_off_time") or DEFAULT_WRITE_OFF_TIME)
        self.uses_per_unit = int(subentry.data.get("uses_per_unit") or 0) if self.mode == USES else 0
        self.people: list[str] = subentry.data.get("people") or []
        self.use_minimum: float | None = subentry.data.get("use_minimum")
        if saved is None:
            self.stock = Stock(subentry.data.get("initial_stock", 0))
        else:
            self.stock = Stock.load(saved["stock"])
            if saved["inputs"] != self.inputs:
                self.stock = replace(
                    self.stock, last_reset=None, pending_reset=None, before_reset=None, used_rise=None,
                    charged_week=None, charged_at=None, uses=0, last_use=None,
                )
        self.remaining: float | None = None
        self.recent_rise: float | None = None
        self.count_uses()

    def count_uses(self) -> None:
        if self.mode == USES:
            self.remaining = self.uses_per_unit - self.stock.uses

    def is_use(self, state: State) -> bool:
        """This sensor value stands for a use that is not counted yet."""
        last = self.stock.last_use
        if last is None or state.state == last:
            return False
        new_time, last_time = dt_util.parse_datetime(state.state), dt_util.parse_datetime(last)
        if new_time is not None and last_time is not None:
            if (new_time - last_time).total_seconds() < SAME_USE_SECONDS:
                return False
        if self.attribute is None or self.use_minimum is None:
            return True
        value = self.read_resource(state)
        return value is not None and value >= self.use_minimum

    def week_use(self, monday: date) -> int:
        if monday < self.weekly_from:
            return 0
        return self.weekly[(monday - self.weekly_from).days // 7 % len(self.weekly)]

    def write_offs(self, after: datetime, until: datetime) -> list[tuple[datetime, int]]:
        """The write-offs due after one moment up to and including another."""
        found = []
        week = _monday(after.date())
        while week <= until.date():
            use = self.week_use(week)
            # One a day, in order; what is left goes on the last day.
            shares = [0] * len(self.write_off_days)
            for piece in range(use):
                shares[min(piece, len(shares) - 1)] += 1
            for day, share in zip(self.write_off_days, shares):
                moment = datetime.combine(week + timedelta(days=day), self.write_off_time, tzinfo=until.tzinfo)
                if after < moment <= until:
                    found.append((moment, share))
            week += timedelta(days=7)
        return found

    def uses(self, pieces: int) -> int:
        """Replacements a purchase of this many pieces brings."""
        return max(1, pieces // self.per_use) if pieces > 0 else 0

    @property
    def inputs(self) -> list[str | None]:
        return [self.mode, self.source, self.attribute, self.button]

    @property
    def signal(self) -> str:
        return f"consumables_item_{self.id}"

    @property
    def replace_by(self) -> date | None:
        raw = self.stock.replace_by
        if self.mode == SCHEDULE:
            return None
        return date.fromisoformat(raw) if raw else None

    @property
    def days_left(self) -> int | None:
        if self.mode == SCHEDULE:
            return self._runs_out_in()
        replace_by = self.replace_by
        return (replace_by - dt_util.now().date()).days if replace_by else None

    def _runs_out_in(self) -> int | None:
        """Days until the schedule uses up the stock."""
        if not any(self.weekly):
            return None
        now = dt_util.now()
        if self.stock.count <= 0:
            return 0
        used = 0
        for moment, share in self.write_offs(now, now + timedelta(days=SCHEDULE_HORIZON_DAYS)):
            used += share
            if used >= self.stock.count:
                return (moment.date() - now.date()).days
        return None

    @property
    def due_soon(self) -> bool:
        days = self.days_left
        return days is not None and days <= self.lead_days

    def installed(self, stock: Stock) -> Stock:
        """A new unit is in use: its service life starts today."""
        today = dt_util.now().date()
        lasted = stock.lasted
        if stock.opened_on:
            days = (today - date.fromisoformat(stock.opened_on)).days
            if days >= LEARN_MIN_DAYS:
                lasted = (*lasted, days)[-LEARN_UNITS:]
        life = self.lifetime
        if self.mode == ASK and lasted:
            # Nothing measures the unit, so learn from how long the past ones lasted.
            life = round(sum(lasted) / len(lasted))
        return replace(
            stock, low=False, uses=0, opened_on=today.isoformat(), lasted=lasted,
            replace_by=(today + timedelta(days=life)).isoformat() if life else None,
        )

    @property
    def needs_purchase(self) -> bool:
        if self.stock.count + self.stock.on_the_way > self.reorder_at:
            return False
        if self.reorder_at:
            return True
        if self.stock.low:
            return True
        if self.mode == ASK:
            return False
        if self.mode in (MANUAL, SCHEDULE) or self.due_soon:
            return True
        return (
            self.stock.pending_reset is None
            and self.remaining is not None
            and self.remaining < self.low
        )

    @property
    def should_ask(self) -> bool:
        """The unit in use has probably run low, but only a person can tell."""
        return (
            self.mode == ASK and self.stock.count + self.stock.on_the_way == 0 and not self.stock.low
            and self.stock.purchase.uid is None and self.due_soon
        )

    @property
    def worn(self) -> bool:
        """The resource says that the unit in use has to be replaced."""
        return (
            self.replace_below is not None and self.stock.pending_reset is None
            and self.remaining is not None and self.remaining < self.replace_below
        )

    def read_resource(self, state: State | None) -> float | None:
        if state is None or state.state in _NO_STATE:
            return None
        raw = state.attributes.get(self.attribute) if self.attribute else state.state
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return None
        return value if isfinite(value) else None

    def is_rise(self, old: float | None, new: float | None) -> bool:
        return old is not None and new is not None and new >= self.full and new - old >= self.minimum_gain


class Inventory:
    """Serialize local updates and reconcile list items with a durable inventory."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.subentries = entry.get_subentries_of_type(ITEM_TYPE)
        self.shopping = ShoppingList(hass, entry.data["shopping_list"])
        self.store: Store[dict[str, Any]] = Store(hass, 1, f"consumables.{entry.entry_id}", atomic_writes=True)
        self.items: dict[str, Consumable] = {}
        # Called when an order may be picked up, if someone wants to know.
        self.on_ready: Any = None
        self._lock = Lock()
        self._reset_requests: set[str] = set()
        self._unsub = []
        self._stopped = False
        self._today: date | None = None

    @property
    def products(self) -> dict[str, Product]:
        """Products of all categories."""
        return all_products(self.hass)

    async def async_load(self) -> None:
        saved = await self.store.async_load() or {}
        products = self.products
        for subentry in self.subentries:
            item = Consumable(
                subentry, saved.get(subentry.subentry_id), products.get(subentry.data.get("product")),
            )
            self.items[item.id] = item
            if item.mode == USES:
                state = self.hass.states.get(item.source)
                if item.stock.last_use is None and state is not None and state.state not in _NO_STATE:
                    # The current value was there before counting began.
                    item.stock = replace(item.stock, last_use=state.state)
            elif item.source:
                item.remaining = item.read_resource(self.hass.states.get(item.source))
            if item.button and item.stock.last_reset is None:
                item.stock = replace(item.stock, last_reset=_timestamp(self.hass.states.get(item.button)))
            if item.lifetime is not None and item.stock.replace_by is None:
                # Service life was just enabled: treat the unit in use as new.
                # The replace-by date entity corrects this.
                # Its real age is unknown, so it must not count towards learning.
                item.stock = replace(item.installed(item.stock), opened_on=item.stock.opened_on)
        if saved != self._snapshot():
            await self.store.async_save(self._snapshot())

    def async_start(self) -> None:
        sources = {
            entity_id for item in self.items.values()
            for entity_id in (item.source, item.button) if entity_id
        }
        if sources:
            self._unsub.append(async_track_state_change_event(self.hass, sources, self._async_source_event))
        self._unsub.append(
            self.hass.bus.async_listen("shopping_list_updated", self._async_list_event)
        )
        self._unsub.append(
            async_track_time_interval(self.hass, self._async_tick, timedelta(minutes=1))
        )
        self.hass.async_create_task(self._async_tick(dt_util.utcnow()))

    async def async_close(self) -> None:
        self._stopped = True
        for unsubscribe in self._unsub:
            unsubscribe()
        async with self._lock:
            pass

    def _snapshot(self, changed: Consumable | None = None, stock: Stock | None = None) -> dict[str, Any]:
        return {
            item.id: {
                "inputs": item.inputs,
                "stock": asdict(stock if item is changed and stock is not None else item.stock),
            }
            for item in self.items.values()
        }

    async def _async_commit(self, item: Consumable, stock: Stock) -> None:
        if stock != item.stock:
            await self.store.async_save(self._snapshot(item, stock))
            item.stock = stock
            item.count_uses()
            async_dispatcher_send(self.hass, item.signal)

    async def async_set_stock(self, item: Consumable, count: int) -> None:
        async with self._lock:
            if self._stopped:
                return
            stock = item.stock
            if count > stock.count:
                # What was on its way is in this count.
                stock = self._take_transit(stock, count - stock.count)
            purchase = stock.purchase
            if count > item.stock.count and (purchase.uid is not None or purchase.existing_ids is not None):
                # The new count already includes the restock. A checkmark can still close the list item.
                purchase = replace(purchase, quantity=0)
            if count > item.stock.count:
                purchase = replace(purchase, restocks={
                    uid: replace(restock, quantity=0) if restock.applied is None else restock
                    for uid, restock in purchase.restocks.items()
                })
            await self._async_commit(
                item, replace(stock, count=count, purchase=purchase, low=stock.low and count == 0)
            )
            await self._async_reconcile(item)

    async def async_report_opened(self, item: Consumable) -> str:
        """Record an opening or request the configured hardware resource reset."""
        if item.mode == RESET:
            return await self._async_request_reset(item)
        if item.mode not in OPENED_BY_HAND:
            return "automatic"
        if self._stopped:
            return "unavailable"
        await self.async_replace_manually(item)
        return "opened"

    async def _async_request_reset(self, item: Consumable) -> str:
        """Press the reset button; only the existing sensor handler writes off stock."""
        button = item.button
        if self._stopped or not button:
            return "unavailable"
        if button in self._reset_requests:
            return "reset_pending"
        now = dt_util.utcnow().timestamp()
        stock = item.stock
        if stock.pending_reset is not None and now <= stock.pending_reset + _RESET_WAIT:
            return "reset_pending"
        state = self.hass.states.get(button)
        if state is None or state.state == "unavailable":
            return "unavailable"
        # A repeated command immediately after a completed or manual reset
        # must not reset the newly installed part again.
        pressed = _timestamp(state)
        if pressed is not None and 0 <= now - pressed <= _RESET_EVENT_ORDER_WINDOW:
            return "reset_pending"
        self._reset_requests.add(button)
        try:
            # Do not hold the inventory lock: button and resource events must
            # be processed by _async_source_event, including during this call.
            await self.hass.services.async_call(
                "button", "press", {"entity_id": button}, blocking=True,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Could not request reset for %s: %s", item.name, err)
            return "unavailable"
        finally:
            self._reset_requests.discard(button)
        return "reset_requested"

    async def async_replace_manually(self, item: Consumable) -> None:
        async with self._lock:
            if not self._stopped:
                stock = item.installed(item.stock)
                await self._async_commit(item, replace(stock, count=max(0, stock.count - 1)))
                await self._async_reconcile(item)

    async def async_add_product(self, product: Product) -> bool:
        """Put a product on the shopping list unless it is already there; True if added."""
        return await self.async_add_title(product.name)

    async def async_add_title(self, name: str) -> bool:
        """Put a line on the shopping list unless it is already there; True if added."""
        async with self._lock:
            if self._stopped:
                return False
            items = await self.shopping.async_items()
            title = name.strip().casefold()
            if any(not row.completed and row.title.strip().casefold() == title for row in items.values()):
                return False
            await self.shopping.async_add(name.strip())
            return True

    async def async_report_low(self, item: Consumable) -> str:
        """Someone says the unit in use is running low: buy one unless there is a spare."""
        async with self._lock:
            if self._stopped:
                return "unavailable"
            stock = item.stock
            if stock.count > 0:
                return "in_stock"
            if stock.on_the_way:
                return "on_the_way"
            if stock.purchase.uid is not None:
                return "already_listed"
            await self._async_commit(
                item, replace(stock, low=True, purchase=replace(stock.purchase, dismissed=False))
            )
            await self._async_reconcile(item)
            return "added" if item.stock.purchase.uid is not None else "pending"

    async def async_set_purchase_units(self, uid: str, units: int) -> str | None:
        """A store says how many units the purchase for this list item really brings."""
        async with self._lock:
            if self._stopped:
                return None
            for item in self.items.values():
                stock = item.stock
                purchase = stock.purchase
                if purchase.uid == uid and uid not in purchase.credited:
                    # Zero means the stock was already raised by hand: keep it.
                    if purchase.quantity:
                        await self._async_commit(
                            item, replace(stock, purchase=replace(purchase, quantity=item.uses(units)))
                        )
                    return item.name
                restock = purchase.restocks.get(uid)
                if restock is not None:
                    if restock.quantity:
                        count = stock.count
                        applied = restock.applied
                        if applied is not None:
                            base = count - applied
                            applied = min(MAX_STOCK - base, item.uses(units))
                            count = base + applied
                        restocks = purchase.restocks | {uid: Restock(item.uses(units), applied)}
                        await self._async_commit(item, replace(
                            stock, count=count, purchase=replace(purchase, restocks=restocks),
                        ))
                    return item.name
            # A list item of its own, put there with the product's button.
            row = (await self.shopping.async_items()).get(uid)
            item = self._labelled(row.title) if row is not None else None
            if item is None:
                return None
            kept = {key: value for key, value in item.stock.units.items() if key != uid}
            kept = dict(list(kept.items())[-(KEEP_ORDERS - 1):]) | {uid: units}
            await self._async_commit(item, replace(item.stock, units=kept))
            return item.name

    @staticmethod
    def _take_transit(stock: Stock, quantity: int, *, newest: bool = False) -> Stock:
        """Remove this much from the orders on their way."""
        for key in sorted(stock.transit, key=list(stock.transit).index, reverse=newest):
            order = stock.transit[key]
            if order.quantity > quantity:
                if quantity > 0:
                    stock = replace(stock, transit=stock.transit | {
                        key: replace(order, quantity=order.quantity - quantity),
                    })
                break
            quantity -= order.quantity
            stock = stock.without_transit(key)
        return stock

    async def async_report_ordered(self, item: Consumable) -> None:
        """Someone ordered it themselves."""
        async with self._lock:
            if not self._stopped:
                await self._async_order(item, self._own_key())

    async def async_report_received(self, item: Consumable) -> None:
        """Someone received the oldest order."""
        async with self._lock:
            if not self._stopped and item.stock.transit:
                await self._async_receive(item, next(iter(item.stock.transit)))

    async def async_set_on_the_way(self, item: Consumable, quantity: int) -> None:
        """Correct by hand how much is on its way."""
        async with self._lock:
            if self._stopped:
                return
            stock = item.stock
            change = quantity - stock.on_the_way
            if change < 0:
                await self._async_commit(item, self._take_transit(stock, -change, newest=True))
                await self._async_reconcile(item)
            elif change > 0 and stock.transit:
                key, order = list(stock.transit.items())[-1]
                order = replace(order, quantity=order.quantity + change)
                await self._async_commit(item, replace(stock, transit=stock.transit | {key: order}))
            elif change > 0:
                await self._async_order(item, self._own_key(), change)

    @staticmethod
    def _own_key() -> str:
        return f"own:{dt_util.utcnow().timestamp()}"

    async def async_report_order(
        self, key: str, status: str, *, uid: str | None = None, title: str | None = None,
        store: str | None = None, code: str | None = None,
        store_status: str | None = None, ready: bool = False, units: int | None = None,
    ) -> tuple[str, str | None]:
        """A store says what became of an order; saying it again changes nothing.

        units is how many pieces the order brings, when the store knows it.
        """
        async with self._lock:
            if self._stopped:
                return "unavailable", None
            for item in self.items.values():
                if key in item.stock.handled:
                    return "unchanged", item.name
                if key in item.stock.transit and status == ORDERED:
                    order = item.stock.transit[key]
                    changed = replace(
                        order, status=store_status or order.status, ready=ready,
                        quantity=item.uses(units) if units else order.quantity,
                    )
                    if changed == order:
                        return "unchanged", item.name
                    await self._async_commit(
                        item, replace(item.stock, transit=item.stock.transit | {key: changed}),
                    )
                    if ready and not order.ready:
                        self._tell_ready(item, changed)
                    return "updated", item.name
                if key in item.stock.transit:
                    if status == RECEIVED:
                        await self._async_receive(item, key)
                    else:
                        await self._async_cancel(item, key)
                    return status, item.name
            if status == CANCELLED:
                return "not_found", None
            listed = None
            if uid is not None:
                for item in self.items.values():
                    restock = item.stock.purchase.restocks.get(uid)
                    if restock is not None and restock.applied is not None:
                        # Ticked off as bought, so it is in stock already.
                        return "unchanged", item.name
                listed = next((item for item in self.items.values() if item.stock.purchase.uid == uid), None)
            item = listed or self._ordered_item(title, store, code)
            if item is None:
                return "not_found", None
            # A store item from the shopping list was put there on purpose, even with
            # stock to spare (the product's button): its order counts.
            if listed is None and uid is None and (
                # Nobody waits for it, or it may have been counted long ago.
                status == RECEIVED or item.stock.purchase.uid is None and not item.needs_purchase
            ):
                return "ignored", item.name
            quantity = item.uses(units) if units else None
            if quantity is None and listed is None and uid is not None:
                # The store said how many pieces it put in the cart; else one pack.
                quantity = item.uses(item.stock.units.get(uid) or item.pack)
            await self._async_order(item, key, quantity, store_status=store_status, ready=ready)
            if uid in item.stock.units:
                units = {other: n for other, n in item.stock.units.items() if other != uid}
                await self._async_commit(item, replace(item.stock, units=units))
            if status == RECEIVED and key in item.stock.transit:
                await self._async_receive(item, key)
            elif ready and key in item.stock.transit:
                self._tell_ready(item, item.stock.transit[key])
            return status, item.name

    def _tell_ready(self, item: Consumable, order: Transit) -> None:
        if self.on_ready is not None:
            self.hass.async_create_task(self.on_ready(item, order.status))

    def _ordered_item(self, title: str | None, store: str | None, code: str | None) -> Consumable | None:
        for item in self.items.values():
            if item.product is not None and store is not None and code is not None:
                if code in [part.strip() for part in item.product.codes.get(store, "").split(",")]:
                    return item
        return self._labelled(title)

    def _labelled(self, title: str | None) -> Consumable | None:
        if title is None:
            return None
        wanted = title.strip().casefold()
        return next((item for item in self.items.values() if item.label.strip().casefold() == wanted), None)

    async def _async_order(
        self, item: Consumable, key: str, quantity: int | None = None, *,
        store_status: str | None = None, ready: bool = False,
    ) -> None:
        """It is on its way: off the list, but not in stock yet."""
        stock = item.stock
        purchase = stock.purchase
        uid = purchase.uid
        if quantity is None:
            # A store may have told how much the purchase brings; zero is already in stock.
            quantity = purchase.quantity if uid is not None else 1
        closed = replace(
            purchase.without_order, dismissed=False,
            credited=(*purchase.credited, uid) if uid is not None else purchase.credited,
        )
        if quantity:
            stock = replace(stock, transit=stock.transit | {key: Transit(quantity, uid, store_status, ready)})
        else:
            stock = stock.without_transit(key)
        await self._async_commit(item, replace(stock, purchase=closed))
        if uid is not None:
            await self._async_tick_off(item, uid, True)

    async def _async_receive(self, item: Consumable, key: str) -> None:
        stock = item.stock
        count = min(MAX_STOCK, stock.count + stock.transit[key].quantity)
        await self._async_commit(item, replace(stock.without_transit(key), count=count, low=False))

    async def _async_cancel(self, item: Consumable, key: str) -> None:
        """It will not come: buy it again if it is still needed."""
        uid = item.stock.transit[key].uid
        stock = item.stock.without_transit(key)
        purchase = replace(
            stock.purchase, dismissed=False,
            credited=tuple(other for other in stock.purchase.credited if other != uid),
        )
        await self._async_commit(item, replace(stock, purchase=purchase))
        if uid is not None and item.needs_purchase and purchase.uid is None:
            await self._async_tick_off(item, uid, False)
        await self._async_reconcile(item)

    async def _async_tick_off(self, item: Consumable, uid: str, completed: bool) -> None:
        try:
            await self.shopping.async_set_completed(uid, completed)
        except HomeAssistantError as err:
            _LOGGER.debug("Could not update the list item of %s: %s", item.name, err)

    async def async_postpone(self, item: Consumable, days: int) -> None:
        """Ask again this many days from now."""
        await self.async_set_replace_by(
            item, dt_util.now().date() + timedelta(days=days + item.lead_days)
        )

    async def async_set_replace_by(self, item: Consumable, value: date | None) -> None:
        async with self._lock:
            if not self._stopped:
                await self._async_commit(
                    item, replace(item.stock, replace_by=value.isoformat() if value else None)
                )
                await self._async_reconcile(item)

    async def _async_source_event(self, event: Event[EventStateChangedData]) -> None:
        entity = event.data["entity_id"]
        async with self._lock:
            if self._stopped:
                return
            for item in self.items.values():
                if entity == item.source and item.mode == USES:
                    await self._async_use(item, event.data["new_state"])
                elif entity == item.source:
                    await self._async_resource(item, event)
                elif entity == item.button:
                    await self._async_reset(item, event.data["new_state"])
                else:
                    continue
                await self._async_reconcile(item)

    async def _async_use(self, item: Consumable, state: State | None) -> None:
        if state is None or state.state in _NO_STATE:
            return
        if item.stock.last_use is None:
            await self._async_commit(item, replace(item.stock, last_use=state.state))
        elif item.is_use(state):
            await self._async_commit(
                item, replace(item.stock, uses=item.stock.uses + 1, last_use=state.state)
            )

    async def _async_write_off(self, item: Consumable) -> None:
        """Take what the schedule used, weeks missed while Home Assistant was off included."""
        stock = item.stock
        now = dt_util.now()
        if stock.charged_at is not None:
            after = datetime.fromisoformat(stock.charged_at)
        elif stock.charged_week is not None:
            # Saved before write-off days existed: that week ended on Sunday evening.
            sunday = date.fromisoformat(stock.charged_week) + timedelta(days=6)
            after = datetime.combine(sunday, time(WEEK_DONE_HOUR), tzinfo=now.tzinfo)
        else:
            # New: only what is still to come.
            await self._async_commit(item, replace(stock, charged_at=now.isoformat()))
            return
        due = item.write_offs(after, now)
        if due:
            used = sum(share for _, share in due)
            await self._async_commit(
                item, replace(stock, count=max(0, stock.count - used), charged_at=now.isoformat()),
            )

    async def _async_resource(self, item: Consumable, event: Event[EventStateChangedData]) -> None:
        old = item.read_resource(event.data["old_state"])
        new = item.read_resource(event.data["new_state"])
        stock = item.stock
        now = event.time_fired.timestamp()
        item.remaining = new
        if item.is_rise(old, new):
            item.recent_rise = now
            if item.mode == RISE:
                stock = item.installed(stock)
                await self._async_commit(item, replace(stock, count=max(0, stock.count - 1)))
        if (
            item.mode == RESET and stock.pending_reset is not None
            and stock.pending_reset <= now <= stock.pending_reset + _RESET_WAIT
            and item.is_rise(stock.before_reset, new)
        ):
            await self._async_finish_reset(item, now)
        async_dispatcher_send(self.hass, item.signal)

    async def _async_reset(self, item: Consumable, state: State | None) -> None:
        pressed = _timestamp(state)
        stock = item.stock
        if pressed is None or (stock.last_reset is not None and pressed <= stock.last_reset):
            return
        if dt_util.utcnow().timestamp() - pressed > _RESET_WAIT:
            await self._async_commit(item, replace(stock, last_reset=pressed))
            return
        if stock.pending_reset is not None and pressed <= stock.pending_reset + _RESET_WAIT:
            await self._async_commit(item, replace(stock, last_reset=pressed))
            return
        await self._async_commit(
            item, replace(stock, last_reset=pressed, pending_reset=pressed, before_reset=item.remaining)
        )
        rise = item.recent_rise
        if (
            rise is not None and abs(rise - pressed) <= _RESET_EVENT_ORDER_WINDOW
            and (stock.used_rise is None or rise > stock.used_rise)
            and item.remaining is not None and item.remaining >= item.full
        ):
            await self._async_finish_reset(item, rise)

    async def _async_finish_reset(self, item: Consumable, rise: float) -> None:
        stock = item.installed(item.stock)
        await self._async_commit(
            item, replace(
                stock, count=max(0, stock.count - 1), pending_reset=None,
                before_reset=None, used_rise=rise,
            ),
        )

    async def _async_list_event(self, event: Event) -> None:
        action = event.data.get("action")
        if action not in {"add", "update", "complete", "update_list", "remove", "clear"}:
            return
        updated = event.data.get("item", {})
        completed_id = updated.get("id") if updated.get("complete") and action in {"update", "complete"} else None
        async with self._lock:
            if self._stopped:
                return
            for item in self.items.values():
                if completed_id is not None and item.stock.purchase.uid == completed_id:
                    await self._async_credit(item, completed_id)
                await self._async_reconcile(item)

    async def _async_tick(self, _now: Any) -> None:
        async with self._lock:
            if self._stopped:
                return
            today = dt_util.now().date()
            new_day = today != self._today
            self._today = today
            for item in self.items.values():
                if new_day and (item.replace_by is not None or item.weekly):
                    async_dispatcher_send(self.hass, item.signal)
                if item.weekly:
                    await self._async_write_off(item)
                stock = item.stock
                if stock.pending_reset is not None:
                    await self._async_recover_reset(item, stock)
                await self._async_reconcile(item)

    async def _async_recover_reset(self, item: Consumable, stock: Stock) -> None:
        """Use the current observation if a reset was pending during a reload."""
        if stock.pending_reset is None or item.source is None:
            return
        cutoff = stock.pending_reset + _RESET_WAIT
        state = self.hass.states.get(item.source)
        if state is not None:
            observed = state.last_updated.timestamp()
            if (
                stock.pending_reset <= observed <= cutoff
                and item.is_rise(stock.before_reset, item.read_resource(state))
            ):
                item.remaining = item.read_resource(state)
                await self._async_finish_reset(item, observed)
                return
        if dt_util.utcnow().timestamp() > cutoff:
            await self._async_commit(item, replace(stock, pending_reset=None, before_reset=None))

    async def _async_reconcile(self, item: Consumable) -> None:
        try:
            await self._async_reconcile_purchase(item)
        except HomeAssistantError as err:
            _LOGGER.debug("Could not reconcile shopping for %s: %s", item.name, err)

    async def _async_reconcile_purchase(self, item: Consumable) -> None:
        stock = item.stock
        purchase = stock.purchase
        # A known replenishment or refreshed resource ends a dismissed shortage.
        if purchase.dismissed and (
            stock.count > item.reorder_at
            or item.remaining is not None and item.remaining >= item.low and not item.due_soon
            or item.mode == LIFETIME and not item.needs_purchase
        ):
            purchase = replace(purchase, dismissed=False)
            await self._async_commit(item, replace(stock, purchase=purchase))
            stock = item.stock
        if not (
            purchase.restocks or purchase.uid or purchase.existing_ids is not None
            or item.needs_purchase and not purchase.dismissed
        ):
            return

        items = await self.shopping.async_items()
        await self._async_reconcile_restocks(item, items)
        stock = item.stock
        purchase = stock.purchase
        if purchase.uid is not None:
            await self._async_process_linked(item, items)
            return

        if purchase.existing_ids is None:
            if not item.needs_purchase or purchase.dismissed:
                return
            if any(restock.applied is None for restock in purchase.restocks.values()):
                return
            match = find_item(items, item.label, (), open_only=True)
            if match is not None and match.uid in purchase.credited:
                return
            # One replacement until a store reports what the pack really holds.
            # The pack size is only a wish for the store search.
            purchase = replace(purchase, quantity=1, label=item.label)
            if match is not None:
                await self._async_commit(item, replace(stock, purchase=bind(purchase, match)))
                await self._async_process_linked(item, items)
                return
            purchase = replace(purchase, existing_ids=tuple(items))
            await self._async_commit(item, replace(stock, purchase=purchase))
            stock = item.stock

        match = find_item(items, purchase.label, purchase.existing_ids, open_only=False)
        if match is None:
            if not item.needs_purchase:
                await self._async_commit(item, replace(stock, purchase=purchase.without_order))
                return
            await self.shopping.async_add(purchase.label)
            items = await self.shopping.async_items()
            match = find_item(items, purchase.label, purchase.existing_ids, open_only=False)
        if match is not None:
            await self._async_commit(item, replace(stock, purchase=bind(purchase, match)))
            await self._async_process_linked(item, items)

    async def _async_reconcile_restocks(self, item: Consumable, items: dict[str, ListItem]) -> None:
        stock = item.stock
        count = stock.count
        restocks = {}
        for uid, restock in stock.purchase.restocks.items():
            row = items.get(uid)
            if row is None:
                continue
            if row.completed and restock.applied is None:
                applied = min(MAX_STOCK - count, restock.quantity)
                count += applied
                restock = replace(restock, applied=applied)
            elif not row.completed and restock.applied is not None:
                count = max(0, count - restock.applied)
                restock = replace(restock, applied=None)
            restocks[uid] = restock
        await self._async_commit(
            item, replace(stock, count=count, purchase=replace(stock.purchase, restocks=restocks))
        )

    async def _async_process_linked(self, item: Consumable, items: dict[str, ListItem]) -> None:
        stock = item.stock
        purchase = stock.purchase
        linked = items.get(purchase.uid)
        if linked is None:
            await self._async_commit(
                item, replace(stock, purchase=replace(purchase.without_order, dismissed=item.needs_purchase))
            )
        elif linked.completed:
            await self._async_credit(item, linked.uid)

    async def _async_credit(self, item: Consumable, uid: str) -> None:
        stock = item.stock
        purchase = stock.purchase
        if purchase.uid != uid or uid in purchase.credited:
            return
        applied = min(MAX_STOCK - stock.count, purchase.quantity)
        closed = replace(
            purchase.without_order,
            credited=(*purchase.credited, uid),
            restocks=purchase.restocks | {uid: Restock(purchase.quantity, applied)},
        )
        await self._async_commit(
            item, replace(stock, count=stock.count + applied, purchase=closed, low=False)
        )
