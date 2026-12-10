"""Registration and roles for the Telegram demo bot: client, realtor and admin.

Everyone except configured admins (and realtors named in the settings) registers
once: language, name, phone (Telegram's own "share contact" button, so it is the
sender's real number) and role. Clients are active at once. Someone who asks to
be a realtor stays a client until an admin approves the request; only then may
they change listing status. Roles are always decided here, from the store and
the settings, never from anything a Mini App page sends.

Each role gets its own Mini App page, opened from a keyboard button. The page
is static (it can be hosted anywhere), so what it shows travels in the button
URL's fragment, which browsers never send to the host: a realtor sees listing
summaries without owner details and their leads, an admin sees pending requests,
realtors and recent leads. Ownership, leads and saved searches are in market.py.
Every action a page sends back is checked against the sender's role again.
"""
from __future__ import annotations

import base64
import json
import re
import sqlite3
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from .checker import check
from .connectors import ConnectorError
from .ingest import DISTRICTS
from .kb import Listing
from .details import compact as compact_details, parse as parse_details_of
from .market import (ACCEPT_MINUTES, ACTIVE, Lead, MarketStore, details_lines, details_summary, listing_line, mt,
                     parse_alert, parse_details)
from .replies import _AMENITIES, _DISTRICT_NAMES, format_listing

LANGS = ("uz-latn", "uz-cyrl", "ru")
ROLES = ("client", "pending", "realtor")
_DISTRICT_ORDER = list(DISTRICTS)
_MAX_FRAGMENT = 4000  # keeps the button URL within what Telegram clients open
_PHONE = re.compile(r"\+?\d[\d\s()-]{7,18}\d")
_LISTING_ID = re.compile(r"L-\d{1,20}")
# Amenity bits in page rows, in the Mini App's EXTRAS order.
AMENITY_BITS = ("furnished", "balcony", "wifi", "air conditioning", "washing machine", "parking", "elevator")

T = {
    "choose_lang": ("Assalomu alaykum! Tilni tanlang.\nЗдравствуйте! Выберите язык.",) * 3,
    "lang_buttons": (("🇺🇿 O'zbekcha", "🇺🇿 Ўзбекча", "🇷🇺 Русский"),) * 3,
    "ask_name": ("Ismingiz nima?", "Исмингиз нима?", "Как вас зовут?"),
    "bad_name": ("Ismingizni yozing (2–60 harf).", "Исмингизни ёзинг (2–60 ҳарф).",
                 "Напишите ваше имя (2–60 букв)."),
    "ask_phone": ("Telefon raqamingizni yuboring: pastdagi tugmani bosing.",
                  "Телефон рақамингизни юборинг: пастдаги тугмани босинг.",
                  "Отправьте ваш номер телефона: нажмите кнопку ниже."),
    "phone_button": ("📱 Raqamni yuborish", "📱 Рақамни юбориш", "📱 Отправить номер"),
    "bad_phone": ("Iltimos, pastdagi \"📱 Raqamni yuborish\" tugmasini bosing.",
                  "Илтимос, пастдаги \"📱 Рақамни юбориш\" тугмасини босинг.",
                  "Пожалуйста, нажмите кнопку \"📱 Отправить номер\" ниже."),
    "ask_role": ("Siz kimsiz?", "Сиз кимсиз?", "Кто вы?"),
    "role_client": ("🏠 Uy qidiryapman", "🏠 Уй қидиряпман", "🏠 Ищу жильё"),
    "role_realtor": ("💼 Men rieltorman", "💼 Мен риэлторман", "💼 Я риэлтор"),
    "ask_agency": ("Agentligingiz nomi? Agentliksiz bo'lsangiz, pastdagi tugmani bosing.",
                   "Агентлигингиз номи? Агентликсиз бўлсангиз, пастдаги тугмани босинг.",
                   "Название вашего агентства? Если вы работаете сами, нажмите кнопку ниже."),
    "independent": ("Mustaqil rieltor", "Мустақил риэлтор", "Частный риэлтор"),
    "client_done": ("Ro'yxatdan o'tdingiz, {name}! Pastdagi \"🏠 Uy qidirish\" tugmasini bosing "
                    "yoki shunchaki yozing, masalan: Chilonzor, 2 xonali, 500$ gacha",
                    "Рўйхатдан ўтдингиз, {name}! Пастдаги \"🏠 Уй қидириш\" тугмасини босинг "
                    "ёки шунчаки ёзинг, масалан: Чилонзор, 2 хонали, 500$ гача",
                    "Вы зарегистрированы, {name}! Нажмите \"🏠 Поиск жилья\" внизу "
                    "или просто напишите, например: Чиланзар, 2 комнаты, до 500$"),
    "realtor_wait": ("So'rovingiz adminga yuborildi. Tasdiqlanguncha bot sizga mijoz sifatida javob beradi.",
                     "Сўровингиз админга юборилди. Тасдиқлангунча бот сизга мижоз сифатида жавоб беради.",
                     "Заявка отправлена администратору. Пока её не одобрят, бот отвечает вам как клиенту."),
    "approved": ("Tabriklaymiz, {name}! Siz rieltor sifatida tasdiqlandingiz. "
                 "Pastdagi \"💼 Rieltor paneli\" tugmasini bosing.",
                 "Табриклаймиз, {name}! Сиз риэлтор сифатида тасдиқландингиз. "
                 "Пастдаги \"💼 Риэлтор панели\" тугмасини босинг.",
                 "Поздравляем, {name}! Вы подтверждены как риэлтор. Нажмите \"💼 Панель риэлтора\" внизу."),
    "rejected": ("Rieltor so'rovingiz tasdiqlanmadi. Bot sizga mijoz sifatida xizmat qiladi.",
                 "Риэлтор сўровингиз тасдиқланмади. Бот сизга мижоз сифатида хизмат қилади.",
                 "Заявка риэлтора не одобрена. Бот продолжит работать с вами как с клиентом."),
    "removed": ("Rieltor huquqlaringiz olib tashlandi. Bot sizga mijoz sifatida xizmat qiladi.",
                "Риэлтор ҳуқуқларингиз олиб ташланди. Бот сизга мижоз сифатида хизмат қилади.",
                "Права риэлтора сняты. Бот продолжит работать с вами как с клиентом."),
    "admin_menu": ("Admin paneli. Pastdagi \"🛡 Admin paneli\" tugmasini bosing.\n"
                   "Buyruqlar: /requests — so'rovlar, /approve ID, /reject ID, /users — statistika",
                   "Админ панели. Пастдаги \"🛡 Админ панели\" тугмасини босинг.\n"
                   "Буйруқлар: /requests — сўровлар, /approve ID, /reject ID, /users — статистика",
                   "Панель администратора. Нажмите \"🛡 Панель админа\" внизу.\n"
                   "Команды: /requests — заявки, /approve ID, /reject ID, /users — статистика"),
    "new_request": ("Yangi rieltor so'rovi:\n{card}\n\nTasdiqlash: /approve {id}\nRad etish: /reject {id}",
                    "Янги риэлтор сўрови:\n{card}\n\nТасдиқлаш: /approve {id}\nРад этиш: /reject {id}",
                    "Новая заявка риэлтора:\n{card}\n\nОдобрить: /approve {id}\nОтклонить: /reject {id}"),
    "no_requests": ("Kutilayotgan so'rovlar yo'q.", "Кутилаётган сўровлар йўқ.", "Ожидающих заявок нет."),
    "not_found": ("{id} bo'yicha kutilayotgan so'rov yoki rieltor topilmadi.",
                  "{id} бўйича кутилаётган сўров ёки риэлтор топилмади.",
                  "Заявка или риэлтор {id} не найдены."),
    "did_approve": ("{name} rieltor sifatida tasdiqlandi.", "{name} риэлтор сифатида тасдиқланди.",
                    "{name} подтверждён как риэлтор."),
    "did_reject": ("{name} so'rovi rad etildi.", "{name} сўрови рад этилди.", "Заявка {name} отклонена."),
    "did_remove": ("{name} endi rieltor emas.", "{name} энди риэлтор эмас.", "{name} больше не риэлтор."),
    "users": ("Foydalanuvchilar: {client} mijoz, {realtor} rieltor, {pending} so'rov kutmoqda.",
              "Фойдаланувчилар: {client} мижоз, {realtor} риэлтор, {pending} сўров кутмоқда.",
              "Пользователи: {client} клиентов, {realtor} риэлторов, {pending} заявок ждут."),
    "listing_added": ("Yangi e'lon qo'shildi:", "Янги эълон қўшилди:", "Новое объявление добавлено:"),
    "listing_bad": ("E'lon qo'shilmadi: tuman, xonalar, maydon va narxni tekshiring.",
                    "Эълон қўшилмади: туман, хоналар, майдон ва нархни текширинг.",
                    "Объявление не добавлено: проверьте район, комнаты, площадь и цену."),
    "listing_unsafe": ("E'lon qo'shilmadi: sarlavhada telefon yoki to'lov haqida gap bo'lmasin.",
                       "Эълон қўшилмади: сарлавҳада телефон ёки тўлов ҳақида гап бўлмасин.",
                       "Объявление не добавлено: в заголовке не должно быть телефона или оплаты."),
    "nothing": ("Hech narsa o'zgarmadi.", "Ҳеч нарса ўзгармади.", "Ничего не изменилось."),
    "btn_client": ("🏠 Uy qidirish", "🏠 Уй қидириш", "🏠 Поиск жилья"),
    "btn_realtor": ("💼 Rieltor paneli", "💼 Риэлтор панели", "💼 Панель риэлтора"),
    "btn_admin": ("🛡 Admin paneli", "🛡 Админ панели", "🛡 Панель админа"),
    "card": ("Ism: {name}\nTelefon: {phone}\nAgentlik: {agency}\nTelegram ID: {id}",
             "Исм: {name}\nТелефон: {phone}\nАгентлик: {agency}\nTelegram ID: {id}",
             "Имя: {name}\nТелефон: {phone}\nАгентство: {agency}\nTelegram ID: {id}"),
}


def tr(key: str, lang: str, **values) -> str:
    text = T[key][LANGS.index(lang) if lang in LANGS else 0]
    return text.format(**values) if values else text


@dataclass(frozen=True)
class Account:
    id: str
    lang: str = "uz-latn"
    name: str = ""
    phone: str = ""
    role: str = ""      # "" while registering, then client | pending | realtor
    agency: str = ""
    step: str = "lang"  # lang | name | phone | role | agency | done
    created_at: float = 0.0


class AccountStore:
    """Registered users, kept in a local SQLite file so they survive restarts."""

    _FIELDS = ("id", "lang", "name", "phone", "role", "agency", "step", "created_at")

    def __init__(self, path: str | Path = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, lang TEXT, name TEXT,"
                             " phone TEXT, role TEXT, agency TEXT, step TEXT, created_at REAL)")

    def get(self, user_id: str) -> Account | None:
        with self._lock:
            row = self._db.execute(f"SELECT {', '.join(self._FIELDS)} FROM accounts WHERE id = ?",
                                   (user_id,)).fetchone()
        return Account(*row) if row else None

    def save(self, account: Account) -> Account:
        with self._lock, self._db:
            self._db.execute(f"INSERT OR REPLACE INTO accounts ({', '.join(self._FIELDS)}) VALUES "
                             f"({', '.join('?' * len(self._FIELDS))})",
                             tuple(getattr(account, f) for f in self._FIELDS))
        return account

    def with_role(self, role: str) -> list[Account]:
        with self._lock:
            rows = self._db.execute(f"SELECT {', '.join(self._FIELDS)} FROM accounts WHERE role = ? "
                                    "ORDER BY created_at", (role,)).fetchall()
        return [Account(*row) for row in rows]

    def delete_prefix(self, prefix: str) -> int:
        """Remove accounts whose ID starts with ``prefix`` (sample users); returns how many."""
        with self._lock, self._db:
            return self._db.execute("DELETE FROM accounts WHERE substr(id, 1, ?) = ?",
                                    (len(prefix), prefix)).rowcount

    def counts(self) -> dict:
        with self._lock:
            rows = self._db.execute("SELECT role, COUNT(*) FROM accounts GROUP BY role").fetchall()
        return {role: count for role, count in rows if role}


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _b36(n: int, width: int) -> str:
    n = max(0, min(int(n), 36 ** width - 1))
    out = ""
    for _ in range(width):
        n, d = divmod(n, 36)
        out = _B36[d] + out
    return out


def pack_rows(rows: list[tuple]) -> str:
    """Listing rows for the page link, about 11 characters each.

    A row is (id digits, free, rent, rooms, area, district index, owner flag, amenity bits). Each
    is written as an id token and then 10 base-36 characters: rent (3), rooms (1), area (2),
    district (1), free * 3 + owner (1) and bits (2). The id token is one character, the gap from
    the previous id ("1" for L-071 after L-070), when both are plain three-digit-style ids less
    than 36 apart; otherwise "-" + the digits + ".".
    """
    out, prev = [], None
    for digits, free, rent, rooms, area, district, owner, bits in rows:
        n = int(digits)
        canonical = digits == f"{n:03d}"
        if canonical and prev is not None and 1 <= n - prev <= 35:
            out.append(_B36[n - prev])
        else:
            out.append(f"-{digits}.")
        prev = n if canonical else None
        out.append(_b36(rent, 3) + _b36(rooms, 1) + _b36(round(area), 2) + _b36(min(district, 35), 1)
                   + _b36(free * 3 + owner, 1) + _b36(bits, 2))
    return "".join(out)


def unpack_rows(packed: str) -> list[str]:
    """The page's reading of pack_rows, as "070.1.320.2.50.0.1.5" strings (for tests and tools)."""
    rows, prev, i = [], None, 0
    while i < len(packed):
        if packed[i] == "-":
            end = packed.index(".", i)
            digits = packed[i + 1:end]
            i = end + 1
            n = int(digits)
            prev = n if digits == f"{n:03d}" else None
        else:
            prev += _B36.index(packed[i])
            digits = f"{prev:03d}"
            i += 1
        f = packed[i:i + 10]
        i += 10
        num = lambda a, b: int(f[a:b], 36)
        flag = num(7, 8)
        rows.append(".".join(str(x) for x in (digits, flag // 3, num(0, 3), num(3, 4), num(4, 6), num(6, 7),
                                               flag % 3, num(8, 10))))
    return rows


def _b64(value) -> str:
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _lang_from_button(text: str) -> str | None:
    low = text.casefold()
    if "русск" in low:
        return "ru"
    if "ўзбек" in low:
        return "uz-cyrl"
    if "o'zbek" in low or "ozbek" in low or "o‘zbek" in low:
        return "uz-latn"
    return None


class RoleDesk:
    """Decides, per Telegram update, whether registration or a role action handles it.

    ``handle`` returns True when it answered the update itself; otherwise the
    update goes on to the rental service (client search, realtor commands).
    """

    def __init__(self, store: AccountStore, connector, instance, *, admin_ids=(), realtor_ids=(),
                 webapp_url: str = "", stats: Callable[[], dict] | None = None,
                 apply_changes: Callable[[list[tuple[str, str]], str], str] | None = None,
                 clock: Callable[[], float] = time.time, market: MarketStore | None = None) -> None:
        self.store, self.connector, self.instance = store, connector, instance
        self.market = market or MarketStore()
        self.admin_ids = tuple(admin_ids)
        self.realtor_ids = tuple(realtor_ids)  # from the settings; skip registration
        self.webapp_url = webapp_url
        self.stats = stats or (lambda: {})
        self.apply_changes = apply_changes
        self.clock = clock
        self.sync_rights()
        self._restore_listings()

    # Roles -----------------------------------------------------------------
    def role(self, user_id: str) -> str:
        if user_id in self.admin_ids:
            return "admin"
        if user_id in self.realtor_ids:
            return "realtor"
        account = self.store.get(user_id)
        return account.role if account and account.step == "done" else ""

    def sync_rights(self) -> None:
        """Only admins and approved realtors may send listing commands to the service."""
        approved = [a.id for a in self.store.with_role("realtor")]
        self.instance.telegram_admin_ids = tuple(dict.fromkeys([*self.admin_ids, *self.realtor_ids, *approved]))

    def lang(self, user_id: str) -> str:
        account = self.store.get(user_id)
        return account.lang if account else "uz-latn"

    def realtors(self) -> list[str]:
        return list(dict.fromkeys([*self.realtor_ids, *(a.id for a in self.store.with_role("realtor"))]))

    def display_name(self, user_id: str) -> str:
        account = self.store.get(user_id)
        if account is None or not account.name:
            return f"ID {user_id}"
        return f"{account.name} ({account.agency})" if account.agency else account.name

    def may_change(self, user_id: str, listing_id: str) -> bool:
        """Admins change any listing; a realtor changes their own and the shared (unowned) ones."""
        role = self.role(user_id)
        if role == "admin":
            return True
        return role == "realtor" and self.market.owner(listing_id) in {"", user_id}

    # Mini App pages ----------------------------------------------------------
    def page_url(self, user_id: str) -> str:
        role, lang = self.role(user_id), self.lang(user_id)
        account = self.store.get(user_id)
        name = account.name if account else ""
        view = {"admin": "admin", "realtor": "realtor"}.get(role, "client")
        data: dict = {"v": view, "lang": lang, "name": name}
        free_count, total_count = len(self.instance.kb.available()), len(self.instance.kb.all())
        if view == "client":
            data["alerts"] = [[a.id, a.district, a.rooms, a.budget, list(a.amenities)]
                              for a in self.market.alerts(user_id)]
            data["requests"] = self._client_requests(user_id)
        if view in {"realtor", "admin"}:
            data["mine"] = sum(1 for owner in self.market.owners().values() if owner == user_id)
            data["leads"] = self._lead_rows(user_id, view)
            # Details of the viewer's own flats, so the editor starts from them: 4-digit id + 12 digits
            # each (details.compact). Others' flats open with details unset; unchanged ones are kept.
            owners = self.market.owners()
            det = "".join(f"{int(l.id[2:]):04d}{compact_details(l.details)}" for l in self.instance.kb.all()
                          if l.details and owners.get(l.id) == user_id and re.fullmatch(r"L-\d{1,4}", l.id))
            if det:
                data["det"] = det
            data["lead_counts"] = self.market.lead_counts(None if view == "admin" else user_id)
        if view == "realtor":
            data["agency"] = account.agency if account else ""
            data["stats"] = {k: v for k, v in self.stats().items() if k in ("clients", "today", "requests")}
            data["listings_free"], data["listings_total"] = free_count, total_count
        elif view == "admin":
            data["can_all"] = 1
            data["counts"] = self.store.counts()
            data["stats"] = self.stats()
            data["pending"] = [[a.id, a.name, a.phone, a.agency] for a in self.store.with_role("pending")][-15:]
            realtors = self.store.with_role("realtor")[-30:]
            data["realtors"] = [[a.id, a.name, a.phone, a.agency] for a in realtors]
            data.update(self._admin_insights([a.id for a in realtors]))
            data["clients"] = [[a.id, a.name, a.phone, a.lang] for a in self.store.with_role("client")][-12:]
            data["listings_free"], data["listings_total"] = free_count, total_count
        # Admins get the listing rows too, so they can open the realtor panel from their own page.
        # Clients get the free listings (to browse on the page), realtors and admins all of them.
        all_rows = self._listing_rows(user_id, only_free=view == "client")
        rows = all_rows
        fragment = f"es={_b64(data)}"
        if rows:
            # Packed rows (pack_rows) keep the link short. Own listings come last, so trimming the
            # front for a very large stock keeps them and the newest ones; /list shows them all.
            while rows and len(fragment) + 4 + len(pack_rows(rows)) > _MAX_FRAGMENT:
                rows = rows[len(rows) // 20 or 1:]
            if len(rows) < len(all_rows):
                data["more"] = len(all_rows) - len(rows)
                fragment = f"es={_b64(data)}"
                while rows and len(fragment) + 4 + len(pack_rows(rows)) > _MAX_FRAGMENT:
                    rows = rows[1:]
                    data["more"] = len(all_rows) - len(rows)
                    fragment = f"es={_b64(data)}"
            fragment += "&lz=" + pack_rows(rows)
        return f"{self.webapp_url}#{fragment}"

    def _admin_insights(self, realtor_ids: list[str]) -> dict:
        """Figures for the admin page, kept small because they travel in the page link.

        team: per realtor in ``realtor_ids`` order, [listings owned, of them free, active leads
          (accepted or called), deals, lost, average minutes to accept (-1 if none yet)].
        districts: in the page's district order, [free, taken, median rent of the free ones,
          demand = leads in the last 30 days + saved searches for the district].
        attention: [leads nobody accepted for ACCEPT_MINUTES or more, free listings without an owner].
        offers: [average offer against the listed rent in %, how many offers] (page offers only).
        """
        now = self.clock()
        owners = self.market.owners()
        listings = {l.id: l for l in self.instance.kb.all()}
        leads = self.market.leads(None, limit=2000)
        team = []
        for rid in realtor_ids:
            owned = [lid for lid, owner in owners.items() if owner == rid and lid in listings]
            mine = [l for l in leads if l.realtor_id == rid]
            waits = [(l.accepted_at - l.created_at) / 60 for l in mine if l.accepted_at > l.created_at]
            team.append([len(owned), sum(1 for lid in owned if listings[lid].available),
                         sum(1 for l in mine if l.status in ("accepted", "called")),
                         sum(1 for l in mine if l.status == "deal"), sum(1 for l in mine if l.status == "lost"),
                         round(sum(waits) / len(waits)) if waits else -1])
        districts = []
        recent = [l for l in leads if now - l.created_at <= 30 * 86400]
        alerts = self.market.alerts()
        for name in _DISTRICT_ORDER:
            here = [l for l in listings.values() if l.district == name and l.complete]
            rents = sorted(l.rent_usd for l in here if l.available)
            median = rents[len(rents) // 2] if rents else 0
            demand = (sum(1 for l in recent if l.listing_id in listings and listings[l.listing_id].district == name)
                      + sum(1 for a in alerts if a.district == name))
            districts.append([len(rents), len(here) - len(rents), int(median), demand])
        stale = sum(1 for l in leads if l.status == "new" and now - l.created_at >= ACCEPT_MINUTES * 60)
        unowned = sum(1 for l in listings.values() if l.available and l.id not in owners)
        pcts = [(l.offer - listings[l.listing_id].rent_usd) * 100 / listings[l.listing_id].rent_usd
                for l in leads if l.offer and not l.budget and l.listing_id in listings and listings[l.listing_id].rent_usd]
        return {"team": team, "districts": districts, "attention": [stale, unowned],
                "offers": [round(sum(pcts) / len(pcts)) if pcts else 0, len(pcts)]}

    def _listing_rows(self, viewer: str = "", only_free: bool = False) -> list[tuple]:
        """("070", 1, 320, 2, 50, 0, 1, 5): id without "L-", free (1/0), rent, rooms, area, district index,
        who owns it (1 the viewer, 2 another realtor, 0 nobody: shared stock) and the amenities
        as bits in AMENITY_BITS order.

        No titles or owner details. Oldest first and the viewer's own last, so trimming from the
        front keeps the viewer's listings and the newest.
        """
        owners = self.market.owners()
        rows = []
        for l in sorted(self.instance.kb.all(), key=lambda l: (owners.get(l.id) == viewer != "", len(l.id), l.id)):
            if l.complete and _LISTING_ID.fullmatch(l.id) and (l.available or not only_free):
                district = _DISTRICT_ORDER.index(l.district) if l.district in DISTRICTS else 99
                owner = owners.get(l.id, "")
                flag = 0 if not owner or only_free else 1 if owner == viewer else 2
                bits = sum(1 << i for i, a in enumerate(AMENITY_BITS) if a in l.amenities)
                rows.append((l.id[2:], 1 if l.available else 0, int(l.rent_usd), int(l.rooms), round(l.area_m2),
                             district, flag, bits))
        return rows

    def _client_requests(self, client_id: str) -> list[list]:
        """[id, listing, status, realtor name ("" while open), minutes ago, offer $, move-in, term], newest first."""
        now = self.clock()
        return [[l.id, l.listing_id, l.status, self.display_name(l.realtor_id) if l.realtor_id else "",
                 max(0, int((now - l.created_at) // 60)), 0 if l.budget else l.offer, l.move_in, l.term]
                for l in self.market.client_leads(client_id)[:10]]

    def _lead_rows(self, viewer: str, view: str) -> list[list]:
        """[id, listing, client name, phone ("" until it is the viewer's), status, open (1/0),
        minutes ago, realtor name (admin only, else ""), offer $, offer is a chat budget (1/0), move-in,
        term, note]: unfinished first, then the latest finished."""
        leads = self.market.leads(None if view == "admin" else viewer, limit=60)
        leads = [l for l in leads if l.status in ACTIVE] + [l for l in leads if l.status not in ACTIVE]
        rows = []
        now = self.clock()
        for lead in leads[:12]:
            client = self.store.get(lead.client_id)
            mine = lead.realtor_id == viewer or view == "admin"
            row = [lead.id, lead.listing_id, client.name if client else "—",
                   (client.phone if client and mine and lead.realtor_id else ""), lead.status,
                   0 if lead.realtor_id else 1, max(0, int((now - lead.created_at) // 60))]
            row.append(self.display_name(lead.realtor_id) if lead.realtor_id and view == "admin" else "")
            row += [lead.offer, lead.budget, lead.move_in, lead.term, lead.note[:80]]
            rows.append(row)
        return rows

    def keyboard_for(self, user_id: str) -> dict | None:
        """The reply keyboard every private message to this user carries."""
        if not self.webapp_url or not self.role(user_id):
            return None
        role, lang = self.role(user_id), self.lang(user_id)
        label = tr({"admin": "btn_admin", "realtor": "btn_realtor"}.get(role, "btn_client"), lang)
        return {"keyboard": [[{"text": label, "web_app": {"url": self.page_url(user_id)}}]],
                "resize_keyboard": True, "is_persistent": True}

    # Sending -------------------------------------------------------------------
    def _send(self, user_id: str, text: str, markup: dict | None = None) -> None:
        self.connector._deliver(user_id, text, (), markup if markup is not None else self.keyboard_for(user_id))

    @staticmethod
    def _buttons(*rows: tuple[str, ...]) -> dict:
        return {"keyboard": [[{"text": t} for t in row] for row in rows],
                "resize_keyboard": True, "one_time_keyboard": True}

    # Updates -------------------------------------------------------------------
    def handle(self, update: dict) -> bool:
        if isinstance(update, dict) and isinstance(update.get("callback_query"), dict):
            self._callback(update["callback_query"])
            return True
        message = update.get("message") if isinstance(update, dict) else None
        if not isinstance(message, dict):
            return False
        chat, sender = message.get("chat") or {}, message.get("from") or {}
        if chat.get("type") != "private" or sender.get("is_bot") or not isinstance(sender.get("id"), int):
            return False
        user_id = str(sender["id"])
        if str(chat.get("id")) != user_id:
            return False
        text = message.get("text") if isinstance(message.get("text"), str) else ""
        role = self.role(user_id)
        if role == "admin":
            return self._admin(user_id, message, text)
        if role == "realtor" and user_id in self.realtor_ids and not self.store.get(user_id):
            return self._realtor_action(user_id, message)
        account = self.store.get(user_id)
        if account is None or account.step != "done":
            self._register(user_id, account, message, text, sender)
            return True
        if role == "realtor":
            return self._realtor_action(user_id, message)
        return self._client_action(user_id, message, text)  # else the rental service answers

    # Registration --------------------------------------------------------------
    def _register(self, user_id: str, account: Account | None, message: dict, text: str, sender: dict) -> None:
        if account is None:
            account = self.store.save(Account(user_id, created_at=self.clock()))
            self._send(user_id, tr("choose_lang", "uz-latn"), self._buttons(T["lang_buttons"][0]))
            return
        lang = account.lang
        if account.step == "lang":
            chosen = _lang_from_button(text)
            if chosen is None:
                self._send(user_id, tr("choose_lang", "uz-latn"), self._buttons(T["lang_buttons"][0]))
                return
            account = self.store.save(replace(account, lang=chosen, step="name"))
            first = sender.get("first_name") if isinstance(sender.get("first_name"), str) else ""
            first = first.strip()[:60]
            self._send(user_id, tr("ask_name", chosen),
                       self._buttons((first,)) if len(first) >= 2 else {"remove_keyboard": True})
        elif account.step == "name":
            name = " ".join(text.split())
            if not (2 <= len(name) <= 60) or name.startswith("/") or not re.search(r"[^\W\d_]", name) \
                    or _PHONE.search(name):
                self._send(user_id, tr("bad_name", lang), {"remove_keyboard": True})
                return
            self.store.save(replace(account, name=name, step="phone"))
            self._ask_phone(user_id, lang)
        elif account.step == "phone":
            contact = message.get("contact")
            # Only the sender's own contact card counts, so the number is really theirs.
            if not (isinstance(contact, dict) and str(contact.get("user_id")) == user_id
                    and isinstance(contact.get("phone_number"), str)):
                self._ask_phone(user_id, lang, again=True)
                return
            phone = "+" + re.sub(r"\D", "", contact["phone_number"])[:15]
            self.store.save(replace(account, phone=phone, step="role"))
            self._send(user_id, tr("ask_role", lang), self._buttons((tr("role_client", lang),),
                                                                    (tr("role_realtor", lang),)))
        elif account.step == "role":
            if text == tr("role_client", lang):
                account = self.store.save(replace(account, role="client", step="done"))
                self._send(user_id, tr("client_done", lang, name=account.name))
            elif text == tr("role_realtor", lang):
                self.store.save(replace(account, step="agency"))
                self._send(user_id, tr("ask_agency", lang), self._buttons((tr("independent", lang),)))
            else:
                self._send(user_id, tr("ask_role", lang), self._buttons((tr("role_client", lang),),
                                                                        (tr("role_realtor", lang),)))
        elif account.step == "agency":
            agency = " ".join(text.split())[:80]
            if len(agency) < 2 or agency.startswith("/") or _PHONE.search(agency):
                self._send(user_id, tr("ask_agency", lang), self._buttons((tr("independent", lang),)))
                return
            account = self.store.save(replace(account, agency=agency, role="pending", step="done"))
            self._send(user_id, tr("realtor_wait", lang))
            self._notify_admins(account)

    def _ask_phone(self, user_id: str, lang: str, again: bool = False) -> None:
        self._send(user_id, tr("bad_phone" if again else "ask_phone", lang),
                   {"keyboard": [[{"text": tr("phone_button", lang), "request_contact": True}]],
                    "resize_keyboard": True, "one_time_keyboard": True})

    def _card(self, account: Account, lang: str) -> str:
        return tr("card", lang, name=account.name, phone=account.phone, agency=account.agency, id=account.id)

    def _notify_admins(self, account: Account) -> None:
        for admin_id in self.admin_ids:
            lang = self.lang(admin_id)
            try:
                self._send(admin_id, tr("new_request", lang, card=self._card(account, lang), id=account.id))
            except (ConnectorError, ValueError):
                pass  # an admin who never opened the bot cannot be messaged; /requests still lists it

    # Admin ---------------------------------------------------------------------
    def _admin(self, user_id: str, message: dict, text: str) -> bool:
        lang = self.lang(user_id)
        action = self._web_app_action(message)
        if action is not None:
            kind = action.get("type")
            if kind in {"approve", "reject", "remove"} and isinstance(action.get("user"), str):
                self._send(user_id, self.review(action["user"], kind, lang))
                return True
            if kind in {"status", "listing", "edit"}:
                return self._realtor_action(user_id, message)
            if kind == "view":
                self._send(user_id, mt("admin_no_view", lang))
                return True
            return False  # a search from the admin goes to the service like any client's
        command, _, argument = text.strip().partition(" ")
        command = command.lower()
        if command in {"/start", "/admin"}:
            self._send(user_id, tr("admin_menu", lang))
        elif command == "/requests":
            pending = self.store.with_role("pending")
            self._send(user_id, "\n\n".join(tr("new_request", lang, card=self._card(a, lang), id=a.id)
                                            for a in pending) or tr("no_requests", lang))
        elif command in {"/approve", "/reject"}:
            self._send(user_id, self.review(argument.strip(), command[1:], lang))
        elif command == "/users":
            counts = self.store.counts()
            self._send(user_id, tr("users", lang, client=counts.get("client", 0),
                                   realtor=counts.get("realtor", 0), pending=counts.get("pending", 0)))
        else:
            return False  # admins may also use every realtor command; the service answers
        return True

    def review(self, target: str, decision: str, lang: str) -> str:
        account = self.store.get(target)
        wanted = {"approve": "pending", "reject": "pending", "remove": "realtor"}[decision]
        if account is None or account.role != wanted:
            return tr("not_found", lang, id=target or "?")
        new_role = "realtor" if decision == "approve" else "client"
        account = self.store.save(replace(account, role=new_role))
        self.sync_rights()
        if decision == "remove":
            # Their listings become shared stock and their unfinished clients go to every realtor.
            self.market.release_owner(account.id)
            self.market.reopen_realtor_leads(account.id, self.clock())
        notice = {"approve": "approved", "reject": "rejected", "remove": "removed"}[decision]
        try:
            self._send(account.id, tr(notice, account.lang, name=account.name))
        except (ConnectorError, ValueError):
            pass
        return tr({"approve": "did_approve", "reject": "did_reject", "remove": "did_remove"}[decision],
                  lang, name=account.name)

    # Realtor ---------------------------------------------------------------------
    @staticmethod
    def _web_app_action(message: dict) -> dict | None:
        data = message.get("web_app_data")
        raw = data.get("data") if isinstance(data, dict) else None
        if not isinstance(raw, str) or len(raw) > 4096:
            return None
        try:
            value = json.loads(raw)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None

    def _realtor_action(self, user_id: str, message: dict) -> bool:
        """Mini App actions from a realtor; plain text still goes to the service's realtor commands."""
        action = self._web_app_action(message)
        if action is None or action.get("type") == "search":
            return False
        lang = self.lang(user_id)
        if action.get("type") == "status":
            self._send(user_id, self._status(action.get("changes"), lang, user_id))
        elif action.get("type") == "listing":
            self._send(user_id, self._new_listing(action, lang, user_id))
        elif action.get("type") == "edit":
            self._send(user_id, self._edit_listing(action, lang, user_id))
        elif action.get("type") == "lead" and type(action.get("id")) is int and isinstance(action.get("action"), str):
            self._send(user_id, self.lead_action(user_id, action["id"], action["action"]))
        return True

    def _status(self, changes, lang: str, user_id: str = "") -> str:
        if not isinstance(changes, list):
            return tr("nothing", lang)
        known = {l.id: l for l in self.instance.kb.all()}
        valid = []
        for item in changes[:100]:
            if (isinstance(item, list) and len(item) == 2 and isinstance(item[0], str)
                    and _LISTING_ID.fullmatch(item[0]) and item[1] in {"taken", "available"}
                    and item[0] in known and known[item[0]].available != (item[1] == "available")):
                valid.append((item[0], item[1]))
        valid = list(dict.fromkeys(valid))
        refused = [lid for lid, _ in valid if user_id and not self.may_change(user_id, lid)]
        valid = [(lid, status) for lid, status in valid if lid not in refused]
        note = mt("not_yours", lang, ids=", ".join(refused)) if refused else ""
        if not valid or self.apply_changes is None:
            return note or tr("nothing", lang)
        return self.apply_changes(valid, lang) + ("\n\n" + note if note else "")

    def _new_listing(self, action: dict, lang: str, user_id: str = "") -> str:
        district, rooms, area, rent = (action.get(k) for k in ("district", "rooms", "area", "rent"))
        title = " ".join(str(action.get("title") or "").split())[:120]
        amenities = action.get("amenities") if isinstance(action.get("amenities"), list) else []
        if (district not in DISTRICTS or type(rooms) is not int or not 1 <= rooms <= 6
                or type(area) is not int or not 10 <= area <= 1000
                or type(rent) is not int or not 50 <= rent <= 20000):
            return tr("listing_bad", lang)
        if not title:
            title = (f"{district}, {rooms} xonali kvartira / "
                     f"{rooms}-комнатная квартира, {_DISTRICT_NAMES[district][1]}")
        if not check(title, self.instance.kb, self.instance.realtor_contact).ok or _PHONE.search(title):
            return tr("listing_unsafe", lang)
        details = parse_details_of(action)
        if details is None:
            return tr("listing_bad", lang)
        if not self._safe_about(details):
            return tr("listing_unsafe", lang)
        numbers = [int(l.id[2:]) for l in self.instance.kb.all() if re.fullmatch(r"L-\d{1,6}", l.id)]
        listing = Listing(f"L-{max(numbers, default=0) + 1:03d}", title, district, rooms, float(area), rent,
                          [a for a in dict.fromkeys(amenities) if isinstance(a, str) and a in _AMENITIES],
                          details=details)
        self.instance.kb.add(listing)
        if self.role(user_id) == "realtor":
            self.market.set_owner(listing.id, user_id)  # admins add to the shared stock
        return tr("listing_added", lang) + "\n\n" + format_listing(listing, lang)

    def _safe_about(self, details: dict) -> bool:
        """A description must pass the reply checker (no phones, owner names or payment demands)."""
        about = details.get("about", "")
        return not about or (check(about, self.instance.kb, self.instance.realtor_contact).ok
                             and not _PHONE.search(about))

    def _edit_listing(self, action: dict, lang: str, user_id: str) -> str:
        """Change a listing's price, size, rooms, district, amenities, title or status from the panel."""
        listing_id = action.get("id")
        listing = self.instance.kb.get(listing_id) if isinstance(listing_id, str) and _LISTING_ID.fullmatch(listing_id) else None
        if listing is None:
            return tr("listing_bad", lang)
        if not self.may_change(user_id, listing.id):
            return mt("not_yours", lang, ids=listing.id)
        district, rooms, area, rent = (action.get(k) for k in ("district", "rooms", "area", "rent"))
        status = action.get("status")
        amenities = action.get("amenities") if isinstance(action.get("amenities"), list) else None
        if (district not in DISTRICTS or type(rooms) is not int or not 1 <= rooms <= 6
                or type(area) is not int or not 10 <= area <= 1000
                or type(rent) is not int or not 50 <= rent <= 20000 or status not in {"available", "taken"}
                or amenities is None):
            return tr("listing_bad", lang)
        title = " ".join(str(action.get("title") or "").split())[:120] or listing.title
        if title != listing.title and (not check(title, self.instance.kb, self.instance.realtor_contact).ok
                                       or _PHONE.search(title)):
            return tr("listing_unsafe", lang)
        details = parse_details_of(action, keep=listing.details if isinstance(listing.details, dict) else {})
        if details is None:
            return tr("listing_bad", lang)
        if details.get("about") != listing.details.get("about") and not self._safe_about(details):
            return tr("listing_unsafe", lang)
        # Amenities the page cannot show (e.g. "gym") are kept as they were.
        kept = [a for a in listing.amenities if a not in AMENITY_BITS]
        chosen = [a for a in dict.fromkeys(amenities) if isinstance(a, str) and a in AMENITY_BITS]
        updated = replace(listing, district=district, rooms=rooms, area_m2=float(area), rent_usd=rent,
                          amenities=kept + chosen, title=title, status=status, details=details)
        if updated == listing:
            return tr("nothing", lang)
        self.instance.kb.add(updated)
        self.market.save_listing(updated)
        self.market.save_status(updated.id, updated.status)
        if updated.available:
            self._send_matches([updated])  # a lower price may now fit someone's saved search
        return mt("edited", lang, id=updated.id) + "\n\n" + format_listing(updated, lang)

    # Clients ---------------------------------------------------------------------
    def _client_action(self, user_id: str, message: dict, text: str) -> bool:
        """Saved searches; a search itself still goes on to the service for results."""
        lang = self.lang(user_id)
        action = self._web_app_action(message)
        if action is not None and action.get("type") == "search" and action.get("alert") is True:
            fields = parse_alert(action)
            if fields is not None:
                alert, dropped = self.market.add_alert(user_id, *fields, now=self.clock())
                note = mt("alert_full", lang, n=3) + "\n" if dropped else ""
                self._send(user_id, note + mt("alert_saved", lang, search=alert.describe(lang)))
                # Places that already match go out with the search results; only new ones are sent later.
                for listing in self.instance.kb.available():
                    if alert.matches(listing):
                        self.market.mark_sent(user_id, listing.id)
            return False
        if action is not None and action.get("type") == "view" and isinstance(action.get("listing"), str):
            listing = self.instance.kb.get(action["listing"]) if _LISTING_ID.fullmatch(action["listing"]) else None
            if listing is None or not listing.available or not listing.complete:
                self._send(user_id, mt("view_gone", lang))
                return True
            card = format_listing(listing, lang)
            if check(card, self.instance.kb, self.instance.realtor_contact).ok:
                self._send(user_id, card)
            self.request_viewing(user_id, listing.id, parse_details(action))
            return True
        if action is not None and action.get("type") == "alert_del" and type(action.get("id")) is int:
            deleted = self.market.delete_alert(user_id, action["id"])
            self._send(user_id, mt("alert_deleted", lang) if deleted else tr("nothing", lang))
            return True
        if text.strip().lower() in {"/alerts", "/alert"}:
            self._send_alerts(user_id, lang)
            return True
        return False

    def _send_alerts(self, user_id: str, lang: str, prefix: str = "") -> None:
        alerts = self.market.alerts(user_id)
        if not alerts:
            self._send(user_id, prefix + mt("alerts_none", lang))
            return
        lines = [f"{n}. {a.describe(lang)}" for n, a in enumerate(alerts, 1)]
        buttons = [[{"text": mt("b_delete", lang, n=n), "callback_data": f"alert:{a.id}:del"}]
                   for n, a in enumerate(alerts, 1)]
        self._send(user_id, prefix + mt("alerts_list", lang) + "\n" + "\n".join(lines), {"inline_keyboard": buttons})

    # Leads ---------------------------------------------------------------------
    def on_handover(self, client_id: str, history: list[dict], text: str) -> Lead | None:
        """A client asked in the chat to see a place: make a lead, with the budget they named, if any."""
        from .service import EstateService
        budget = EstateService._criteria(history, text).budget_usd
        details = {"offer": budget, "budget": True} if isinstance(budget, int) and 50 <= budget <= 20000 else {}
        listing_id = self._lead_listing(history, text)
        if self.market.active_lead(client_id, listing_id) is not None:
            details = {}  # asking again in the chat does not overwrite what they set on the page
        return self.request_viewing(client_id, listing_id, details)

    def request_viewing(self, client_id: str, listing_id: str, details: dict | None = None) -> Lead | None:
        """Route a lead to the listing's realtor, or to every realtor; tell the client where it went.

        ``details`` is what the client wants: the $ a month they offer, when they move in, for how
        long and a note. Asking again for the same place updates those and tells the realtor.
        """
        details = details or {}
        account = self.store.get(client_id)
        if account is None or account.step != "done" or self.role(client_id) not in {"client", "pending"}:
            return None
        lang = account.lang
        existing = self.market.active_lead(client_id, listing_id)
        if existing is not None:
            if not details:
                self._safe_send(client_id, mt("client_already", lang, id=existing.id))
                return existing
            self.market.set_details(existing.id, details, self.clock())
            lead = self.market.lead(existing.id)
            self._safe_send(client_id, mt("client_updated", lang, id=lead.id, details=details_summary(details, lang)))
            if lead.realtor_id:
                rlang = self.lang(lead.realtor_id)
                self._safe_send(lead.realtor_id, mt("realtor_updated", rlang, id=lead.id) + "\n\n"
                                + self.lead_text(lead, lead.realtor_id), self.lead_markup(lead, lead.realtor_id))
            return lead
        owner = self.market.owner(listing_id) if listing_id else ""
        if owner and self.role(owner) != "realtor":
            owner = ""
        lead = self.market.add_lead(client_id, listing_id, owner, self.clock(), details)
        said = ("\n" + mt("client_offer", lang, details=details_summary(details, lang))
                if details and not details.get("budget") else "")
        if owner:
            self._notify_lead(owner, lead)
            self._safe_send(client_id, mt("client_sent_owner", lang, listing=listing_id,
                                          realtor=self.display_name(owner)) + said)
        else:
            self._broadcast_lead(lead)
            self._safe_send(client_id, mt("client_sent_open", lang) + said)
        return lead

    def _lead_listing(self, history: list[dict], text: str) -> str:
        """The place the client means: named now, else the only card in the last reply, else named before."""
        known = {l.id for l in self.instance.kb.all()}
        for found in _LISTING_ID.findall(text.upper()):
            if found in known:
                return found
        for record in reversed(history):
            if record.get("role") == "assistant":
                cards = list(dict.fromkeys(re.findall(r"\[(L-\d+)\]", record.get("text") or "")))
                if len(cards) == 1 and cards[0] in known:
                    return cards[0]
                break
        for record in reversed(history):
            if record.get("role") == "user":
                for found in reversed(_LISTING_ID.findall((record.get("text") or "").upper())):
                    if found in known:
                        return found
        return ""

    def lead_text(self, lead: Lead, viewer: str) -> str:
        lang = self.lang(viewer)
        client = self.store.get(lead.client_id)
        listing = self.instance.kb.get(lead.listing_id) if lead.listing_id else None
        lines = [mt("lead_title", lang, id=lead.id),
                 mt("lead_listing", lang, listing=listing_line(listing, lang)) if listing else mt("lead_no_listing", lang),
                 mt("lead_client", lang, name=client.name if client else "—")]
        if lead.realtor_id and (lead.realtor_id == viewer or self.role(viewer) == "admin"):
            lines.append(mt("lead_phone", lang, phone=client.phone if client else "—"))
        else:
            lines.append(mt("lead_hidden", lang))
        lines += details_lines(lead, listing, lang)
        if lead.realtor_id and lead.realtor_id != viewer:
            lines.append(mt("lead_realtor", lang, name=self.display_name(lead.realtor_id)))
        lines.append(mt("lead_status", lang, status=mt("st_" + lead.status, lang)))
        if not lead.realtor_id and lead.status == "new":
            lines.append("")
            lines.append(mt("lead_reopened", lang, minutes=ACCEPT_MINUTES) if lead.reopened else mt("lead_open", lang))
        return "\n".join(lines)

    def lead_markup(self, lead: Lead, viewer: str) -> dict:
        lang = self.lang(viewer)
        if lead.status == "new" and lead.realtor_id in {"", viewer}:
            actions = ["accept"]
        elif lead.realtor_id != viewer:
            actions = []
        else:
            actions = {"accepted": ["called", "deal", "lost"], "called": ["deal", "lost"]}.get(lead.status, [])
        names = {"accept": "b_accept", "called": "b_called", "deal": "b_deal", "lost": "b_lost"}
        return {"inline_keyboard": [[{"text": mt(names[a], lang), "callback_data": f"lead:{lead.id}:{a}"}]
                                    for a in actions]}

    def _notify_lead(self, realtor_id: str, lead: Lead) -> None:
        self._safe_send(realtor_id, self.lead_text(lead, realtor_id), self.lead_markup(lead, realtor_id))

    def _broadcast_lead(self, lead: Lead, skip: str = "") -> None:
        for realtor_id in self.realtors():
            if realtor_id != skip:
                self._notify_lead(realtor_id, lead)

    def lead_action(self, user_id: str, lead_id: int, action: str) -> str:
        """A realtor moves a lead on: accept (an open one, or one sent to them), called, deal, lost."""
        lang = self.lang(user_id)
        lead = self.market.lead(lead_id)
        if lead is None or action not in {"accept", "called", "deal", "lost"}:
            return mt("lead_bad", lang)
        if self.role(user_id) != "realtor":
            return mt("lead_not_yours", lang)
        now = self.clock()
        if action == "accept":
            if lead.realtor_id not in {"", user_id}:
                return mt("lead_gone", lang, id=lead.id)
            if lead.status != "new" or not self.market.update_lead(lead.id, now, status="accepted",
                                                                   realtor_id=user_id, expect_realtor=lead.realtor_id):
                return mt("lead_gone", lang, id=lead.id) if lead.realtor_id != user_id else mt("lead_bad", lang)
            client = self.store.get(lead.client_id)
            if client is not None:
                self._safe_send(client.id, mt("client_accepted", client.lang, realtor=self.display_name(user_id),
                                              listing=f" ({lead.listing_id})" if lead.listing_id else "",
                                              phone=client.phone))
            return mt("did_accept", lang, id=lead.id, phone=client.phone if client else "—")
        allowed = {"called": {"accepted"}, "deal": {"accepted", "called"}, "lost": {"accepted", "called"}}[action]
        if lead.realtor_id != user_id:
            return mt("lead_not_yours", lang)
        if lead.status not in allowed or not self.market.update_lead(lead.id, now, status=action,
                                                                     expect_realtor=user_id):
            return mt("lead_bad", lang)
        listing = self.instance.kb.get(lead.listing_id) if lead.listing_id else None
        if action == "deal" and listing is not None and listing.available and self.may_change(user_id, listing.id):
            self.instance.kb.add(replace(listing, status="taken"))
            return mt("did_deal_taken", lang, id=lead.id, listing=listing.id)
        return mt("did_status", lang, id=lead.id, status=mt("st_" + action, lang))

    def _callback(self, query: dict) -> None:
        """Inline buttons under lead cards and the saved-search list."""
        sender = query.get("from") or {}
        data = query.get("data") if isinstance(query.get("data"), str) else ""
        message = query.get("message") if isinstance(query.get("message"), dict) else {}
        if not isinstance(sender.get("id"), int):
            return
        user_id = str(sender["id"])
        lang = self.lang(user_id)
        answer, new_text, markup = "", None, None
        parts = data.split(":")
        if len(parts) == 3 and parts[0] == "lead" and parts[1].isdecimal():
            answer = self.lead_action(user_id, int(parts[1]), parts[2])
            lead = self.market.lead(int(parts[1]))
            if lead is not None:
                new_text, markup = self.lead_text(lead, user_id), self.lead_markup(lead, user_id)
        elif len(parts) == 3 and parts[0] == "alert" and parts[1].isdecimal() and parts[2] == "del":
            answer = mt("alert_deleted", lang) if self.market.delete_alert(user_id, int(parts[1])) else tr("nothing", lang)
        try:
            self.connector._call("answerCallbackQuery", {"callback_query_id": str(query.get("id", "")),
                                                         "text": answer[:200]})
            chat = message.get("chat") or {}
            if new_text is not None and str(chat.get("id")) == user_id and isinstance(message.get("message_id"), int):
                self.connector._call("editMessageText", {"chat_id": user_id, "message_id": message["message_id"],
                                                         "text": new_text, "reply_markup": markup})
            elif parts[0] == "alert" and str(chat.get("id")) == user_id:
                self._send_alerts(user_id, lang)
        except (ConnectorError, ValueError):
            pass

    def _safe_send(self, user_id: str, text: str, markup: dict | None = None) -> None:
        try:
            self._send(user_id, text, markup)
        except (ConnectorError, ValueError):
            pass  # sample users, and people who never opened the bot, cannot be messaged

    # Background ------------------------------------------------------------------
    def _restore_listings(self) -> None:
        """Listings added after a start, and status changes, come back after a restart."""
        kb = self.instance.kb
        for listing in self.market.saved_listings():
            kb.add(listing)  # new listings, and edits a realtor made to loaded ones
        for listing_id, status in self.market.statuses().items():
            listing = kb.get(listing_id)
            if listing is not None and status in {"available", "taken"} and listing.status != status:
                kb.add(replace(listing, status=status))
        self._snapshot = {l.id: l for l in kb.all()}

    def tick(self) -> None:
        """Run after each batch of updates: save listing changes, send alerts, reopen stale leads."""
        current = {l.id: l for l in self.instance.kb.all()}
        newly_free = []
        for listing_id, listing in current.items():
            before = self._snapshot.get(listing_id)
            if before is None:
                self.market.save_listing(listing)
            elif before.status != listing.status:
                self.market.save_status(listing_id, listing.status)
                if listing.available:
                    self.market.unmark_sent(listing_id)
            if listing.available and listing.complete and (before is None or not before.available):
                newly_free.append(listing)
        self._snapshot = current
        if newly_free:
            self._send_matches(newly_free)
        for lead in self.market.stale_leads(self.clock() - ACCEPT_MINUTES * 60):
            if self.market.update_lead(lead.id, self.clock(), realtor_id="", reopened=True,
                                       expect_realtor=lead.realtor_id):
                self._broadcast_lead(self.market.lead(lead.id))

    def _send_matches(self, listings: list[Listing]) -> None:
        sent: dict[str, int] = {}
        for alert in self.market.alerts():
            for listing in listings:
                if sent.get(alert.client_id, 0) >= 5 or not alert.matches(listing):
                    continue
                if self.role(alert.client_id) not in {"client", "pending"}:
                    continue
                lang = self.lang(alert.client_id)
                card = format_listing(listing, lang)
                if not check(card, self.instance.kb, self.instance.realtor_contact).ok:
                    continue
                if self.market.mark_sent(alert.client_id, listing.id):
                    sent[alert.client_id] = sent.get(alert.client_id, 0) + 1
                    self._safe_send(alert.client_id, mt("alert_match", lang, search=alert.describe(lang)) + "\n\n"
                                    + card + "\n\n" + mt("alert_hint", lang, id=listing.id))
