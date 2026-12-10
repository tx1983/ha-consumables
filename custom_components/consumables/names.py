"""Find the consumable a person means, however they put it."""

from __future__ import annotations

from collections.abc import Iterable
import re

_FILLERS = {"а", "в", "и", "на", "с", "у", "для", "нас", "меня", "что", "мой", "моя", "наш", "наша", "the", "a", "my", "our"}


def _words(text: str) -> list[str]:
    words = re.findall(r"[^\W_]+", text.casefold().replace("ё", "е"))
    return [word for word in words if word not in _FILLERS]


def _stem(word: str) -> str:
    """Drop the inflected ending, so that a word matches in any case or number."""
    if len(word) >= 6:
        return word[:-2]
    return word[:-1] if len(word) >= 4 else word


def find_names(spoken: str, names: Iterable[tuple[str, str]]) -> list[str]:
    """Return the keys of the matching names; more than one means it is unclear.

    An exact name wins. Otherwise every spoken word has to occur in the name.
    """
    said = _words(spoken)
    if not said:
        return []
    exact: list[str] = []
    partial: list[str] = []
    for key, name in names:
        words = _words(name)
        if words == said:
            exact.append(key)
        elif all(any(word.startswith(_stem(one)) for word in words) for one in said):
            partial.append(key)
    return list(dict.fromkeys(exact or partial))
