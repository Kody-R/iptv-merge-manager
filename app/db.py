from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
import os
from typing import Iterable

DATA_DIR = Path(os.getenv('IPTVMM_DATA_DIR', '/app/data'))
OUTPUT_DIR = Path(os.getenv('IPTVMM_OUTPUT_DIR', '/app/output'))
DB_PATH = DATA_DIR / 'iptv.db'


def ensure_dirs() -> None:
    (DATA_DIR / 'cache').mkdir(parents=True, exist_ok=True)
    (DATA_DIR / 'uploads').mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


@contextmanager
def connect():
    ensure_dirs()
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA journal_mode = WAL')
    conn.execute('PRAGMA synchronous = NORMAL')
    conn.execute('PRAGMA temp_store = FILE')
    conn.execute('PRAGMA cache_size = -4096')  # ~4 MiB SQLite page cache per connection
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            '''
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                m3u_kind TEXT NOT NULL CHECK(m3u_kind IN ('url','file')),
                m3u_value TEXT NOT NULL,
                xml_kind TEXT CHECK(xml_kind IN ('url','file')),
                xml_value TEXT,
                enabled INTEGER NOT NULL DEFAULT 1,
                last_status TEXT NOT NULL DEFAULT 'Never refreshed',
                last_refresh TEXT,
                last_error TEXT,
                channel_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                stable_key TEXT NOT NULL,
                tvg_id TEXT,
                name TEXT NOT NULL,
                group_title TEXT,
                logo TEXT,
                stream_url TEXT NOT NULL,
                selected INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER NOT NULL DEFAULT 0,
                channel_number INTEGER,
                is_active INTEGER NOT NULL DEFAULT 1,
                first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source_id, stable_key)
            );

            CREATE INDEX IF NOT EXISTS idx_channels_source ON channels(source_id);
            CREATE INDEX IF NOT EXISTS idx_channels_selected ON channels(selected, is_active);
            CREATE INDEX IF NOT EXISTS idx_channels_tvg ON channels(tvg_id);
            CREATE INDEX IF NOT EXISTS idx_channels_sort ON channels(selected, sort_order);

            CREATE TABLE IF NOT EXISTS lineup_groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                sort_order INTEGER NOT NULL DEFAULT 0,
                number_start INTEGER NOT NULL DEFAULT 1,
                number_increment INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS refresh_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER REFERENCES sources(id) ON DELETE SET NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                status TEXT NOT NULL,
                message TEXT,
                peak_rss_kb INTEGER
            );

            CREATE TABLE IF NOT EXISTS epg_channels (
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                tvg_id TEXT NOT NULL,
                display_name TEXT,
                PRIMARY KEY(source_id, tvg_id)
            );
            CREATE INDEX IF NOT EXISTS idx_epg_tvg ON epg_channels(tvg_id);
            CREATE INDEX IF NOT EXISTS idx_epg_name ON epg_channels(display_name);

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS source_fingerprints (
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                feed TEXT NOT NULL CHECK(feed IN ('m3u','xml')),
                locator_hash TEXT NOT NULL,
                digest TEXT NOT NULL,
                cache_stat TEXT NOT NULL,
                item_count INTEGER NOT NULL,
                etag TEXT,
                last_modified TEXT,
                PRIMARY KEY(source_id, feed)
            );

            CREATE TABLE IF NOT EXISTS output_fingerprints (
                artifact TEXT PRIMARY KEY CHECK(artifact IN ('m3u','xml')),
                input_digest TEXT NOT NULL,
                output_stat TEXT NOT NULL,
                channel_count INTEGER NOT NULL,
                programme_count INTEGER NOT NULL DEFAULT 0
            );

            '''
        )

        # Additive migrations from v0.1/v0.2 databases.
        cols = {r[1] for r in conn.execute('PRAGMA table_info(channels)').fetchall()}
        for name, ddl in {
            'custom_name': 'TEXT',
            'custom_group': 'TEXT',
            'custom_tvg_id': 'TEXT',
            'custom_logo': 'TEXT',
        }.items():
            if name not in cols:
                conn.execute(f'ALTER TABLE channels ADD COLUMN {name} {ddl}')

        source_cols = {r[1] for r in conn.execute('PRAGMA table_info(sources)').fetchall()}
        if 'selection_mode' not in source_cols:
            conn.execute("ALTER TABLE sources ADD COLUMN selection_mode TEXT NOT NULL DEFAULT 'manual' CHECK(selection_mode IN ('manual', 'all'))")

        for name, ddl in {
            'last_m3u_state': 'TEXT',
            'last_xml_state': 'TEXT',
            'last_downloaded_bytes': 'INTEGER',
        }.items():
            if name not in source_cols:
                conn.execute(f'ALTER TABLE sources ADD COLUMN {name} {ddl}')

        log_cols = {r[1] for r in conn.execute('PRAGMA table_info(refresh_log)').fetchall()}
        for name, ddl in {
            'peak_rss_kb': 'INTEGER',
            'm3u_state': 'TEXT',
            'xml_state': 'TEXT',
            'feeds_skipped': 'INTEGER',
            'downloaded_bytes': 'INTEGER',
        }.items():
            if name not in log_cols:
                conn.execute(f'ALTER TABLE refresh_log ADD COLUMN {name} {ddl}')

        conn.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES('resource_profile','low-memory')")
        conn.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES('history_limit','10')")


def sync_include_all(conn: sqlite3.Connection, source_id: int) -> tuple[int, int]:
    """Include active channels at the end of their source's existing lineup block.

    The caller owns the write transaction. Inactive selected channels keep their
    positions and reserve their numbers so they can return without colliding.
    Existing relative ordering, custom numbers below the insertion point, and
    gaps are preserved. A source without any selected channels starts at the end.
    """
    included = conn.execute(
        'SELECT COUNT(*) FROM channels WHERE source_id=? AND selected=0 AND is_active=1',
        (source_id,),
    ).fetchone()[0]
    if included:
        # Re-select previously numbered channels in place rather than treating
        # a temporary manual exclusion as a brand-new channel.
        restored = conn.execute(
            """UPDATE channels SET selected=1
               WHERE source_id=? AND selected=0 AND is_active=1 AND channel_number IS NOT NULL""",
            (source_id,),
        ).rowcount
    else:
        restored = 0
    pending_count = included - restored
    if pending_count:
        anchor = conn.execute(
            """SELECT sort_order,id FROM channels WHERE source_id=? AND selected=1
               ORDER BY sort_order DESC,id DESC LIMIT 1""",
            (source_id,),
        ).fetchone()
        if anchor:
            order = anchor['sort_order']
            # A manual reorder can leave tied sort orders. Move the rows after
            # the anchor in (sort_order, id) order, making room even for ties.
            conn.execute(
                """UPDATE channels
                   SET sort_order=sort_order+?+CASE WHEN sort_order=? THEN 10 ELSE 0 END
                   WHERE (sort_order>? OR (sort_order=? AND id>?))
                     AND NOT (source_id=? AND selected=0 AND is_active=1)""",
                (pending_count*10, order, order, order, anchor['id'], source_id),
            )
        else:
            order = conn.execute(
                '''SELECT COALESCE(MAX(sort_order),0) FROM channels
                   WHERE NOT (source_id=? AND selected=0 AND is_active=1)''',
                (source_id,),
            ).fetchone()[0]

        # Materialize only IDs and row positions in SQLite (disk-backed temp
        # storage); never load the full playlist or metadata into Python.
        conn.execute(
            """WITH pending AS MATERIALIZED (
                   SELECT id, ROW_NUMBER() OVER (ORDER BY sort_order,id) AS pos
                   FROM channels WHERE source_id=? AND selected=0 AND is_active=1
               )
               UPDATE channels SET selected=1,
                   sort_order=?+10*(SELECT pos FROM pending WHERE pending.id=channels.id)
               WHERE id IN (SELECT id FROM pending)""",
            (source_id, order),
        )

    numbered = conn.execute(
        """SELECT COUNT(*) FROM channels
           WHERE source_id=? AND selected=1 AND is_active=1 AND channel_number IS NULL""",
        (source_id,),
    ).fetchone()[0]
    if numbered:
        last_number = conn.execute(
            'SELECT MAX(channel_number) FROM channels WHERE source_id=? AND selected=1',
            (source_id,),
        ).fetchone()[0]
        if last_number is None:
            last_number = conn.execute('SELECT COALESCE(MAX(channel_number),0) FROM channels').fetchone()[0]
        last_number = max(0, last_number)

        # Reserve the new consecutive numbers by shifting all assignments at
        # or above the insertion point, including inactive/disabled channels.
        conn.execute(
            'UPDATE channels SET channel_number=channel_number+? WHERE channel_number>?',
            (numbered, last_number),
        )
        conn.execute(
            """WITH pending AS MATERIALIZED (
                   SELECT id, ROW_NUMBER() OVER (ORDER BY sort_order,id) AS pos
                   FROM channels
                   WHERE source_id=? AND selected=1 AND is_active=1 AND channel_number IS NULL
               )
               UPDATE channels SET channel_number=?+(SELECT pos FROM pending WHERE pending.id=channels.id)
               WHERE id IN (SELECT id FROM pending)""",
            (source_id, last_number),
        )
    return included, numbered


def get_setting(key: str, default: str) -> str:
    with connect() as conn:
        row = conn.execute('SELECT value FROM app_settings WHERE key=?', (key,)).fetchone()
        return row['value'] if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            'INSERT INTO app_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
            (key, value),
        )


def rows_to_dicts(rows: Iterable[sqlite3.Row]) -> list[dict]:
    return [dict(r) for r in rows]
