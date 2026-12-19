# Upgrade to v0.5.3 — Core Cleanup

This maintenance release keeps the v0.5.2 playlist insertion/numbering fix and
removes unused historical playback code. No settings, channels, source
configuration, or historical playback columns need to be deleted from SQLite.

## 1. Back up your existing installation

Use the application's backup feature, or stop the container and back up its
persistent data directory. Keep your existing CasaOS volume mappings, port,
timezone and refresh interval.

## 2. Update your existing GitHub repository

Extract the v0.5.3 ZIP. Copy the **contents of the extracted folder**, including
the hidden `.github` directory, into your existing repository root. Keep your
GHCR owner name in the CasaOS Compose file.

**Important:** Replacing files does not delete files that were removed from
this release. Delete these four old files from the existing GitHub repository
if they are present:

- `app/hls_proxy.py`
- `app/stabilizer.py`
- `tests/test_hls_proxy.py`
- `tests/test_stabilizer.py`

If using Git locally, run the following from the existing repository root
after copying the updated files. It is safe for repositories that have already
deleted some or all four files:

```bash
git rm --ignore-unmatch app/hls_proxy.py app/stabilizer.py
git rm --ignore-unmatch tests/test_hls_proxy.py tests/test_stabilizer.py
git add .
git commit -m "IPTV Merge Manager v0.5.3 - Core cleanup"
git push origin main
git tag v0.5.3
git push origin v0.5.3
```

If using the GitHub web interface instead, delete the above files in GitHub
and commit the updated sources, then create the v0.5.3 tag/release as usual.

## 3. Wait for GitHub Actions

The updated publishing workflow now installs the pinned application requirements
and the test dependency, and runs the full Core test suite before it builds or
pushes a Docker image. The versioned image is published only if the tests pass.
An accidentally retained legacy file will be reported by the Core-scope test
instead of shipping again.

## 4. Update the container in CasaOS

Change the image tag from `0.5.2` to `0.5.3`:

```yaml
image: ghcr.io/YOUR_GITHUB_USERNAME/iptv-merge-manager:0.5.3
```

Keep the existing `/app/data` and `/app/output` volume mappings intact.
Update/recreate the container using the new published image. Verify that the
dashboard and `/health` report v0.5.3, then refresh your sources.

The v0.5.2 behavior is unchanged: if A occupies numbers 1–41 and B 42–50,
a new Include All channel from A receives 42 and B shifts to 43–51.

## Local development

Python 3.12 is recommended. From the extracted repository root:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Development/test packages are not included in the production container.
The normal runtime requirements are unchanged.
