"""Keep a to-do task, for example in Google Tasks, for each replacement that is due soon."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store

from .const import CONF_TASKS_LIST, DOMAIN, PURCHASE_LEAD_DAYS
from .runtime import Consumable, Inventory

_LOGGER = logging.getLogger(__name__)
_TITLE = {"en": "🔧 Replace: {name}", "ru": "🔧 Заменить: {name}"}
_CHECK_EVERY = timedelta(hours=1)
_SETTLE = 5


class Tasks:
    """One open task per replacement due within a week, closed once it is replaced.

    A task the user ticks off or deletes is not made again for the same date.
    """

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, inventory: Inventory) -> None:
        self.hass = hass
        self.inventory = inventory
        self.list: str | None = entry.options.get(CONF_TASKS_LIST) or None
        self.title = _TITLE["ru" if hass.config.language == "ru" else "en"]
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.tasks")
        # Consumable id -> {"uid": task uid or None, "due": ISO date}.
        self.tasks: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._later: CALLBACK_TYPE | None = None

    def async_start(self) -> list[CALLBACK_TYPE]:
        if not self.list:
            return []
        listeners = [async_track_time_interval(self.hass, self.async_sync, _CHECK_EVERY), self._cancel_later]
        for item in self.inventory.items.values():
            listeners.append(async_dispatcher_connect(self.hass, item.signal, self._soon))
        self.hass.async_create_task(self._async_first())
        return listeners

    async def _async_first(self) -> None:
        saved = await self.store.async_load() or {}
        # Tasks kept for another list are not ours to touch any more.
        self.tasks = dict(saved.get("tasks", {})) if saved.get("list") == self.list else {}
        await self.async_sync()

    @callback
    def _soon(self) -> None:
        """A consumable changed: look again once its updates settle."""
        if self._later is None:
            self._later = async_call_later(self.hass, _SETTLE, self._async_later)

    async def _async_later(self, _now: Any) -> None:
        self._later = None
        await self.async_sync()

    @callback
    def _cancel_later(self) -> None:
        if self._later is not None:
            self._later()
            self._later = None

    async def async_sync(self, _now: Any = None) -> None:
        async with self._lock:
            changed = False
            for item in self.inventory.items.values():
                changed |= await self._async_sync_item(item)
            for gone in set(self.tasks) - set(self.inventory.items):
                del self.tasks[gone]
                changed = True
            if changed:
                await self.store.async_save({"list": self.list, "tasks": self.tasks})

    async def _async_sync_item(self, item: Consumable) -> bool:
        due = item.replace_by
        days = item.days_left
        task = self.tasks.get(item.id)
        if due is None or days is None or days > PURCHASE_LEAD_DAYS:
            if task is None:
                return False
            # Replaced, or the date moved away: the task is done.
            if task.get("uid"):
                await self._async_call("update_item", {"item": task["uid"], "status": "completed"})
            del self.tasks[item.id]
            return True
        if task is not None and task["due"] == due.isoformat():
            return False
        if task is not None and task.get("uid"):
            # The date was changed by hand: move the task with it.
            if await self._async_call("update_item", {"item": task["uid"], "due_date": due.isoformat()}):
                self.tasks[item.id] = {"uid": task["uid"], "due": due.isoformat()}
                return True
        uid = await self._async_add(item, due)
        self.tasks[item.id] = {"uid": uid, "due": due.isoformat()}
        return True

    async def _async_add(self, item: Consumable, due: date) -> str | None:
        title = self.title.format(name=item.name)
        if not await self._async_call("add_item", {"item": title, "due_date": due.isoformat()}, quiet=True):
            # Some lists keep no dates.
            if not await self._async_call("add_item", {"item": title}):
                return None
        try:
            answer = await self.hass.services.async_call(
                "todo", "get_items", {"status": ["needs_action"]},
                target={"entity_id": self.list}, blocking=True, return_response=True,
            )
        except HomeAssistantError as err:
            _LOGGER.debug("Could not read %s: %s", self.list, err)
            return None
        rows = [row for row in (answer or {}).get(self.list, {}).get("items", []) if row.get("summary") == title]
        dated = [row for row in rows if row.get("due") == due.isoformat()]
        found = (dated or rows)[-1:]
        return found[0].get("uid") if found else None

    async def _async_call(self, service: str, data: dict[str, Any], *, quiet: bool = False) -> bool:
        try:
            await self.hass.services.async_call(
                "todo", service, data, target={"entity_id": self.list}, blocking=True,
            )
        except HomeAssistantError as err:
            (_LOGGER.debug if quiet else _LOGGER.warning)(
                "Could not %s in %s: %s", service.replace("_", " "), self.list, err
            )
            return False
        return True
