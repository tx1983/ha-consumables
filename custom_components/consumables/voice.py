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

# Verbs that cannot mean much else are enough; the others need "new" next to them.
_OPENED = (
    "(открыл[а|и]|вскрыл[а|и]|распечатал[а|и]|распаковал[а|и]|откупорил[а|и]|почал[а|и]"
    "|заменил[а|и]|поменял[а|и]|сменил[а|и])"
)
_TOOK = (
    "(открыл[а|и]|вскрыл[а|и]|распечатал[а|и]|распаковал[а|и]|начал[а|и]|взял[а|и]|достал[а|и]"
    "|поставил[а|и]|установил[а|и]|вставил[а|и]|надел[а|и]|повесил[а|и]|заменил[а|и]|поменял[а|и])"
)
_NEW_ONE = (
    "(новый|новую|новая|новое|новые|нового|следующий|следующую|следующая|следующее|следующие"
    "|другой|другую|другая|другое|другие|запасной|запасную|запасная|запасное|запасные|очередной|очередную|очередная|свежий|свежую|свежая)"
)
_START = "[отметь|запиши|запомни] [что] [я|мы]"
_SENTENCES = {
    "ru": [
        f"{_START} {_OPENED} {{item}}",
        f"{_START} {_TOOK} {_NEW_ONE} {{item}}",
        f"{{item}} [я|мы] {_OPENED}",
        f"{{item}} [я|мы] {_TOOK} [на] {_NEW_ONE}",
        f"[отметь|запиши|запомни] [что] (открыт|открыта|открыто|открыты|начат|начата|начато|начаты) {_NEW_ONE} {{item}}",
        f"[в ход] (пошел|пошёл|пошла|пошло|пошли|начался|началась|началось|начались) {_NEW_ONE} {{item}}",
        "(спиши|спишите|списать) {item}",
    ],
    "en": [
        "[that] [I|we] [have] (opened|replaced|started) [a|the] new {item}",
        "[that] [I|we] [have] (changed|replaced) the {item}",
        "(write off|use up) [a|one] {item}",
    ],
}

# What gets into {item} besides the name: the sentence around it, and the packaging.
_NOISE = re.compile(
    r"\b(?:я|мы|что|отметь|запиши|запомни|и|new"
    r"|нов(?:ый|ую|ое|ые|ая|ого|ой|ых)|следующ(?:ий|ую|ее|ие|ая|его)|очередн(?:ой|ую|ая)"
    r"|друг(?:ой|ую|ая|ое|ие)|запасн(?:ой|ую|ая|ое|ые)|свеж(?:ий|ую|ая|ее|ие)|один|одну|одна|одно"
    r"|законч(?:ился|илась|илось|ились)|конч(?:ился|илась|илось|ились))\b",
    re.IGNORECASE,
)
_PACKAGING = re.compile(
    r"^(?:пачк\w|упаковк\w|бутылк\w|бутылочк\w|флакон\w?|флакончик\w?|тюбик\w?"
    r"|банк\w|баночк\w|рулон\w?|коробк\w|коробочк\w|баллон\w?|штук\w)\s+",
    re.IGNORECASE,
)

_TEXT = {
    "ru": {
        "opened": "{name}: списал один, в запасе осталось {stock}.",
        "empty": "{name}: записал, в запасе больше нет.",
        "coming": " Новый уже едет.",
        "listed": " Новый в списке покупок.",
        "automatic": "{name}: замену я вижу сам по датчику.",
        "ambiguous": "Уточните, что именно: {matches}?",
        "not_found": "Не знаю такого расходника: {spoken}.",
        "unavailable": "Не получилось записать, попробуйте позже.",
    },
    "en": {
        "opened": "{name}: one used, {stock} left in stock.",
        "empty": "{name}: noted, no spares left.",
        "coming": " A new one is on its way.",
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
    spoken = _PACKAGING.sub("", " ".join(_NOISE.sub(" ", spoken).split()))
    items = find_items(inventory, spoken)
    if len(items) != 1:
        key = "ambiguous" if items else "not_found"
        return text[key].format(matches=", ".join(item.name for item in items), spoken=spoken)
    item = items[0]
    status = await inventory.async_report_opened(item)
    if status != "opened":
        return text[status].format(name=item.name)
    reply = text["opened" if item.stock.count else "empty"].format(name=item.name, stock=item.stock.count)
    if item.stock.on_the_way:
        return reply + text["coming"]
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
