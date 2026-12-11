"""Release notes for the realtor's /version, /changelog and change-group commands, read from CHANGELOG.md."""

from __future__ import annotations

import re
from pathlib import Path

from . import __version__

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?: - (?P<date>\S+))?")

# The Keep a Changelog groups, in file order, and what each one is for.
GROUPS = {
    "Added": "New features",
    "Changed": "Changes to how existing features work",
    "Deprecated": "Features that will be removed later",
    "Removed": "Features taken out",
    "Fixed": "Bug fixes",
    "Security": "Security-related fixes",
}
# Realtor command -> group, e.g. "/fixed" -> "Fixed".
GROUP_COMMANDS = {f"/{group.lower()}": group for group in GROUPS}


def releases(text: str) -> list[dict]:
    """Released versions, newest first, as {title, intro, groups: {group: [entries]}}.

    Skips [Unreleased], joins wrapped bullet lines and drops Markdown
    backticks and link definitions. Groups with no entries are left out.
    """
    found: list[dict] = []
    current = group = None
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading:
            group = None
            if heading["version"] == "Unreleased":
                current = None
                continue
            date = f" ({heading['date']})" if heading["date"] else ""
            current = {"title": f"v{heading['version']}{date}", "intro": [], "groups": {}}
            found.append(current)
        elif current is None or not line.strip() or line.startswith("["):
            continue
        elif line.startswith("### "):
            group = line[4:].strip()
        elif line.startswith("- ") and group:
            current["groups"].setdefault(group, []).append(line[2:].strip().replace("`", ""))
        elif line.startswith("  ") and group and current["groups"].get(group):
            current["groups"][group][-1] += " " + line.strip().replace("`", "")
        elif group is None:
            current["intro"].append(line.strip().replace("`", ""))
    return found


def release_notes(text: str, versions: int = 2) -> list[str]:
    """Plain-text notes for the newest released versions, newest first."""
    notes = []
    for release in releases(text)[:versions]:
        rows = [release["title"], *release["intro"]]
        for group, entries in release["groups"].items():
            rows += [f"{group}:", *("• " + entry for entry in entries)]
        notes.append("\n".join(rows))
    return notes


def _read(path: Path) -> list[dict]:
    try:
        return releases(path.read_text(encoding="utf-8"))
    except OSError:
        return []


_LIMIT = 4000  # Telegram refuses messages over 4096 characters


def _fit(text: str, limit: int = _LIMIT) -> str:
    """Cut at a line break so a long changelog still fits one Telegram message."""
    if len(text) <= limit:
        return text
    tail = "\n… (full list: CHANGELOG.md)"
    return text[:text.rfind("\n", 0, limit - len(tail))] + tail


def version_reply(path: Path = CHANGELOG, versions: int = 2) -> str:
    """Running version plus what changed in the newest released versions."""
    try:
        notes = release_notes(path.read_text(encoding="utf-8"), versions)
    except OSError:
        notes = []
    return _fit("\n\n".join([f"E-state v{__version__}", *notes]))


def changelog_reply(path: Path = CHANGELOG) -> str:
    """Overview for /changelog: every change group, its command and how many entries it has."""
    found = _read(path)
    rows = [f"E-state v{__version__} — changelog ({len(found)} versions)", ""]
    for command, group in GROUP_COMMANDS.items():
        count = sum(len(release["groups"].get(group, [])) for release in found)
        rows.append(f"{command} — {GROUPS[group]} ({count})")
    rows += ["", "/version — the two newest versions in full"]
    return "\n".join(rows)


def group_reply(group: str, path: Path = CHANGELOG) -> str:
    """Every released entry in one change group, newest version first."""
    sections = [f"{group} — {GROUPS[group]}"]
    for release in _read(path):
        entries = release["groups"].get(group)
        if entries:
            sections.append("\n".join([release["title"], *("• " + entry for entry in entries)]))
    if len(sections) == 1:
        sections.append(f"No {group.lower()} entries in any released version yet.")
    return _fit("\n\n".join(sections))
