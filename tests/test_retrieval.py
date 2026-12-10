"""Offline tests for the RAG retrieval step that picks the listings a model reply may see."""
import json
import unittest
from pathlib import Path

from estate.agent import respond
from estate.ai import AIUnavailable, ClaudeResponder
from estate.kb import KnowledgeBase, Listing
from estate.matcher import Criteria
from estate.retrieval import (RETRIEVE_LIMIT, known_criteria, mentioned_ids, retrieve, score,
                              wanted_amenities)
from tests.test_ai import FakeClaude, StubResponder, answer
from tests.test_polling import CONTACT

ALL_DISTRICTS = Path(__file__).resolve().parent.parent / "data" / "listings_all_districts.json"


def big_kb() -> KnowledgeBase:
    return KnowledgeBase.from_json("demo", ALL_DISTRICTS)


class RetrieveTest(unittest.TestCase):
    def setUp(self):
        self.kb = big_kb()
        self.stock = self.kb.available()

    def test_the_all_district_stock_is_larger_than_the_limit(self):
        self.assertGreater(len(self.stock), RETRIEVE_LIMIT)

    def test_a_small_stock_is_sent_whole(self):
        small = KnowledgeBase.from_json("demo").available()
        self.assertEqual([l.id for l in retrieve(small, Criteria())],
                         sorted(l.id for l in small))

    def test_a_large_stock_is_cut_to_the_limit_sorted_by_id(self):
        picked = retrieve(self.stock, Criteria())
        self.assertEqual(len(picked), RETRIEVE_LIMIT)
        self.assertEqual([l.id for l in picked], sorted(l.id for l in picked))
        self.assertEqual(len({l.id for l in picked}), RETRIEVE_LIMIT)

    def test_exact_fits_come_before_near_misses(self):
        criteria = Criteria(budget_usd=600, district="Chilonzor", rooms=2)
        picked = retrieve(self.stock, criteria)
        exact = [l for l in self.stock
                 if l.district == "Chilonzor" and l.rooms == 2 and l.rent_usd <= 600]
        self.assertTrue(exact, "test data should hold an exact fit")
        self.assertTrue({l.id for l in exact} <= {l.id for l in picked})
        best = max(score(l, criteria) for l in picked)
        self.assertEqual(best, 10)
        # Alternatives still come along so the model can suggest another option.
        self.assertTrue(any(l.district != "Chilonzor" for l in picked))

    def test_criteria_come_from_the_conversation_when_the_caller_has_none(self):
        picked = retrieve(self.stock, Criteria(),
                          [{"role": "user", "text": "Yunusobodda 3 xonali kerak"}], "800$ gacha")
        fits = [l for l in picked if l.district == "Yunusobod"]
        self.assertGreaterEqual(len(fits), min(3, len([l for l in self.stock if l.district == "Yunusobod"])))

    def test_places_named_in_the_chat_stay_in_the_list(self):
        far = next(l for l in self.stock if l.district == "Bektemir")
        history = [{"role": "assistant", "text": f"[{far.id}] {far.title}"},
                   {"role": "user", "text": "Chilonzor 2 xonali 500$"}]
        picked = retrieve(self.stock, Criteria(500, "Chilonzor", 2), history, "shuni ko'rsam bo'ladimi?")
        self.assertIn(far.id, {l.id for l in picked})

    def test_taken_places_are_never_retrieved(self):
        target = self.stock[0]
        self.kb.apply_control_message(f"{target.id} band")
        picked = retrieve(self.kb.available(), Criteria(), [], f"{target.id} bormi?")
        self.assertNotIn(target.id, {l.id for l in picked})

    def test_wanted_amenities_ignore_negations(self):
        self.assertEqual(wanted_amenities([], "balkon va konditsioner bo'lsin"),
                         {"balcony", "air conditioning"})
        self.assertEqual(wanted_amenities([], "mebelsiz kvartira"), set())
        self.assertEqual(wanted_amenities([{"role": "assistant", "text": "balkon"}], "salom"), set())

    def test_mentioned_ids_are_newest_first_without_repeats(self):
        history = [{"role": "user", "text": "L-001 va l-002"}, {"role": "assistant", "text": "[L-001]"}]
        self.assertEqual(mentioned_ids(history, "L-003"), ["L-003", "L-001", "L-002"])

    def test_known_criteria_prefers_the_callers_values(self):
        known = known_criteria(Criteria(budget_usd=700), [{"role": "user", "text": "Chilonzor 400$"}],
                               "2 xonali")
        self.assertEqual((known.budget_usd, known.district, known.rooms), (700, "Chilonzor", 2))

    def test_score_ignores_unknown_criteria(self):
        listing = Listing("L-1", "t", "Sergeli", 2, 50, 400, ["balcony"])
        self.assertEqual(score(listing, Criteria()), 0)
        self.assertEqual(score(listing, Criteria(budget_usd=350)), 1)  # within 20% over budget
        self.assertEqual(score(listing, Criteria(rooms=3), {"balcony"}), 1.5)


class RetrievalRequestTest(unittest.TestCase):
    def test_prompt_holds_only_the_retrieved_places_and_says_so(self):
        kb = big_kb()
        claude = FakeClaude(answer("Qaysi tuman?"))
        stock = kb.available()
        picked = retrieve(stock, Criteria(600, "Chilonzor", 2))
        ClaudeResponder(claude).draft(picked, [], "Chilonzor 2 xonali 600$", stock_size=len(stock))
        text = claude.requests[0]["system"][-1]["text"]
        heading, body = text.split("\n", 1)
        self.assertIn(f"{RETRIEVE_LIMIT} of the realtor's {len(stock)}", heading)
        self.assertEqual(len(json.loads(body)), RETRIEVE_LIMIT)
        with open(ALL_DISTRICTS, encoding="utf-8") as f:
            rows = json.load(f)
        for row in rows:
            self.assertNotIn(row["owner_phone"], text)

    def test_whole_stock_heading_when_nothing_was_left_out(self):
        claude = FakeClaude(answer("Salom"))
        stock = KnowledgeBase.from_json("demo").available()
        ClaudeResponder(claude).draft(stock, [], "Salom", stock_size=len(stock))
        self.assertTrue(claude.requests[0]["system"][-1]["text"].startswith(
            "Free places, the realtor's whole current stock (JSON):"))

    def test_respond_passes_retrieved_places_and_the_stock_size(self):
        kb = big_kb()
        stub = StubResponder(AIUnavailable("stub"))
        respond(kb, "Chilonzor 2 xonali 600$", Criteria(600, "Chilonzor", 2), CONTACT, responder=stub)
        self.assertEqual(len(stub.listings), RETRIEVE_LIMIT)
        self.assertEqual(stub.stock_size, len(kb.available()))
        self.assertTrue(any(l.district == "Chilonzor" and l.rooms == 2 for l in stub.listings))


if __name__ == "__main__":
    unittest.main()
