"""Reconcile purchases through Home Assistant's public to-do actions."""

from dataclasses import dataclass, field, replace
import logging

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Restock:
    """Keep the original quantity and the actual stock increase while checked."""

    quantity: int
    applied: int | None


@dataclass(frozen=True)
class Transit:
    """An order on its way, and the list item it closed."""

    quantity: int
    uid: str | None = None
    # What the store calls the order's state now, and whether it may be picked up.
    status: str | None = None
    ready: bool = False


@dataclass(frozen=True)
class Purchase:
    """Track one outstanding restock and previously credited list items."""

    uid: str | None = None
    quantity: int = 0
    label: str = ""
    existing_ids: tuple[str, ...] | None = None
    credited: tuple[str, ...] = ()
    dismissed: bool = False
    restocks: dict[str, Restock] = field(default_factory=dict)

    @property
    def without_order(self) -> "Purchase":
        return Purchase(credited=self.credited, dismissed=self.dismissed, restocks=self.restocks)


@dataclass(frozen=True)
class ListItem:
    uid: str
    title: str
    completed: bool


class ShoppingList:
    """Read and add items without reaching into the shopping list's storage."""

    def __init__(self, hass: HomeAssistant, entity_id: str) -> None:
        self.hass = hass
        self.entity_id = entity_id

    async def async_items(self) -> dict[str, ListItem]:
        state = self.hass.states.get(self.entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            raise HomeAssistantError("Shopping list is unavailable")
        response = await self.hass.services.async_call(
            "todo", "get_items", {"entity_id": self.entity_id},
            blocking=True, return_response=True,
        )
        if response is None or self.entity_id not in response:
            raise HomeAssistantError("Shopping list is unavailable")
        return {
            item["uid"]: ListItem(item["uid"], item["summary"], item["status"] == "completed")
            for item in response[self.entity_id]["items"]
        }

    async def async_add(self, title: str) -> None:
        await self.hass.services.async_call(
            "todo", "add_item", {"entity_id": self.entity_id, "item": title}, blocking=True
        )
        await self._async_tell(title)

    async def async_set_completed(self, uid: str, completed: bool) -> None:
        await self.hass.services.async_call("todo", "update_item", {
            "entity_id": self.entity_id, "item": uid,
            "status": "completed" if completed else "needs_action",
        }, blocking=True)

    async def _async_tell(self, title: str) -> None:
        """Show in Home Assistant's own notifications what was added."""
        russian = self.hass.config.language == "ru"
        list_name = "список покупок" if russian else "shopping list"
        link = f"[{list_name}](/todo?entity_id={self.entity_id})"
        try:
            await self.hass.services.async_call("persistent_notification", "create", {
                "title": "🛒 Список покупок" if russian else "🛒 Shopping list",
                "message": f"В {link} добавлено: **{title}**" if russian else f"Added to the {link}: **{title}**",
                # One notification per item: adding it again replaces the old one.
                "notification_id": f"consumables_added_{title.strip().casefold()}",
            }, blocking=True)
        except HomeAssistantError as err:
            # The item is on the list: a missing notification must not undo that.
            _LOGGER.warning("Could not show a notification about %s: %s", title, err)


def find_item(
    items: dict[str, ListItem], title: str, excluded: tuple[str, ...], *,
    open_only: bool,
) -> ListItem | None:
    """Find only a unique match, even if the list already contains duplicate titles."""
    matches = [
        item for item in items.values()
        if item.title.strip().casefold() == title.strip().casefold()
        and item.uid not in excluded
        and (not open_only or not item.completed)
    ]
    if len(matches) > 1:
        raise HomeAssistantError("More than one shopping list entry matches the purchase")
    return matches[0] if matches else None


def bind(purchase: Purchase, item: ListItem) -> Purchase:
    """Keep a purchase attached to its row even if the row is later renamed."""
    return replace(purchase, uid=item.uid, existing_ids=None)
