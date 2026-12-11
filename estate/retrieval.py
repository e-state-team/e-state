"""Pick the listings a model-written reply may see (RAG retrieval step, F-02, F-03).

A realtor with a few dozen free places sends them all, as before. Above
``RETRIEVE_LIMIT`` the model gets only the places that best fit the
conversation, so prompts stay small and quick however large the stock grows:

1. Places the chat already named (by ID, in the client's words or in a card the
   bot sent) and that are still free, newest first, so the model can still talk
   about them ("L-005 ni ko'rsam bo'ladimi?").
2. Then the closest fits to what is known so far: district, rooms and budget,
   plus a small bonus for amenities the client asked for. Near misses (another
   district, one room off, a little over budget) rank after exact fits, so the
   model can still suggest an alternative when nothing fits exactly.

Retrieval is deterministic and runs in code: it never sees owner details and
never decides what is offered. The model picks from what it gets, and the
knowledge base, conversation-order check and safety checker still apply.
"""
from __future__ import annotations

import re

from .extract import extract
from .ingest import AMENITIES, _present
from .kb import Listing
from .language import normalize_text
from .matcher import Criteria

# Enough for every free place of a typical realtor, and for three good fits
# plus alternatives when the stock is large.
RETRIEVE_LIMIT = 15
_LISTING_ID = re.compile(r"\bL-\d+\b", re.I)


def known_criteria(criteria: Criteria, history: list[dict], message: str) -> Criteria:
    """The caller's criteria, with any gap filled from the client's own messages (latest wins)."""
    found = Criteria()
    for text in [h["text"] for h in history if h.get("role") == "user"] + [message]:
        current = extract(text)
        for key in ("budget_usd", "district", "rooms"):
            if getattr(current, key) is not None:
                setattr(found, key, getattr(current, key))
    return Criteria(criteria.budget_usd or found.budget_usd,
                    criteria.district or found.district,
                    criteria.rooms or found.rooms)


def mentioned_ids(history: list[dict], message: str) -> list[str]:
    """Listing IDs named in the conversation, most recent first, without repeats."""
    texts = [h.get("text") or "" for h in history] + [message]
    ids: list[str] = []
    for text in reversed(texts):
        for match in reversed(_LISTING_ID.findall(text)):
            if match.upper() not in ids:
                ids.append(match.upper())
    return ids


def wanted_amenities(history: list[dict], message: str) -> set[str]:
    """Amenities the client asked for; "mebelsiz" / "без мебели" do not count."""
    low = normalize_text(" ".join([h["text"] for h in history if h.get("role") == "user"] + [message]))
    return {name for name, keys in AMENITIES.items() if any(_present(low, k) for k in keys)}


def score(listing: Listing, criteria: Criteria, amenities: set[str] = frozenset()) -> float:
    """Higher is a better fit. Unknown criteria neither help nor hurt."""
    points = 0.0
    if criteria.district:
        points += 4 if listing.district.lower() == criteria.district.lower() else 0
    if criteria.rooms:
        gap = abs(listing.rooms - criteria.rooms)
        points += 3 if gap == 0 else 1 if gap == 1 else 0
    if criteria.budget_usd:
        if listing.rent_usd <= criteria.budget_usd:
            points += 3
        elif listing.rent_usd <= criteria.budget_usd * 1.2:
            points += 1
    points += 0.5 * len(amenities & set(listing.amenities))
    return points


def retrieve(listings: list[Listing], criteria: Criteria, history: list[dict] | None = None,
             message: str = "", limit: int = RETRIEVE_LIMIT) -> list[Listing]:
    """At most ``limit`` of ``listings`` for the model, sorted by ID; all of them if they fit."""
    if len(listings) <= limit:
        return sorted(listings, key=lambda l: l.id)
    history = history or []
    by_id = {listing.id: listing for listing in listings}
    chosen = [by_id[i] for i in mentioned_ids(history, message) if i in by_id][:limit]
    taken = {listing.id for listing in chosen}
    known = known_criteria(criteria, history, message)
    wanted = wanted_amenities(history, message)
    rest = sorted((l for l in listings if l.id not in taken),
                  key=lambda l: (-score(l, known, wanted), l.rent_usd / l.area_m2, l.rent_usd, l.id))
    chosen += rest[:limit - len(chosen)]
    return sorted(chosen, key=lambda l: l.id)
