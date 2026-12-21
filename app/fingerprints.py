"""Bounded-memory materialization and cache fingerprints for smart refresh."""
from __future__ import annotations

import gzip
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import httpx

from .db import connect

CHUNK_SIZE = 256 * 1024


def digest_json(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def file_identity(path: Path) -> str | None:
    try:
        st = path.stat()
        return json.dumps([st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino])
    except FileNotFoundError:
        return None


@dataclass
class StagedFeed:
    feed: str
    locator_hash: str
    digest: str
    etag: str | None
    last_modified: str | None
    state: str  # updated, unchanged, not_modified
    downloaded_bytes: int
    item_count: int = 0
    expected_cache_stat: str | None = None

    @property
    def process(self) -> bool:
        return self.state == 'updated'


def _copy_and_hash(source, destination: Path) -> tuple[str, int]:
    sha = hashlib.sha256()
    size = 0
    with destination.open('wb') as dest:
        while chunk := source.read(CHUNK_SIZE):
            sha.update(chunk)
            dest.write(chunk)
            size += len(chunk)
    return sha.hexdigest(), size


async def _download(url: str, destination: Path, validators: dict[str, str]) -> tuple[int, str | None, str | None, str, int]:
    headers = {'User-Agent': 'IPTV-Merge-Manager/0.5.5', **validators}
    timeout = httpx.Timeout(90.0, connect=20.0)
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout, headers=headers) as client:
        async with client.stream('GET', url) as response:
            etag, modified = response.headers.get('ETag'), response.headers.get('Last-Modified')
            if response.status_code == 304:
                return 304, etag, modified, '', 0
            response.raise_for_status()
            sha = hashlib.sha256()
            size = 0
            with destination.open('wb') as fh:
                async for chunk in response.aiter_bytes(CHUNK_SIZE):
                    sha.update(chunk)
                    fh.write(chunk)
                    size += len(chunk)
            return response.status_code, etag, modified, sha.hexdigest(), size


async def stage_feed(source_id: int, feed: str, kind: str, value: str, cache: Path,
                     candidate: Path, force: bool = False) -> StagedFeed:
    """Compare validated, committed cache identity and digest, not untrusted input timestamps."""
    locator_hash = digest_json([kind, value])
    with connect() as conn:
        saved = conn.execute('SELECT * FROM source_fingerprints WHERE source_id=? AND feed=?',
                             (source_id, feed)).fetchone()
    trusted = saved if (not force and saved and saved['locator_hash'] == locator_hash
                        and file_identity(cache) == saved['cache_stat']) else None
    candidate.parent.mkdir(parents=True, exist_ok=True)
    raw = candidate.with_suffix(candidate.suffix + '.raw') if feed == 'xml' else candidate
    # All bytes stay in staged files; a failed transfer cannot overwrite the cache.
    try:
        validators = {}
        if kind == 'url' and trusted:
            if trusted['etag']:
                validators['If-None-Match'] = trusted['etag']
            if trusted['last_modified']:
                validators['If-Modified-Since'] = trusted['last_modified']
        etag = modified = None
        if kind == 'url':
            status, etag, modified, digest, size = await _download(value, raw, validators)
            if status == 304:
                if validators and trusted and file_identity(cache) == trusted['cache_stat']:
                    return StagedFeed(feed, locator_hash, trusted['digest'], etag or trusted['etag'],
                                      modified or trusted['last_modified'], 'not_modified', 0,
                                      trusted['item_count'], trusted['cache_stat'])
                # Cache vanished or changed while request was in flight: retry
                # without validators. An unsolicited 304 is never a valid body.
                trusted = None
                status, etag, modified, digest, size = await _download(value, raw, {})
                if status == 304:
                    raise ValueError('Provider returned HTTP 304 without a usable cached response')
        else:
            with Path(value).open('rb') as src:
                digest, size = _copy_and_hash(src, raw)
        if feed == 'xml':
            with raw.open('rb') as fh:
                magic = fh.read(2)
            if magic == b'\x1f\x8b':
                # Hash the decompressed XML, so changed gzip timestamps or
                # compression level alone cannot trigger a guide rebuild.
                with gzip.open(raw, 'rb') as src:
                    digest, _ = _copy_and_hash(src, candidate)
            else:
                os.replace(raw, candidate)
        unchanged = bool(trusted and digest == trusted['digest'] and file_identity(cache) == trusted['cache_stat'])
        if unchanged:
            candidate.unlink(missing_ok=True)
        return StagedFeed(feed, locator_hash, digest, etag, modified,
                          'unchanged' if unchanged else 'updated', size if kind == 'url' else 0,
                          trusted['item_count'] if unchanged else 0,
                          trusted['cache_stat'] if unchanged else None)
    except Exception:
        candidate.unlink(missing_ok=True)
        raise
    finally:
        if raw != candidate:
            raw.unlink(missing_ok=True)


def verify_unchanged(staged: StagedFeed, cache: Path) -> None:
    if not staged.process and file_identity(cache) != staged.expected_cache_stat:
        raise ValueError('Source cache changed during refresh; retry to revalidate')


def remember_feed(conn, source_id: int, staged: StagedFeed, cache: Path):
    verify_unchanged(staged, cache)
    stamp = file_identity(cache)
    if stamp is None:
        raise FileNotFoundError('Validated source cache is missing')
    conn.execute(
        """INSERT INTO source_fingerprints(source_id,feed,locator_hash,digest,cache_stat,item_count,etag,last_modified)
           VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(source_id,feed) DO UPDATE SET locator_hash=excluded.locator_hash,digest=excluded.digest,
             cache_stat=excluded.cache_stat,item_count=excluded.item_count,etag=excluded.etag,last_modified=excluded.last_modified
           WHERE digest IS NOT excluded.digest OR locator_hash IS NOT excluded.locator_hash
              OR cache_stat IS NOT excluded.cache_stat OR item_count IS NOT excluded.item_count
              OR etag IS NOT excluded.etag OR last_modified IS NOT excluded.last_modified""",
        (source_id, staged.feed, staged.locator_hash, staged.digest, stamp, staged.item_count,
         staged.etag, staged.last_modified),
    )
