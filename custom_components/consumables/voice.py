"""Voice phrases such as "I opened a new shampoo" or "we ran out of shower gel"."""

from __future__ import annotations

from collections.abc import Callable
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant

from .catalog import all_products
from .names import find_names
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
_VERB = "[отметь|запиши|запомни|отметить|записать|запомнить]"
_START = f"{_VERB} [что] [я|мы]"
_RAN_OUT = (
    "(закончился|закончилась|закончилось|закончились|кончился|кончилась|кончилось|кончились"
    "|заканчивается|заканчиваются|кончается|кончаются)"
)
_RAN_OUT_SENTENCES = {
    "ru": [
        f"{_VERB} [что] [у нас|у меня] [уже] {_RAN_OUT} {{item}}",
        f"{_VERB} [что] {{item}} [у нас|у меня] [уже] {_RAN_OUT}",
    ],
    "en": [
        "[that] [I|we] (ran|are|have run) out of {item}",
        "[that] [the] {item} (ran|has run) out",
        "[that] [I|we] (are|'re) running (out of|low on) {item}",
    ],
}
_SENTENCES = {
    "ru": [
        f"{_START} {_OPENED} {{item}}",
        f"{_START} {_TOOK} {_NEW_ONE} {{item}}",
        f"{{item}} [я|мы] {_OPENED}",
        f"{{item}} [я|мы] {_TOOK} [на] {_NEW_ONE}",
        f"{_VERB} [что] (открыт|открыта|открыто|открыты|начат|начата|начато|начаты) {_NEW_ONE} {{item}}",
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
    r"\b(?:я|мы|что|отметь|запиши|запомни|отметить|записать|запомнить|у нас|у меня|уже|и|new"
    r"|нов(?:ый|ую|ое|ые|ая|ого|ой|ых)|следующ(?:ий|ую|ее|ие|ая|его)|очередн(?:ой|ую|ая)"
    r"|друг(?:ой|ую|ая|ое|ие)|запасн(?:ой|ую|ая|ое|ые)|свеж(?:ий|ую|ая|ее|ие)|один|одну|одна|одно"
    r"|законч(?:ился|илась|илось|ились)|конч(?:ился|илась|илось|ились)|заканчива(?:ется|ются)|конча(?:ется|ются))\b",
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
        "reset_requested": "{name}: отправил команду сброса. Запас спишется после подтверждения датчиком.",
        "reset_pending": "{name}: сброс уже запрошен или только что выполнен.",
        "ambiguous": "Уточните, что именно: {matches}?",
        "not_found": "Не знаю такого расходника: {spoken}.",
        "unavailable": "Не получилось записать, попробуйте позже.",
        "added": "{name}: добавил в список покупок.",
        "already_listed": "{name} уже в списке покупок.",
        "in_stock": "{name}: в запасе есть ещё {stock}.",
        "on_the_way": "{name}: новый уже едет.",
    },
    "en": {
        "opened": "{name}: one used, {stock} left in stock.",
        "empty": "{name}: noted, no spares left.",
        "coming": " A new one is on its way.",
        "listed": " A new one is on the shopping list.",
        "automatic": "{name}: the sensor reports replacements by itself.",
        "reset_requested": "{name}: reset requested. Stock is updated after sensor confirmation.",
        "reset_pending": "{name}: a reset was already requested or just completed.",
        "ambiguous": "Which one: {matches}?",
        "not_found": "I do not know this consumable: {spoken}.",
        "unavailable": "Could not note that, try again later.",
        "added": "{name}: added to the shopping list.",
        "already_listed": "{name} is already on the shopping list.",
        "in_stock": "{name}: {stock} more in stock.",
        "on_the_way": "{name}: a new one is on its way.",
    },
}


def _clean(spoken: str) -> str:
    return _PACKAGING.sub("", " ".join(_NOISE.sub(" ", spoken).split()))


async def _async_product(
    inventory: Inventory, spoken: str, text: dict[str, str], *, anything: bool = False
) -> str:
    """Not a consumable: put the catalog product on the list under its own name.

    The exact name is what ties the list item to the product's store codes.
    With anything, a name no product has goes on the list as it was said.
    """
    products = all_products(inventory.hass)
    names = [(product.id, name) for product in products.values() for name in (product.name, *product.aliases)]
    found = [products[key] for key in find_names(spoken, names)]
    if not found and anything and spoken:
        name = spoken[0].upper() + spoken[1:]
        added = await inventory.async_add_title(name)
        return text["added" if added else "already_listed"].format(name=name)
    if len(found) != 1:
        key = "ambiguous" if found else "not_found"
        return text[key].format(matches=", ".join(product.name for product in found), spoken=spoken)
    added = await inventory.async_add_product(found[0])
    return text["added" if added else "already_listed"].format(name=found[0].name)


async def async_opened(inventory: Inventory, spoken: str, language: str) -> str:
    """Write off a spare of what was named, and say what came of it."""
    text = _TEXT[language]
    spoken = _clean(spoken)
    items = find_items(inventory, spoken)
    if not items:
        return await _async_product(inventory, spoken, text)
    if len(items) != 1:
        return text["ambiguous"].format(matches=", ".join(item.name for item in items))
    item = items[0]
    status = await inventory.async_report_opened(item)
    if status != "opened":
        return text[status].format(name=item.name)
    reply = text["opened" if item.stock.count else "empty"].format(name=item.name, stock=item.stock.count)
    if item.stock.on_the_way:
        return reply + text["coming"]
    return reply + (text["listed"] if item.stock.purchase.uid is not None else "")


async def async_ran_out(inventory: Inventory, spoken: str, language: str) -> str:
    """Something ran out: buy a new one, as the «Running low» button does."""
    text = _TEXT[language]
    spoken = _clean(spoken)
    items = find_items(inventory, spoken)
    if not items:
        # Whatever ran out is to be bought, known or not.
        return await _async_product(inventory, spoken, text, anything=True)
    if len(items) != 1:
        return text["ambiguous"].format(matches=", ".join(item.name for item in items))
    item = items[0]
    status = await inventory.async_report_low(item)
    key = "added" if status in ("added", "pending") else status
    return text[key].format(name=item.name, stock=item.stock.count)


def async_listen(hass: HomeAssistant, inventory: Inventory) -> Callable[[], None]:
    """Answer the phrases in Assist and in everything connected to it."""
    language = "ru" if hass.config.language == "ru" else "en"

    async def heard(user_input: Any, result: Any) -> str | None:
        return await async_opened(inventory, str(result.entities["item"].value), language)

    async def ran_out(user_input: Any, result: Any) -> str | None:
        return await async_ran_out(inventory, str(result.entities["item"].value), language)

    try:
        # Not a public API of Home Assistant: without it only the phrases are lost.
        from homeassistant.components.conversation.agent_manager import get_agent_manager

        manager = get_agent_manager(hass)
        unsubs = [
            manager.register_trigger(sentences=_SENTENCES[language], trigger_callback=heard),
            manager.register_trigger(sentences=_RAN_OUT_SENTENCES[language], trigger_callback=ran_out),
        ]

        def unregister() -> None:
            for unsub in unsubs:
                unsub()

        return unregister
    except (ImportError, AttributeError, KeyError, TypeError):
        _LOGGER.warning("Voice phrases are not supported by this Home Assistant version", exc_info=True)
        return lambda: None
