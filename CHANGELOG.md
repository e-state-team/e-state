# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Requirement IDs (F-xx, N-xx) refer to the team F1 SRD v2.0.
See [RELEASING.md](RELEASING.md) for how to record changes and publish a release.

## [Unreleased]

### Added

### Changed

### Deprecated

### Removed

### Fixed

### Security

## [1.3.0] - 2026-12-10

### Added

- AI replies now use a retrieval (RAG) step: when a realtor has more than 15
  free listings, the model gets only the 15 that best fit the conversation
  (places already named in the chat first, then the closest district, rooms,
  budget and amenity fits), so prompts stay small as the stock grows. Realtors
  with 15 or fewer free listings see no change (F-02, F-03).
- Telegram Mini App search form (`webapp/index.html`): clients pick a district,
  rooms, budget and amenities with buttons in Uzbek (Latin or Cyrillic) or
  Russian, and the bot answers in the chat with live matching listings. The
  page shows no listings, so owner details never leave the bot. Turn it on by
  hosting the page and setting `ESTATE_DEMO_WEBAPP_URL` (F-02, F-03, F-08).
- Registration and roles in the demo bot: everyone signs up once (language,
  name, phone via Telegram's "share contact" button, role). Clients start at
  once; realtor sign-ups wait for an admin (`ESTATE_DEMO_ADMIN_IDS`) to approve
  them with `/approve ID` or from the admin page. Registrations are kept in
  `var/demo-accounts.sqlite3` (F-13, F-14).
- Each role has its own Mini App page: clients get the search form, realtors
  a panel with their listings, status switches, totals and a new-listing form,
  and admins a panel with realtor requests, realtors and totals (F-05, F-14, F-15).
- Admins can open the client page and the realtor panel from the admin panel
  ("Boshqalar ko'rinishi") and come back with "← Admin"; actions there really
  run, with the admin's own rights. The admin panel also lists recent clients.
- `ESTATE_DEMO_FAKE_DATA=true` fills the bot with sample clients, realtors,
  realtor requests (IDs starting `demo-`, marked "namuna"), a week of
  statistics and some taken listings, for demos before real users arrive.
  Turning it off removes the sample users on the next start.
- Realtors own the listings they add: only the owner or an admin can change
  their status (panel, `L-003 band` and AI-confirmed changes alike); listings
  nobody owns stay shared stock. The realtor panel shows "Mening" (own,
  marked ★) first and locks other realtors' listings (🔒).
- Viewing requests become leads: the listing's realtor gets the client's name,
  phone and the listing with buttons (Accept → Called → Deal / Lost); a deal
  marks the listing taken. Leads for shared listings, or not accepted within
  30 minutes, go to every realtor and the first to accept gets them (the phone
  shows only then). The client is told who accepted. The realtor panel has a
  "Mijozlar" tab with the leads, and the admin panel lists recent ones. When an
  admin removes a realtor, their listings become shared and their unfinished
  leads open to everyone.
- Saved searches: clients turn on "🔔" in the search form (up to 3 searches)
  and get a message when a matching listing is added or becomes free again,
  once per listing; `/alerts` lists them with delete buttons.
- Listings added after start and status changes are kept in
  `var/demo-accounts.sqlite3`, so they survive a restart.
- The client page shows matching free flats right on the page as the client
  changes the filters (district optional, cheapest first), each with a
  "👀 Ko'rmoqchiman" button that sends the viewing request to the realtor.
  A "📋 So'rovlarim" tab shows the client's requests (sent, accepted by which
  realtor, done) and saved searches.
- A viewing request from the page asks how much the client wants to pay a month
  (with the listed price and −5%/−10% shortcuts), when they move in, for how long
  and a note. The realtor's lead card shows the offer against the listed price
  (e.g. "$450/oy (e'londa $500, -10%)"); a request made in the chat carries the
  budget the client named. Sending again for the same flat updates the request
  and tells the realtor.
- `data/listings_demo.json`: 300 sample flats (150 new, varied by district,
  price, size, floor and amenities), made by `tools/make_demo_listings.py`. The
  demo bot now starts from it.
- Realtors can describe each flat in more detail, all optional: floor and
  number of floors, new or older building, renovation, deposit, whether
  utilities are included, minimum term, who it suits, pets, and a short
  description (checked for phone numbers like titles are). Clients see these
  on the listing card as "Uy", "Shartlar" and "Izoh" lines.
- The realtor's listing editor shows how the price compares with free flats of
  the same district and size, and how many requests the flat has with the
  average offer. Listings with open requests show the count in the list.
- Sample flats come with floors, terms and descriptions.
- The admin panel shows much more:
  - *E'tibor bering* (needs attention): requests nobody accepted for 30
    minutes and realtors waiting for approval;
  - the request funnel (new, accepted, called, deal, lost) with the share that
    became deals, the average time realtors take to accept, how offers compare
    with listed prices and the average conversation length;
  - a 7-day chart of conversations and viewing requests;
  - under each realtor: their listings (free), requests in progress, deals,
    lost requests and average response time (red when over 30 minutes);
  - a district table: free and taken flats, typical (median) price and demand
    (requests in the last 30 days plus saved searches).
  Requests now record when they were first accepted.
- Realtors tap a listing in their panel to edit it: price, area, rooms,
  district, amenities, title and status, and see the requests for that flat.
  Only the owner (or an admin, or anyone for shared stock) can save; a lower
  price is sent to clients whose saved search it now fits. Edits survive a
  restart.

### Changed

- The Mini App has a new look: a brand header card, tiles with icons, softer
  cards and pill filters. Every page (client, realtor, admin) has a theme
  button in the header: ◐ automatic (follows Telegram or the phone), ☀️ light
  or 🌙 dark, remembered on the device; Telegram's header, background and
  bottom button follow the chosen theme.
- A calmer, more native look for the Mini App: a plain top bar and large page
  title instead of the gradient banner, Telegram-like greys, one muted green
  for actions and prices, selections in dark ink, segmented tabs, flats and
  requests as clean lists, and no emoji icons on labels, tiles or amenities.
- Bot messages read more naturally: no emoji at the start of every line, lead
  details as plain "Taklif / Ko'chib kirish / Muddat / Izoh" lines, and listing
  cards show photos and the post link only when the listing has them (no more
  "Rasmlar: 0 | E'lon:"); "·" separates the details.
- Mini App links carry the listings packed (`&lz=`, about 11 characters a
  flat instead of about 22), so about 300 flats fit on a page. The page still
  reads the older `&ls=` form from buttons sent before.
- The AI prompt now says whether the listed places are the realtor's whole
  stock or only the best fits out of a larger number (F-02).
- The bot no longer repeats itself: instead of sending the same question or
  the same cards again, it sends a short example of what to write (F-03).

### Fixed

- "Мирзо Улуғбек" (Uzbek Cyrillic with ғ) is now recognised as a district (F-08).
- `/list` no longer fails for a realtor with many listings: it stops before
  Telegram's 4096-character limit and says how many more there are (F-05).
- `/version` and `/added` stay under Telegram's 4096-character limit as the
  changelog grows (they used to get no reply).

### Security

- The demo bot token was removed from `.env.example`; it must also be revoked
  in @BotFather because it remains in git history.

## [1.2.0] - 2026-12-04

### Added

- The realtor can send `/changelog` to the Telegram bot to see every change
  group (Added, Changed, Deprecated, Removed, Fixed, Security), what each one
  is for and how many entries it has.
- The realtor can send `/added`, `/changed`, `/deprecated`, `/removed`,
  `/fixed` or `/security` to see every entry in that group across all
  released versions (from CHANGELOG.md), and the realtor menu lists the
  commands in Uzbek (Latin and Cyrillic) and Russian.

## [1.1.0] - 2026-12-04

### Added

- The realtor can send `/version` to the Telegram bot to see which E-state
  version is running and what changed in the two newest versions (from
  CHANGELOG.md), and the realtor menu lists the command.
- The demo bot prints its version when it starts
  (`E-state v1.1.0 demo bot @... is running`).

## [1.0.1] - 2026-12-04

### Changed

- `[Unreleased]` now starts with all six change groups (Added, Changed,
  Deprecated, Removed, Fixed, Security), so new entries go under the right
  heading. `RELEASING.md` explains how to use them when releasing.

## [1.0.0] - 2026-12-04

First stable release of E-state, a tenant-isolated rental assistant for
Tashkent realtors.

### Added

- Realtor agent core: knowledge base, listing matcher, property Q&A, viewing
  booking and safety checker (KAN-14, KAN-15, KAN-16).
- Parsing of a realtor's Telegram post into a structured listing (F-01, KAN-19).
- Extraction of budget, district and rooms from client free text (F-03, KAN-20).
- Admin creation of realtor instances with isolated knowledge bases and
  per-instance statistics (F-14, F-15, N-02, N-03, KAN-17).
- Official Telegram Bot API and Instagram Messaging API adapters (KAN-21).
- Persistent, tenant-isolated listings, conversations and event receipts (KAN-14).
- Durable conversation statistics and first-reply latency telemetry (N-01, KAN-22).
- Localized rental listing cards and replies in Uzbek Latin/Cyrillic and
  Russian (F-08, KAN-16).
- Optional bounded local voice transcription via whisper.cpp and signed
  listing media delivery (F-04, F-09, KAN-15).
- Authenticated tenant runtime, controls and admin panel (KAN-21).
- Telegram demo bot with optional AI replies and a realtor assistant (KAN-21).
- Listings for all Tashkent districts in `data/listings_all_districts.json`.
- Operator setup documentation with blank credential defaults (KAN-22).
- CI/CD workflow that runs the unit tests and packages the application, and
  an explicitly gated Jira sync workflow.
- Pull request template.

### Fixed

- Instagram UTF-8 messages are split safely and Telegram aliases are resolved
  (KAN-21).
- Tenant availability reads and writes are serialized (KAN-14).
- Phone-number encoding, payment and listing-ID bypasses in the safety checker
  are closed, including owner phones embedded after word prefixes (KAN-16).

### Security

- Privacy, payment and availability checks run independently of reply
  generation, with a checked safe fallback (F-06, F-07, F-10, F-11, F-12).

[Unreleased]: https://github.com/e-state-team/e-state/compare/v1.3.0...HEAD
[1.3.0]: https://github.com/e-state-team/e-state/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/e-state-team/e-state/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/e-state-team/e-state/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/e-state-team/e-state/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/e-state-team/e-state/releases/tag/v1.0.0
