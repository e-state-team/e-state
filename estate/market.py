"""Listing ownership, client leads and saved-search alerts for the Telegram demo bot.

* **Ownership.** A listing a realtor adds belongs to them; only they (or an
  admin) may change its status. Listings nobody owns are the shared stock any
  approved realtor may update.
* **Leads.** When a client asks to see a place, a lead goes to that listing's
  realtor with the client's name and phone. Leads for shared listings, and
  leads a realtor has not accepted in time, go to every realtor; the first to
  accept gets it, and only then sees the phone. The client is told who accepted.
  A realtor moves a lead on with buttons: accepted → called → deal (the listing
  is marked taken) or lost.
* **Alerts.** A client can save up to three searches; when a matching listing
  is added or becomes free again, the client gets it in the chat.

Everything here is kept in the same SQLite file as the accounts, so it
survives restarts. So do listings added after start and status changes.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from .ingest import DISTRICTS
from .kb import Listing
from .replies import _AMENITIES, _DISTRICT_NAMES

LANGS = ("uz-latn", "uz-cyrl", "ru")
ACTIVE = ("new", "accepted", "called")
STATUSES = (*ACTIVE, "deal", "lost")
MAX_ALERTS = 3
ACCEPT_MINUTES = 30  # an owner's lead not accepted by then goes to every realtor

M = {
    "lead_title": ("Mijoz so'rovi #{id}", "Мижоз сўрови #{id}", "Заявка клиента #{id}"),
    "lead_open": ("Ushbu e'lonning egasi yo'q: birinchi qabul qilgan rieltor oladi.",
                  "Бу эълоннинг эгаси йўқ: биринчи қабул қилган риэлтор олади.",
                  "У объявления нет владельца: заявку получит первый, кто примет."),
    "lead_reopened": ("Egasi {minutes} daqiqada qabul qilmadi: birinchi qabul qilgan rieltor oladi.",
                      "Эгаси {minutes} дақиқада қабул қилмади: биринчи қабул қилган риэлтор олади.",
                      "Владелец не принял за {minutes} мин.: заявку получит первый, кто примет."),
    "lead_listing": ("E'lon: {listing}", "Эълон: {listing}", "Объявление: {listing}"),
    "lead_no_listing": ("E'lon: tanlanmagan (umumiy so'rov)", "Эълон: танланмаган (умумий сўров)",
                        "Объявление: не выбрано (общий запрос)"),
    "lead_client": ("Mijoz: {name}", "Мижоз: {name}", "Клиент: {name}"),
    "lead_phone": ("Telefon: {phone}", "Телефон: {phone}", "Телефон: {phone}"),
    "lead_hidden": ("Telefon: qabul qilgandan keyin ko'rinadi", "Телефон: қабул қилгандан кейин кўринади",
                    "Телефон: появится после принятия"),
    "lead_realtor": ("Rieltor: {name}", "Риэлтор: {name}", "Риэлтор: {name}"),
    "lead_status": ("Holat: {status}", "Ҳолат: {status}", "Статус: {status}"),
    "st_new": ("yangi", "янги", "новая"),
    "st_accepted": ("qabul qilindi", "қабул қилинди", "принята"),
    "st_called": ("qo'ng'iroq qilindi", "қўнғироқ қилинди", "был звонок"),
    "st_deal": ("kelishildi", "келишилди", "сделка"),
    "st_lost": ("bo'lmadi", "бўлмади", "не состоялась"),
    "b_accept": ("✅ Qabul qilaman", "✅ Қабул қиламан", "✅ Принять"),
    "b_called": ("📞 Qo'ng'iroq qildim", "📞 Қўнғироқ қилдим", "📞 Позвонил"),
    "b_deal": ("🤝 Kelishildi", "🤝 Келишилди", "🤝 Сделка"),
    "b_lost": ("✖ Bo'lmadi", "✖ Бўлмади", "✖ Не вышло"),
    "client_sent_owner": ("So'rovingiz {listing} rieltoriga yuborildi: {realtor}. "
                          "Qabul qilishi bilan sizga xabar beraman.",
                          "Сўровингиз {listing} риэлторига юборилди: {realtor}. "
                          "Қабул қилиши билан сизга хабар бераман.",
                          "Заявка отправлена риэлтору {listing}: {realtor}. "
                          "Сообщу, как только он её примет."),
    "client_sent_open": ("So'rovingiz rieltorlarga yuborildi. Birinchi qabul qilgan rieltor haqida xabar beraman.",
                         "Сўровингиз риэлторларга юборилди. Биринчи қабул қилган риэлтор ҳақида хабар бераман.",
                         "Заявка отправлена риэлторам. Сообщу, кто из них её примет."),
    "client_already": ("Bu e'lon bo'yicha so'rovingiz allaqachon rieltorda (#{id}).",
                       "Бу эълон бўйича сўровингиз аллақачон риэлторда (#{id}).",
                       "Ваша заявка по этому объявлению уже у риэлтора (#{id})."),
    "client_accepted": ("Rieltor {realtor} so'rovingizni qabul qildi{listing}. Tez orada {phone} raqamiga "
                        "qo'ng'iroq qiladi.",
                        "Риэлтор {realtor} сўровингизни қабул қилди{listing}. Тез орада {phone} рақамига "
                        "қўнғироқ қилади.",
                        "Риэлтор {realtor} принял вашу заявку{listing}. Скоро позвонит на номер {phone}."),
    "did_accept": ("#{id} sizniki. Mijozga qo'ng'iroq qiling: {phone}", "#{id} сизники. Мижозга қўнғироқ қилинг: {phone}",
                   "Заявка #{id} ваша. Позвоните клиенту: {phone}"),
    "did_status": ("#{id}: {status}", "#{id}: {status}", "#{id}: {status}"),
    "did_deal_taken": ("#{id}: kelishildi. {listing} band deb belgilandi.",
                       "#{id}: келишилди. {listing} банд деб белгиланди.",
                       "#{id}: сделка. {listing} отмечено как занятое."),
    "lead_gone": ("#{id} boshqa rieltorga o'tdi.", "#{id} бошқа риэлторга ўтди.", "Заявку #{id} уже принял другой риэлтор."),
    "lead_not_yours": ("Bu so'rov sizga tegishli emas.", "Бу сўров сизга тегишли эмас.", "Это не ваша заявка."),
    "lead_bad": ("Bu amalni hozir bajarib bo'lmaydi.", "Бу амални ҳозир бажариб бўлмайди.", "Сейчас это действие недоступно."),
    "not_yours": ("{ids}: boshqa rieltorning e'loni, holatini faqat egasi yoki admin o'zgartiradi.",
                  "{ids}: бошқа риэлторнинг эълони, ҳолатини фақат эгаси ёки админ ўзгартиради.",
                  "{ids}: объявление другого риэлтора, статус меняет только владелец или админ."),
    "alert_saved": ("Qidiruv saqlandi: {search}. Mos yangi e'lon chiqsa yoki joy bo'shasa, shu yerga yozaman. "
                    "Ro'yxat: /alerts",
                    "Қидирув сақланди: {search}. Мос янги эълон чиқса ёки жой бўшаса, шу ерга ёзаман. "
                    "Рўйхат: /alerts",
                    "Поиск сохранён: {search}. Когда появится подходящая квартира или освободится, напишу сюда. "
                    "Список: /alerts"),
    "alert_full": ("Ko'pi bilan {n} ta qidiruv saqlanadi: eng eskisi o'chirildi.",
                   "Кўпи билан {n} та қидирув сақланади: энг эскиси ўчирилди.",
                   "Можно хранить до {n} поисков: самый старый удалён."),
    "alerts_list": ("Saqlangan qidiruvlar:", "Сақланган қидирувлар:", "Сохранённые поиски:"),
    "alerts_none": ("Saqlangan qidiruv yo'q. \"🏠 Uy qidirish\" sahifasida \"🔔\" ni yoqing.",
                    "Сақланган қидирув йўқ. \"🏠 Уй қидириш\" саҳифасида \"🔔\" ни ёқинг.",
                    "Сохранённых поисков нет. Включите «🔔» на странице «🏠 Поиск жилья»."),
    "alert_deleted": ("Qidiruv o'chirildi.", "Қидирув ўчирилди.", "Поиск удалён."),
    "b_delete": ("🗑 {n}-ni o'chirish", "🗑 {n}-ни ўчириш", "🗑 Удалить {n}"),
    "alert_match": ("🔔 Saqlangan qidiruvingizga mos e'lon ({search}):",
                    "🔔 Сақланган қидирувингизга мос эълон ({search}):",
                    "🔔 Подходит под ваш сохранённый поиск ({search}):"),
    "alert_hint": ("Ko'rmoqchi bo'lsangiz, yozing: {id} ni ko'rmoqchiman",
                   "Кўрмоқчи бўлсангиз, ёзинг: {id} ни кўрмоқчиман",
                   "Хотите посмотреть? Напишите: хочу посмотреть {id}"),
    "view_gone": ("Bu joy endi bo'sh emas. Sahifani qayta oching: ro'yxat yangilanadi.",
                  "Бу жой энди бўш эмас. Саҳифани қайта очинг: рўйхат янгиланади.",
                  "Эта квартира уже занята. Откройте страницу заново: список обновится."),
    "admin_no_view": ("Admin ko'rish so'rovini yubora olmaydi: bu tugma mijozlar uchun.",
                      "Админ кўриш сўровини юбора олмайди: бу тугма мижозлар учун.",
                      "Админ не может отправить заявку: эта кнопка для клиентов."),
    "edited": ("{id} yangilandi:", "{id} янгиланди:", "{id} обновлено:"),
    "lead_offer": ("Taklif: ${offer}/oy{diff}", "Таклиф: ${offer}/ой{diff}", "Предложение: ${offer}/мес{diff}"),
    "lead_budget": ("Byudjeti: ${offer}/oy gacha", "Бюджети: ${offer}/ой гача", "Бюджет: до ${offer}/мес"),
    "diff_listed": (" (e'londa ${rent}, {pct})", " (эълонда ${rent}, {pct})", " (в объявлении ${rent}, {pct})"),
    "lead_move_in": ("Ko'chib kirish: {value}", "Кўчиб кириш: {value}", "Заезд: {value}"),
    "lead_term": ("Muddat: {value}", "Муддат: {value}", "Срок: {value}"),
    "lead_note": ("Izoh: «{note}»", "Изоҳ: «{note}»", "Комментарий: «{note}»"),
    "mi_asap": ("imkon qadar tez", "имкон қадар тез", "как можно скорее"),
    "mi_month": ("shu oy", "шу ой", "в этом месяце"),
    "mi_next_month": ("keyingi oy", "кейинги ой", "в следующем месяце"),
    "mi_flexible": ("kelishamiz", "келишамиз", "договоримся"),
    "tm_3": ("3 oygacha", "3 ойгача", "до 3 месяцев"),
    "tm_6": ("6 oy", "6 ой", "6 месяцев"),
    "tm_12": ("1 yil", "1 йил", "1 год"),
    "tm_long": ("1 yildan ko'p", "1 йилдан кўп", "больше года"),
    "client_offer": ("Rieltorga aytildi: {details}.", "Риэлторга айтилди: {details}.", "Риэлтору передано: {details}."),
    "client_updated": ("So'rov #{id} yangilandi: {details}. Rieltorga xabar berdim.",
                       "Сўров #{id} янгиланди: {details}. Риэлторга хабар бердим.",
                       "Заявка #{id} обновлена: {details}. Риэлтору сообщил."),
    "realtor_updated": ("Mijoz so'rov #{id} ni o'zgartirdi:", "Мижоз сўров #{id} ни ўзгартирди:",
                        "Клиент изменил заявку #{id}:"),
    "rooms": ("{n} xona", "{n} хона", "{n} комн."),
    "upto": ("{n}$ gacha", "{n}$ гача", "до {n}$"),
}


def mt(key: str, lang: str, **values) -> str:
    text = M[key][LANGS.index(lang) if lang in LANGS else 0]
    return text.format(**values) if values else text


def district_name(district: str, lang: str) -> str:
    index = LANGS.index(lang) if lang in LANGS else 0
    return district if index == 0 or district not in _DISTRICT_NAMES else _DISTRICT_NAMES[district][index - 1]


def listing_line(listing: Listing | None, lang: str) -> str:
    if listing is None:
        return ""
    return (f"{listing.id} · {district_name(listing.district, lang)} · {mt('rooms', lang, n=listing.rooms)} · "
            f"{listing.area_m2:g} m² · ${listing.rent_usd}")


@dataclass(frozen=True)
class Lead:
    id: int
    client_id: str
    listing_id: str
    realtor_id: str   # "" while it is open to every realtor
    status: str
    created_at: float
    updated_at: float
    reopened: int = 0
    offer: int = 0        # $ a month the client wants to pay (0 = not said)
    move_in: str = ""     # one of MOVE_IN
    term: str = ""        # one of TERMS
    note: str = ""        # the client's own words to the realtor
    budget: int = 0       # 1 when ``offer`` is the budget the client named in the chat, not an offer
    accepted_at: float = 0.0  # when a realtor first accepted it (0 = not yet)


MOVE_IN = ("asap", "month", "next_month", "flexible")
TERMS = ("3", "6", "12", "long")


def parse_details(value: dict) -> dict:
    """The optional offer fields of a viewing request; anything out of range is dropped."""
    details = {}
    offer = value.get("offer")
    if type(offer) is int and 50 <= offer <= 20000:
        details["offer"] = offer
    if value.get("move_in") in MOVE_IN:
        details["move_in"] = value["move_in"]
    if value.get("term") in TERMS:
        details["term"] = value["term"]
    note = " ".join(str(value.get("note") or "").split())[:200]
    if note:
        details["note"] = note
    return details


@dataclass(frozen=True)
class Alert:
    id: int
    client_id: str
    district: str
    rooms: int
    budget: int
    amenities: tuple[str, ...]
    created_at: float

    def matches(self, listing: Listing) -> bool:
        rooms_ok = listing.rooms == self.rooms or (self.rooms >= 4 and listing.rooms >= 4)
        return (listing.available and listing.complete and listing.district == self.district and rooms_ok
                and listing.rent_usd <= self.budget and set(self.amenities) <= set(listing.amenities))

    def describe(self, lang: str) -> str:
        index = LANGS.index(lang) if lang in LANGS else 0
        extras = [_AMENITIES[a][index] for a in self.amenities if a in _AMENITIES]
        rooms = f"{self.rooms}+" if self.rooms >= 4 else str(self.rooms)
        return " · ".join([district_name(self.district, lang), mt("rooms", lang, n=rooms),
                           mt("upto", lang, n=self.budget), *extras])


def parse_alert(value: dict) -> tuple[str, int, int, tuple[str, ...]] | None:
    """The saved-search fields of a Mini App search, or None if any is out of range."""
    district, rooms, budget = value.get("district"), value.get("rooms"), value.get("budget")
    amenities = value.get("amenities") if isinstance(value.get("amenities"), list) else []
    if (district not in DISTRICTS or type(rooms) is not int or not 1 <= rooms <= 6
            or type(budget) is not int or not 50 <= budget <= 20000):
        return None
    return district, rooms, budget, tuple(dict.fromkeys(a for a in amenities if isinstance(a, str) and a in _AMENITIES))


class MarketStore:
    """Owners, leads, alerts and listing changes, in the accounts SQLite file."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS owners (listing_id TEXT PRIMARY KEY, realtor_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS leads (id INTEGER PRIMARY KEY AUTOINCREMENT, client_id TEXT NOT NULL,
                    listing_id TEXT NOT NULL, realtor_id TEXT NOT NULL, status TEXT NOT NULL,
                    created_at REAL NOT NULL, updated_at REAL NOT NULL, reopened INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS alerts (id INTEGER PRIMARY KEY AUTOINCREMENT, client_id TEXT NOT NULL,
                    district TEXT NOT NULL, rooms INTEGER NOT NULL, budget INTEGER NOT NULL,
                    amenities TEXT NOT NULL, created_at REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS alert_sent (client_id TEXT NOT NULL, listing_id TEXT NOT NULL,
                    PRIMARY KEY (client_id, listing_id));
                CREATE TABLE IF NOT EXISTS listings (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS listing_status (id TEXT PRIMARY KEY, status TEXT NOT NULL);
            """)
            # Offer columns came later: add them to files made before.
            have = {row[1] for row in self._db.execute("PRAGMA table_info(leads)")}
            for column, kind in (("offer", "INTEGER NOT NULL DEFAULT 0"), ("move_in", "TEXT NOT NULL DEFAULT ''"),
                                 ("term", "TEXT NOT NULL DEFAULT ''"), ("note", "TEXT NOT NULL DEFAULT ''"),
                                 ("budget", "INTEGER NOT NULL DEFAULT 0"),
                                 ("accepted_at", "REAL NOT NULL DEFAULT 0")):
                if column not in have:
                    self._db.execute(f"ALTER TABLE leads ADD COLUMN {column} {kind}")

    def _rows(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _write(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock, self._db:
            return self._db.execute(sql, args)

    # Owners ------------------------------------------------------------------
    def owner(self, listing_id: str) -> str:
        rows = self._rows("SELECT realtor_id FROM owners WHERE listing_id = ?", (listing_id,))
        return rows[0][0] if rows else ""

    def owners(self) -> dict[str, str]:
        return dict(self._rows("SELECT listing_id, realtor_id FROM owners"))

    def set_owner(self, listing_id: str, realtor_id: str) -> None:
        if realtor_id:
            self._write("INSERT OR REPLACE INTO owners VALUES (?, ?)", (listing_id, realtor_id))
        else:
            self._write("DELETE FROM owners WHERE listing_id = ?", (listing_id,))

    def release_owner(self, realtor_id: str) -> int:
        """A removed realtor's listings go back to the shared stock."""
        return self._write("DELETE FROM owners WHERE realtor_id = ?", (realtor_id,)).rowcount

    # Leads -------------------------------------------------------------------
    _LEAD_COLUMNS = "id, client_id, listing_id, realtor_id, status, created_at, updated_at, reopened, offer, move_in, term, note, budget, accepted_at"

    def add_lead(self, client_id: str, listing_id: str, realtor_id: str, now: float, details: dict | None = None) -> Lead:
        d = details or {}
        cursor = self._write("INSERT INTO leads (client_id, listing_id, realtor_id, status, created_at, updated_at, "
                             "offer, move_in, term, note, budget) VALUES (?, ?, ?, 'new', ?, ?, ?, ?, ?, ?, ?)",
                             (client_id, listing_id, realtor_id, now, now, d.get("offer", 0), d.get("move_in", ""),
                              d.get("term", ""), d.get("note", ""), 1 if d.get("budget") else 0))
        return self.lead(cursor.lastrowid)

    def set_details(self, lead_id: int, details: dict, now: float) -> None:
        if "offer" in details:
            details = {**details, "budget": 1 if details.get("budget") else 0}
        for key in ("offer", "move_in", "term", "note", "budget"):
            if key in details:
                self._write(f"UPDATE leads SET {key} = ?, updated_at = ? WHERE id = ?", (details[key], now, lead_id))

    def lead(self, lead_id: int) -> Lead | None:
        rows = self._rows(f"SELECT {self._LEAD_COLUMNS} FROM leads WHERE id = ?", (lead_id,))
        return Lead(*rows[0]) if rows else None

    def leads(self, realtor_id: str | None = None, limit: int = 200) -> list[Lead]:
        """Newest first; ``realtor_id`` also includes open leads, None lists everyone's."""
        if realtor_id is None:
            rows = self._rows(f"SELECT {self._LEAD_COLUMNS} FROM leads ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = self._rows(f"SELECT {self._LEAD_COLUMNS} FROM leads WHERE realtor_id = ? OR (realtor_id = '' AND status = 'new') "
                              "ORDER BY id DESC LIMIT ?", (realtor_id, limit))
        return [Lead(*row) for row in rows]

    def client_leads(self, client_id: str) -> list[Lead]:
        return [Lead(*row) for row in self._rows(f"SELECT {self._LEAD_COLUMNS} FROM leads WHERE client_id = ? ORDER BY id DESC",
                                                 (client_id,))]

    def active_lead(self, client_id: str, listing_id: str) -> Lead | None:
        rows = self._rows(f"SELECT {self._LEAD_COLUMNS} FROM leads WHERE client_id = ? AND listing_id = ? AND status IN "
                          "('new', 'accepted', 'called') ORDER BY id DESC LIMIT 1", (client_id, listing_id))
        return Lead(*rows[0]) if rows else None

    def update_lead(self, lead_id: int, now: float, *, status: str | None = None, realtor_id: str | None = None,
                    reopened: bool = False, expect_realtor: str | None = None) -> bool:
        """Change a lead; with ``expect_realtor`` only if it still belongs to that realtor ("" = open)."""
        sets, args = ["updated_at = ?"], [now]
        if status is not None:
            sets.append("status = ?"); args.append(status)
            if status == "accepted":  # the first acceptance counts for response time
                sets.append("accepted_at = CASE WHEN accepted_at = 0 THEN ? ELSE accepted_at END"); args.append(now)
        if realtor_id is not None:
            sets.append("realtor_id = ?"); args.append(realtor_id)
        if reopened:
            sets.append("reopened = 1")
        where, wargs = "id = ?", [lead_id]
        if expect_realtor is not None:
            where += " AND realtor_id = ?"; wargs.append(expect_realtor)
        return self._write(f"UPDATE leads SET {', '.join(sets)} WHERE {where}", (*args, *wargs)).rowcount == 1

    def lead_counts(self, realtor_id: str | None = None) -> dict:
        if realtor_id is None:
            rows = self._rows("SELECT status, COUNT(*) FROM leads GROUP BY status")
            opened = self._rows("SELECT COUNT(*) FROM leads WHERE realtor_id = '' AND status = 'new'")[0][0]
        else:
            rows = self._rows("SELECT status, COUNT(*) FROM leads WHERE realtor_id = ? GROUP BY status", (realtor_id,))
            opened = self._rows("SELECT COUNT(*) FROM leads WHERE realtor_id = '' AND status = 'new'")[0][0]
        counts = dict(rows)
        counts["open"] = opened
        return counts

    def stale_leads(self, before: float) -> list[Lead]:
        rows = self._rows(f"SELECT {self._LEAD_COLUMNS} FROM leads WHERE status = 'new' AND realtor_id != '' AND reopened = 0 "
                          "AND created_at < ?", (before,))
        return [Lead(*row) for row in rows]

    def reopen_realtor_leads(self, realtor_id: str, now: float) -> int:
        """A removed realtor's unfinished leads go back to every realtor."""
        return self._write("UPDATE leads SET realtor_id = '', status = 'new', updated_at = ? "
                           "WHERE realtor_id = ? AND status IN ('new', 'accepted', 'called')",
                           (now, realtor_id)).rowcount

    # Alerts ------------------------------------------------------------------
    def alerts(self, client_id: str | None = None) -> list[Alert]:
        rows = (self._rows("SELECT * FROM alerts ORDER BY id") if client_id is None else
                self._rows("SELECT * FROM alerts WHERE client_id = ? ORDER BY id", (client_id,)))
        return [Alert(i, c, d, r, b, tuple(json.loads(a)), t) for i, c, d, r, b, a, t in rows]

    def add_alert(self, client_id: str, district: str, rooms: int, budget: int, amenities: tuple[str, ...],
                  now: float) -> tuple[Alert, bool]:
        """Saves a search (an identical one is replaced); returns it and whether the oldest was dropped."""
        for alert in self.alerts(client_id):
            if (alert.district, alert.rooms, alert.budget, alert.amenities) == (district, rooms, budget, amenities):
                self.delete_alert(client_id, alert.id)
        dropped = False
        existing = self.alerts(client_id)
        while len(existing) >= MAX_ALERTS:
            self.delete_alert(client_id, existing.pop(0).id)
            dropped = True
        cursor = self._write("INSERT INTO alerts (client_id, district, rooms, budget, amenities, created_at) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (client_id, district, rooms, budget,
                                                           json.dumps(list(amenities)), now))
        return next(a for a in self.alerts(client_id) if a.id == cursor.lastrowid), dropped

    def delete_alert(self, client_id: str, alert_id: int) -> bool:
        return self._write("DELETE FROM alerts WHERE id = ? AND client_id = ?", (alert_id, client_id)).rowcount == 1

    def mark_sent(self, client_id: str, listing_id: str) -> bool:
        """True the first time this listing is sent to this client."""
        return self._write("INSERT OR IGNORE INTO alert_sent VALUES (?, ?)", (client_id, listing_id)).rowcount == 1

    def unmark_sent(self, listing_id: str) -> None:
        """A listing that was taken and is free again may be sent again."""
        self._write("DELETE FROM alert_sent WHERE listing_id = ?", (listing_id,))

    # Listings ----------------------------------------------------------------
    def save_listing(self, listing: Listing) -> None:
        self._write("INSERT OR REPLACE INTO listings VALUES (?, ?)",
                    (listing.id, json.dumps(asdict(listing), ensure_ascii=False)))

    def saved_listings(self) -> list[Listing]:
        out = []
        for _, data in self._rows("SELECT id, data FROM listings ORDER BY rowid"):
            try:
                out.append(Listing(**json.loads(data)))
            except (TypeError, ValueError):
                continue
        return out

    def save_status(self, listing_id: str, status: str) -> None:
        self._write("INSERT OR REPLACE INTO listing_status VALUES (?, ?)", (listing_id, status))

    def statuses(self) -> dict[str, str]:
        return dict(self._rows("SELECT id, status FROM listing_status"))

    # Sample data -------------------------------------------------------------
    def delete_leads_of_prefix(self, prefix: str) -> None:
        like = prefix.replace("%", "") + "%"
        self._write("DELETE FROM leads WHERE client_id LIKE ?", (like,))

    def delete_prefix(self, prefix: str) -> None:
        like = prefix.replace("%", "") + "%"
        with self._lock, self._db:
            self._db.execute("DELETE FROM owners WHERE realtor_id LIKE ?", (like,))
            self._db.execute("DELETE FROM leads WHERE client_id LIKE ? OR realtor_id LIKE ?", (like, like))
            self._db.execute("DELETE FROM alerts WHERE client_id LIKE ?", (like,))
            self._db.execute("DELETE FROM alert_sent WHERE client_id LIKE ?", (like,))


def details_lines(lead: Lead, listing: Listing | None, lang: str) -> list[str]:
    """The offer lines of a lead card, in the reader's language."""
    lines = []
    if lead.offer:
        if lead.budget:
            lines.append(mt("lead_budget", lang, offer=lead.offer))
        else:
            diff = ""
            if listing is not None and listing.rent_usd and listing.rent_usd != lead.offer:
                pct = round((lead.offer - listing.rent_usd) * 100 / listing.rent_usd)
                diff = mt("diff_listed", lang, rent=listing.rent_usd, pct=f"{pct:+d}%")
            lines.append(mt("lead_offer", lang, offer=lead.offer, diff=diff))
    if lead.move_in:
        lines.append(mt("lead_move_in", lang, value=mt("mi_" + lead.move_in, lang)))
    if lead.term:
        lines.append(mt("lead_term", lang, value=mt("tm_" + lead.term, lang)))
    if lead.note:
        lines.append(mt("lead_note", lang, note=lead.note))
    return lines


def details_summary(details: dict, lang: str) -> str:
    """"$450/oy, shu oy, 6 oy" for the client's confirmation."""
    parts = []
    if details.get("offer"):
        parts.append(f"${details['offer']}" + {"uz-latn": "/oy", "uz-cyrl": "/ой", "ru": "/мес"}.get(lang, "/oy"))
    if details.get("move_in"):
        parts.append(mt("mi_" + details["move_in"], lang))
    if details.get("term"):
        parts.append(mt("tm_" + details["term"], lang))
    if details.get("note"):
        parts.append(f"«{details['note']}»")
    return ", ".join(parts)
