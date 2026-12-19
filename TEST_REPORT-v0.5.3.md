# IPTV Merge Manager v0.5.3 — Verification

## Full Core suite

Command (Python 3.12, application requirements installed exactly from requirements.txt):

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

**Result: 15 passed, 0 failed, 0 skipped.**

The only remaining warning came from the installed Starlette/AnyIO test-client
dependency's deprecated BlockingPortal alias. It is not a failed test or an
application playback dependency.

## What was verified

| Area | Status |
|---|---|
| Retired modules and test files physically absent | Pass |
| No retired imports/route tokens/FFmpeg references in active application files | Pass |
| Fresh FastAPI startup, dashboard, health, scheduler job and all three output routes | Pass |
| Retired playback routes return 404 | Pass |
| Legacy SQLite schema receives additive migration, retains metadata and settings | Pass |
| Old proxy-generated M3U replaced with original provider URLs on startup | Pass |
| Legacy database refresh and automatic Include All numbering | Pass |
| Backup and restore preserve historical columns, channel selections and custom metadata | Pass |
| Original exact A 1–41, B 42–50 -> A 1–42, B 43–51 regression | Pass |
| Multiple additions, ties, custom number gaps, returning channels, repeated refresh | Pass |
| Real HTTP selection-mode changes, worker refreshes and generated M3U/XMLTV/gzip | Pass |
| Rejected invalid/suddenly reduced feeds and preservation of the last known good source | Pass |
| Separate worker process execution | Pass |

The old test set contained 39 tests: 26 passed and 13 failed. The retired
HLS proxy/stabilizer test suites (26 tests, including 12 of those failures)
were removed, the Core-scope failure was resolved by actually removing the
retired files, and the retained Core suite was strengthened with real HTTP and
legacy backup/restore tests. The v0.5.2 lineup and database algorithm are unchanged.

## Release-scope checks

- Runtime requirements are identical to v0.5.2.
- Only active application changes are release metadata and the supported
  dashboard template-response call signature.
- No schema removal, no automated data deletion, and no renumber-on-upgrade.
- GitHub Actions now gates Docker publishing on a successful full test run.
- Docker/CasaOS deployment and GitHub Actions execution were not run here.
  No live IPTV provider was accessed; tests use local fixtures.
