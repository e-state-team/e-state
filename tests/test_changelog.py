import tempfile
import unittest
from pathlib import Path

from estate import __version__
from estate.changelog import (CHANGELOG, GROUP_COMMANDS, GROUPS, changelog_reply, group_reply,
                              release_notes, releases, version_reply)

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


class ChangeGroupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "CHANGELOG.md"
        self.path.write_text(SAMPLE, encoding="utf-8")

    def test_six_groups_each_have_a_command(self):
        self.assertEqual(list(GROUPS), ["Added", "Changed", "Deprecated", "Removed", "Fixed", "Security"])
        self.assertEqual(GROUP_COMMANDS, {"/added": "Added", "/changed": "Changed", "/deprecated": "Deprecated",
                                          "/removed": "Removed", "/fixed": "Fixed", "/security": "Security"})

    def test_releases_skip_unreleased_and_empty_groups(self):
        found = releases(SAMPLE)
        self.assertEqual([r["title"] for r in found],
                         ["v2.0.0 (2027-01-02)", "v1.0.0 (2026-12-04)", "v0.9.0 (2026-11-01)"])
        self.assertEqual(found[0]["groups"], {"Added": ["A /new command that wraps onto a second line."]})
        self.assertEqual(found[1]["intro"], ["First release."])

    def test_group_reply_lists_every_version_newest_first(self):
        self.assertEqual(group_reply("Added", self.path),
                         "Added — New features\n\n"
                         "v2.0.0 (2027-01-02)\n• A /new command that wraps onto a second line.\n\n"
                         "v0.9.0 (2026-11-01)\n• Too old to show.")

    def test_empty_group_says_so_instead_of_inventing_entries(self):
        self.assertEqual(group_reply("Removed", self.path),
                         "Removed — Features taken out\n\nNo removed entries in any released version yet.")

    def test_changelog_overview_counts_released_entries_per_group(self):
        overview = changelog_reply(self.path)
        self.assertTrue(overview.startswith(f"E-state v{__version__} — changelog (3 versions)\n"))
        for row in ("/added — New features (2)", "/changed — Changes to how existing features work (0)",
                    "/deprecated — Features that will be removed later (0)", "/removed — Features taken out (0)",
                    "/fixed — Bug fixes (1)", "/security — Security-related fixes (0)"):
            self.assertIn(row, overview)

    def test_missing_changelog_still_answers(self):
        missing = self.path.with_name("missing.md")
        self.assertIn("/fixed — Bug fixes (0)", changelog_reply(missing))
        self.assertIn("No fixed entries", group_reply("Fixed", missing))

    def test_real_changelog_has_entries_for_the_running_version(self):
        self.assertIn(f"v{__version__} (", group_reply("Added"))

    def test_long_replies_still_fit_one_telegram_message(self):
        for reply in [version_reply(), *(group_reply(g) for g in GROUP_COMMANDS.values())]:
            self.assertLessEqual(len(reply), 4096)
        long = group_reply("Added")
        if len(long) > 3900:
            self.assertTrue(long.endswith("(full list: CHANGELOG.md)"))


if __name__ == "__main__":
    unittest.main()
