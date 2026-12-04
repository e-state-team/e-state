# Releasing E-state

This guide explains how versions are numbered, how changes are recorded in
[`CHANGELOG.md`](CHANGELOG.md), and how to publish a new release.

## Version numbers

E-state follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html):
`MAJOR.MINOR.PATCH`.

| Bump | When | Example |
|---|---|---|
| **PATCH** (`1.0.0` → `1.0.1`) | Bug fixes only; nothing new, nothing breaks | Fix a wrong price in a listing card |
| **MINOR** (`1.0.0` → `1.1.0`) | New features that do not break existing setups | Add a new district, a new admin statistic |
| **MAJOR** (`1.0.0` → `2.0.0`) | Changes that break existing setups or config | Rename `.env` variables, change the storage format |

The current version lives in `estate/__init__.py` as `__version__`.

## Recording changes

`CHANGELOG.md` has one section per version, newest at the top. Changes that
are merged but not yet released go under `## [Unreleased]`.

When you merge a pull request, add one line under `[Unreleased]` in the right
group:

| Group | Use for |
|---|---|
| `### Added` | New features |
| `### Changed` | Changes to how existing features work |
| `### Deprecated` | Features that will be removed later |
| `### Removed` | Features taken out |
| `### Fixed` | Bug fixes |
| `### Security` | Security-related fixes |

Realtors read these groups in the bot with `/added`, `/changed`, `/deprecated`,
`/removed`, `/fixed` and `/security` (and `/changelog` for an overview), so an
entry in the wrong group shows up under the wrong command.

Write each line for a reader, not for the code: say what changed for the
realtor, renter or operator, and end with the Jira key and requirement IDs.

```markdown
## [Unreleased]

### Added

- Renters can filter listings by floor (F-03, KAN-30).

### Fixed

- Cyrillic district names now match their Latin spelling (F-08, KAN-31).
```

## Publishing a release

1. Pick the new version number using the table above (for example `1.1.0`).
2. In `CHANGELOG.md`:
   - Rename `## [Unreleased]` to `## [1.1.0] - YYYY-MM-DD` (today's date).
   - In that new section, delete any group heading that has no entries.
   - Add a new `## [Unreleased]` above it with all six empty group headings
     (Added, Changed, Deprecated, Removed, Fixed, Security).
   - Update the links at the bottom of the file:

     ```markdown
     [Unreleased]: https://github.com/e-state-team/e-state/compare/v1.1.0...HEAD
     [1.1.0]: https://github.com/e-state-team/e-state/compare/v1.0.0...v1.1.0
     [1.0.0]: https://github.com/e-state-team/e-state/releases/tag/v1.0.0
     ```

3. Set `__version__ = "1.1.0"` in `estate/__init__.py`.
4. Run the tests:

   ```sh
   python -m unittest discover -s tests -t . -v
   ```

5. Open a pull request named `Release v1.1.0`, get it reviewed, and merge it.
6. Tag the merge commit on `main` and publish the GitHub release, using that
   version's changelog section as the release notes:

   ```sh
   git switch main && git pull
   git tag -a v1.1.0 -m "E-state v1.1.0"
   git push origin v1.1.0
   gh release create v1.1.0 --title "v1.1.0" --notes "<paste the 1.1.0 section>"
   ```

Each GitHub release then shows exactly what changed in that version.
