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
summaries without owner details, an admin sees pending requests and realtors.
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
from .replies import _AMENITIES, _DISTRICT_NAMES, format_listing

LANGS = ("uz-latn", "uz-cyrl", "ru")
ROLES = ("client", "pending", "realtor")
_DISTRICT_ORDER = list(DISTRICTS)
_MAX_FRAGMENT = 4000  # keeps the button URL within what Telegram clients open
_PHONE = re.compile(r"\+?\d[\d\s()-]{7,18}\d")
_LISTING_ID = re.compile(r"L-\d{1,20}")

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
                 clock: Callable[[], float] = time.time) -> None:
        self.store, self.connector, self.instance = store, connector, instance
        self.admin_ids = tuple(admin_ids)
        self.realtor_ids = tuple(realtor_ids)  # from the settings; skip registration
        self.webapp_url = webapp_url
        self.stats = stats or (lambda: {})
        self.apply_changes = apply_changes
        self.clock = clock
        self.sync_rights()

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

    # Mini App pages ----------------------------------------------------------
    def page_url(self, user_id: str) -> str:
        role, lang = self.role(user_id), self.lang(user_id)
        account = self.store.get(user_id)
        name = account.name if account else ""
        view = {"admin": "admin", "realtor": "realtor"}.get(role, "client")
        data: dict = {"v": view, "lang": lang, "name": name}
        free_count, total_count = len(self.instance.kb.available()), len(self.instance.kb.all())
        if view == "realtor":
            data["agency"] = account.agency if account else ""
            data["stats"] = self.stats()
            data["listings_free"], data["listings_total"] = free_count, total_count
        elif view == "admin":
            data["counts"] = self.store.counts()
            data["stats"] = self.stats()
            data["pending"] = [[a.id, a.name, a.phone, a.agency] for a in self.store.with_role("pending")][-15:]
            data["realtors"] = [[a.id, a.name, a.phone, a.agency] for a in self.store.with_role("realtor")][-30:]
            data["clients"] = [[a.id, a.name, a.phone, a.lang] for a in self.store.with_role("client")][-12:]
            data["listings_free"], data["listings_total"] = free_count, total_count
        # Admins get the listing rows too, so they can open the realtor panel from their own page.
        rows = self._listing_rows() if view in {"realtor", "admin"} else []
        fragment = f"es={_b64(data)}"
        if rows:
            # Compact rows keep the link short: id.free.rent.rooms.area.district, joined by "_".
            # The newest listings stay if a very large stock does not fit; /list shows them all.
            while rows and len(fragment) + sum(len(r) + 1 for r in rows) > _MAX_FRAGMENT:
                rows = rows[len(rows) // 10 or 1:]
            if len(rows) < len(self._listing_rows()):
                data["more"] = len(self._listing_rows()) - len(rows)
                fragment = f"es={_b64(data)}"
            fragment += "&ls=" + "_".join(rows)
        return f"{self.webapp_url}#{fragment}"

    def _listing_rows(self) -> list[str]:
        """"070.1.320.2.50.0": id without "L-", free (1/0), rent, rooms, area, district index.

        No titles or owner details. Oldest first, so trimming from the front keeps the newest.
        """
        rows = []
        for l in sorted(self.instance.kb.all(), key=lambda l: (len(l.id), l.id)):
            if l.complete and _LISTING_ID.fullmatch(l.id):
                district = _DISTRICT_ORDER.index(l.district) if l.district in DISTRICTS else 99
                rows.append(f"{l.id[2:]}.{1 if l.available else 0}.{l.rent_usd}.{l.rooms}.{round(l.area_m2)}.{district}")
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
        return False  # clients and pending realtors: the rental service answers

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
            if kind in {"status", "listing"}:
                return self._realtor_action(user_id, message)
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
            self._send(user_id, self._status(action.get("changes"), lang))
        elif action.get("type") == "listing":
            self._send(user_id, self._new_listing(action, lang))
        return True

    def _status(self, changes, lang: str) -> str:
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
        if not valid or self.apply_changes is None:
            return tr("nothing", lang)
        return self.apply_changes(valid, lang)

    def _new_listing(self, action: dict, lang: str) -> str:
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
        numbers = [int(l.id[2:]) for l in self.instance.kb.all() if re.fullmatch(r"L-\d{1,6}", l.id)]
        listing = Listing(f"L-{max(numbers, default=0) + 1:03d}", title, district, rooms, float(area), rent,
                          [a for a in dict.fromkeys(amenities) if isinstance(a, str) and a in _AMENITIES])
        self.instance.kb.add(listing)
        return tr("listing_added", lang) + "\n\n" + format_listing(listing, lang)
