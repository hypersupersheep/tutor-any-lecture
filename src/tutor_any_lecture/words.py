"""The words that the tool prints of its own, in one file for each language: ``data/words/<language>.json``.

A file has four groups: ``handout`` (the words of the typeset pages), ``legend`` (the kinds in the legend of the
drawn map), ``sheet`` (the heading over the answers) and ``progress`` (the text of the progress page). A new
language is a new file with the groups and the keys of ``en.json``.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources

DEFAULT_LANGUAGE = "en"
# The three-letter names of the languages that have a file: ``@lang zho`` means Chinese too.
_THREE_LETTERS = {"deu": "de", "ger": "de", "eng": "en", "spa": "es", "fra": "fr", "fre": "fr", "ita": "it", "por": "pt",
                  "zho": "zh", "chi": "zh", "cmn": "zh"}


def _folder():
    return resources.files("tutor_any_lecture").joinpath("data", "words")


@lru_cache(maxsize=None)
def languages() -> tuple[str, ...]:
    """The languages that have a file, in alphabetical order."""
    return tuple(sorted(file.name.removesuffix(".json") for file in _folder().iterdir() if file.name.endswith(".json")))


@lru_cache(maxsize=None)
def _file(key: str) -> dict[str, dict[str, str]]:
    return json.loads(_folder().joinpath(f"{key}.json").read_text(encoding="utf-8"))


def language(tag: str) -> str | None:
    """The language of ``tag`` that the words are in: ``es-MX`` is "es", ``zh_Hant`` and ``zho`` "zh". None when it has no file."""
    key = tag.strip().lower().replace("_", "-").split("-")[0]
    key = _THREE_LETTERS.get(key, key)
    return key if key in languages() else None


def words(group: str, tag: str) -> dict[str, str]:
    """The words of ``group`` in the language of ``tag``, in English when it has no file (``language`` tells)."""
    return _file(language(tag) or DEFAULT_LANGUAGE)[group]
