"""Offline tests for listing ownership, client leads and saved-search alerts."""
import json
import tempfile
import unittest
from pathlib import Path

from estate.accounts import AccountStore, tr, unpack_rows
from estate.market import ACCEPT_MINUTES, MarketStore, mt
from estate.polling import build_desk, build_service
from estate.connectors import TelegramConnector
from tests import test_accounts as base
from tests.test_accounts import ADMIN, AGENT, ALL_DISTRICTS, CLIENT, URL, page_data
from tests.test_polling import TG_TOKEN, FakeTelegram

AGENT2 = 504


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class MarketTest(base.RoleTest):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.desk.clock = self.clock
        self.register(CLIENT)
        self.register(AGENT, realtor=True, agency="Uy Plus")
        self.register(AGENT2, name="Olga Pak", realtor=True, agency="Dom")
        self.desk.review(str(AGENT), "approve", "uz-latn")
        self.desk.review(str(AGENT2), "approve", "uz-latn")

    def add_listing(self, realtor, district="Chilonzor", rooms=2, rent=450):
        replies = self.web_app(realtor, {"type": "listing", "district": district, "rooms": rooms,
                                         "area": 55, "rent": rent})
        return replies[0].split("[", 1)[1].split("]", 1)[0]

    def callbacks(self, sender, data, message_id=77):
        self.next_id += 1
        self.wire.batches.append([{"update_id": self.next_id, "callback_query": {
            "id": f"q{self.next_id}", "from": {"id": sender, "is_bot": False}, "data": data,
            "message": {"message_id": message_id, "chat": {"id": sender, "type": "private"}}}}])
        before = len(self.wire.calls)
        from estate.polling import poll_once
        self.offset = poll_once(self.service, self.connector, self.offset, log=lambda line: None, desk=self.desk)
        return [(m, b) for m, b, _ in self.wire.calls[before:] if m != "getUpdates"]

    # Ownership -------------------------------------------------------------------
    def test_a_realtors_listing_is_theirs_and_others_cannot_change_it(self):
        listing_id = self.add_listing(AGENT)
        self.assertEqual(self.desk.market.owner(listing_id), str(AGENT))
        refused = self.web_app(AGENT2, {"type": "status", "changes": [[listing_id, "taken"]]})
        self.assertIn(listing_id, refused[0])
        self.assertTrue(self.instance.kb.get(listing_id).available)
        self.assertIn(listing_id, self.say(AGENT2, f"{listing_id} band")[0])
        self.assertTrue(self.instance.kb.get(listing_id).available)
        self.say(AGENT, f"{listing_id} band")
        self.assertFalse(self.instance.kb.get(listing_id).available)
        # Shared stock: any realtor; admins: anything.
        self.web_app(AGENT2, {"type": "status", "changes": [["L-070", "taken"]]})
        self.assertFalse(self.instance.kb.get("L-070").available)
        self.web_app(ADMIN, {"type": "status", "changes": [[listing_id, "available"]]})
        self.assertTrue(self.instance.kb.get(listing_id).available)

    def test_the_realtor_page_marks_own_listings_and_lists_them_last(self):
        listing_id = self.add_listing(AGENT)
        url = self.desk.page_url(str(AGENT))
        rows = unpack_rows(url.split("&lz=", 1)[1])
        self.assertEqual(rows[-1], f"{listing_id[2:]}.1.450.2.55.0.1.0")
        self.assertTrue(all(r.split(".")[6] == "0" for r in rows[:-1]))
        self.assertIn(f"{listing_id[2:]}.1.450.2.55.0.2.0", unpack_rows(self.desk.page_url(str(AGENT2)).split("&lz=", 1)[1]))
        self.assertEqual(page_data(url)["mine"], 1)

    # Leads -----------------------------------------------------------------------
    def test_a_viewing_request_goes_to_the_owner_who_accepts_and_closes_a_deal(self):
        listing_id = self.add_listing(AGENT)
        before = len(self.wire.sent())
        to_client = self.say(CLIENT, f"{listing_id} ni ko'rmoqchiman")
        self.assertTrue(any(mt("client_sent_owner", "uz-latn", listing=listing_id,
                                  realtor="Aziz Karimov (Uy Plus)") == t for t in to_client))
        to_agent = [b for _, b in self.wire.sent()[before:] if b["chat_id"] == str(AGENT)]
        self.assertEqual(len(to_agent), 1)
        self.assertIn("+998901112233", to_agent[0]["text"])
        self.assertEqual(to_agent[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"], "lead:1:accept")
        self.assertFalse([b for _, b in self.wire.sent()[before:] if b["chat_id"] == str(AGENT2)])
        # Asking again does not make a second lead.
        self.assertIn(mt("client_already", "uz-latn", id=1), self.say(CLIENT, f"{listing_id} ni ko'rmoqchiman"))

        calls = self.callbacks(AGENT, "lead:1:accept")
        methods = [m for m, _ in calls]
        self.assertIn("answerCallbackQuery", methods)
        edited = next(b for m, b in calls if m == "editMessageText")
        self.assertEqual([r[0]["callback_data"] for r in edited["reply_markup"]["inline_keyboard"]],
                         ["lead:1:called", "lead:1:deal", "lead:1:lost"])
        told = [b["text"] for m, b in calls if m == "sendMessage" and b["chat_id"] == str(CLIENT)]
        self.assertTrue(told and "Aziz Karimov" in told[0])
        self.callbacks(AGENT, "lead:1:deal")
        self.assertEqual(self.desk.market.lead(1).status, "deal")
        self.assertFalse(self.instance.kb.get(listing_id).available)
        # Someone else's lead cannot be moved.
        self.assertEqual(self.desk.lead_action(str(AGENT2), 1, "lost"), mt("lead_not_yours", "uz-latn"))

    def test_a_shared_listing_lead_goes_to_every_realtor_and_the_first_to_accept_gets_it(self):
        before = len(self.wire.sent())
        self.say(CLIENT, "L-070 ni ko'rmoqchiman")
        cards = {b["chat_id"]: b for _, b in self.wire.sent()[before:] if b["chat_id"] in {str(AGENT), str(AGENT2)}}
        self.assertEqual(set(cards), {str(AGENT), str(AGENT2)})
        self.assertNotIn("+998901112233", cards[str(AGENT)]["text"])  # hidden until accepted
        self.assertEqual(self.desk.lead_action(str(AGENT2), 1, "accept"), mt("did_accept", "ru", id=1, phone="+998901112233")
                         if self.desk.lang(str(AGENT2)) == "ru" else
                         mt("did_accept", "uz-latn", id=1, phone="+998901112233"))
        self.assertEqual(self.desk.lead_action(str(AGENT), 1, "accept"), mt("lead_gone", "uz-latn", id=1))
        self.assertEqual(self.desk.market.lead(1).realtor_id, str(AGENT2))

    def test_an_owner_who_does_not_accept_in_time_loses_the_lead_to_everyone(self):
        listing_id = self.add_listing(AGENT)
        self.say(CLIENT, f"{listing_id} ni ko'rmoqchiman")
        self.clock.now += ACCEPT_MINUTES * 60 + 1
        before = len(self.wire.sent())
        self.desk.tick()
        lead = self.desk.market.lead(1)
        self.assertEqual((lead.realtor_id, lead.reopened), ("", 1))
        self.assertEqual({b["chat_id"] for _, b in self.wire.sent()[before:]}, {str(AGENT), str(AGENT2)})
        self.desk.tick()
        self.assertEqual(len(self.wire.sent()), before + 2)  # only once

    def test_removing_a_realtor_shares_their_listings_and_reopens_their_leads(self):
        listing_id = self.add_listing(AGENT)
        self.say(CLIENT, f"{listing_id} ni ko'rmoqchiman")
        self.desk.lead_action(str(AGENT), 1, "accept")
        self.desk.review(str(AGENT), "remove", "uz-latn")
        self.assertEqual(self.desk.market.owner(listing_id), "")
        self.assertEqual((self.desk.market.lead(1).realtor_id, self.desk.market.lead(1).status), ("", "new"))

    def test_realtor_and_admin_pages_carry_leads(self):
        self.say(CLIENT, "L-070 ni ko'rmoqchiman")
        realtor = page_data(self.desk.page_url(str(AGENT)))
        self.assertEqual(realtor["leads"][0][:6], [1, "L-070", "Aziz Karimov", "", "new", 1])
        self.assertEqual(realtor["lead_counts"]["open"], 1)
        self.desk.lead_action(str(AGENT), 1, "accept")
        self.assertEqual(page_data(self.desk.page_url(str(AGENT)))["leads"][0][3], "+998901112233")
        self.assertEqual(page_data(self.desk.page_url(str(AGENT2)))["leads"], [])
        admin = page_data(self.desk.page_url(str(ADMIN)))
        self.assertEqual(admin["leads"][0][7], "Aziz Karimov (Uy Plus)")

    # Client page -------------------------------------------------------------------
    def test_the_client_page_lists_free_listings_with_amenities(self):
        url = self.desk.page_url(str(CLIENT))
        rows = [r.split(".") for r in unpack_rows(url.split("&lz=", 1)[1])]
        free = {l.id for l in self.instance.kb.available()}
        self.assertTrue(rows and all(f"L-{r[0]}" in free and r[1] == "1" and r[6] == "0" for r in rows))
        l070 = next(r for r in rows if r[0] == "070")
        self.assertEqual(int(l070[7]), 2)  # balcony is the second amenity bit

    def test_a_client_asks_to_see_a_flat_from_the_page_and_sees_the_request(self):
        listing_id = self.add_listing(AGENT)
        replies = self.web_app(CLIENT, {"type": "view", "listing": listing_id})
        self.assertTrue(replies[0].startswith(f"[{listing_id}]"))
        self.assertIn(mt("client_sent_owner", "uz-latn", listing=listing_id, realtor="Aziz Karimov (Uy Plus)"), replies)
        self.assertEqual(self.desk.market.lead(1).realtor_id, str(AGENT))
        requests = page_data(self.desk.page_url(str(CLIENT)))["requests"]
        self.assertEqual(requests[0][:4], [1, listing_id, "new", "Aziz Karimov (Uy Plus)"])
        self.say(AGENT, f"{listing_id} band")
        self.assertEqual(self.web_app(CLIENT, {"type": "view", "listing": listing_id}), [mt("view_gone", "uz-latn")])

    def test_a_client_offers_a_price_and_terms_and_the_realtor_sees_them(self):
        listing_id = self.add_listing(AGENT, rent=500)
        before = len(self.wire.sent())
        replies = self.web_app(CLIENT, {"type": "view", "listing": listing_id, "offer": 450, "move_in": "month",
                                        "term": "12", "note": "Ikki kishimiz, uy hayvoni yo'q"})
        self.assertIn("$450/oy, shu oy, 1 yil, «Ikki kishimiz, uy hayvoni yo'q»", replies[-1])
        card = next(b["text"] for _, b in self.wire.sent()[before:] if b["chat_id"] == str(AGENT))
        for line in ("Taklif: $450/oy (e'londa $500, -10%)", "Ko'chib kirish: shu oy",
                     "Muddat: 1 yil", "Izoh: «Ikki kishimiz, uy hayvoni yo'q»"):
            self.assertIn(line, card)
        lead_row = page_data(self.desk.page_url(str(AGENT)))["leads"][0]
        self.assertEqual(lead_row[8:], [450, 0, "month", "12", "Ikki kishimiz, uy hayvoni yo'q"])
        self.assertEqual(page_data(self.desk.page_url(str(CLIENT)))["requests"][0][5:], [450, "month", "12"])

    def test_changing_the_offer_updates_the_request_and_tells_the_realtor(self):
        listing_id = self.add_listing(AGENT, rent=500)
        self.web_app(CLIENT, {"type": "view", "listing": listing_id, "offer": 400})
        before = len(self.wire.sent())
        replies = self.web_app(CLIENT, {"type": "view", "listing": listing_id, "offer": 470})
        self.assertTrue(replies[-1].startswith("So'rov #1 yangilandi"))
        self.assertEqual(self.desk.market.lead(1).offer, 470)
        self.assertIsNone(self.desk.market.lead(2))
        told = [b["text"] for _, b in self.wire.sent()[before:] if b["chat_id"] == str(AGENT)]
        self.assertTrue(told and "$470/oy" in told[0])

    def test_a_chat_request_carries_the_budget_the_client_named(self):
        self.say(CLIENT, "Chilonzor 2 xonali 400$ gacha")
        before = len(self.wire.sent())
        self.say(CLIENT, "L-070 ni ko'rmoqchiman")
        lead = self.desk.market.lead(1)
        self.assertEqual((lead.offer, lead.budget), (400, 1))
        card = next(b["text"] for _, b in self.wire.sent()[before:] if b["chat_id"] == str(AGENT))
        self.assertIn("Byudjeti: $400/oy gacha", card)

    def test_out_of_range_offer_details_are_dropped(self):
        listing_id = self.add_listing(AGENT)
        self.web_app(CLIENT, {"type": "view", "listing": listing_id, "offer": 5, "move_in": "tomorrow",
                              "term": 99, "note": "   "})
        lead = self.desk.market.lead(1)
        self.assertEqual((lead.offer, lead.move_in, lead.term, lead.note), (0, "", "", ""))

    def test_the_admin_page_has_team_district_and_attention_figures(self):
        listing_id = self.add_listing(AGENT, "Chilonzor", 2, 500)
        self.web_app(CLIENT, {"type": "view", "listing": listing_id, "offer": 450})
        self.clock.now += 12 * 60
        self.callbacks(AGENT, "lead:1:accept")
        self.clock.now += ACCEPT_MINUTES * 60
        self.callbacks(AGENT, "lead:1:deal")
        data = page_data(self.desk.page_url(str(ADMIN)))
        agent = [r[0] for r in data["realtors"]].index(str(AGENT))
        self.assertEqual(data["team"][agent], [1, 0, 0, 1, 0, 12])  # the deal took the flat
        chilonzor = data["districts"][0]
        self.assertGreaterEqual(chilonzor[3], 1)  # the request counts as demand
        self.assertEqual(data["offers"], [-10, 1])
        self.assertEqual(len(data["attention"]), 2)
        self.assertEqual(self.desk.market.lead(1).accepted_at, self.clock.now - ACCEPT_MINUTES * 60)
        self.assertNotIn("team", page_data(self.desk.page_url(str(AGENT))))

    def test_a_request_nobody_accepts_shows_up_as_needing_attention(self):
        self.say(CLIENT, "Chilonzor 2 xonali 500$ gacha")
        self.say(CLIENT, "L-070 ni ko'rmoqchiman")
        self.assertEqual(page_data(self.desk.page_url(str(ADMIN)))["attention"][0], 0)
        self.clock.now += ACCEPT_MINUTES * 60
        self.assertEqual(page_data(self.desk.page_url(str(ADMIN)))["attention"][0], 1)

    def test_a_realtor_adds_floor_terms_and_a_description_and_clients_see_them(self):
        replies = self.web_app(AGENT, {"type": "listing", "district": "Chilonzor", "rooms": 2, "area": 55, "rent": 450,
                                       "title": "", "amenities": ["balcony"], "floor": 4, "floors": 9, "building": "new",
                                       "repair": "euro", "deposit": 1, "utilities": "extra", "min_term": "6",
                                       "tenants": "family", "pets": "no", "about": "Metroga 5 daqiqa, oynalar janubga."})
        card = replies[-1]
        for line in ("Uy: 4/9 qavat, yangi bino, evro ta'mir",
                     "Shartlar: garov 1 oy, kommunal alohida, kamida 6 oy, oilaga, uy hayvonisiz",
                     "Izoh: Metroga 5 daqiqa, oynalar janubga."):
            self.assertIn(line, card)
        listing = max(self.instance.kb.all(), key=lambda l: int(l.id[2:]))
        self.assertEqual(listing.details["floor"], 4)
        data = page_data(self.desk.page_url(str(AGENT)))
        self.assertEqual(data["det"], f"{int(listing.id[2:]):04d}040911223121")
        self.assertNotIn("det", page_data(self.desk.page_url(str(AGENT2))))

    def test_editing_only_the_deposit_keeps_the_other_details(self):
        self.web_app(AGENT, {"type": "listing", "district": "Chilonzor", "rooms": 2, "area": 55, "rent": 450,
                             "title": "", "amenities": [], "floor": 4, "floors": 9, "about": "Tinch hovli."})
        listing = max(self.instance.kb.all(), key=lambda l: int(l.id[2:]))
        self.edit(AGENT, listing.id, deposit=2)
        self.assertEqual(self.instance.kb.get(listing.id).details,
                         {"floor": 4, "floors": 9, "about": "Tinch hovli.", "deposit": 2})
        self.edit(AGENT, listing.id, about="-")
        self.assertNotIn("about", self.instance.kb.get(listing.id).details)

    def test_details_out_of_range_or_a_phone_in_the_description_are_refused(self):
        before = len(self.instance.kb.all())
        bad = {"type": "listing", "district": "Chilonzor", "rooms": 2, "area": 55, "rent": 450, "title": "", "amenities": []}
        self.web_app(AGENT, {**bad, "floor": 10, "floors": 9})
        self.web_app(AGENT, {**bad, "repair": "gold"})
        self.web_app(AGENT, {**bad, "about": "Qo'ng'iroq qiling: +998 90 123 45 67"})
        self.web_app(AGENT, {**bad, "about": "x" * 301})
        self.assertEqual(len(self.instance.kb.all()), before)

    def test_an_admin_previewing_the_client_page_cannot_request_a_viewing(self):
        self.assertEqual(self.web_app(ADMIN, {"type": "view", "listing": "L-070"}), [mt("admin_no_view", "uz-latn")])
        self.assertIsNone(self.desk.market.lead(1))

    # Editing -----------------------------------------------------------------------
    def edit(self, sender, listing_id, **changes):
        listing = self.instance.kb.get(listing_id)
        payload = {"type": "edit", "id": listing_id, "district": listing.district, "rooms": listing.rooms,
                   "area": round(listing.area_m2), "rent": listing.rent_usd, "status": listing.status,
                   "amenities": [a for a in listing.amenities], "title": ""}
        payload.update(changes)
        return self.web_app(sender, payload)

    def test_the_owner_edits_a_listing_and_others_cannot(self):
        listing_id = self.add_listing(AGENT)
        reply = self.edit(AGENT, listing_id, rent=390, rooms=3, amenities=["balcony", "wifi"], title="Yorug' kvartira")
        self.assertTrue(reply[0].startswith(mt("edited", "uz-latn", id=listing_id)))
        listing = self.instance.kb.get(listing_id)
        self.assertEqual((listing.rent_usd, listing.rooms, listing.amenities, listing.title),
                         (390, 3, ["balcony", "wifi"], "Yorug' kvartira"))
        self.assertIn(listing_id, self.edit(AGENT2, listing_id, rent=100)[0])
        self.assertEqual(self.instance.kb.get(listing_id).rent_usd, 390)
        self.assertEqual(self.edit(AGENT, listing_id, rent=10), [tr("listing_bad", "uz-latn")])
        self.assertEqual(self.edit(AGENT, listing_id, title="Qo'ng'iroq qiling +998901234567"),
                         [tr("listing_unsafe", "uz-latn")])
        self.assertEqual(self.edit(AGENT, listing_id), [tr("nothing", "uz-latn")])
        self.edit(AGENT, listing_id, status="taken")
        self.assertFalse(self.instance.kb.get(listing_id).available)

    def test_editing_keeps_amenities_the_page_does_not_show(self):
        listing = next(l for l in self.instance.kb.all() if "gym" in l.amenities)
        self.edit(AGENT, listing.id, amenities=["wifi"])
        self.assertEqual(sorted(self.instance.kb.get(listing.id).amenities),
                         sorted([a for a in listing.amenities if a in {"gym", "concierge", "park view", "renovated",
                                                                         "school nearby"}] + ["wifi"]))

    def test_a_lower_price_sends_the_listing_to_matching_saved_searches(self):
        self.web_app(CLIENT, {"type": "search", "lang": "uz-latn", "district": "Bektemir", "rooms": 3,
                              "budget": 300, "amenities": [], "alert": True})
        listing_id = self.add_listing(AGENT, "Bektemir", 3, 900)
        before = len(self.wire.sent())
        self.edit(AGENT, listing_id, rent=280)
        to_client = [b["text"] for _, b in self.wire.sent()[before:] if b["chat_id"] == str(CLIENT)]
        self.assertEqual(len(to_client), 1)
        self.assertIn(f"[{listing_id}]", to_client[0])

    # Alerts ----------------------------------------------------------------------
    def test_a_saved_search_sends_new_matching_listings_once(self):
        replies = self.web_app(CLIENT, {"type": "search", "lang": "uz-latn", "district": "Bektemir", "rooms": 3,
                                        "budget": 2000, "amenities": [], "alert": True})
        self.assertTrue(replies[0].startswith("Qidiruv saqlandi"))
        self.assertGreater(len(replies), 1)  # the search results still come
        self.assertEqual(len(self.desk.market.alerts(str(CLIENT))), 1)
        before = len(self.wire.sent())
        listing_id = self.add_listing(AGENT, "Bektemir", 3, 600)
        self.add_listing(AGENT, "Chilonzor", 3, 600)  # another district: no alert
        alerts = [b["text"] for _, b in self.wire.sent()[before:] if b["chat_id"] == str(CLIENT)]
        self.assertEqual(len(alerts), 1)
        self.assertIn(f"[{listing_id}]", alerts[0])
        # Taken and free again: sent again; otherwise never twice.
        self.say(AGENT, f"{listing_id} band")
        self.desk.tick()
        before = len(self.wire.sent())
        self.say(AGENT, f"{listing_id} bo'sh")
        self.assertEqual(len([1 for _, b in self.wire.sent()[before:] if b["chat_id"] == str(CLIENT)]), 1)

    def test_clients_list_and_delete_saved_searches(self):
        self.web_app(CLIENT, {"type": "search", "lang": "uz-latn", "district": "Bektemir", "rooms": 3,
                              "budget": 2000, "amenities": ["balcony"], "alert": True})
        listing = self.deliver(CLIENT, "/alerts")
        self.assertIn("Bektemir · 3 xona · 2000$ gacha · balkon", listing[0]["text"])
        alert_id = self.desk.market.alerts(str(CLIENT))[0].id
        self.assertEqual(listing[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"], f"alert:{alert_id}:del")
        self.assertEqual(page_data(self.desk.page_url(str(CLIENT)))["alerts"][0][1:4], ["Bektemir", 3, 2000])
        self.callbacks(CLIENT, f"alert:{alert_id}:del")
        self.assertEqual(self.desk.market.alerts(str(CLIENT)), [])

    def test_at_most_three_saved_searches(self):
        for budget in (500, 600, 700, 800):
            self.web_app(CLIENT, {"type": "search", "lang": "uz-latn", "district": "Bektemir", "rooms": 3,
                                  "budget": budget, "amenities": [], "alert": True})
        self.assertEqual([a.budget for a in self.desk.market.alerts(str(CLIENT))], [600, 700, 800])


# Run only this file's tests, not the registration tests MarketTest inherits its helpers from.
for _name in list(vars(base.RoleTest)):
    if _name.startswith("test_") and _name not in vars(MarketTest):
        setattr(MarketTest, _name, None)


class PackRowsTest(unittest.TestCase):
    def test_rows_survive_packing_with_gaps_odd_ids_and_large_values(self):
        from estate.accounts import pack_rows
        rows = [("001", 1, 350, 1, 38, 3, 0, 7), ("002", 0, 20000, 6, 1000, 11, 2, 127), ("040", 1, 99, 2, 50, 99, 1, 0),
                ("8812345678901", 1, 500, 3, 70, 0, 0, 1), ("041", 1, 500, 3, 70.4, 0, 0, 1), ("0070", 1, 1, 1, 1, 1, 1, 1)]
        packed = pack_rows(rows)
        self.assertRegex(packed, r"^[0-9a-z.-]+$")
        self.assertEqual(unpack_rows(packed), ["001.1.350.1.38.3.0.7", "002.0.20000.6.1000.11.2.127", "040.1.99.2.50.35.1.0",
                                               "8812345678901.1.500.3.70.0.0.1", "041.1.500.3.70.0.0.1", "0070.1.1.1.1.1.1.1"])

    def test_three_hundred_free_flats_fit_the_client_link(self):
        from estate.accounts import pack_rows
        rows = [(f"{n:03d}", 1, 450, 2, 55, n % 12, 0, 21) for n in range(1, 301)]
        self.assertLess(len(pack_rows(rows)), 3400)


class DemoListingsTest(unittest.TestCase):
    def test_every_sample_card_passes_the_checker(self):
        # A made-up owner name that is also a place name (e.g. "Ulug'bek" in "Mirzo Ulug'bek")
        # would make the checker block every card that names the place.
        from estate.checker import check
        from estate.kb import KnowledgeBase
        from estate.replies import format_listing
        kb = KnowledgeBase.from_json("x", Path(__file__).resolve().parent.parent / "data" / "listings_demo.json")
        self.assertEqual(len(kb.all()), 300)
        for listing in kb.available():
            for lang in ("uz-latn", "uz-cyrl", "ru"):
                verdict = check(format_listing(listing, lang), kb)
                self.assertTrue(verdict.ok, (listing.id, lang, verdict.reasons))


class PersistenceTest(unittest.TestCase):
    def test_an_older_leads_table_gets_the_offer_columns(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.sqlite3"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, client_id TEXT NOT NULL, "
                       "listing_id TEXT NOT NULL, realtor_id TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, "
                       "updated_at REAL NOT NULL, reopened INTEGER NOT NULL DEFAULT 0)")
            db.execute("INSERT INTO leads (client_id, listing_id, realtor_id, status, created_at, updated_at) "
                       "VALUES ('1', 'L-001', '', 'new', 1, 1)")
            db.commit(); db.close()
            lead = MarketStore(path).lead(1)
            self.assertEqual((lead.listing_id, lead.offer, lead.note, lead.budget), ("L-001", 0, "", 0))

    def test_new_listings_and_status_changes_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "accounts.sqlite3"

            def start():
                connector = TelegramConnector(TG_TOKEN, transport=FakeTelegram(), webapp_url=URL)
                service, _ = build_service(connector, listings=ALL_DISTRICTS)
                return service, build_desk(service, connector, AccountStore(path), admin_ids=(str(ADMIN),),
                                           webapp_url=URL, market=MarketStore(path))

            service, desk = start()
            kb = service.registry.get("demo").kb
            desk._new_listing({"district": "Sergeli", "rooms": 1, "area": 30, "rent": 250}, "uz-latn", str(ADMIN))
            kb.apply_control_message("L-070 taken")
            desk.tick()
            new_id = max(kb.all(), key=lambda l: int(l.id[2:])).id
            service, desk = start()
            kb = service.registry.get("demo").kb
            self.assertIsNotNone(kb.get(new_id))
            self.assertFalse(kb.get("L-070").available)
            desk._edit_listing({"id": "L-071", "district": "Chilonzor", "rooms": 2, "area": 58, "rent": 333,
                                "status": "available", "amenities": []}, "uz-latn", str(ADMIN))
            service, desk = start()
            self.assertEqual(service.registry.get("demo").kb.get("L-071").rent_usd, 333)


if __name__ == "__main__":
    unittest.main()
