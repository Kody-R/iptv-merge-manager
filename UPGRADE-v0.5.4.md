# Upgrade to v0.5.4 — Intelligent Refresh Optimization

This release adds change detection without changing the v0.5.2 source-local
channel ordering logic or v0.5.3 Core scope.

## Install in your existing CasaOS deployment

1. Back up the application using its Backup button or back up its persistent
   data directory while stopped.
2. Extract the ZIP and copy the contents (including hidden .github files) into
   your existing GitHub source repository. Keep your configured GHCR owner name.
   If updating directly from v0.5.2 or earlier, also delete the four retired
   files listed in UPGRADE-v0.5.3.md.
3. Commit, push and tag:

   ```bash
   git add .
   git commit -m "IPTV Merge Manager v0.5.4 - intelligent refresh optimization"
   git push origin main
   git tag v0.5.4
   git push origin v0.5.4
   ```

4. Wait for GitHub Actions to pass the Core tests and publish the image.
5. Change the existing image tag from 0.5.3 to 0.5.4:
   `ghcr.io/YOUR_GITHUB_USERNAME/iptv-merge-manager:0.5.4`.
   Keep the existing data/output volume mappings, port, timezone, and
   four-hour refresh schedule (or your configured interval).
6. Recreate/update the container. Confirm v0.5.4 in the dashboard and refresh.

SQLite adds two small tables and additive status columns. No data migration
command, database reset, change to the lineup, or new dependency is required.

## What to expect

Your first normal refresh after upgrade or backup restore processes each
configured feed once to establish validated fingerprints. On subsequent refreshes:

| Feed/result | Action |
|---|---|
| HTTP 304, validated cache present | No download body, no parser/index work |
| HTTP 200 or local file with identical SHA-256 | Read/copy chunks, skip parser/index work |
| Changed playlist | Process playlist; keep the guide if unchanged |
| Changed guide | Parse/index guide; preserve unchanged master M3U |
| New selected TVG IDs | Regenerate XMLTV if affected, even if its source guide is unchanged |
| Missing or modified source cache | Download/copy and validate again |
| Missing or modified master output | Regenerate only the affected artifact |
| Invalid provider response | Keep existing validated caches and record the error |

Normal refresh preserves unchanged output file timestamps. The dashboard
reports the latest successful check for each feed and recent skip counts.

### Full recovery / troubleshooting

Use **Force Full Refresh** in the header if you suspect a provider returns
incorrect cache validators, or want to deliberately rebuild everything.
It bypasses validators and unchanged-feed processing and forces the master
outputs to be rebuilt, while maintaining the normal invalid-feed safety checks.

Source cache fingerprints are cleared after a configuration restore because
backups do not contain every provider cache. Existing startup reindex and
regeneration remain as in v0.5.3.

Note: non-HTTP sources and servers without cache validators still require
reading their input data; only parsing/indexing and redundant output writes
are skipped. Actual performance depends on provider behavior and guide sizes.
