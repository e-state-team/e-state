"""Write data/listings_demo.json: the 150 listings of listings_all_districts.json plus more
made-up flats with varied prices, sizes, floors and amenities, for the demo bot.

The output is the same every run (fixed seed), so it can be committed and regenerated:

    python3 tools/make_demo_listings.py            # 150 extra flats, L-151..L-300
    python3 tools/make_demo_listings.py --extra 250
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "data" / "listings_all_districts.json"
OUT = ROOT / "data" / "listings_demo.json"

# District: (Russian name, price factor, landmarks in Uzbek / Russian)
DISTRICTS = {
    "Yunusobod": ("Юнусабад", 1.15, [("Minor metrosi", "метро Минор"), ("Mega Planet", "Мега Планет"),
                                       ("Yunusobod bozori", "Юнусабадский рынок")]),
    "Mirobod": ("Мирабад", 1.25, [("Oybek metrosi", "метро Ойбек"), ("Amir Temur xiyoboni", "сквер Амира Темура"),
                                   ("Mirobod bozori", "Мирабадский рынок")]),
    "Yakkasaroy": ("Яккасарай", 1.2, [("Bobur bog'i", "парк Бабура"), ("Shota Rustaveli ko'chasi", "ул. Шота Руставели")]),
    "Shayxontohur": ("Шайхантахур", 1.05, [("Chorsu bozori", "базар Чорсу"), ("Alay bozori", "Алайский базар"),
                                           ("Anhor bo'yi", "набережная Анхора")]),
    "Mirzo Ulug'bek": ("Мирзо-Улугбек", 1.05, [("Buyuk Ipak Yo'li metrosi", "метро Буюк Ипак Йули"),
                                                ("Parkentskiy bozori", "Паркентский рынок")]),
    "Chilonzor": ("Чиланзар", 0.95, [("Chilonzor metrosi", "метро Чиланзар"), ("Novza metrosi", "метро Новза"),
                                     ("Chilonzor bozori", "Чиланзарский рынок")]),
    "Olmazor": ("Алмазар", 0.9, [("Universitet shaharchasi", "Вузгородок"), ("Beruniy metrosi", "метро Беруни")]),
    "Yashnobod": ("Яшнабад", 0.9, [("Tuzel", "Тузель"), ("Aviasozlar", "Авиастроитель")]),
    "Uchtepa": ("Учтепа", 0.85, [("Farxod bozori", "Фархадский рынок"), ("Mirzo Ulug'bek metrosi", "метро Мирзо Улугбек")]),
    "Sergeli": ("Сергели", 0.75, [("Sergeli bozori", "Сергелийский рынок"), ("yangi metro", "новое метро")]),
    "Bektemir": ("Бектемир", 0.7, [("Bektemir markazi", "центр Бектемира")]),
    "Yangihayot": ("Янгихаёт", 0.7, [("Yangihayot ko'chasi", "ул. Янгихаёт")]),
}
# How many of the extra flats land in each district (busier districts get more).
WEIGHTS = {"Yunusobod": 16, "Chilonzor": 16, "Mirzo Ulug'bek": 13, "Mirobod": 11, "Yakkasaroy": 10,
           "Shayxontohur": 10, "Olmazor": 8, "Yashnobod": 8, "Uchtepa": 8, "Sergeli": 7, "Bektemir": 5,
           "Yangihayot": 5}
ROOMS = {1: 25, 2: 35, 3: 25, 4: 11, 5: 4}
AREA = {1: (28, 45), 2: (42, 68), 3: (60, 95), 4: (85, 130), 5: (120, 180)}
BASE_RENT = {1: 260, 2: 360, 3: 480, 4: 650, 5: 900}

KINDS = [  # (amenities, Uzbek, Russian, price factor)
    (["furnished", "wifi", "air conditioning", "washing machine", "renovated"],
     "evro ta'mirli, mebelli", "с евроремонтом и мебелью", 1.25),
    (["furnished", "wifi", "balcony"], "mebelli", "с мебелью", 1.05),
    (["balcony"], "mebelsiz", "без мебели", 0.85),
    (["furnished", "elevator", "parking", "air conditioning", "concierge", "gym"],
     "yangi turar-joy majmuasida", "в новом ЖК", 1.45),
    (["washing machine", "wifi", "balcony", "school nearby"], "oilaviy, maktab yonida", "для семьи, рядом школа", 1.0),
    (["furnished", "wifi", "park view", "balcony"], "park manzarali", "с видом на парк", 1.15),
    ([], "arzon", "недорогая", 0.75),
]
OWNERS = ["Dilshod", "Gulnora", "Otabek", "Kamola", "Bekzod", "Zilola", "Rustam", "Madina", "Sherzod",
          "Dilnoza", "Javlon", "Sevara", "Nodirbek", "Nigora", "Farrux", "Barno"]


def make(n: int, rng: random.Random) -> dict:
    district = rng.choices(list(WEIGHTS), weights=list(WEIGHTS.values()))[0]
    ru, factor, places = DISTRICTS[district]
    rooms = rng.choices(list(ROOMS), weights=list(ROOMS.values()))[0]
    amenities, uz_kind, ru_kind, kind_factor = rng.choice(KINDS)
    amenities = list(amenities)
    if rooms >= 3 and "parking" not in amenities and rng.random() < 0.3:
        amenities.append("parking")
    floors = rng.choice([4, 5, 9, 9, 12, 16])
    floor = rng.randint(1, floors)
    if floors >= 9 and "elevator" not in amenities:
        amenities.append("elevator")
    area = rng.randint(*AREA[rooms])
    rent = BASE_RENT[rooms] * factor * kind_factor * (0.9 + area / AREA[rooms][1] * 0.2) * rng.uniform(0.92, 1.08)
    rent = int(round(rent / 10) * 10)
    place_uz, place_ru = rng.choice(places)
    title = (f"{place_uz} yonida {uz_kind} {rooms} xonali, {floor}/{floors} qavat"
             f" / {rooms}-комн. {ru_kind}, {place_ru}, {floor}/{floors} эт.")
    return {
        "id": f"L-{n:03d}",
        "title": title,
        "district": district,
        "rooms": rooms,
        "area_m2": area,
        "rent_usd": rent,
        "amenities": amenities,
        "photos": [],
        "post_url": "",
        "owner_name": rng.choice(OWNERS),
        "owner_phone": f"+99890{n:07d}",
        "status": "taken" if rng.random() < 0.08 else "available",
    }


ABOUT = [
    "Metroga 5 daqiqa piyoda, yonida supermarket va dorixona bor.",
    "Oynalar hovliga qaragan, tinch. Hovlida bolalar maydonchasi bor.",
    "Yangi texnika: muzlatgich, kir yuvish mashinasi, konditsioner.",
    "Uy issiq, isitish markaziy. Qishda ham qulay.",
    "Mebel to'liq, faqat kiyimingiz bilan kirib yashaysiz.",
    "Maktab va bog'cha yaqin, oilalar uchun qulay hudud.",
    "Avtoturargoh hovlida, kechasi qo'riqlanadi.",
    "Квартира светлая, окна на юг. Рядом остановка и парк.",
    "Тихий двор, вежливые соседи. Хозяин живёт в другом районе.",
    "",
]


def details_for(listing: dict) -> dict:
    """Floor, building, renovation and terms for a sample flat (its own seed, so listings stay the same)."""
    rng = random.Random(f"details-{listing['id']}")
    floors = rng.choice([4, 5, 9, 9, 12, 16])
    floor = rng.randint(1, floors)
    title = listing["title"]
    if "/" in title and "qavat" in title:  # the generated titles already name "4/16 qavat"
        try:
            floor, floors = (int(x) for x in title.split(" qavat")[0].rsplit(" ", 1)[1].split("/"))
        except ValueError:
            pass
    amenities = set(listing["amenities"])
    repair = ("euro" if {"renovated", "air conditioning"} & amenities or "concierge" in amenities
              else rng.choice(["good", "good", "basic"]))
    details = {"floor": floor, "floors": floors, "building": "new" if floors >= 9 else rng.choice(["old", "old", "new"]),
               "repair": repair, "deposit": rng.choice([0, 1, 1, 1, 2]),
               "utilities": rng.choice(["extra", "extra", "included"]), "min_term": rng.choice(["3", "6", "6", "12", "12"]),
               "tenants": rng.choice(["any", "any", "family", "family", "students"]), "pets": rng.choice(["no", "no", "yes"])}
    about = rng.choice(ABOUT)
    if about:
        details["about"] = about
    return details


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--extra", type=int, default=150, help="how many flats to add (default 150)")
    args = parser.parse_args()
    base = json.loads(BASE.read_text(encoding="utf-8"))
    rng = random.Random(2026)
    start = len(base) + 1
    extra = [make(n, rng) for n in range(start, start + args.extra)]
    listings = base + extra
    for listing in listings:
        listing["details"] = details_for(listing)
    OUT.write_text(json.dumps(listings, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    free = sum(1 for l in listings if l["status"] == "available")
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(base) + len(extra)} listings ({free} free), {len(extra)} new.")


if __name__ == "__main__":
    main()
