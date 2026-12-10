"""Optional details a realtor gives about a flat: floor, building, renovation, rental terms and a
short description. All of them are optional; cards show only what is set.

The page sends them as plain values and the bot checks every one here before saving.
"""
from __future__ import annotations

BUILDING = ("new", "old")
REPAIR = ("euro", "good", "basic")
UTILITIES = ("included", "extra")
MIN_TERM = ("1", "3", "6", "12")
TENANTS = ("family", "students", "any")
PETS = ("yes", "no")
ABOUT_MAX = 300

# Card wording per language: labels, then the words for each value.
_WORDS = {
    "uz-latn": {
        "house": "Uy", "terms": "Shartlar", "about": "Izoh", "floor": "{f}/{F} qavat", "floor1": "{f}-qavat",
        "new": "yangi bino", "old": "eski uy", "euro": "evro ta'mir", "good": "yaxshi ta'mir", "basic": "oddiy ta'mir",
        "deposit0": "garovsiz", "deposit": "garov {n} oy", "included": "kommunal narxga kiradi",
        "extra": "kommunal alohida", "term": "kamida {n} oy", "term1": "1 oydan",
        "family": "oilaga", "students": "talabalarga", "any": "hammaga", "pets_yes": "uy hayvoni mumkin",
        "pets_no": "uy hayvonisiz",
    },
    "uz-cyrl": {
        "house": "Уй", "terms": "Шартлар", "about": "Изоҳ", "floor": "{f}/{F} қават", "floor1": "{f}-қават",
        "new": "янги бино", "old": "эски уй", "euro": "евро таъмир", "good": "яхши таъмир", "basic": "оддий таъмир",
        "deposit0": "гаровсиз", "deposit": "гаров {n} ой", "included": "коммунал нархга киради",
        "extra": "коммунал алоҳида", "term": "камида {n} ой", "term1": "1 ойдан",
        "family": "оилага", "students": "талабаларга", "any": "ҳаммага", "pets_yes": "уй ҳайвони мумкин",
        "pets_no": "уй ҳайвонисиз",
    },
    "ru": {
        "house": "Дом", "terms": "Условия", "about": "Описание", "floor": "{f}/{F} этаж", "floor1": "{f} этаж",
        "new": "новостройка", "old": "вторичка", "euro": "евроремонт", "good": "хороший ремонт", "basic": "простой ремонт",
        "deposit0": "без залога", "deposit": "залог {n} мес.", "included": "коммунальные включены",
        "extra": "коммунальные отдельно", "term": "от {n} мес.", "term1": "от 1 мес.",
        "family": "для семьи", "students": "для студентов", "any": "для всех", "pets_yes": "можно с животными",
        "pets_no": "без животных",
    },
    "en": {
        "house": "Building", "terms": "Terms", "about": "About", "floor": "floor {f} of {F}", "floor1": "floor {f}",
        "new": "new building", "old": "older building", "euro": "fully renovated", "good": "good repair",
        "basic": "basic repair", "deposit0": "no deposit", "deposit": "{n}-month deposit",
        "included": "utilities included", "extra": "utilities extra", "term": "{n} months minimum",
        "term1": "from 1 month", "family": "for a family", "students": "for students", "any": "for anyone",
        "pets_yes": "pets allowed", "pets_no": "no pets",
    },
}


def parse(value: dict, *, keep: dict | None = None) -> dict | None:
    """The details in a page action, or None when one is out of range.

    Missing keys keep what ``keep`` had (editing), and ``None`` clears a value. "about" is only
    trimmed here: the caller checks it for phone numbers and with the reply checker.
    """
    out = dict(keep or {})
    for key in ("floor", "floors", "deposit"):
        if key in value:
            v = value[key]
            if v is None:
                out.pop(key, None)
            elif type(v) is int and (0 if key == "deposit" else 1) <= v <= (6 if key == "deposit" else 60):
                out[key] = v
            else:
                return None
    for key, allowed in (("building", BUILDING), ("repair", REPAIR), ("utilities", UTILITIES),
                         ("min_term", MIN_TERM), ("tenants", TENANTS), ("pets", PETS)):
        if key in value:
            v = value[key]
            if v is None or v == "":
                out.pop(key, None)
            elif v in allowed:
                out[key] = v
            else:
                return None
    if "about" in value:
        about = " ".join(str(value["about"] or "").split())
        if len(about) > ABOUT_MAX:
            return None
        if about in ("", "-"):
            out.pop("about", None)
        else:
            out["about"] = about
    if "floor" in out and "floors" in out and out["floor"] > out["floors"]:
        return None
    return out


def card_lines(details: dict, lang: str) -> list[str]:
    """"Uy: 4/9 qavat, yangi bino, evro ta'mir", "Shartlar: …" and "Izoh: …", whichever are set."""
    if not details:
        return []
    w = _WORDS.get(lang, _WORDS["en"])
    house = []
    if "floor" in details:
        house.append(w["floor"].format(f=details["floor"], F=details["floors"]) if "floors" in details
                     else w["floor1"].format(f=details["floor"]))
    house += [w[details[k]] for k in ("building", "repair") if k in details]
    terms = []
    if "deposit" in details:
        terms.append(w["deposit0"] if details["deposit"] == 0 else w["deposit"].format(n=details["deposit"]))
    if "utilities" in details:
        terms.append(w[details["utilities"]])
    if "min_term" in details:
        terms.append(w["term1"] if details["min_term"] == "1" else w["term"].format(n=details["min_term"]))
    if details.get("tenants") in ("family", "students"):  # "anyone" is the usual case, not worth a word
        terms.append(w[details["tenants"]])
    if "pets" in details:
        terms.append(w["pets_" + details["pets"]])
    lines = []
    if house:
        lines.append(f"{w['house']}: {', '.join(house)}")
    if terms:
        lines.append(f"{w['terms']}: {', '.join(terms)}")
    if details.get("about"):
        lines.append(f"{w['about']}: {details['about']}")
    return lines


_CODES = {"building": BUILDING, "repair": REPAIR, "utilities": UTILITIES, "min_term": MIN_TERM,
          "tenants": TENANTS, "pets": PETS}


def compact(details: dict) -> str:
    """12 digits for the page: floor (2), floors (2), then building, repair, deposit + 1, utilities,
    minimum term, tenants and pets as each choice's index + 1 (0 = not set), and 1 when there is a
    description ("040912212310"). The description itself is not sent."""
    def choice(key: str) -> int:
        return _CODES[key].index(details[key]) + 1 if key in details else 0
    return (f"{details.get('floor', 0):02d}{details.get('floors', 0):02d}{choice('building')}{choice('repair')}"
            f"{details['deposit'] + 1 if 'deposit' in details else 0}{choice('utilities')}{choice('min_term')}"
            f"{choice('tenants')}{choice('pets')}{1 if details.get('about') else 0}")
