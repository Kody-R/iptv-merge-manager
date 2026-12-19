"""Verify that the Core app ignores legacy playback settings without losing data."""
from __future__ import annotations

import gzip
import importlib
import io
import sqlite3
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from lxml import etree


ROOT = Path(__file__).resolve().parents[1]


def test_no_playback_modules():
    for path in (
        'app/hls_proxy.py', 'app/stabilizer.py', 'app/playback.py',
        'tests/test_hls_proxy.py', 'tests/test_stabilizer.py',
    ):
        assert not (ROOT / path).exists(), f'Retired file must be deleted: {path}'
    docker = (ROOT / 'Dockerfile').read_text().lower()
    assert 'ffmpeg' not in docker

    # Catch stale imports, route strings, playback tokens, or UI controls in
    # production source. M3U8 providers are still valid and are not prohibited.
    forbidden = ('hls_proxy', 'stabilizer_mode', '/hls/channel/',
                 '/stabilized/channel/', '__IPTVMM_BASE__', 'ffmpeg')
    for p in (ROOT / 'app').rglob('*'):
        if p.suffix in ('.py', '.html', '.js', '.css'):
            contents = p.read_text().lower()
            for token in forbidden:
                assert token.lower() not in contents, f'{p}: retired token {token}'


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setenv('IPTVMM_DATA_DIR', str(tmp_path / 'data'))
    monkeypatch.setenv('IPTVMM_OUTPUT_DIR', str(tmp_path / 'output'))
    from app import db, iptv, main
    importlib.reload(db)
    importlib.reload(iptv)
    importlib.reload(main)
    db.init_db()
    return db, iptv, main, tmp_path


def test_fresh_startup_core_routes_and_outputs(core):
    db, iptv, main, td = core
    with TestClient(main.app) as client:
        health = client.get('/health')
        assert health.status_code == 200
        assert health.json() == {'status': 'ok', 'version': '0.5.4'}
        dashboard = client.get('/')
        assert dashboard.status_code == 200
        assert 'v0.5.4 Core' in dashboard.text
        status = client.get('/api/status').json()
        assert status['source_count'] == 0
        assert status['selected_channels'] == 0
        assert main.scheduler.get_job('refresh-all') is not None
        assert client.get('/output/master.m3u').text.strip() == '#EXTM3U'
        xml = client.get('/output/master.xml').content
        assert etree.fromstring(xml).tag == 'tv'
        assert gzip.decompress(client.get('/output/master.xml.gz').content) == xml
        for route in ('/hls/channel/1/index.m3u8', '/stabilized/channel/1/index.m3u8'):
            assert client.get(route).status_code == 404
        paths = [r.path for r in main.app.routes]
        assert not any('/hls/' in p or '/stabilized/' in p for p in paths)


@pytest.fixture
def legacy(core):
    """Create a representative pre-Core database carrying retired columns."""
    db, iptv, main, td = core
    m3u = td / 'data' / 'uploads' / 'legacy.m3u'
    m3u.write_text('#EXTM3U\n#EXTINF:-1 tvg-id="test",Test\nhttps://example.test/live.m3u8\n')
    with db.connect() as c:
        # Mimic old schema: older releases had playback settings but did not
        # have the v0.5.1 per-source selection mode.
        c.execute('ALTER TABLE sources DROP COLUMN selection_mode')
        for table in ('sources', 'channels'):
            c.execute(f"ALTER TABLE {table} ADD COLUMN hls_mode TEXT DEFAULT 'protected'")
            c.execute(f"ALTER TABLE {table} ADD COLUMN hls_max_height INTEGER DEFAULT 720")
            c.execute(f"ALTER TABLE {table} ADD COLUMN stabilizer_mode TEXT DEFAULT 'remux'")
        c.execute('ALTER TABLE channels ADD COLUMN hls_proxy_enabled INTEGER NOT NULL DEFAULT 1')
        sid = c.execute(
            """INSERT INTO sources(name,m3u_kind,m3u_value,enabled,hls_mode,stabilizer_mode)
               VALUES('Legacy','file',?,1,'protected','remux')""", (str(m3u),)
        ).lastrowid
        cid = c.execute(
            """INSERT INTO channels(source_id,stable_key,tvg_id,stream_url,name,selected,is_active,
                 sort_order,channel_number,custom_name,custom_group,hls_mode,hls_max_height,
                 hls_proxy_enabled,stabilizer_mode)
               VALUES(?,'tvg:test','test','https://example.test/live.m3u8','Test',1,1,
                      10,15,'Custom Test','Favorites','fixed',480,1,'transcode')""", (sid,)
        ).lastrowid
        c.execute("INSERT INTO app_settings(key,value) VALUES('hls_proxy_default_mode','protected')")
        c.execute("INSERT INTO app_settings(key,value) VALUES('stabilizer_default_mode','remux')")
    # Simulate a stale output left by an earlier playback-enabled release.
    (td/'output'/'master.m3u').write_text(
        '#EXTM3U\n#EXTINF:-1,Test\n__IPTVMM_BASE__/stabilized/channel/1/index.m3u8\n'
    )
    return db, iptv, main, td, sid, cid, m3u


def test_generator_uses_stored_stream_url_even_with_legacy_columns(legacy):
    db, iptv, main, td, sid, cid, m3u = legacy
    with TestClient(main.app) as client:
        # Startup reindexes the database and replaces historical proxied output.
        out = client.get('/output/master.m3u').text
        assert 'https://example.test/live.m3u8' in out
        assert 'Custom Test' in out
        assert 'tvg-chno="15"' in out
        assert '/stabilized/channel/' not in out
        assert '/hls/channel/' not in out
        assert '__IPTVMM_BASE__' not in out

        # Idempotent additive migrations must not erase historical columns,
        # old settings, identifiers, metadata, or user numbering.
        db.init_db()
        db.init_db()
        with db.connect() as c:
            assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            source = c.execute('SELECT * FROM sources WHERE id=?', (sid,)).fetchone()
            channel = c.execute('SELECT * FROM channels WHERE id=?', (cid,)).fetchone()
            assert (source['selection_mode'], source['hls_mode'], source['stabilizer_mode']) == (
                'manual', 'protected', 'remux')
            assert (channel['hls_mode'], channel['hls_max_height'], channel['hls_proxy_enabled'],
                    channel['stabilizer_mode']) == ('fixed', 480, 1, 'transcode')
            assert (channel['selected'], channel['channel_number'], channel['custom_group']) == (
                1, 15, 'Favorites')
            for key, value in [('hls_proxy_default_mode','protected'),
                               ('stabilizer_default_mode','remux')]:
                assert c.execute('SELECT value FROM app_settings WHERE key=?', (key,)).fetchone()[0] == value

        # Refreshing the upgraded source still works, including the v0.5.2
        # Include All policy; retired flags are not consulted for new output.
        assert client.patch(f'/api/sources/{sid}/selection-mode', json={'selection_mode':'all'}).status_code == 200
        with m3u.open('a') as f:
            f.write('#EXTINF:-1 tvg-id="new",New\nhttps://example.test/new.m3u8\n')
        response = client.post(f'/api/sources/{sid}/refresh')
        assert response.status_code == 200
        assert response.json()['output']['m3u_channels'] == 2
        with db.connect() as c:
            rows = c.execute('SELECT tvg_id,channel_number FROM channels WHERE source_id=? ORDER BY sort_order,id', (sid,)).fetchall()
            assert [tuple(r) for r in rows] == [('test',15),('new',16)]
        out = client.get('/output/master.m3u').text
        assert 'https://example.test/live.m3u8' in out
        assert 'https://example.test/new.m3u8' in out
        assert '__IPTVMM_BASE__' not in out


def test_legacy_database_backup_restore_preserves_metadata(legacy):
    db, iptv, main, td, sid, cid, m3u = legacy
    with TestClient(main.app) as client:
        assert client.post(f'/api/sources/{sid}/refresh').status_code == 200
        with db.connect() as c:
            assert c.execute('SELECT COUNT(*) FROM source_fingerprints').fetchone()[0] == 1
        response = client.get('/api/backup')
        assert response.status_code == 200
        backup = response.content
        with zipfile.ZipFile(io.BytesIO(backup)) as archive:
            assert archive.testzip() is None
            assert 'data/iptv.db' in archive.namelist()
            assert 'data/uploads/legacy.m3u' in archive.namelist()
            snapshot = td/'snapshot.db'
            snapshot.write_bytes(archive.read('data/iptv.db'))
        with sqlite3.connect(snapshot) as c:
            assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert c.execute('SELECT custom_name,channel_number,hls_mode FROM channels WHERE id=?', (cid,)).fetchone() == (
                'Custom Test',15,'fixed')

        with db.connect() as c:
            c.execute("UPDATE channels SET custom_name='Changed',channel_number=999 WHERE id=?", (cid,))
        restore = client.post('/api/restore', files={'file': ('backup.zip', backup, 'application/zip')})
        assert restore.status_code == 200, restore.text
        assert restore.json()['ok'] is True
        with db.connect() as c:
            assert tuple(c.execute('SELECT custom_name,channel_number,hls_mode FROM channels WHERE id=?', (cid,)).fetchone()) == (
                'Custom Test',15,'fixed')
            assert c.execute('SELECT selection_mode FROM sources WHERE id=?', (sid,)).fetchone()[0] == 'manual'
            assert c.execute('SELECT COUNT(*) FROM source_fingerprints').fetchone()[0] == 0
        assert 'Custom Test' in client.get('/output/master.m3u').text
        assert 'tvg-chno="15"' in client.get('/output/master.m3u').text
