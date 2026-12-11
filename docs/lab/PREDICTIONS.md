# KAN-26 Lab: predictions for the duplicate-listing fix (written before any code change)

Base: `main` at `b52a741`, 364 tests pass.
Feature: F-01 channel-post ingestion (`EstateService.process`, `event.is_listing` branch in `estate/service.py`).

Bug: a channel post without `🆔 L-xxx` gets an ID hashed from `channel:chat_id:message_id`.
Re-posting the same e'lon is a new message, so it gets a new ID and appears twice.
Worse: if the realtor marked the first copy taken, the re-post is a new **available**
listing, so clients are offered a taken flat (breaks F-06). Reproduced offline.

## Predictions per alternative

| Alternative | Hours | Lines changed (code + tests) | Tests likely to break |
|---|---|---|---|
| A0 Do nothing (tell realtors to always add 🆔) | 0 | 0 | 0 |
| A1 Patch: hash the normalized post text instead of the message ID; on a repeat, keep the stored status and owner data | 1.5 | ~35 (12 + 23) | 0 (no test pins a hashed ID; one checks only its length) |
| A2 Refactor: move ID choice into `ingest.listing_id_for()` and merging into a `KnowledgeBase.upsert()`, then patch | 3 | ~90 | 1-2 |
| A3 Rewrite: detect duplicates by fields (district, rooms, area, rent) inside the knowledge base and storage | 5 | ~150 | 2-4 |
| A4 Replace with a library: fuzzy text matching (rapidfuzz), >= 90% similar = same listing | 6 | ~120 + new dependency and CI change | 1-3 |

Chosen: **A1 (patch)**. Known limit: a re-post with edited text still gets a new ID.
