# Upgrade to v0.5.5 — Provider Lineup Synchronization

This release is based on v0.5.4 and supersedes the old append-to-source-block
behavior. It retains intelligent refresh optimization.

## CasaOS installation

1. Back up the existing app/database using Backup or the stopped container's
   persistent data directory. Keep data and output volumes.
2. Extract the source ZIP and copy its contents, including the hidden .github
   directory, to the root of your existing repository.
3. If your repository still contains the retired files below, delete them
   before publishing (existing files are not deleted just by uploading a ZIP).

   ```bash
   git rm --ignore-unmatch app/hls_proxy.py app/stabilizer.py
   git rm --ignore-unmatch tests/test_hls_proxy.py tests/test_stabilizer.py
   git add .
   git commit -m "IPTV Merge Manager v0.5.5 - provider lineup synchronization"
   git push origin main
   git tag v0.5.5
   git push origin v0.5.5
   ```

4. Wait for the GitHub Actions Core tests and image publish job.
5. Change the CasaOS image tag from 0.5.4 to 0.5.5 and recreate/update the
   container without changing volume mounts or refresh settings.
6. Use **Refresh All** once to capture provider order for all sources. The
   first successful refresh processes each M3U once; previously validated
   unchanged XMLTV feeds can still be skipped. A forced refresh is unnecessary.

## Expected behavior

| Scenario | Master lineup behavior |
|---|---|
| A 1–41, B 42–50; A inserts a channel at its provider position 10 | New channel is 10; former A10 becomes 11; A ends at 42; B becomes 43–51 |
| A removes a channel | Later visible channels compact by one |
| A reorders channels | A is reordered to match the M3U, with no block-size change |
| A is unchanged | No feed parsing, unchanged lineup row writes or output regeneration |
| Manual source refresh | Retains chosen selections and relative lineup order; next sync with an Include All source keeps visible numbers consecutive |

Numbers start at 1 in actual master order. The order of entries in the M3U is
authoritative for an Include All source, not the provider's numeric attributes.
The source's block is inserted at its current first selected location; new
sources without selected channels append at the end. Previously scattered
Include All channels are consolidated on the next successful refresh.

**Important:** Sequential numbering replaces existing custom numbers and
intentional gaps across the visible master lineup when Include All syncs.
Manual sources retain selection/order but may have their numbers changed by
a sync. If every source is Manual, the existing manual numbering controls still
work normally. Temporarily missing Include All channels retain metadata but
no longer hold a reserved number; on return they take the provider position.
Custom metadata is preserved for matched stable channel IDs; providers that
reuse duplicate IDs or change channel identities can still require manual
review of those ambiguous matches.

SQLite adds the nullable provider_order column automatically. There is no
data reset or destructive migration. Old source fingerprint rows for M3U only
are removed on the one-time upgrade so provider order is captured even when
the actual provider playlist hasn't changed. Until this initial refresh,
switching an older source to Include All uses the saved order as a fallback.
