# IPTV Merge Manager v0.5.2 — Verification

## Targeted regression and integration suite

Command:

```bash
python -m pytest -q tests/test_auto_sync.py tests/test_core_scope.py::test_generator_uses_stored_stream_url_even_with_legacy_columns
```

**Result: 12 passed.**

The exact reported defect was reproduced against the unmodified v0.5.1 archive:
the regression test failed because B1 remained at 42 rather than the new A42.
The same test passes with v0.5.2, verifying both database positions and generated M3U entries.

| Scenario | Result |
|---|---|
| A 1–41 and B 42–50; A adds A42; B moves to 43–51 | Pass |
| Repeated A/B refreshes without changes; no number drift | Pass |
| Multiple additions in the middle of three playlists, with a curated Manual tail | Pass |
| Inactive reserved numbers shift and returning channels remain collision-free | Pass |
| Tied ordering keys and custom channel number gaps | Pass |
| Existing Manual source changes to Include All, including its missing channels | Pass |
| Actual separate worker processes; persistent SQLite and M3U files | Pass |
| Custom metadata, provider URLs, XMLTV and gzip output | Pass |
| Existing database migration, refresh safety, and Manual selection behavior | Pass |

## Full supplied suite

The unmodified uploaded archive has 20 passing tests and 13 failures.
The updated archive has 26 passing tests and the *same* 13 failures.
The 13 failing cases belong to old HLS proxy/stabilizer tests and the old
Core-scope check asserting that those legacy modules are absent. Several old
tests expect removed database fields; others require a missing SOCKS dependency
in this test environment. These legacy modules/tests were left unchanged
to keep the release scoped to the requested lineup bug.

Verification used local Python 3.12, temp SQLite databases, local synthetic
M3U/XMLTV input files, pytest, and the bundled worker. No live IPTV provider,
CasaOS host, or Docker image deployment was tested.
