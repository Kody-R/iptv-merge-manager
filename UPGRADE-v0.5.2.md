# IPTV Merge Manager v0.5.2 — Upgrade from v0.5.1

This is a targeted channel lineup ordering and numbering fix.

## Upgrade existing CasaOS installation

1. Back up your existing data from the application's Backup feature (or stop
   the container and back up its persistent data directory).
2. Replace the project source files in your existing GitHub repository with the
   contents of the v0.5.2 source ZIP. Preserve your existing GHCR owner name in
   the CasaOS Compose configuration.
3. Commit and push the update, then publish the versioned Docker image:

   ```bash
   git add .
   git commit -m "IPTV Merge Manager v0.5.2 - source-local channel insertion"
   git push origin main
   git tag v0.5.2
   git push origin v0.5.2
   ```

4. Wait for the repository's Docker publishing workflow to succeed.
5. In CasaOS change the existing image tag from
   `ghcr.io/YOUR_GITHUB_USERNAME/iptv-merge-manager:0.5.1` to
   `ghcr.io/YOUR_GITHUB_USERNAME/iptv-merge-manager:0.5.2`, then update/recreate
   the container. Keep both existing volume mappings and all other settings.
6. Open the dashboard and confirm v0.5.2 is displayed. Refresh All or wait for the
   next scheduled refresh.

## What changes during a successful refresh?

| Playlist | Before | After one new A channel |
|---|---|---|
| A | 1–41 | 1–42 |
| B | 42–50 | 43–51 |

- New Include All channels receive positions immediately after their source's
  last selected channel; later lineup entries shift down.
- New numbers begin after the source's highest selected assigned number.
  Number assignments at or above that point shift by the number of new
  assignments, even when those assignments belong to a Manual source.
- Reserved numbers for inactive channels also shift when needed, so a returning
  channel does not reclaim another channel's assigned number.
- Existing channel IDs, custom metadata, existing relative order, source modes,
  and EPG/source settings remain intact. No schema migration is needed from
  v0.5.1.
- New channels in Manual sources still remain unselected.
- Custom numbering gaps are not compacted; no existing assignments below the
  insertion point are changed. Previously scattered or manually interleaved
  playlists are not automatically regrouped. If desired, use the existing lineup
  editor and Renumber All to correct old misplaced channels once.
- Master M3U and both XMLTV variants regenerate normally.

If rolling back to v0.5.1, restore your pre-update backup if you also want to
restore the exact previous channel positions/numbers.
