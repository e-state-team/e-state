"""Offline tests for registration, roles and the per-role Mini App pages."""
import base64
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from estate.accounts import AccountStore, T, tr
from estate.connectors import TelegramConnector
from estate.polling import build_desk, build_service, poll_once
from tests.test_polling import TG_TOKEN, FakeTelegram

ALL_DISTRICTS = Path(__file__).resolve().parent.parent / "data" / "listings_all_districts.json"
URL = "https://example.github.io/e-state/"
ADMIN, CLIENT, AGENT, STRANGER = 900, 501, 502, 503


def update(sender, text=None, message_id=1, **extra):
    msg = {"message_id": message_id, "date": 1, "chat": {"id": sender, "type": "private"},
           "from": {"id": sender, "is_bot": False, "first_name": "Aziz"}}
    if text is not None:
        msg["text"] = text
    msg.update(extra)
    return {"update_id": message_id, "message": msg}


def page_data(url):
    match = re.search(r"es=([A-Za-z0-9_-]+)", url)
    raw = match.group(1)
    return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


class RoleTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch("socket.socket", side_effect=AssertionError("live network forbidden")).start()
        self.wire = FakeTelegram()
        self.connector = TelegramConnector(TG_TOKEN, transport=self.wire, webapp_url=URL)
        self.service, _ = build_service(self.connector, listings=ALL_DISTRICTS)
        self.store = AccountStore()
        self.desk = build_desk(self.service, self.connector, self.store, admin_ids=(str(ADMIN),), webapp_url=URL)
        self.instance = self.service.registry.get("demo")
        self.offset, self.next_id = None, 1

    def deliver(self, sender, text=None, **extra):
        self.next_id += 1
        self.wire.batches.append([update(sender, text, self.next_id, **extra)])
        before = len(self.wire.sent())
        self.offset = poll_once(self.service, self.connector, self.offset, log=lambda line: None, desk=self.desk)
        return [body for _, body in self.wire.sent()[before:] if str(body.get("chat_id")) == str(sender)]

    def say(self, sender, text=None, **extra):
        return [b.get("text") for b in self.deliver(sender, text, **extra)]

    def register(self, sender, lang_button="🇺🇿 O'zbekcha", name="Aziz Karimov", realtor=False, agency="Uy Plus"):
        self.say(sender, "/start")
        self.say(sender, lang_button)
        self.say(sender, name)
        self.say(sender, contact={"phone_number": "998901112233", "user_id": sender})
        lang = {"🇺🇿 O'zbekcha": "uz-latn", "🇺🇿 Ўзбекча": "uz-cyrl", "🇷🇺 Русский": "ru"}[lang_button]
        if not realtor:
            return self.say(sender, tr("role_client", lang))
        self.say(sender, tr("role_realtor", lang))
        return self.say(sender, agency)

    def web_app(self, sender, payload):
        return self.say(sender, web_app_data={"data": json.dumps(payload), "button_text": "x"})

    # Registration ----------------------------------------------------------------
    def test_new_users_register_before_anything_else(self):
        first = self.deliver(CLIENT, "Chilonzor 2 xonali 500$")
        self.assertEqual(first[0]["text"], tr("choose_lang", "uz-latn"))
        self.assertEqual([b["text"] for b in first[0]["reply_markup"]["keyboard"][0]], list(T["lang_buttons"][0]))
        name_step = self.deliver(CLIENT, "🇷🇺 Русский")
        self.assertEqual(name_step[0]["text"], tr("ask_name", "ru"))
        self.assertEqual(name_step[0]["reply_markup"]["keyboard"][0][0]["text"], "Aziz")  # Telegram first name
        self.assertEqual(self.say(CLIENT, "12345"), [tr("bad_name", "ru")])
        phone_step = self.deliver(CLIENT, "Азиз")
        self.assertTrue(phone_step[0]["reply_markup"]["keyboard"][0][0]["request_contact"])
        # A typed number or someone else's contact card is not accepted.
        self.assertEqual(self.say(CLIENT, "+998901112233"), [tr("bad_phone", "ru")])
        self.assertEqual(self.say(CLIENT, contact={"phone_number": "998900000000", "user_id": 777}),
                         [tr("bad_phone", "ru")])
        self.say(CLIENT, contact={"phone_number": "+998 90 111 22 33", "user_id": CLIENT})
        done = self.deliver(CLIENT, tr("role_client", "ru"))
        self.assertEqual(done[0]["text"], tr("client_done", "ru", name="Азиз"))
        account = self.store.get(str(CLIENT))
        self.assertEqual((account.role, account.phone, account.lang), ("client", "+998901112233", "ru"))
        button = done[0]["reply_markup"]["keyboard"][0][0]
        self.assertEqual(button["text"], tr("btn_client", "ru"))
        self.assertEqual(page_data(button["web_app"]["url"])["v"], "client")

    def test_registered_clients_get_the_rental_service_with_their_page(self):
        self.register(CLIENT)
        reply = self.deliver(CLIENT, "Chilonzor 2 xonali 700$")
        self.assertIn("[L-", reply[0]["text"])
        self.assertEqual(page_data(reply[0]["reply_markup"]["keyboard"][0][0]["web_app"]["url"])["v"], "client")

    def test_registration_survives_a_restart(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            self.desk.store = AccountStore(Path(folder) / "accounts.sqlite3")
            self.register(CLIENT)
            self.assertEqual(AccountStore(Path(folder) / "accounts.sqlite3").get(str(CLIENT)).role, "client")

    # Realtor requests and admin review -------------------------------------------
    def test_realtor_request_needs_admin_approval(self):
        self.say(ADMIN, "/start")  # the admin has opened the bot, so it can be notified
        before = len(self.wire.sent())
        self.assertEqual(self.register(AGENT, realtor=True), [tr("realtor_wait", "uz-latn")])
        notices = [b for _, b in self.wire.sent()[before:] if str(b["chat_id"]) == str(ADMIN)]
        self.assertIn(f"/approve {AGENT}", notices[-1]["text"])
        self.assertIn("+998901112233", notices[-1]["text"])
        # Pending: answered as a client, and listing commands are not accepted.
        self.assertNotIn(str(AGENT), self.instance.telegram_admin_ids)
        self.say(AGENT, "L-070 band")
        self.assertTrue(self.instance.kb.get("L-070").available)
        self.assertEqual(self.web_app(AGENT, {"type": "status", "changes": [["L-070", "taken"]]}), [])
        self.assertTrue(self.instance.kb.get("L-070").available)
        # A non-admin cannot approve anyone, not even through a Mini App message.
        self.register(CLIENT)
        self.web_app(CLIENT, {"type": "approve", "user": str(AGENT)})
        self.say(CLIENT, f"/approve {AGENT}")
        self.assertEqual(self.store.get(str(AGENT)).role, "pending")
        # The admin approves from the Mini App.
        reply = self.web_app(ADMIN, {"type": "approve", "user": str(AGENT)})
        self.assertEqual(reply, [tr("did_approve", "uz-latn", name="Aziz Karimov")])
        self.assertEqual(self.store.get(str(AGENT)).role, "realtor")
        self.assertIn(str(AGENT), self.instance.telegram_admin_ids)
        self.say(AGENT, "L-070 band")
        self.assertFalse(self.instance.kb.get("L-070").available)

    def test_admin_commands_reject_and_remove(self):
        self.register(AGENT, realtor=True)
        self.assertIn(f"/approve {AGENT}", self.say(ADMIN, "/requests")[0])
        self.assertEqual(self.say(ADMIN, f"/reject {AGENT}"), [tr("did_reject", "uz-latn", name="Aziz Karimov")])
        self.assertEqual(self.store.get(str(AGENT)).role, "client")
        self.assertEqual(self.say(ADMIN, f"/approve {AGENT}"), [tr("not_found", "uz-latn", id=str(AGENT))])
        self.register(STRANGER, realtor=True)
        self.say(ADMIN, f"/approve {STRANGER}")
        self.assertIn(str(STRANGER), self.instance.telegram_admin_ids)
        self.web_app(ADMIN, {"type": "remove", "user": str(STRANGER)})
        self.assertEqual(self.store.get(str(STRANGER)).role, "client")
        self.assertNotIn(str(STRANGER), self.instance.telegram_admin_ids)
        self.assertIn("2 mijoz", self.say(ADMIN, "/users")[0])

    # Pages ------------------------------------------------------------------------
    def test_each_role_gets_its_own_page_without_owner_details(self):
        self.register(CLIENT)
        self.register(AGENT, realtor=True)
        admin_page = self.desk.page_url(str(ADMIN))
        self.assertEqual(page_data(admin_page)["v"], "admin")
        self.assertEqual(page_data(admin_page)["pending"][0][:3], [str(AGENT), "Aziz Karimov", "+998901112233"])
        self.say(ADMIN, f"/approve {AGENT}")
        realtor_reply = self.deliver(AGENT, "/list")
        self.assertLess(len(realtor_reply[0]["text"]), 4096)
        button = realtor_reply[0]["reply_markup"]["keyboard"][0][0]
        self.assertEqual(button["text"], tr("btn_realtor", "uz-latn"))
        url = button["web_app"]["url"]
        self.assertTrue(url.startswith(URL + "#es="))
        self.assertEqual(page_data(url)["v"], "realtor")
        rows = re.search(r"&ls=([0-9._]+)$", url).group(1).split("_")
        self.assertEqual(len(rows), len(self.instance.kb.all()))
        self.assertLess(len(url), 4200)
        with open(ALL_DISTRICTS, encoding="utf-8") as f:
            for row in json.load(f):
                self.assertNotIn(row["owner_phone"], url)
                self.assertNotIn(row["owner_name"], url)
        self.assertEqual(page_data(self.desk.page_url(str(CLIENT)))["v"], "client")

    def test_a_refused_keyboard_still_delivers_the_reply(self):
        self.register(CLIENT)
        calls = []

        def refuses_keyboards(request, *, timeout):
            with_keyboard = "reply_markup" in json.loads(request.data)
            calls.append(with_keyboard)
            return (400, b'{"ok": false}') if with_keyboard else self.wire(request, timeout=timeout)

        self.connector._transport = refuses_keyboards
        self.connector.send(str(CLIENT), "Salom")
        self.assertEqual(calls, [True, False])
        self.assertEqual(self.wire.sent()[-1][1]["text"], "Salom")

    # Realtor actions -----------------------------------------------------------------
    def test_realtor_mini_app_status_changes_and_new_listing(self):
        self.register(AGENT, realtor=True)
        self.say(ADMIN, f"/approve {AGENT}")
        reply = self.web_app(AGENT, {"type": "status", "changes": [["L-070", "taken"], ["L-071", "taken"],
                                                                  ["L-999", "taken"], ["L-072", "available"],
                                                                  ["bad", "taken"], "junk"]})
        self.assertFalse(self.instance.kb.get("L-070").available)
        self.assertFalse(self.instance.kb.get("L-071").available)
        self.assertTrue(self.instance.kb.get("L-072").available)
        self.assertEqual(len(reply[0].splitlines()), 2)
        added = self.web_app(AGENT, {"type": "listing", "district": "Chilonzor", "rooms": 2, "area": 55,
                                     "rent": 480, "title": "", "amenities": ["balcony", "pool"]})
        self.assertTrue(added[0].startswith(tr("listing_added", "uz-latn")))
        new = self.instance.kb.get("L-151")
        self.assertEqual((new.district, new.rooms, new.rent_usd, new.amenities), ("Chilonzor", 2, 480, ["balcony"]))
        self.assertEqual(self.web_app(AGENT, {"type": "listing", "district": "Moscow", "rooms": 2, "area": 55,
                                              "rent": 480}), [tr("listing_bad", "uz-latn")])
        self.assertEqual(self.web_app(AGENT, {"type": "listing", "district": "Chilonzor", "rooms": 2, "area": 55,
                                              "rent": 480, "title": "Tel +998901234567"}),
                         [tr("listing_unsafe", "uz-latn")])
        # The new place is offered to clients straight away.
        self.register(CLIENT)
        self.assertIn("L-151", self.say(CLIENT, "Chilonzor 2 xonali 500$")[0])


class SampleDataTest(unittest.TestCase):
    def test_sample_users_and_activity_fill_the_admin_page_and_can_be_removed(self):
        import time
        from estate import demo_data
        connector = TelegramConnector(TG_TOKEN, transport=FakeTelegram(), webapp_url=URL)
        service, _ = build_service(connector, listings=ALL_DISTRICTS)
        store = AccountStore()
        now = time.time()
        self.assertEqual(demo_data.seed_accounts(store, now), len(demo_data.PEOPLE))
        self.assertEqual(demo_data.seed_accounts(store, now), 0)  # running it again adds nothing
        demo_data.seed_activity(service.stats, service.registry.get("demo"), "demo", now)
        desk = build_desk(service, connector, store, admin_ids=(str(ADMIN),), webapp_url=URL)
        url = desk.page_url(str(ADMIN))
        data = page_data(url)
        self.assertEqual(data["counts"], {"client": 8, "realtor": 3, "pending": 3})
        self.assertEqual(len(data["clients"]), 8)
        self.assertGreater(data["stats"]["clients"], 0)
        self.assertEqual(data["listings_total"] - data["listings_free"], len(demo_data.TAKEN) + 1)
        self.assertIn("&ls=", url)  # the admin can open the realtor panel from the same link
        self.assertLess(len(url), 4200)
        # Approving a sample request works even though the sample user cannot be messaged.
        self.assertEqual(desk.review("demo-p1", "approve", "uz-latn"),
                         tr("did_approve", "uz-latn", name="Dilnoza Karimova"))
        self.assertEqual(demo_data.remove_accounts(store), len(demo_data.PEOPLE))
        self.assertEqual(store.counts(), {})


if __name__ == "__main__":
    unittest.main()
