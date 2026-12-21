# IPTV Merge Manager v0.5.5 Core

A lean self-hosted Docker application focused on the original IPTV Merge Manager job: combine multiple IPTV M3U/M3U8 channel lists and optional XMLTV guides into one curated master lineup and guide.


## v0.5.5 — Provider Lineup Synchronization

Include All (Sync) now mirrors the **order of entries in the provider M3U**.
The entire source block stays at its existing first selected position in the
master lineup; newly added channels appear in their provider positions,
existing channels can move, and removed channels disappear from the block.
All visible selected channels across the enabled master lineup receive
consecutive numbers from 1. Raw provider `tvg-chno` values are not used as
master channel numbers.

Example: A has channels 1–41 and B has 42–50. A adds a channel in position
10; that channel receives 10, the rest of A shifts down, and B becomes 43–51.
If A later removes a channel, the visible numbers compact again.

- Source blocks retain their master block location; existing scattered
  Include All entries are consolidated at the source's first selected position.
- Manual sources retain their selected channels and relative order; their
  visible channel numbers also become sequential when Include All sync runs.
- Custom names, logos, groups, EPG IDs and channel database IDs are retained
  for matched stable channel identities. A removed synced channel retains
  its historical metadata, but no longer reserves its old number.
- Custom number ranges/gaps are reset to consecutive numbers on Include All
  sync. Pure Manual-only lineups are not automatically renumbered.
- The v0.5.4 smart-check logic still skips unchanged M3U/XMLTV parsing and output
  writes. Source order is persisted in an additive `provider_order` column.
  On upgrade, M3U fingerprints are invalidated once so each source captures its
  real provider order on its next successful refresh; XMLTV fingerprints remain.

See [UPGRADE-v0.5.5.md](UPGRADE-v0.5.5.md). No data reset is required.

## v0.5.4 — Intelligent Refresh Optimization

Smart refresh checks the M3U and XMLTV feeds independently. Successful cached
responses have persistent SHA-256 fingerprints and, where available, HTTP ETag
and Last-Modified validators. A 304 response skips the download body entirely.
If validators are unsupported, the body is downloaded/copied in bounded chunks
and compared by SHA-256. XMLTV is fingerprinted after decompression so gzip
timestamp/compression changes alone do not trigger guide processing.

Unchanged feeds keep their validated cache files and catalog/index rows.
The master M3U and XMLTV (including gzip) are independently generated only
when their effective inputs change or an output is missing/modified.
Include All still enforces selections and numbers even when a source is
unchanged. Manual channel edits, mode changes and startup continue to regenerate
outputs as before; startup also retains its existing guide reindex for safety.

- Regular Refresh All, individual Refresh, and scheduled refresh use smart checks.
- **Force Full Refresh** bypasses validators and fingerprints and rebuilds the
  feeds and outputs. API: `POST /api/refresh?force=true` or
  `POST /api/sources/{id}/refresh?force=true`.
- Source rows and history report processed, unchanged/skipped, HTTP 304/skipped,
  or not configured. The monitor aggregates skipped feeds and downloaded body
  bytes from retained recent checks. Downloaded body bytes are decoded HTTP
  payload bytes; local source file reads are not network downloads.
- The first successful refresh after upgrading or restoring a backup processes
  feeds once to establish trustworthy fingerprints.
- Source check time/history still advance; per-channel `last_seen` is updated
  only when its playlist is processed.
- Source validation failures continue to preserve existing validated caches.

No configuration reset is required. SQLite creates two small fingerprint tables
and additive status/log columns automatically. See
[UPGRADE-v0.5.4.md](UPGRADE-v0.5.4.md).

## v0.5.3 — Core cleanup

- Removes unused HLS proxy and stream stabilizer modules and the obsolete playback test suites.
- Keeps the v0.5.2 source-local Include All insertion fix unchanged.
- Retains legacy database columns and settings without using them for playback.
- Adds a GitHub Actions Core test gate before Docker publishing and stronger
  startup and upgrade compatibility tests.

**Upgrade:** Existing v0.5.2 installations need no database migration or reset.
Keep the persistent `/app/data` and `/app/output` volumes. If you upload into an
existing GitHub repository, explicitly delete the four retired files listed in
[UPGRADE-v0.5.3.md](UPGRADE-v0.5.3.md); uploading a new ZIP over an existing
repository will not remove old files automatically.

## v0.5.2 — Source-local Include All synchronization (historical; superseded by v0.5.5)

Each playlist source can use **Manual** (default for existing sources) or **Include All (Sync)**.
In Include All mode, every successfully refreshed channel is included in the master M3U.
New channels are inserted immediately after their source's existing selected channels,
rather than at the end of the master lineup. For example, if playlist A occupies
channels 1–41 and B occupies 42–50, one new A channel receives number 42 and
B shifts to 43–51. The M3U order is updated along with the channel numbers.
Multiple new channels append in provider discovery order; subsequent refreshes do
not move or renumber them again.

Numbering starts after the highest selected number in that source (including
inactive reservations). Assigned numbers at or above the insertion point shift by
the number of new assignments. Custom number gaps are retained, not compressed.
A new source without existing selected channels is appended. The order of existing
channels is preserved; deliberately interleaved or previously scattered playlists
are not automatically regrouped on upgrade.

Channels missing from the latest successful provider playlist are excluded from
both master outputs but keep their stored metadata, position and number reservation
(which may shift to make room for additions to another source). Switching an
existing source to Include All immediately includes its currently active channels
using the same insertion rules and regenerates the outputs.
Switching it back to Manual stops automatic inclusion, but does not deselect the
channels that were already included.

All three outputs (`master.m3u`, `master.xml`, and `master.xml.gz`) are regenerated
after each scheduled/manual refresh. XMLTV still requires a matching TVG-ID. To avoid
misleading output on provider failures, empty or invalid feeds and >50% sudden channel
losses (for playlists with at least 20 channels) are still rejected. A legitimate
>50% provider reduction requires deliberately adjusting the safety policy; this
release does not silently disable that protection.

**Database compatibility:** Keep existing `/app/data` and `/app/output` volumes. No database
schema change is required from v0.5.1. Older databases still receive the existing
additive migrations. Back up your data folder before updating. See
[UPGRADE-v0.5.2.md](UPGRADE-v0.5.2.md).

## v0.5.0 Core direction

This release intentionally returns IPTV Merge Manager to playlist and guide management only. Media-proxy, HLS protection, FFmpeg stabilization, stream-repair workers, and playback diagnostics are **not part of this container**. Those experiments live in the separate Samsung TV Plus Stream Lab container.

Existing v0.4.x SQLite databases can be reused. Extra playback/stabilizer columns are left in place but ignored. On startup, `master.m3u` is regenerated from each channel's original provider `stream_url`, so old `/hls/channel/...` and `/stabilized/channel/...` routes are not emitted by the Core release.

## Features

- Multiple IPTV sources
- Remote M3U/M3U8 URLs or uploaded M3U/M3U8 files
- Optional XMLTV URL or uploaded `.xml` / `.xml.gz`
- Persistent SQLite channel catalog and lineup
- Individual channel selection
- Per-source Manual / Include All (Sync) automatic channel selection
- Search, source filtering, and group filtering
- Drag-and-drop master lineup ordering
- Manual channel numbers
- Automatic sequential numbering
- Automatic fill-blank/gap numbering
- Duplicate channel-number warning
- Four-hour automatic refresh schedule
- Manual Refresh All and per-source refresh
- Last-known-good behavior when a provider refresh fails
- Detection of new, changed, and removed upstream channels
- Generated `/output/master.m3u`
- Generated `/output/master.xml`
- XMLTV output filtered to selected TVG IDs
- Refresh history in the web UI

## Requirements

- Docker Engine
- Docker Compose plugin (`docker compose`)

## Install

```bash
unzip iptv-merge-manager-v0.5.5.zip
cd iptv-merge-manager-v0.5.5
docker compose up -d --build
```

Open:

```text
http://YOUR-SERVER-IP:8080/
```

Generated feeds:

```text
http://YOUR-SERVER-IP:8080/output/master.m3u
http://YOUR-SERVER-IP:8080/output/master.xml
```

For Jellyfin, add the M3U URL as an M3U tuner and the XML URL as an XMLTV guide provider.


## CasaOS / GitHub deployment

v0.5.0 includes a CasaOS Compose template and an automated GitHub Container Registry workflow. See `GITHUB-CASAOS.md` for the recommended setup. Once published, CasaOS can pull the prebuilt image from GHCR rather than building the application locally.

Files added for this workflow:

```text
casaos/docker-compose.yml
casaos/icon.svg
.github/workflows/docker-publish.yml
GITHUB-CASAOS.md
```

The GitHub Actions workflow first runs the full Core test suite on Python 3.12.
Only after it passes does the workflow build and publish both `linux/amd64`
and `linux/arm64` images.

To run the same tests locally (Python 3.12 recommended):

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The development test dependencies are not installed in the production image.

## Data persistence

The Compose file mounts:

```text
./data   -> /app/data
./output -> /app/output
```

Important files:

```text
data/iptv.db          SQLite configuration/database
data/cache/            Last successful fetched M3U/XML files
data/uploads/          Uploaded source files
output/master.m3u      Generated master playlist
output/master.xml      Generated filtered XMLTV guide
```

Your selection, sort order, and assigned channel numbers live in SQLite and are not replaced when upstream playlists refresh.

## Refresh behavior

By default the container refreshes on a four-hour wall-clock schedule at hours divisible by four in the configured timezone. With the supplied Compose configuration and `America/New_York`, that is approximately:

```text
00:00
04:00
08:00
12:00
16:00
20:00
```

Change the interval with:

```yaml
environment:
  REFRESH_HOURS: "4"
```

Supported integer values should divide sensibly into a 24-hour day. v0.5.0 is designed around the default four-hour cycle.

## Source refresh safety

When a refresh fails, the application records the error but does not mark the existing channels from that source as removed. The last successfully imported channel catalog and cached guide remain available.

When a refresh succeeds, channels missing from the new playlist are marked inactive. They are retained in SQLite so their historical lineup state is not immediately destroyed.

New channels in **Manual** sources are imported as not selected. Channels in **Include All (Sync)** sources are selected automatically after each successful refresh.

## Automatic numbering

The Master Lineup includes two modes:

### Renumber all

Assigns numbers in lineup order using the configured start and increment.

Example: start `100`, increment `10` gives `100, 110, 120...`.

### Fill blanks only

Keeps existing numbers and assigns numbers only to selected channels with no number. Existing numbers are skipped.

## M3U notes

The input needs to be an IPTV-style extended M3U containing `#EXTINF` channel entries. A raw single-channel HLS media manifest containing only HLS segments is not treated as a channel lineup.

The generated M3U includes `tvg-id`, `tvg-name`, `tvg-logo`, `group-title`, and `tvg-chno` when available.

## XMLTV behavior

v0.5.0 associates a selected channel with XMLTV from its own source using `tvg-id`. Only matching `<channel>` and `<programme>` records are copied into `master.xml`.

Channels without a TVG-ID can still be streamed in `master.m3u`, but they will not contribute guide entries to `master.xml` in v0.5.0.

Cross-provider manual EPG mapping is intentionally reserved for a later release.

## Security note

v0.5.0 does not include login/authentication. It is intended for a trusted home LAN. Do not expose port 8080 directly to the public Internet without placing it behind your own authenticated reverse proxy or VPN.

Also note that source URLs are stored in the local SQLite database. If a provider embeds credentials/tokens in its URL, protect the `data` directory accordingly.

## Useful commands

Start/build:

```bash
docker compose up -d --build
```

View logs:

```bash
docker compose logs -f
```

Restart:

```bash
docker compose restart
```

Stop:

```bash
docker compose down
```

Update after replacing application files:

```bash
docker compose up -d --build
```

The persistent `data` and `output` folders remain on the host.

## v0.5.0 highlights

- Channel metadata overrides
- Bulk channel operations
- Custom lineup groups
- Group-based auto numbering
- EPG match suggestions
- Expanded dashboard
- Configuration backup and restore

## v0.5.0 low-memory architecture

v0.5.0 is designed for small CasaOS systems and large IPTV/XMLTV feeds. The long-running FastAPI process no longer parses XMLTV or retains provider payloads. Heavy refresh, EPG, and output work runs in a short-lived worker process, which returns its memory to the operating system when the job ends.

Resource changes include:

- Streaming HTTP downloads in 256 KiB chunks directly to disk.
- Streaming M3U parsing instead of reading the whole playlist into memory.
- `lxml.iterparse()` XMLTV processing with aggressive element cleanup.
- Disk-backed raw XMLTV cache; programme records are not stored in RAM or SQLite.
- A compact SQLite EPG channel index used by the dashboard and EPG suggestions.
- Sequential source refreshes so multiple large guides never overlap in memory.
- Short-lived worker isolation for XMLTV parsing and output generation.
- Backend channel pagination (100 rows in Low Memory mode).
- Resource profiles: Low Memory, Balanced, and Performance.
- Resource Monitor showing web RSS, container usage/limit, last refresh peak, cache size, and output size.
- Atomic `.tmp` output generation and automatic `master.xml.gz` output.
- Last-known-good source protection for empty/invalid feeds and sudden >50% channel loss.
- Configurable refresh-history retention via resource profile.
- Single Uvicorn worker and lightweight `/health` container health check.

### Resource profiles

| Profile | Channel page size | Refresh history | Refresh concurrency |
|---|---:|---:|---:|
| Low Memory | 100 | 10 | 1 |
| Balanced | 250 | 30 | 1 |
| Performance | 500 | 100 | 1 |

The refresh worker's peak RAM depends on provider guide size and XML structure, so specific RAM usage cannot be guaranteed. The architecture is intended to keep idle memory substantially below v0.2 because large XML allocations no longer live in the web-server process.
