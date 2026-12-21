# IPTV Merge Manager v0.5.5 — Test Report

Run with Python 3.12 and the unchanged v0.5.4 pinned runtime requirements:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

**34 passed, 0 failed, 0 skipped.** The existing Starlette/AnyIO test-client
deprecation warning remains. Six new regression tests were added; four older
tests' assertions were updated deliberately to reflect the requested
provider ordering and sequential master numbers replacing append-only order
and reserved/custom numbers.

| Requirement | Result |
|---|---|
| A 1–41, B 42–50, new A channel at position 10, B shifts to 43–51 | Pass |
| Provider numeric attributes ignored; master numbers sequential | Pass |
| Provider-only reorder without metadata changes rebuilds M3U but skips XMLTV | Pass |
| Multiple additions interleaved with existing channels in provider order | Pass |
| Inactive synced numbers released, later channels compact, returning channel reinserted | Pass |
| Alternate smart refreshes while one source has missing channels cause no channel row drift | Pass |
| Entire source replaced while preserving its original block location | Pass |
| Manual selections and ordering retained, then stored provider order used on mode switch | Pass |
| Selected Manual channel disappearance/return keeps mixed master consecutive | Pass |
| Pre-v0.5.5 migration invalidates old M3U fingerprints only, preserves EPG fingerprints, consolidates scattered channels | Pass |
| Existing metadata, channel IDs and legacy backup/restore preserved | Pass |
| All earlier smart-refresh, HTTP conditional, cache-safety, worker and output tests | Pass |

The underlying runtime requirements and Docker publication CI gate remain
unchanged. No live CasaOS deployment or real-provider refresh was performed.
