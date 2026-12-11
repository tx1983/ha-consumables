"""Voice phrases such as "I opened a new shampoo"."""

from __future__ import annotations

from collections.abc import Callable
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant

from .runtime import Inventory
from .services import find_items

_LOGGER = logging.getLogger(__name__)

_NEW = r"\b(нов(ый|ую|ое|ые|ая|ого|ой|ых)|new)\b"

# A sentence without "new" is accepted only for verbs that cannot mean much else.
_SENTENCES = {
    "ru": [
        "[что] [я|мы] (открыл|открыла|открыли|распечатал|распечатала|распечатали|заменил|заменила|заменили"
        "|поменял|поменяла|поменяли) {item}",
        "[что] [я|мы] (поставил|поставила|поставили|начал|начала|начали) (новый|новую|новое|новые) {item}",
    ],
    "en": ["[that] [I|we] [have] (opened|replaced|started) [a|the] new {item}"],
}
_TEXT = {
    "ru": {
        "opened": "{name}: списал один, в запасе осталось {stock}.",
        "empty": "{name}: записал, в запасе больше нет.",
        "listed": " Новый в списке покупок.",
        "automatic": "{name}: замену я вижу сам по датчику.",
        "ambiguous": "Уточните, что именно: {matches}?",
        "not_found": "Не знаю такого расходника: {spoken}.",
        "unavailable": "Не получилось записать, попробуйте позже.",
    },
    "en": {
        "opened": "{name}: one used, {stock} left in stock.",
        "empty": "{name}: noted, no spares left.",
        "listed": " A new one is on the shopping list.",
        "automatic": "{name}: the sensor reports replacements by itself.",
        "ambiguous": "Which one: {matches}?",
        "not_found": "I do not know this consumable: {spoken}.",
        "unavailable": "Could not note that, try again later.",
    },
}


async def async_opened(inventory: Inventory, spoken: str, language: str) -> str:
    """Write off a spare of what was named, and say what came of it."""
    text = _TEXT[language]
    spoken = " ".join(re.sub(_NEW, " ", spoken, flags=re.IGNORECASE).split())
    items = find_items(inventory, spoken)
    if len(items) != 1:
        key = "ambiguous" if items else "not_found"
        return text[key].format(matches=", ".join(item.name for item in items), spoken=spoken)
    item = items[0]
    status = await inventory.async_report_opened(item)
    if status != "opened":
        return text[status].format(name=item.name)
    reply = text["opened" if item.stock.count else "empty"].format(name=item.name, stock=item.stock.count)
    return reply + (text["listed"] if item.stock.purchase.uid is not None else "")


def async_listen(hass: HomeAssistant, inventory: Inventory) -> Callable[[], None]:
    """Answer the phrases in Assist and in everything connected to it."""
    language = "ru" if hass.config.language == "ru" else "en"

    async def heard(user_input: Any, result: Any) -> str | None:
        return await async_opened(inventory, str(result.entities["item"].value), language)

    try:
        # Not a public API of Home Assistant: without it only the phrases are lost.
        from homeassistant.components.conversation.agent_manager import get_agent_manager

        return get_agent_manager(hass).register_trigger(
            sentences=_SENTENCES[language], trigger_callback=heard,
        )
    except (ImportError, AttributeError, KeyError, TypeError):
        _LOGGER.warning("Voice phrases are not supported by this Home Assistant version", exc_info=True)
        return lambda: None
