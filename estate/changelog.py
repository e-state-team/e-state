"""Release notes for the realtor's /version command, read from CHANGELOG.md."""

from __future__ import annotations

import re
from pathlib import Path

from . import __version__

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?: - (?P<date>\S+))?")


def release_notes(text: str, versions: int = 2) -> list[str]:
    """Plain-text notes for the newest released versions, newest first.

    Skips [Unreleased], turns "### Added" into "Added:", joins wrapped bullet
    lines and drops Markdown backticks and link definitions.
    """
    sections: list[list[str]] = []
    current: list[str] | None = None
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading:
            if heading["version"] == "Unreleased":
                current = None
                continue
            if len(sections) == versions:
                break
            date = f" ({heading['date']})" if heading["date"] else ""
            current = [f"v{heading['version']}{date}"]
            sections.append(current)
        elif current is None or not line.strip() or line.startswith("["):
            continue
        elif line.startswith("### "):
            current.append(line[4:].strip() + ":")
        elif line.startswith("- "):
            current.append("• " + line[2:].strip())
        elif current[-1].startswith("• ") and line.startswith("  "):
            current[-1] += " " + line.strip()
        else:
            current.append(line.strip())
    notes = []
    for section in sections:
        # Drop group headings with no entries under them.
        kept = [row for i, row in enumerate(section)
                if not row.endswith(":") or (i + 1 < len(section) and section[i + 1].startswith("• "))]
        notes.append("\n".join(kept).replace("`", ""))
    return notes


def version_reply(path: Path = CHANGELOG, versions: int = 2) -> str:
    """Running version plus what changed in the newest released versions."""
    try:
        notes = release_notes(path.read_text(encoding="utf-8"), versions)
    except OSError:
        notes = []
    return "\n\n".join([f"E-state v{__version__}", *notes])
