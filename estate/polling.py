"""Laptop demo: run one realtor's Telegram bot with long polling (no server, no webhook).

    python3 -m estate.polling

Settings come from the environment or from the repository's local ``.env`` file
(never committed; see ``.env.example``). Values already in the environment win.
The token is only ever passed to the connector; it is never printed.

Each run starts fresh from data/listings.json in memory, so a rehearsal and the
live demo begin from the same state and no client chat is written to disk. Only
registrations (name, phone, role) are kept, in var/demo-accounts.sqlite3.
This is not the deployment path: production uses the webhooks in estate.server.
"""
from __future__ import annotations

import argparse
import os
import re
import ssl
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

from . import __version__
from .accounts import AccountStore, RoleDesk
from .admin import StatsLog
from . import demo_data
from .ai import ClaudeResponder
from .connectors import ConnectorError, TelegramConnector, _FILE_ID, _https_media
from .instances import InstanceRegistry
from .kb import DEMO_DATA, KnowledgeBase
from .market import MarketStore
from .service import ConfigurationError, EstateService
from .storage import TenantStore
from .telemetry import LatencyLog

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
LOCK_FILE = ENV_FILE.parent / "var" / "demo-bot.lock"
INSTANCE_ID = "demo"
TOKEN_ENV = "ESTATE_DEMO_BOT_TOKEN"
REALTOR_IDS_ENV = "ESTATE_DEMO_REALTOR_IDS"
CONTACT_ENV = "ESTATE_DEMO_REALTOR_CONTACT"
CHANNEL_ENV = "ESTATE_DEMO_CHANNEL"
WEBAPP_ENV = "ESTATE_DEMO_WEBAPP_URL"
ADMIN_IDS_ENV = "ESTATE_DEMO_ADMIN_IDS"
FAKE_DATA_ENV = "ESTATE_DEMO_FAKE_DATA"
ACCOUNTS_FILE = ENV_FILE.parent / "var" / "demo-accounts.sqlite3"
DEFAULT_CONTACT = "@demo_realtor"
# An instance must name a channel. Telegram never issues this ID, so with no
# channel configured every channel post is ignored.
NO_CHANNEL = "-1000000000000"


def single_copy(path: str | Path = LOCK_FILE):
    """Lock held while this process runs; returns (lock, None) or (None, the running copy's PID).

    Two copies polling one bot both answer every message (each with its own
    code), so a second copy on this computer refuses to start.
    """
    try:
        import fcntl
    except ImportError:  # Windows has no fcntl; Telegram's conflict warning still shows
        return object(), None
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.seek(0)
        other = handle.read().strip()
        handle.close()
        return None, other or "?"
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle, None


def load_env_file(path: str | Path = ENV_FILE) -> None:
    """Copy KEY=VALUE lines into os.environ without overriding existing values."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if line.startswith("#") or not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def _sendable(reference: str) -> bool:
    """Telegram accepts public HTTPS media or its own file_id, not local file names."""
    return _https_media(reference) or bool(_FILE_ID.fullmatch(reference))


def build_service(connector: TelegramConnector, *, listings: str | Path = DEMO_DATA,
                  realtor_ids: tuple[str, ...] = (), contact: str = DEFAULT_CONTACT,
                  channel: str = "", responder=None) -> tuple[EstateService, list[str]]:
    """An in-memory service with one demo instance; also returns IDs that lost media."""
    store, stats, latency = TenantStore(":memory:"), StatsLog(), LatencyLog()
    registry = InstanceRegistry(store=store)
    instance = registry.create(
        INSTANCE_ID, "Demo realtor", telegram_channel=channel or NO_CHANNEL,
        realtor_contact=contact, telegram_token_env=TOKEN_ENV, telegram_admin_ids=realtor_ids)
    stripped = []
    for listing in KnowledgeBase.from_json(INSTANCE_ID, listings).all():
        photos = [p for p in listing.photos if _sendable(p)]
        videos = [v for v in listing.videos if _sendable(v)]
        if (photos, videos) != (listing.photos, listing.videos):
            stripped.append(listing.id)
        instance.kb.add(replace(listing, photos=photos, videos=videos))
    service = EstateService(registry, stats, latency, {(INSTANCE_ID, "telegram"): connector},
                            responder=responder)
    return service, stripped


def build_desk(service: EstateService, connector: TelegramConnector, store: AccountStore, *,
               admin_ids: tuple[str, ...] = (), realtor_ids: tuple[str, ...] = (),
               webapp_url: str = "", market: MarketStore | None = None) -> RoleDesk:
    """Registration and roles in front of the service; each role's replies carry its own Mini App page."""
    instance = service.registry.get(INSTANCE_ID)

    def stats() -> dict:
        s = service._stats_summary(INSTANCE_ID)
        # The last 7 calendar days (oldest first): [conversations, clients, viewing requests].
        midnight = time.mktime(time.localtime(service.clock())[:3] + (0, 0, 0, 0, 0, -1))
        week = [[0, set(), 0] for _ in range(7)]
        for session in service.stats.sessions(INSTANCE_ID):
            ago = 0 if session["started_at"] >= midnight else 1 + int((midnight - session["started_at"]) // 86400)
            if ago < 7:
                day = week[6 - ago]
                day[0] += 1; day[1].add((session["channel"], session["client_id"])); day[2] += session["handed_over"]
        return {"clients": s["clients_total"], "today": s["last_24_hours"]["clients"],
                "requests": s["viewing_or_realtor_requests_total"], "deals": s["closed_deals_total"],
                "avg_min": s["average_conversation_minutes"], "week": [[c, len(u), r] for c, u, r in week]}

    desk = RoleDesk(store, connector, instance, admin_ids=admin_ids, realtor_ids=realtor_ids,
                    webapp_url=webapp_url, stats=stats,
                    apply_changes=lambda changes, lang: service._apply_changes(instance, changes, lang),
                    market=market)
    connector.keyboard_for = desk.keyboard_for
    service.change_guard = desk.may_change
    service.on_handover = desk.on_handover
    return desk


def _describe(update: dict, result) -> str:
    message = update.get("message")
    sender_info = message.get("from", {}) if isinstance(message, dict) else {}
    sender = sender_info.get("id", "?")
    if sender_info.get("username"):
        sender = f"{sender} @{sender_info['username']}"  # helps tell test accounts apart
    if result.status == "control":
        return f"realtor {sender}: {'AI: ' if result.ai else ''}{result.reply.splitlines()[0] if result.reply else ''}"
    if result.status == "sent":
        cards = re.findall(r"\[(L-\d+)\]", result.reply)
        return (f"client {sender}: {'AI' if result.ai else 'rules'} replied"
                + (f" with {', '.join(cards)}" if cards else "")
                + (f" ({result.note})" if result.note else ""))
    if result.status == "ingested":
        return "channel post saved as a new listing"
    if result.status == "incomplete_listing":
        return "channel post skipped: it needs a district, rooms, area (m2) and a $ price"
    if result.status == "blocked":
        return f"client {sender}: reply blocked by the checker ({'; '.join(result.blocked)})"
    return f"update {result.message_id}: {result.status}"


def poll_once(service: EstateService, connector: TelegramConnector, offset: int | None,
              *, timeout: int = 25, log: Callable[[str], None] = print, desk: RoleDesk | None = None) -> int | None:
    """Fetch one batch, answer every message in it, and return the next offset.

    A message that fails is logged and skipped rather than retried forever; the
    client can simply send it again. Connector errors never contain the token.
    """
    for update in connector.get_updates(offset, timeout=timeout):
        update_id = update.get("update_id")
        if type(update_id) is not int:
            continue
        offset = update_id + 1
        try:
            if desk is not None and desk.handle(update):
                sender = (update.get("message") or update.get("callback_query") or {}).get("from") or {}
                log(f"user {sender.get('id', '?')}: {desk.role(str(sender.get('id'))) or 'registering'}")
                continue
            results = service.receive(INSTANCE_ID, "telegram", update)
        except (ConnectorError, ConfigurationError, ValueError) as error:
            log(f"update {update_id}: not answered ({error})")
            continue
        except Exception as error:
            # Keep the demo alive; only the type is shown in case a value is private.
            log(f"update {update_id}: not answered ({type(error).__name__})")
            continue
        for result in results:
            log(_describe(update, result))
    if desk is not None:
        try:
            desk.tick()
        except Exception as error:
            log(f"background step failed ({type(error).__name__})")
    return offset


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m estate.polling",
                                     description="Run the E-state demo bot on this laptop.")
    parser.add_argument("--env-file", default=str(ENV_FILE), help="local settings file (default: .env)")
    parser.add_argument("--listings", default=str(DEMO_DATA), help="listings JSON to start from")
    args = parser.parse_args(argv)
    lock, other = single_copy(LOCK_FILE)
    if lock is None:
        print(f"Another copy of this bot is already running (process {other}). Stop it first with "
              f"Ctrl+C in its terminal, or run: kill {other}")
        return 1
    load_env_file(args.env_file)

    token = os.environ.get(TOKEN_ENV, "").strip()
    if not token:
        parser.error(f"set {TOKEN_ENV} in .env (the token @BotFather gave you)")
    realtor_ids = tuple(x.strip() for x in os.environ.get(REALTOR_IDS_ENV, "").split(",") if x.strip())
    contact = os.environ.get(CONTACT_ENV, "").strip() or DEFAULT_CONTACT
    channel = os.environ.get(CHANNEL_ENV, "").strip()
    try:
        responder = ClaudeResponder.from_environment()
        ai_status = f"on ({responder.model})" if responder else "off (set ANTHROPIC_API_KEY in .env to turn it on)"
    except ImportError:
        responder = None
        ai_status = "off: ANTHROPIC_API_KEY is set but the anthropic package is missing (see README)"

    webapp_url = os.environ.get(WEBAPP_ENV, "").strip()
    try:
        connector = TelegramConnector(token, channel=channel, webapp_url=webapp_url)
    except ValueError:
        print(f"{WEBAPP_ENV} must be a public https:// address (where webapp/index.html is hosted).")
        return 1
    try:
        bot = connector.get_me()
    except ValueError:
        print(f"{TOKEN_ENV} does not look like a bot token (123456789:AA...). Is .env saved?")
        return 1
    except ConnectorError as error:
        # The connector hides details; only a missing certificate store needs its own advice.
        if isinstance(getattr(error.__context__, "reason", None), ssl.SSLCertVerificationError):
            print("This Python cannot check Telegram's security certificate (its certificates are not "
                  "installed). Use another Python, e.g. python3.12 -m estate.polling, or run "
                  "'Install Certificates.command' in that Python's Applications folder.")
        else:
            print(f"Telegram refused {TOKEN_ENV} or could not be reached. Check the token and the internet.")
        return 1
    try:
        if channel.startswith("@"):
            connector.resolve_channel()
    except (ConnectorError, ValueError):
        print(f"Could not use {CHANNEL_ENV}={channel}. Add the bot to that channel as an admin.")
        return 1
    try:
        service, stripped = build_service(connector, listings=args.listings,
                                          realtor_ids=realtor_ids, contact=contact, channel=channel,
                                          responder=responder)
    except ValueError as error:
        parser.error(f"check {REALTOR_IDS_ENV} and {CONTACT_ENV}: {error}")
    admin_ids = tuple(x.strip() for x in os.environ.get(ADMIN_IDS_ENV, "").split(",") if x.strip())
    if not all(x.isdecimal() for x in admin_ids):
        parser.error(f"{ADMIN_IDS_ENV} must be numeric Telegram user IDs, comma-separated")
    # Registered users are kept in var/ (git-ignored) so they survive restarts; listings still start fresh.
    store, market = AccountStore(ACCOUNTS_FILE), MarketStore(ACCOUNTS_FILE)
    fake = os.environ.get(FAKE_DATA_ENV, "").strip().lower() in {"1", "true", "yes", "on"}
    if fake:
        demo_data.seed_accounts(store, time.time())
        demo_data.seed_activity(service.stats, service.registry.get(INSTANCE_ID), INSTANCE_ID, time.time())
    else:
        demo_data.remove_accounts(store)
        demo_data.remove_market(market)
    desk = build_desk(service, connector, store, admin_ids=admin_ids,
                      realtor_ids=realtor_ids, webapp_url=webapp_url, market=market)
    if fake:
        demo_data.seed_market(market, service.registry.get(INSTANCE_ID), time.time())

    username = bot.get("username", "")
    print(f"E-state v{__version__} demo bot @{username} is running: https://t.me/{username}")
    print(f"{len(service.registry.get(INSTANCE_ID).kb.available())} free listings loaded. Handover contact: {contact}")
    print(f"AI replies: {ai_status}")
    print(f"Mini App button: {webapp_url}" if webapp_url
          else f"Mini App button: off (host webapp/index.html and set {WEBAPP_ENV} to turn it on)")
    if stripped:
        print(f"Photos for {', '.join(stripped)} are local file names, so those cards are sent as text.")
    counts = desk.store.counts()
    print(f"Users: {counts.get('client', 0)} clients, {counts.get('realtor', 0)} approved realtors, "
          f"{counts.get('pending', 0)} realtor requests waiting (registrations in {ACCOUNTS_FILE.name}).")
    print(f"Sample data: on (users whose ID starts with {demo_data.PREFIX}, a week of statistics)" if fake
          else f"Sample data: off (set {FAKE_DATA_ENV}=true to fill the panels with made-up users)")
    if admin_ids:
        print(f"Admins (approve realtors with /approve ID): {', '.join(admin_ids)}.")
    else:
        print(f"No admin set: put your Telegram user ID in {ADMIN_IDS_ENV} to approve realtors.")
    if channel:
        print(f"New posts in {channel} are added as listings.")
    print("Press Ctrl+C to stop.\n")

    offset = None
    try:
        while True:
            try:
                offset = poll_once(service, connector, offset, desk=desk,
                                   log=lambda line: print(time.strftime("%H:%M:%S"), line, flush=True))
            except (ConnectorError, ValueError):
                print("Telegram is unreachable, or another copy of this bot is running. Retrying in 3 s.",
                      flush=True)
                time.sleep(3)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
