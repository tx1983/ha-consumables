"""Products: what a shopping list item means and which stores may sell it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
import re
from typing import Any

from .const import STORE_CODES

# An alias also matches a word that is longer by at most this many letters.
_MAX_ENDING = 3
_QUANTITY = re.compile(r"[\s,]+\d+(?:[.,]\d+)?\s*(?:кг|г|шт|уп|упак|пачк[аи]?|л|мл|kg|g|pcs|l|ml)?\.?$")


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    aliases: tuple[str, ...]
    stores: tuple[str, ...]
    codes: dict[str, str]

    @property
    def list_only(self) -> bool:
        """No store may sell it: it only stays on the shopping list."""
        return not self.stores

    @classmethod
    def load(cls, key: str, data: Mapping[str, Any]) -> Product:
        stores = () if data.get("list_only") else tuple(data.get("stores") or ())
        return cls(
            key, data["name"], split_aliases(data.get("aliases")), stores,
            # A code of a store that is not allowed must not leak into an order.
            {store: data[field] for store, field in STORE_CODES.items() if store in stores and data.get(field)},
        )


def split_aliases(raw: str | None) -> tuple[str, ...]:
    return tuple(alias for part in (raw or "").split(",") if (alias := part.strip()))


def normalize(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split()).strip(" .,;:!")


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:[.,]\d+)*", text)


def _covers(alias: str, words: list[str]) -> bool:
    return all(
        any(word.startswith(part) and len(word) - len(part) <= _MAX_ENDING for word in words)
        for part in _words(alias)
    )


def match_product(title: str, products: Iterable[Product]) -> tuple[Product | None, tuple[str, ...] | None]:
    """Find the product a list item means, and the stores allowed to sell it.

    The product is only given for an exact name or alias; a trailing quantity
    such as "2 pcs" is ignored. An item that merely mentions known names, such
    as "coffee filters" for "coffee", is another product, but to be safe it is
    bought only in the stores all the products allow. The stores are None when
    nothing matches, and empty when the products agree on no store.
    """
    text = normalize(title)
    wanted = {text, normalize(_QUANTITY.sub("", text))}
    words = _words(text)
    mentioned: dict[str, Product] = {}
    for product in products:
        for name in (product.name, *product.aliases):
            alias = normalize(name)
            if not alias:
                continue
            if alias in wanted:
                return product, product.stores
            if _words(alias) and _covers(alias, words):
                mentioned[product.id] = product
    if not mentioned:
        return None, None
    first, *rest = mentioned.values()
    return None, tuple(store for store in first.stores if all(store in other.stores for other in rest))
