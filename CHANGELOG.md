# Changelog

## v0.5.5 — Provider Lineup Synchronization

- Mirror the latest provider M3U ordering within each Include All source block instead of appending new channels.
- Number the visible master lineup consecutively from 1, shifting following sources on insertions/removals.
- Store provider order independently of master order; invalidate only existing M3U fingerprints once during additive migration.
- Keep Manual source channel selections and relative order; compact their numbers when combined with Include All synchronization.
- Retain historical channel metadata and stable IDs; removed synced channels no longer reserve numbers.
- Preserve smart refresh and independent EPG/output fingerprints. Report changed provider positions in the refresh log.

## v0.5.4 — Intelligent Refresh Optimization

- Independently fingerprint M3U and decoded XMLTV feeds using streamed SHA-256.
- Use persisted HTTP ETag/Last-Modified validators when a validated cache exists.
- Skip unchanged playlist parsing, EPG parsing/indexing, and channel catalog writes.
- Compare effective output input fingerprints to skip unchanged master M3U and XMLTV/gzip writes separately.
- Rebuild missing/modified output files and reprocess missing/modified source caches.
- Retain source-local Include All insertion and reselect/number enforcement.
- Stage and validate both feeds before accepting updates; preserve last-known-good inputs for failed provider validation.
- Add refresh statistics, source check indicators, and an explicit Force Full Refresh control/API.
- Add backward-compatible fingerprint tables and status columns; invalidate validators on backup restore.

## v0.5.3 — Core Cleanup

- Physically removes unused legacy HLS proxy and FFmpeg stabilizer modules and obsolete tests left in the repository snapshot.
- Retains all active v0.5.2 Core behavior, including source-local Include All insertion and numbering.
- Keeps historical playback columns/settings in existing SQLite databases; no destructive migration.
- Strengthens tests for startup, direct provider URLs, legacy database preservation, backup, and retired routes.
- Uses the current supported template-response calling convention to remove the dashboard deprecation warning.
- Makes successful Core tests a prerequisite for publishing Docker images on GitHub Actions.

## v0.5.2 — Source-Local Channel Insertion

- Insert new Include All channels directly after the source's existing selected channels.
- Shift later lineup positions and channel numbers to make room without a global renumber.
- Apply the same policy when switching a source from Manual to Include All.
- Preserve channel IDs, custom metadata, original stream URLs, historical inactive reservations, and relative lineup order.
- No database migration beyond existing migrations; no changes to the refresh schedule.
- Regression tests cover the 41 + 9 example, bulk additions, manual sources, repeated refreshes, tied positions, custom numbering, and returning channels.

## v0.5.1 — Automatic Playlist Synchronization

- Forward-ported v0.3.1's per-source Manual / Include All (Sync) option onto v0.5.0 Core.
- Additive SQLite migration; existing sources stay Manual.
- Immediate inclusion of active channels when switched to Include All.
- New channels selected and auto-numbered after successful source refreshes.
- Disappearing channels excluded from master M3U/XMLTV; returning channels retain metadata and numbers.
- Every refresh regenerates master.m3u, master.xml and master.xml.gz.
- Preserves v0.5.0's low-memory worker, original-stream URL output, backup/restore, and refresh safety.
- Removes accidentally bundled, unused pre-Core proxy/stabilizer modules and obsolete tests.


## v0.5.0 Core

Scope-simplification release:

- Returns the application to playlist/XMLTV merge and lineup management only.
- Removes HLS proxy/protected playback and FFmpeg stabilizer code from the production container.
- Retains the v0.3 low-memory worker architecture, source safety, channel editor, bulk actions, groups, numbering, EPG suggestions, resource monitor, backup/restore, and compressed XMLTV output.
- Accepts existing v0.4.x SQLite databases; additive playback columns are ignored.
- Regenerates `master.m3u` from original stored provider stream URLs on startup.
- Stream troubleshooting moves to Samsung TV Plus Stream Lab.

## v0.3.0

Resource-optimization release retained as the Core codebase foundation.

## v0.2.0

- Full channel metadata editor.
- Bulk channel operations.
- Custom groups and group-based numbering.
- EPG match suggestions.
- Expanded dashboard.
- Backup and restore.
