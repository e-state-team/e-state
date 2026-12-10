"""Offline tests for the Telegram Mini App search form and the no-repeat hint."""
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from estate.connectors import TelegramConnector
from estate.extract import extract
from estate.miniapp import BUTTON_TEXT, keyboard, search_text
from estate.polling import build_service, poll_once
from estate.replies import REPEAT, REPEAT_ASK
from tests.test_polling import TG_TOKEN, FakeTelegram, message

ALL_DISTRICTS = Path(__file__).resolve().parent.parent / "data" / "listings_all_districts.json"
URL = "https://example.github.io/e-state/"


def form(**fields):
    data = {"type": "search", "lang": "uz-latn", "district": "Chilonzor", "rooms": 2, "budget": 500,
            "amenities": []}
    data.update(fields)
    return json.dumps(data)


class SearchTextTest(unittest.TestCase):
    def test_each_language_reads_back_as_the_same_criteria(self):
        for lang in ("uz-latn", "uz-cyrl", "ru"):
            for district in ("Chilonzor", "Mirzo Ulug'bek", "Shayxontohur", "Yangihayot"):
                with self.subTest(lang=lang, district=district):
                    text = search_text(form(lang=lang, district=district, rooms=3, budget=700))
                    c = extract(text)
                    self.assertEqual((c.district, c.rooms, c.budget_usd), (district, 3, 700), text)

    def test_sentences(self):
        self.assertEqual(search_text(form(amenities=["balcony", "furnished", "balcony"])),
                         "Chilonzor, 2 xonali, 500$ gacha, balkon, mebelli")
        self.assertEqual(search_text(form(lang="ru")), "Чиланзар, 2-комнатная, до 500$")

    def test_untrusted_data_is_rejected_or_trimmed(self):
        for bad in ("not json", "[]", json.dumps({"type": "other"}), form(district="Moscow"),
                    form(rooms=0), form(rooms="2"), form(rooms=True), form(budget=10), form(budget=10 ** 9),
                    form(budget=500.5), "x" * 5000, None):
            with self.subTest(bad=str(bad)[:40]):
                self.assertEqual(search_text(bad), "")
        self.assertEqual(search_text(form(lang="xx", amenities=["pool", 5, "wifi"])),
                         "Chilonzor, 2 xonali, 500$ gacha, Wi-Fi")


class HintTest(unittest.TestCase):
    def test_hints_pass_the_safety_checker(self):
        from estate.checker import check
        from estate.kb import KnowledgeBase
        kb = KnowledgeBase.from_json("demo", ALL_DISTRICTS)
        for table in (REPEAT, REPEAT_ASK):
            for lang, text in table.items():
                with self.subTest(lang=lang):
                    self.assertTrue(check(text, kb, "@demo_realtor").ok, text)


class MiniAppBotTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch("socket.socket", side_effect=AssertionError("live network forbidden")).start()
        self.wire = FakeTelegram()
        self.connector = TelegramConnector(TG_TOKEN, transport=self.wire, webapp_url=URL)
        self.service, _ = build_service(self.connector, listings=ALL_DISTRICTS)
        self.offset, self.next_id = None, 1

    def deliver(self, update_message):
        self.wire.batches.append([update_message])
        before = len(self.wire.sent())
        self.offset = poll_once(self.service, self.connector, self.offset, log=lambda line: None)
        return self.wire.sent()[before:]

    def say(self, text):
        self.next_id += 1
        return [body.get("text") for _, body in self.deliver(message(text, sender=555, message_id=self.next_id))]

    def test_form_submission_returns_matching_cards_with_the_keyboard(self):
        update = message("", sender=555, message_id=1)
        update["message"].pop("text", None)
        update["message"]["web_app_data"] = {"data": form(district="Chilonzor", rooms=2, budget=700),
                                             "button_text": BUTTON_TEXT}
        sent = self.deliver(update)
        self.assertTrue(sent)
        self.assertIn("Chilonzor", sent[0][1]["text"])
        self.assertIn("[L-", sent[0][1]["text"])
        self.assertEqual(sent[0][1]["reply_markup"], keyboard(URL))
        self.assertEqual(sent[0][1]["reply_markup"]["keyboard"][0][0]["web_app"], {"url": URL})

    def test_a_bad_submission_gets_no_reply(self):
        update = message("", sender=555, message_id=1)
        update["message"].pop("text", None)
        update["message"]["web_app_data"] = {"data": "{\"type\": \"search\"}"}
        self.assertEqual(self.deliver(update), [])

    def test_no_keyboard_without_a_url_and_bad_urls_are_refused(self):
        plain = FakeTelegram()
        TelegramConnector(TG_TOKEN, transport=plain).send("555", "Salom")
        self.assertNotIn("reply_markup", plain.sent()[0][1])
        for url in ("http://example.com/", "https://localhost/", "https://user:pw@example.com/"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                TelegramConnector(TG_TOKEN, webapp_url=url)

    def test_the_bot_does_not_repeat_itself(self):
        self.assertIn("Iltimos", self.say("kvartira kerak")[0])
        self.assertEqual(self.say("arzonroq bo'lsin"), [REPEAT_ASK["uz-latn"]])
        cards = self.say("Chilonzor 2 xonali 700$")
        self.assertIn("[L-", cards[0])
        self.assertEqual(self.say("rahmat"), [REPEAT["uz-latn"]])
        # Payment refusals and the realtor contact are always given in full.
        self.assertNotEqual(self.say("oldindan to'lov kerakmi?"), [REPEAT["uz-latn"]])
        self.assertNotEqual(self.say("oldindan to'lov kerakmi?"), [REPEAT["uz-latn"]])
        self.assertIn("@demo_realtor", self.say("ko'rmoqchiman")[0])
        self.assertIn("@demo_realtor", self.say("ko'rmoqchiman")[0])


if __name__ == "__main__":
    unittest.main()
