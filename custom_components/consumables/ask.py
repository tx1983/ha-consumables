"""Ask on the phone about units that run out, and remind about due replacements."""

from datetime import time
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_change

from .const import (
    CONF_NOTIFY, CONF_NOTIFY_PICKUP, CONF_NOTIFY_TIME, CONF_NOTIFY_URL, DEFAULT_NOTIFY_TIME, LIFETIME,
    POSTPONE_DAYS, PURCHASE_LEAD_DAYS,
)
from .recipients import as_list, targets
from .runtime import Consumable, Inventory

_LOGGER = logging.getLogger(__name__)
_ACTION_EVENT = "mobile_app_notification_action"
_YES = "CONSUMABLES_YES"
_LATER = "CONSUMABLES_LATER"

_TEXT = {
    "en": {
        "ask_title": "🧴 {name}: running out?",
        "ask": "It should be about time to order. Check how much is left.",
        "yes": "Yes, order",
        "later": "Still enough",
        "due_title": "🔧 {name}: replace by {date}",
        "due_spare": "There is a spare at home.",
        "due_coming": "A new one is on its way.",
        "ready_title": "📦 {name}: ready for pickup",
        "ready": "The order may be picked up.",
        "due_listed": "A new one is on the shopping list.",
        "due_none": "There is no spare.",
        "worn_title": "🔧 {name}: time to replace",
        "worn": "Resource left: {left}.",
        "today_title": "🔧 {name}: replace today",
        "today": "After replacing it, press Opened a new unit.",
    },
    "ru": {
        "ask_title": "🧴 {name} скоро закончится?",
        "ask": "По расчёту пора заказывать. Проверьте, сколько осталось.",
        "yes": "Да, заказать",
        "later": "Ещё есть",
        "due_title": "🔧 {name}: заменить до {date}",
        "due_spare": "Запасной дома есть.",
        "due_coming": "Новый уже едет.",
        "ready_title": "📦 {name}: можно забирать",
        "ready": "Заказ можно забирать.",
        "due_listed": "Новый уже в списке покупок.",
        "due_none": "Запасного нет.",
        "worn_title": "🔧 {name}: пора заменить",
        "worn": "Осталось ресурса: {left}.",
        "today_title": "🔧 {name}: сегодня пора заменить",
        "today": "После замены нажмите «Открыл новый».",
    },
}


class Asker:
    """Send the questions once a day and act on the answers."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, inventory: Inventory) -> None:
        self.hass = hass
        self.inventory = inventory
        self.default = as_list(entry.options.get(CONF_NOTIFY))
        self.time: str = entry.options.get(CONF_NOTIFY_TIME, DEFAULT_NOTIFY_TIME)
        self.url: str = entry.options.get(CONF_NOTIFY_URL, "")
        self.pickup = bool(entry.options.get(CONF_NOTIFY_PICKUP))
        self.text = _TEXT["ru" if hass.config.language == "ru" else "en"]

    def async_start(self) -> list[CALLBACK_TYPE]:
        listeners: list[CALLBACK_TYPE] = []
        if self.pickup:
            self.inventory.on_ready = self._async_ready

            def _stop() -> None:
                self.inventory.on_ready = None

            listeners.append(_stop)
        if not self.default and not any(item.people for item in self.inventory.items.values()):
            return listeners
        at = time.fromisoformat(self.time)
        return [
            *listeners,
            async_track_time_change(
                self.hass, self._async_daily, hour=at.hour, minute=at.minute, second=at.second,
            ),
            self.hass.bus.async_listen(_ACTION_EVENT, self._async_answer),
        ]

    async def _async_daily(self, _now: Any) -> None:
        for item in self.inventory.items.values():
            if item.should_ask:
                await self._async_send(
                    item, self.text["ask_title"].format(name=item.name), self.text["ask"], ask=True,
                )
            elif item.mode == LIFETIME and item.days_left == PURCHASE_LEAD_DAYS:
                title = self.text["due_title"].format(name=item.name, date=f"{item.replace_by:%d.%m.%Y}")
                await self._async_send(item, title, self._spare(item))
            elif item.mode == LIFETIME and item.days_left == 0:
                await self._async_send(
                    item, self.text["today_title"].format(name=item.name), self.text["today"],
                )
            elif item.worn:
                # Every day until the resource recovers after the replacement.
                left = self.text["worn"].format(left=f"{item.remaining:g}")
                await self._async_send(
                    item, self.text["worn_title"].format(name=item.name), f"{left} {self._spare(item)}",
                )

    async def _async_ready(self, item: Consumable, status: str | None) -> None:
        data: dict[str, Any] = {"tag": f"{self._tag(item)}_pickup"}
        if self.url:
            data |= {"clickAction": self.url, "url": self.url}
        await self._async_notify(item, {
            "title": self.text["ready_title"].format(name=item.name),
            "message": f"{status}." if status else self.text["ready"],
            "data": data,
        })

    def _spare(self, item: Consumable) -> str:
        if item.stock.count:
            return self.text["due_spare"]
        if item.stock.on_the_way:
            return self.text["due_coming"]
        if item.stock.purchase.uid is not None:
            return self.text["due_listed"]
        return self.text["due_none"]

    async def _async_send(self, item: Consumable, title: str, message: str, *, ask: bool = False) -> None:
        data: dict[str, Any] = {"tag": self._tag(item)}
        if self.url:
            data |= {"clickAction": self.url, "url": self.url}
        if ask:
            data["actions"] = [
                {"action": f"{_YES}|{item.id}", "title": self.text["yes"]},
                {"action": f"{_LATER}|{item.id}", "title": self.text["later"]},
            ]
        await self._async_notify(item, {"title": title, "message": message, "data": data})

    def _targets(self, item: Consumable) -> list[str]:
        """The people and labels chosen for this consumable, or else the default recipients."""
        found = targets(self.hass, item.people)
        if found:
            return found
        if item.people:
            _LOGGER.warning("No phone found for %s, notifying the default recipients about %s", item.people, item.name)
        found = targets(self.hass, self.default)
        if self.default and not found:
            _LOGGER.warning("No phone found for the default recipients: %s", self.default)
        return found

    async def _async_notify(self, item: Consumable, payload: dict[str, Any]) -> None:
        for target in self._targets(item):
            domain, service = target.split(".", 1)
            try:
                await self.hass.services.async_call(domain, service, payload, blocking=True)
            except HomeAssistantError as err:
                _LOGGER.warning("Could not notify through %s: %s", target, err)

    async def _async_answer(self, event: Event) -> None:
        answer, _, key = str(event.data.get("action") or "").partition("|")
        item = self.inventory.items.get(key)
        if item is None or answer not in (_YES, _LATER):
            return
        if answer == _YES:
            await self.inventory.async_report_low(item)
        else:
            await self.inventory.async_postpone(item, POSTPONE_DAYS)
        await self._async_notify(item, {"message": "clear_notification", "data": {"tag": self._tag(item)}})

    @staticmethod
    def _tag(item: Consumable) -> str:
        return f"consumable_{item.id}"
