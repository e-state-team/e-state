# E-state

A tenant-isolated rental assistant for Tashkent realtors. Each instance answers
Telegram/Instagram rental enquiries from its own listings, recommends at most
three available matches, and hands viewing/renting requests to the realtor.

CS363 Software Project Management, team **F1**. Requirement IDs refer to SRD v2.0.

## Implemented code

| Capability | Modules | Requirements |
|---|---|---|
| Source-post ingestion, complete listing facts and persistent availability | `ingest`, `kb`, `storage` | F-01, F-05, F-06 |
| Tenant-scoped listings/history, restart persistence and control updates | `instances`, `storage` | N-02 |
| Official Telegram Bot API and Instagram Messaging API adapters | `connectors` | F-02, N-03 |
| Stateful criteria extraction and up to three matching cards | `extract`, `matcher`, `service` | F-02, F-03 |
| Listing retrieval (RAG) for model-written replies | `retrieval`, `ai`, `agent` | F-02, F-03 |
| Individual listing photos/videos, signed cross-platform file delivery | `connectors`, `media`, `service` | F-04 |
| Uzbek Latin/Cyrillic and Russian controlled replies/cards | `language`, `replies` | F-08 |
| Telegram Mini App search form | `miniapp`, `connectors`, `webapp/index.html` | F-02, F-03, F-08 |
| Demo bot registration, roles and per-role Mini App pages | `accounts`, `polling`, `webapp/index.html` | F-05, F-13, F-14, F-15 |
| Independent privacy/payment/availability checking and checked fallback | `checker`, `agent`, `service` | F-06, F-07, F-10, F-11, F-12 |
| Optional local whisper.cpp voice transcription | `voice`, `service` | F-09 |
| Authorised Telegram `/publish` command | `connectors`, `service` | F-13 |
| Authenticated instance creation, statistics and explicit deal recording | `server`, `admin_panel.html`, `admin` | F-14, F-15 |
| ACK-boundary first-reply measurements and offline 100-message benchmark | `telemetry`, `tools/benchmark_latency.py` | N-01 code instrumentation |

Core runtime/tests use standard-library Python **3.11+**; no provider SDK or LLM
key is required (AI replies are optional, see below). Free-text extraction is deterministic, not a claim of LLM/RAG
coverage for arbitrary wording. Controlled labels are translated; source titles
and place spellings are not fabricated translations.

## Offline verification

```sh
python -m unittest discover -s tests -t . -v
python tools/benchmark_latency.py --messages 100
python -m estate.cli chat "2 xonali Yunusobodda 600$ gacha"
python -m estate.cli control "L-003 band"
```

`chat` reads budget, district and rooms from the message; `--budget`,
`--district` and `--rooms` only override what it found.

Connector tests inject HTTP transports, voice tests inject a local process runner,
and application tests use synthetic data. They do **not** contact Telegram,
Instagram, Jira or a transcription provider. The benchmark actually processes
100 distinct synthetic messages but measures **local reply preparation**, not
platform delivery, end-to-end API latency or 24/7 availability. A successful send
is recorded by the runtime only after the connector returns a platform ACK.

## Laptop demo bot (real Telegram chat, no server)

`estate.polling` runs one demo realtor's bot on a laptop with Telegram long
polling, so no public URL or webhook is needed. It is a demo runner, not the
deployment path, and it starts fresh from `data/listings.json` in memory on
every run. Only registrations are written to disk (`var/demo-accounts.sqlite3`).

1. In Telegram, message **@BotFather**, send `/newbot`, and copy the token.
2. `cp .env.example .env` and fill in the four `ESTATE_DEMO_*` lines. `.env` is
   git-ignored; never commit or share the token.
3. Run `python3 -m estate.polling` from the repository root and open the
   `t.me` link it prints.

The realtor and the client must be **different Telegram accounts**: messages
from `ESTATE_DEMO_REALTOR_IDS` are treated as commands (`L-003 band`,
`L-003 занято`), not questions. To find the realtor's ID, start the bot with the line blank, message
it from the realtor's account, and copy the number the terminal shows.

Conversation order: the bot first asks for district, rooms and monthly budget,
then lists up to three places, and gives the realtor's contact only when the
client asks to see a place or to talk to the realtor ("show me the options" is a
search, not a viewing). Payment questions are refused without a contact.

Each reply uses one language, the client's: Uzbek (Latin or Cyrillic) or
Russian, cards and listing titles included (titles are stored as
`Uzbek / Russian`). A message with no clear language (`700$`) keeps the client's
earlier language. Only before the client has shown one (`/start`, an English
first message) does the bot answer in Uzbek and Russian together.

The demo channel: add the bot to a channel as an admin and set
`ESTATE_DEMO_CHANNEL` to its numeric ID (`-100...`; post anything in the channel
and the ID appears in the bot's updates). `python3 tools/post_demo_listings.py`
prints the demo listings as Uzbek + Russian e'lons; `--send` posts them and
saves each post link in `data/listings.json`. Telegram does not let a bot read
old channel posts, so the bot starts from that file and learns **new** posts
while it runs. A post that contains its ID (`🆔 L-007`) keeps that ID, so the
realtor can send `L-007 band`; any other post gets a long generated ID.

The demo listings' photos are local file names, which Telegram cannot send, so
those cards go out as text. To show real photos, post a new e'lon with a photo
in the channel, for example `Chilonzor, 2 xonali, 60 m2, 450$` plus `🆔 L-007`.
Only one copy of the bot can poll at a time; stop the other one if the terminal
says Telegram is unreachable.

If it says Python cannot check Telegram's security certificate, that `python3`
(often the python.org installer) has no certificates installed. Use another
Python, such as Homebrew's `python3.12 -m estate.polling`, or run
`Install Certificates.command` from that Python's folder in Applications.

### Registration and roles

When the bot runs with `python3 -m estate.polling`, every new user registers
once before anything else: language (Uzbek Latin, Uzbek Cyrillic or Russian),
name, phone and role. The phone comes from Telegram's **share contact** button
and must be the sender's own card, so it is their real number.

| Role | How you get it | What the bot does | Mini App page |
|---|---|---|---|
| Client | Choose "🏠 Uy qidiryapman" | Rental search and replies | Search form |
| Realtor | Choose "💼 Men rieltorman", then an admin approves | Listing commands (`L-003 band`, `/list`, …) | Listings with status switches, totals, new-listing form |
| Admin | Telegram ID in `ESTATE_DEMO_ADMIN_IDS` | `/requests`, `/approve ID`, `/reject ID`, `/users`, plus every realtor command | Realtor requests, realtors, totals |

A realtor request is sent to every admin; until it is approved the person is
answered as a client and cannot change listings. Admins can also take realtor
rights away from the admin page. Roles are decided by the bot from its own
records, never from what a page sends: every Mini App action is checked
against the sender's role again. IDs in `ESTATE_DEMO_REALTOR_IDS` are realtors
without registering.

Registrations are stored in `var/demo-accounts.sqlite3` (git-ignored) and
survive restarts; listings and chats still start fresh. The file holds names
and phone numbers, so keep it private and delete it to start over.

From the admin panel, **Boshqalar ko'rinishi** opens the client page or the
realtor panel exactly as those users see them; a banner and **← Admin** lead
back. Actions there are real and run with the admin's rights.

**Sample data.** Set `ESTATE_DEMO_FAKE_DATA=true` in `.env` to fill the panels
before real users arrive: 8 clients, 3 realtors and 3 realtor requests (made-up
names and +998 90 000 0x xx numbers, IDs starting `demo-`, marked "namuna"), a
week of conversation statistics and 11 taken listings. Sample users can be
approved or removed like real ones but are never messaged. Set it back to
blank and restart to remove them; real registrations are kept.

**More sample flats.** `data/listings_demo.json` holds the 150 listings of
`data/listings_all_districts.json` plus 150 made-up flats (L-151 to L-300) with
varied prices, sizes, floors, landmarks and amenities, some already taken. Start
the bot with `--listings data/listings_demo.json` to use it. Regenerate or make it
bigger with `python3 tools/make_demo_listings.py --extra 250` (the same output
every run). The Mini App link packs each flat into about 11 characters, so about
300 flats fit on the page; with more, the oldest are left out and `/list` shows all.

**Listings, leads and saved searches.**

- *Own listings.* A listing a realtor adds in the panel is theirs: only they or an
  admin can change its status. Listings nobody owns (the loaded stock) are shared:
  any approved realtor may update them.
- *Leads.* When a client asks to see a place ("L-070 ni ko'rmoqchiman"), the
  listing's realtor gets a card with the client's name and phone and buttons:
  ✅ Accept, then 📞 Called, 🤝 Deal (marks the listing taken) or ✖ Lost. The
  client is told when the realtor accepts. A lead for a shared listing, or one the
  owner does not accept within 30 minutes, goes to every realtor; the first to
  accept gets it and only then sees the phone. The panel's **Mijozlar** tab shows
  the same leads.
- *Saved searches.* In the search form a client switches on **🔔** before
  searching; when a matching listing is added or becomes free again, the bot
  sends it (once per listing, up to 3 saved searches). `/alerts` lists and
  deletes them.

- *Client page.* Free flats that fit the filters are listed on the page itself,
  cheapest first (no district chosen means every district). "👀 Ko'rmoqchiman"
  sends the viewing request like the chat does. The **📋 So'rovlarim** tab shows
  the client's requests with their status and their saved searches.
- *Listing details.* In "Yangi e'lon" and in the listing editor a realtor can
  add floor, building, renovation, deposit, utilities, minimum term, tenants,
  pets and a description (up to 300 characters, no phone numbers). Only filled
  fields appear on the client's card. The editor also compares the price with
  similar free flats and sums up the flat's requests and offers.
- *Admin panel.* Besides approvals, realtors and clients it shows what needs
  attention (requests waiting over 30 minutes, realtors to approve), the request
  funnel with deal share, response time and offers against listed prices, a
  7-day activity chart, each realtor's results and a district table with free,
  taken, typical price and demand. These figures travel in the page link too, so
  the admin's preview of the realtor panel carries fewer listings.
- *Offer.* Before sending, the client says how much they want to pay a month,
  when they move in, for how long and a note; the realtor sees it on the lead
  with the difference from the listed price. Chat requests carry the budget the
  client named.
- *Editing.* A realtor taps one of their listings (or a shared one) to change its
  price, area, rooms, district, amenities, title or status and to see that flat's
  requests.

Leads, saved searches, ownership, listings added after start, edits and status
changes are kept in `var/demo-accounts.sqlite3` next to the registrations.

Each page gets its data from the button link's `#fragment`, which browsers never
send to the host: a realtor's page carries listing summaries (no titles or owner
details, only whether a listing is theirs, another realtor's or shared) and their
leads (a client's phone only once the lead is theirs), an admin's page carries
pending requests, realtors and recent leads with names and phones. The data is as of the bot's last message; any reply refreshes
it.

### Mini App search form (optional)

`webapp/index.html` is a Telegram Mini App: clients choose a district, rooms,
budget and amenities with buttons instead of typing, in Uzbek (Latin or
Cyrillic) or Russian, following their Telegram light or dark theme. Pressing
**Qidirish** sends the choice to the chat, and the bot answers with live cards
exactly as if the client had typed "Chilonzor, 2 xonali, 500$ gacha". The
client page shows no listings, so owner details and availability stay in the
bot; the bot accepts only known districts and amenities and bounded numbers
from it. The same file also holds the realtor and admin pages (see
Registration and roles).

1. Host `webapp/index.html` on any public HTTPS address (for example GitHub
   Pages). It is a single static file.
2. Set `ESTATE_DEMO_WEBAPP_URL` in `.env` to that address and restart the bot.
3. Every reply in a private chat then carries a "🏠 Uy qidirish · Поиск
   жилья" keyboard button that opens the form. (Only a keyboard button can
   send data back, so the chat menu button is not used.)

Open the file in a normal browser to preview it; outside Telegram it shows the
data it would send.

## AI replies (optional)

With `ANTHROPIC_API_KEY` set, Claude writes the reply to normal rental
questions, so clients can use their own wording ("Yunusobod tomonda arzonroq
narsa bormi?"). Without it, the rule-based replies above are used.

- **What is sent:** the client's current conversation plus the realtor's free
  listings (id, title, district, rooms, area, rent, amenities, photo count, post
  link). Owner names and phones are never sent.
- **Retrieval (RAG):** with up to 15 free listings, all of them are sent. With
  more, `estate.retrieval` sends only 15: first the places the chat already
  named (still free), then the closest fits to the district, rooms, budget and
  amenities known so far, with near misses (another district, one room off, up
  to 20% over budget) after exact fits so the model can suggest alternatives.
  The prompt tells the model how many of the realtor's free places it sees.
  Retrieval runs in code and is deterministic; it is not semantic search over
  free text. The realtor assistant still sees every listing.
- **What stays in code:** listing cards, photos and links come from the
  knowledge base, not from the model. Code picks the reply language and rejects
  a draft that lists places before district, rooms and budget are known. The
  model never sees the realtor's contact; code adds it only to a handover.
  `/start` and payment questions keep fixed replies. Every model draft passes
  the same independent checker, and a failed, slow (30 s) or rejected draft is
  replaced by the rule-based reply. The bot log says which one answered.
- **Model and cost:** `claude-opus-5-5` at low effort by default (change with
  `ESTATE_AI_MODEL`); each reply is billed to the key's Anthropic account.
  Server-side refusal fallbacks are on for models that support them.
- **Setup:** the SDK needs Python 3.10+. Homebrew's Python blocks a global
  `pip install`, so use the project's git-ignored virtual environment:

  ```sh
  python3.12 -m venv .venv
  .venv/bin/pip install anthropic
  .venv/bin/python -m estate.polling
  ```

Tests never call the API; they inject a fake client.

## Operator setup (not deployed)

All values in `.env.example` are intentionally blank. The server does not
source dotenv files (only the laptop demo bot reads `.env`). Export values through your own secret manager or
process supervisor; never commit them. Do not reuse credentials from another
project. Tenant records store credential **environment-variable names**, not
credential values.

1. Set a unique `ESTATE_ADMIN_TOKEN` with at least 24 characters.
2. For each realtor, supply its own Telegram bot/Instagram account credentials and
   webhook verification settings in the operator environment.
3. Start the reference adapter locally:

   ```sh
   python -m estate.server --database var/estate.sqlite3 --host 127.0.0.1 --port 8080
   ```

4. Open `/admin`, enter the admin token, and create an instance. Enter environment
   variable **names** in credential fields, numeric Instagram account ID, source
   Telegram channel, realtor contact and authorised Telegram control-user IDs.
   Creation means configured, **not live connected or verified**.
5. When deploying later, register official HTTPS webhook URLs:
   `/webhooks/{instance_id}/telegram` and `/webhooks/{instance_id}/instagram`.
   Configure Telegram's secret header; Meta POSTs require the raw-body app-secret
   HMAC. The Instagram subscribe challenge uses the instance verification secret.

Telegram channel aliases are explicitly resolved with official `getChat` when a
credential-configured connector is first used. The bot needs channel access and
publication privileges. Numeric channel IDs avoid alias lookups. Source posts
are processed from authenticated channel updates; no historical account scraping
or userbot is used.

### Availability and publication commands

Only configured `telegram_admin_ids` can issue control commands through Telegram:

```text
L-003 band        (or: L-003 банд, L-003 занято, L-003 taken)
bo'sh L-003       (or: L-003 бўш, L-003 свободно)
```

The reply comes back in the language of the status word. `/list` shows every listing with
its status, and `/start` shows a command menu (never a client reply).

The realtor can also ask the bot what changed, read live from `CHANGELOG.md`:

| Command | Shows |
|---|---|
| `/version` | Running version and the two newest versions in full |
| `/changelog` | Every change group, what it is for and how many entries it has |
| `/added` | New features, from every released version |
| `/changed` | Changes to how existing features work |
| `/deprecated` | Features that will be removed later |
| `/removed` | Features taken out |
| `/fixed` | Bug fixes |
| `/security` | Security-related fixes |

A group with no released entries says so rather than showing an empty reply.

With AI replies on, the realtor can also write plain sentences ("Minor metrodagi
uy ijaraga berildi", "Сколько клиентов писали сегодня?", "e'lon yozib ber"). The
assistant sees every listing with its status and client counts (no owner
details, client IDs or chats), answers questions and drafts e'lons. It only
*proposes* status changes: the bot asks "Ha / Yo'q" and changes nothing until
the realtor confirms within 10 minutes. Exact commands, `/list`, `/start` and the
confirmation itself never go to the model.

Publication syntax (new listing details on the next line):

```text
/publish L-004
Yunusobod, 2 xonali, 55 m2, 500$
```

Attach that property's photos/video to the command. The publication gate checks
facts, owner privacy and existing availability before using the configured
Telegram channel. Normal renters cannot acquire control privileges by sending
these words. The authenticated admin API also supports scoped listing/control
operations.

### Photos and video across platforms

Telegram file IDs are reusable only within Telegram. For Instagram delivery of
those files, configure `ESTATE_PUBLIC_BASE_URL` to your HTTPS application origin
and a unique `ESTATE_MEDIA_SIGNING_KEY` of at least 24 characters. The gateway
issues ten-minute tenant/listing-bound capabilities and resolves file bytes
server-side. It does not expose Telegram bot-token download URLs. Public HTTPS
media references must not contain credentials. Unavailable/taken listings and
expired/tampered capabilities fail closed.

### Optional voice

Install **whisper.cpp**, a suitable multilingual model, and optionally **ffmpeg**
for Telegram/Instagram audio conversion. Set `WHISPER_CPP_BIN`,
`WHISPER_MODEL_PATH`, and `FFMPEG_BIN` to operator-managed local paths. With both
whisper settings blank, users are asked to send text. Files and process execution
are size/time bounded; Instagram downloads are limited to trusted Meta CDNs.
No model is bundled and actual Uzbek/Russian transcription quality has **not**
been validated by the stubbed tests.

### Statistics and delivery semantics

The admin panel shows distinct clients (channel/client namespace), average
conversation elapsed time, handovers and **explicitly confirmed** closed deals.
A handover or 30-minute inactivity gap starts a new session. Deal closure is never
inferred from chat text. Session and latency records persist in SQLite.
Duplicate receipts are tenant/channel/client scoped. Failed sends are retryable;
partial multi-part delivery can duplicate on retry. This is **at-least-once**, not
an exactly-once delivery promise.

## Deployment acceptance still required

This repository has not been deployed or validated with live platform accounts.
N-01's live <60-second first reply and 24/7 availability remain deferred. Operators
must supply credentials, app permissions, HTTPS/reverse proxy, process supervision,
backups, health monitoring, and realistic load/live media/voice checks. The bundled
HTTP adapter is a development/reference adapter, **not** a production worker
architecture. Verify media fetching during platform ACK handling and use an
appropriate concurrent production HTTP adapter before real traffic.

Keep SQLite files/backups private: they include client history and owner facts.
Do not expose the global admin bearer token to realtor clients; it authorises the
operator across instances. Rotate tokens/keys, restrict filesystem permissions,
and set retention/access policies before deployment.

## Jira and GitHub

Branches/commits/PRs carry requirement-associated Jira keys such as `KAN-14`.
Reviews describe actual findings and verification, rather than ceremonial approval.
The CI workflow runs offline tests; local results do not prove a hosted Actions
run occurred. Jira credentials/integration are deliberately deferred. Jira sync
is disabled and additionally requires **both** `JIRA_SYNC_ENABLED=true` and a
`jira-done` label on a merged PR for a fully completed Jira task. Missing secrets
skip transitions. Partial requirements must not transition a broader shared task.
