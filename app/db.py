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

        # Record source-file order separately from the user's master sort order.
        # Existing smart-refresh fingerprints predate this data: reprocess each
        # playlist once after upgrade, but retain the independent XMLTV cache.
        if 'provider_order' not in cols:
            conn.execute('ALTER TABLE channels ADD COLUMN provider_order INTEGER')
            conn.execute("DELETE FROM source_fingerprints WHERE feed='m3u'")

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


def source_block_anchor(conn: sqlite3.Connection, source_id: int) -> tuple[int, int]:
    """Keep an existing source at its first selected position, or append a new block."""
    row = conn.execute(
        """SELECT sort_order,id FROM channels WHERE source_id=? AND selected=1 AND is_active=1
           ORDER BY sort_order,id LIMIT 1""", (source_id,),
    ).fetchone()
    if row:
        return row['sort_order'], row['id']
    order = conn.execute('SELECT COALESCE(MAX(sort_order),0) FROM channels WHERE selected=1').fetchone()[0]
    return order + 10, 0


def sync_include_all(conn: sqlite3.Connection, source_id: int,
                     anchor: tuple[int, int] | None = None) -> tuple[int, int]:
    """Replace a source's visible block in provider order; compact master numbers.

    Other sources keep their relative order and selections, even if some are
    temporarily inactive. Only visible selected channels consume channel
    numbers. Provider ordinals are stored independently of master positions.
    The caller owns the write transaction; unchanged lineups do not update rows.
    """
    anchor = anchor if anchor is not None else source_block_anchor(conn, source_id)
    included, numbered = conn.execute(
        """SELECT COUNT(CASE WHEN selected=0 THEN 1 END),
                  COUNT(CASE WHEN channel_number IS NULL THEN 1 END)
           FROM channels WHERE source_id=? AND is_active=1""", (source_id,),
    ).fetchone()

    # Place every active member of this source at the same block key, ordered
    # by the latest M3U sequence. Retain the existing ordering of every other
    # selected row. Inactive Manual/disabled rows may retain sort positions but are
    # excluded from the running visible channel count. For pre-migration
    # catalogs, use stored master order until the next successful M3U refresh.
    conn.execute(
        """WITH ordered AS MATERIALIZED (
               SELECT c.id,
                      CASE WHEN c.source_id=:sid THEN :anchor_order ELSE c.sort_order END AS block_order,
                      CASE WHEN c.source_id=:sid THEN :anchor_id ELSE c.id END AS block_id,
                      CASE WHEN c.source_id=:sid THEN COALESCE(c.provider_order,c.sort_order) ELSE 0 END AS provider_pos,
                      CASE WHEN c.source_id=:sid THEN c.sort_order ELSE 0 END AS old_pos,
                      CASE WHEN c.is_active=1 AND s.enabled=1 THEN 1 ELSE 0 END AS visible
               FROM channels c JOIN sources s ON s.id=c.source_id
               WHERE (c.source_id=:sid AND c.is_active=1)
                  OR (c.source_id<>:sid AND c.selected=1 AND (c.is_active=1 OR s.selection_mode='manual'))
           ), ranked AS MATERIALIZED (
               SELECT id,visible,
                      ROW_NUMBER() OVER lineup AS pos,
                      SUM(visible) OVER lineup AS number
               FROM ordered
               WINDOW lineup AS (
                   ORDER BY block_order,block_id,provider_pos,old_pos,id
                   ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
               )
           )
           UPDATE channels
           SET selected=1,sort_order=ranked.pos*10,
               channel_number=CASE WHEN ranked.visible=1 THEN ranked.number ELSE channels.channel_number END
           FROM ranked WHERE channels.id=ranked.id
             AND (channels.selected<>1 OR channels.sort_order<>ranked.pos*10
                  OR (ranked.visible=1 AND channels.channel_number IS NOT ranked.number))""",
        {'sid':source_id, 'anchor_order':anchor[0], 'anchor_id':anchor[1]},
    )
    # Inactive synced channels retain metadata and identity, but do not reserve
    # numbers. If they return, the provider determines their new position.
    conn.execute(
        """UPDATE channels SET channel_number=NULL
           WHERE source_id=? AND is_active=0 AND channel_number IS NOT NULL""", (source_id,),
    )
    return included, numbered


def renumber_visible_master(conn: sqlite3.Connection) -> None:
    """Compact visible master numbers without changing any selected row's order."""
    conn.execute(
        """WITH ranked AS MATERIALIZED (
               SELECT c.id,ROW_NUMBER() OVER (ORDER BY c.sort_order,c.id) AS number
               FROM channels c JOIN sources s ON s.id=c.source_id
               WHERE c.selected=1 AND c.is_active=1 AND s.enabled=1
           )
           UPDATE channels SET channel_number=ranked.number FROM ranked
           WHERE channels.id=ranked.id AND channels.channel_number IS NOT ranked.number"""
    )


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
