"""Sample data for showing the demo bot before real users arrive.

Turned on with ``ESTATE_DEMO_FAKE_DATA=true``. It adds made-up clients,
realtors and realtor requests (IDs start with ``demo-``, which Telegram never
issues, so they cannot clash with real users and the bot never manages to
message them), a week of conversation statistics, and marks some listings as
taken. It also gives the sample realtors their own listings, some client
requests (leads) in every state, and a few saved searches. Turning the setting
off removes the sample users and their leads, listings ownership and searches
on the next start; statistics are in memory and start fresh anyway.
"""
from __future__ import annotations

import hashlib

from .accounts import Account, AccountStore
from .market import MarketStore

PREFIX = "demo-"

# id, language, name, phone, role, agency
PEOPLE = [
    ("demo-c1", "uz-latn", "Aziza Rahimova", "+998900000101", "client", ""),
    ("demo-c2", "ru", "Дмитрий Ли", "+998900000102", "client", ""),
    ("demo-c3", "uz-latn", "Jasur Toshmatov", "+998900000103", "client", ""),
    ("demo-c4", "uz-cyrl", "Нилуфар Юсупова", "+998900000104", "client", ""),
    ("demo-c5", "ru", "Анна Ким", "+998900000105", "client", ""),
    ("demo-c6", "uz-latn", "Bekzod Ergashev", "+998900000106", "client", ""),
    ("demo-c7", "uz-latn", "Malika Saidova", "+998900000107", "client", ""),
    ("demo-c8", "ru", "Тимур Абдуллаев", "+998900000108", "client", ""),
    ("demo-r1", "uz-latn", "Sardor Aliyev", "+998900000201", "realtor", "Toshkent Uylari"),
    ("demo-r2", "ru", "Ольга Пак", "+998900000202", "realtor", "Ташкент Недвижимость"),
    ("demo-r3", "uz-latn", "Otabek Nazarov", "+998900000203", "realtor", "Mustaqil rieltor"),
    ("demo-p1", "uz-latn", "Dilnoza Karimova", "+998900000301", "pending", "Yunusobod Estate"),
    ("demo-p2", "ru", "Рустам Хасанов", "+998900000302", "pending", "Частный риэлтор"),
    ("demo-p3", "uz-cyrl", "Шахзода Мирзаева", "+998900000303", "pending", "Чилонзор Уй"),
]
# Listings shown as already rented, so the panels have both states.
TAKEN = ("L-003", "L-012", "L-024", "L-037", "L-046", "L-058", "L-071", "L-083", "L-095", "L-108", "L-120")


def seed_accounts(store: AccountStore, now: float) -> int:
    """Add the sample users that are missing; returns how many were added."""
    added = 0
    for index, (user_id, lang, name, phone, role, agency) in enumerate(PEOPLE):
        if store.get(user_id) is None:
            store.save(Account(user_id, lang, name, phone, role, agency, "done", now - 86400 * 6 + index * 3600))
            added += 1
    return added


def remove_accounts(store: AccountStore) -> int:
    return store.delete_prefix(PREFIX)


def seed_activity(stats, instance, instance_id: str, now: float) -> None:
    """A week of sample conversations by the sample clients, and some taken listings."""
    clients = [p[0] for p in PEOPLE if p[4] == "client"]
    for n in range(34):
        client = clients[(n * 5) % len(clients)]
        started = now - (n * 4.7 % 7) * 86400 - (n * 37 % 600) * 60
        session = hashlib.sha256(f"demo-session-{n}".encode()).hexdigest()
        stats.begin(instance_id, "telegram", client, session, at=started)
        stats.finish(instance_id, session, at=started + 120 + (n * 53 % 900), handed_over=(n * 7) % 10 < 3)
        if n % 9 == 0:
            stats.close_deal(instance_id, session)
    for listing_id in TAKEN:
        if instance.kb.get(listing_id) is not None:
            instance.kb.apply_control_message(f"{listing_id} taken")


# Sample realtors own these listing numbers; the rest stay shared stock.
OWNED = {"demo-r1": range(1, 26), "demo-r2": range(26, 51), "demo-r3": range(51, 66)}
# client, listing, status, minutes ago ("new" ones are open to every realtor)
LEADS = [
    ("demo-c1", "L-005", "accepted", 50), ("demo-c2", "L-031", "called", 180),
    ("demo-c3", "L-012", "deal", 2900), ("demo-c4", "L-058", "lost", 4100),
    ("demo-c5", "L-090", "new", 12), ("demo-c6", "", "new", 35),
    ("demo-c7", "L-040", "accepted", 400), ("demo-c8", "L-020", "called", 1500),
]
# client, district, rooms, budget, amenities
ALERTS = [
    ("demo-c1", "Chilonzor", 2, 500, ()), ("demo-c2", "Yunusobod", 3, 800, ("furnished",)),
    ("demo-c5", "Mirobod", 1, 400, ()),
]


def seed_market(market: MarketStore, instance, now: float) -> None:
    """Sample ownership, leads and saved searches; adds nothing that is already there."""
    owners = market.owners()
    for realtor_id, numbers in OWNED.items():
        for n in numbers:
            listing_id = f"L-{n:03d}"
            if instance.kb.get(listing_id) is not None and listing_id not in owners:
                market.set_owner(listing_id, realtor_id)
    owners = market.owners()
    sample = [l for l in market.leads() if l.client_id.startswith(PREFIX)]
    if sample and not any(l.accepted_at or l.offer for l in sample):
        # Sample leads from before offers and response times: make them again with both.
        market.delete_leads_of_prefix(PREFIX)
        sample = []
    if not sample:
        for n, (client_id, listing_id, status, minutes) in enumerate(LEADS):
            at = now - minutes * 60
            realtor = "" if status == "new" else owners.get(listing_id, "demo-r1")
            listing = instance.kb.get(listing_id) if listing_id else None
            details = {}
            if listing is not None and n % 3 != 2:
                details = {"offer": int(round(listing.rent_usd * (0.9, 0.95, 1.0)[n % 3] / 10) * 10),
                           "move_in": ("month", "asap", "next_month", "flexible")[n % 4], "term": ("12", "6", "long")[n % 3]}
            lead = market.add_lead(client_id, listing_id, realtor, at, details)
            if status != "new":
                # Accept first (realistic response times for the admin figures), then the final status.
                market.update_lead(lead.id, at + 240 + (lead.id * 420) % 1500, status="accepted")
                if status != "accepted":
                    market.update_lead(lead.id, at + 2400, status=status)
    for client_id, district, rooms, budget, amenities in ALERTS:
        if not market.alerts(client_id):
            alert, _ = market.add_alert(client_id, district, rooms, budget, tuple(amenities), now)
            for listing in instance.kb.available():
                if alert.matches(listing):
                    market.mark_sent(client_id, listing.id)


def remove_market(market: MarketStore) -> None:
    market.delete_prefix(PREFIX)
