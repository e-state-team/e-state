import tempfile
import unittest
from pathlib import Path

from estate import __version__
from estate.changelog import CHANGELOG, release_notes, version_reply

SAMPLE = """# Changelog

## [Unreleased]

### Added

- Not released yet.

### Fixed

## [2.0.0] - 2027-01-02

### Added

- A `/new` command that wraps
  onto a second line.

### Removed

## [1.0.0] - 2026-12-04

First release.

### Fixed

- Old bug.

## [0.9.0] - 2026-11-01

### Added

- Too old to show.

[Unreleased]: https://example.com/compare/v2.0.0...HEAD
"""


class ReleaseNotesTest(unittest.TestCase):
    def test_newest_versions_as_plain_text(self):
        self.assertEqual(release_notes(SAMPLE), [
            "v2.0.0 (2027-01-02)\nAdded:\n• A /new command that wraps onto a second line.",
            "v1.0.0 (2026-12-04)\nFirst release.\nFixed:\n• Old bug.",
        ])

    def test_version_count_is_respected(self):
        self.assertEqual(len(release_notes(SAMPLE, versions=3)), 3)
        self.assertEqual(release_notes(SAMPLE, versions=1)[0].splitlines()[0], "v2.0.0 (2027-01-02)")

    def test_missing_changelog_still_reports_the_version(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(version_reply(Path(folder) / "missing.md"), f"E-state v{__version__}")

    def test_real_changelog_starts_with_the_running_version(self):
        notes = release_notes(CHANGELOG.read_text(encoding="utf-8"))
        self.assertTrue(notes[0].startswith(f"v{__version__} ("))


if __name__ == "__main__":
    unittest.main()
