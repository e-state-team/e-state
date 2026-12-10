"""Telegram Mini App search form support (F-02, F-03, F-08).

The Mini App (``webapp/index.html``) is only a search form: the client picks a
district, rooms, budget and amenities, and Telegram delivers that choice to the
bot as ``web_app_data``. This module turns it into the same plain sentence a
client could have typed ("Chilonzor, 2 xonali, 500$ gacha"), so it goes through
the normal extraction, matching and checking path. The page shows no listings
and receives no data from the bot, so owner details and availability never
leave the process and results are always live.

The data is written by the client's device, so it is untrusted: only known
districts, amenities and languages and bounded numbers are used; anything else
yields no message.
"""
from __future__ import annotations

import json

from .ingest import DISTRICTS
from .replies import _AMENITIES, _DISTRICT_NAMES

BUTTON_TEXT = "🏠 Uy qidirish · Поиск жилья"
MAX_ROOMS = 6
MAX_BUDGET = 20000
_LANGS = ("uz-latn", "uz-cyrl", "ru")


def _rooms_phrase(rooms: int, lang: str) -> str:
    return {"uz-latn": f"{rooms} xonali", "uz-cyrl": f"{rooms} хонали", "ru": f"{rooms}-комнатная"}[lang]


def _budget_phrase(budget: int, lang: str) -> str:
    return {"uz-latn": f"{budget}$ gacha", "uz-cyrl": f"{budget}$ гача", "ru": f"до {budget}$"}[lang]


def search_text(data: str) -> str:
    """The search sentence for a Mini App submission, or "" if it is not a valid one."""
    if not isinstance(data, str) or len(data) > 4096:
        return ""
    try:
        value = json.loads(data)
    except ValueError:
        return ""
    if not isinstance(value, dict) or value.get("type") != "search":
        return ""
    lang = value.get("lang") if value.get("lang") in _LANGS else "uz-latn"
    district, rooms, budget = value.get("district"), value.get("rooms"), value.get("budget")
    if (district not in DISTRICTS or type(rooms) is not int or not 1 <= rooms <= MAX_ROOMS
            or type(budget) is not int or not 50 <= budget <= MAX_BUDGET):
        return ""
    index = _LANGS.index(lang)
    name = district if index == 0 else _DISTRICT_NAMES[district][index - 1]
    amenities = value.get("amenities", [])
    words = [_AMENITIES[a][index] for a in (amenities if isinstance(amenities, list) else [])
             if isinstance(a, str) and a in _AMENITIES][:len(_AMENITIES)]
    return ", ".join([name, _rooms_phrase(rooms, lang), _budget_phrase(budget, lang), *dict.fromkeys(words)])


def keyboard(url: str) -> dict:
    """A persistent reply keyboard with one button that opens the Mini App.

    Only a keyboard button (not the menu button or an inline button) lets the
    Mini App send its choice back with ``Telegram.WebApp.sendData``.
    """
    return {"keyboard": [[{"text": BUTTON_TEXT, "web_app": {"url": url}}]],
            "resize_keyboard": True, "is_persistent": True}
