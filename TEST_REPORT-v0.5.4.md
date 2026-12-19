# IPTV Merge Manager v0.5.4 — Test Report

## Full suite

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

**28 passed, 0 failed, 0 skipped.** This includes all 15 retained v0.5.3
tests and 13 additional smart-refresh tests. The prior Starlette/AnyIO
test-client deprecation warning remains, without an application test failure.

| Verification | Result |
|---|---|
| Identical M3U/XMLTV: both parsers and all output generators are explicitly blocked by test assertions | Pass |
| Unchanged source caches, channel metadata, EPG index, fingerprints and master file timestamps preserved | Pass |
| Guide-only change: master M3U timestamp preserved; both XML outputs updated | Pass |
| URL-only playlist change: M3U updated; XMLTV/index skipped | Pass |
| New selected channels use pre-existing guide data and source-local insertion shifts following channels | Pass |
| Identical decompressed XML with changed gzip timestamp is skipped | Pass |
| Forced refresh bypasses fingerprints; missing/corrupt outputs rebuilt independently | Pass |
| Include All still reselects and assigns numbers on unchanged source files | Pass |
| Invalid guide prevents acceptance of changed playlist and fingerprints | Pass |
| Independent ETag and Last-Modified conditional requests, HTTP 304 skip | Pass |
| Provider without validators still downloads, hashes, skips parsing | Pass |
| Last-Modified-only provider and missing source cache recovery | Pass |
| A cache modified externally during refresh is rejected, then revalidated | Pass |
| Actual web API/worker smart and forced refresh, source state and aggregate statistics | Pass |
| Existing v0.5.2 exact 41 + 9 numbering case, returning channels and manual selection | Pass |
| Legacy SQLite migration and backup/restore fingerprint invalidation | Pass |

## Synthetic benchmark

A single local synthetic source contained 245 selected channels, 61,250
programmes, and an 11,109,991-byte uncompressed XMLTV guide. The benchmark
ran separate production worker processes for refresh and output generation
using Python 3.12 with the pinned runtime dependencies.

| Worker | Initial processing | Unchanged follow-up |
|---|---:|---:|
| Source refresh time | 0.630 s | 0.117 s |
| Output generation/check time | 0.606 s | 0.124 s |
| Combined wall time | 1.236 s | 0.241 s |
| Peak refresh worker RSS | 218.3 MiB | 28.9 MiB |
| Peak output worker RSS | 124.2 MiB | 28.6 MiB |

In this particular synthetic run the combined elapsed time fell by about 81%
and the peak of the two sequential workers fell by about 87%. The first run
performed a full new import; the second had identical source bytes. These are
illustrative results rather than guarantees for a CasaOS installation.
No actual IPTV providers, network throughput, or production server RAM were
measured. Servers without validators still require body download; changed
guides still require full parsing. The unchanged test used local copies so
downloaded network bytes were zero. Raw benchmark results are included.

The Docker image and GitHub workflow were not deployed here. Runtime
dependencies are unchanged. The existing v0.5.3 test gate remains enabled.
