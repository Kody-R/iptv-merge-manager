"""Offline integration tests for v0.5.5 provider-order sync behavior and disk-backed outputs."""
from __future__ import annotations

import asyncio
import gzip
import importlib
from pathlib import Path

import pytest
from lxml import etree


def playlist(channels: list[str]) -> str:
    text = '#EXTM3U\n'
    for channel in channels:
        text += (f'#EXTINF:-1 tvg-id="{channel}" tvg-name="{channel}" '
                 f'group-title="Sports",{channel}\nhttps://example.test/{channel}.m3u8\n')
    return text


def guide(channels: list[str]) -> str:
    return ('<?xml version="1.0"?><tv>'
            + ''.join(f'<channel id="{c}"><display-name>{c}</display-name></channel>'
                      f'<programme channel="{c}" start="20261116000000 +0000" stop="20261116003000 +0000">'
                      f'<title>{c} show</title></programme>' for c in channels)
            + '</tv>')


@pytest.fixture
def installed(tmp_path: Path, monkeypatch):
    monkeypatch.setenv('IPTVMM_DATA_DIR', str(tmp_path/'data'))
    monkeypatch.setenv('IPTVMM_OUTPUT_DIR', str(tmp_path/'output'))
    from app import db, iptv
    importlib.reload(db)
    importlib.reload(iptv)
    db.init_db()
    return db, iptv, tmp_path


def create_source(db, folder, name: str, channels: list[str], mode='manual', xml=True):
    src = folder/f'{name}.m3u'
    src.write_text(playlist(channels))
    epg = folder/f'{name}.xml'
    epg.write_text(guide(channels))
    with db.connect() as c:
        sid = c.execute('''INSERT INTO sources(name,m3u_kind,m3u_value,xml_kind,xml_value,selection_mode)
                          VALUES(?,?,?,?,?,?)''', (name,'file',str(src),'file' if xml else None,str(epg) if xml else None,mode)).lastrowid
    return sid, src, epg


def get_channels(db, sid: int) -> dict[str, dict]:
    with db.connect() as c:
        return {r['tvg_id']: dict(r) for r in c.execute('SELECT * FROM channels WHERE source_id=?', (sid,))}


def test_dynamic_sync_outputs_and_returns(installed):
    db, iptv, td = installed
    mid, mp, me = create_source(db, td, 'manual', ['man1', 'man2'])
    sid, src, epg = create_source(db, td, 'dynamic', ['alpha', 'bravo', 'charlie'], mode='all')
    asyncio.run(iptv.refresh_source(mid))
    result = asyncio.run(iptv.refresh_source(sid))
    assert result['auto_included'] == 3
    assert result['auto_numbered'] == 3
    auto = get_channels(db, sid)
    assert [auto[c]['channel_number'] for c in ['alpha', 'bravo', 'charlie']] == [1,2,3]
    assert all(c['selected'] == 1 for c in auto.values())
    assert all(c['selected'] == 0 for c in get_channels(db, mid).values())
    with db.connect() as c:
        c.execute("UPDATE channels SET custom_name='Custom Alpha',channel_number=99 WHERE source_id=? AND tvg_id='alpha'", (sid,))
        c.execute("UPDATE channels SET selected=1,channel_number=11 WHERE source_id=? AND tvg_id='man1'", (mid,))
    src.write_text(playlist(['alpha','charlie','delta']))
    epg.write_text(guide(['alpha','charlie','delta']))
    result = asyncio.run(iptv.refresh_source(sid))
    assert result['new'] == 1 and result['removed'] == 1
    assert result['auto_numbered'] == 1
    auto = get_channels(db,sid)
    assert not auto['bravo']['is_active']
    assert auto['bravo']['channel_number'] is None
    assert auto['charlie']['channel_number'] == 3
    assert auto['alpha']['channel_number'] == 2
    assert auto['alpha']['custom_name'] == 'Custom Alpha'
    assert auto['delta']['selected'] == 1 and auto['delta']['channel_number'] == 4
    generated = iptv.generate_outputs()
    assert generated['m3u_channels'] == 4  # 3 dynamic + 1 curated
    master = (td/'output'/'master.m3u').read_text()
    assert 'Custom Alpha' in master and 'man1' in master
    assert get_channels(db,mid)['man1']['channel_number']==1
    assert 'bravo' not in master and 'man2' not in master
    xmlpath = td/'output'/'master.xml'
    xml = etree.parse(str(xmlpath))
    assert {e.get('id') for e in xml.getroot().findall('channel')} == {'alpha','charlie','delta','man1'}
    assert {e.get('channel') for e in xml.getroot().findall('programme')} == {'alpha','charlie','delta','man1'}
    assert gzip.decompress((td/'output'/'master.xml.gz').read_bytes()) == xmlpath.read_bytes()
    src.write_text(playlist(['alpha','bravo','charlie','delta']))
    epg.write_text(guide(['alpha','bravo','charlie','delta']))
    asyncio.run(iptv.refresh_source(sid))
    assert get_channels(db, sid)['bravo']['is_active'] == 1
    assert get_channels(db, sid)['bravo']['channel_number'] == 3


def test_manual_source_new_channel_remains_unselected(installed):
    db, iptv, td = installed
    sid, src, epg = create_source(db, td, 'manual', ['one','two'])
    asyncio.run(iptv.refresh_source(sid))
    src.write_text(playlist(['one','two','three']))
    epg.write_text(guide(['one','two','three']))
    asyncio.run(iptv.refresh_source(sid))
    assert not any(c['selected'] for c in get_channels(db,sid).values())
    assert iptv.generate_outputs()['m3u_channels'] == 0


def test_large_drop_rejected_last_known_good_preserved(installed):
    db, iptv, td = installed
    all_channels = [f'c{i:02}' for i in range(24)]
    sid, src, epg = create_source(db, td, 'dynamic', all_channels, mode='all')
    asyncio.run(iptv.refresh_source(sid))
    cached = (td/'data'/'cache'/f'source_{sid}.m3u').read_bytes()
    src.write_text(playlist(all_channels[:5]))
    epg.write_text(guide(all_channels[:5]))
    with pytest.raises(ValueError, match='sudden channel loss'):
        asyncio.run(iptv.refresh_source(sid))
    assert (td/'data'/'cache'/f'source_{sid}.m3u').read_bytes() == cached
    assert len([c for c in get_channels(db,sid).values() if c['is_active']]) == 24
    assert iptv.generate_outputs()['m3u_channels'] == 24


def test_migration_adds_manual_to_existing_sources(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setenv('IPTVMM_DATA_DIR', str(tmp_path/'data'))
    monkeypatch.setenv('IPTVMM_OUTPUT_DIR', str(tmp_path/'output'))
    (tmp_path/'data').mkdir()
    # A real pre-v0.5.1 SQLite sources table, without selection_mode.
    conn = sqlite3.connect(tmp_path/'data'/'iptv.db')
    conn.executescript("""CREATE TABLE sources (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
        m3u_kind TEXT NOT NULL CHECK(m3u_kind IN ('url','file')),
        m3u_value TEXT NOT NULL, xml_kind TEXT, xml_value TEXT,
        enabled INTEGER NOT NULL DEFAULT 1,
        last_status TEXT NOT NULL DEFAULT 'Never refreshed',
        last_refresh TEXT, last_error TEXT,
        channel_count INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
        INSERT INTO sources(name,m3u_kind,m3u_value)
        VALUES('legacy','url','https://example.test/list.m3u');""")
    conn.commit()
    conn.close()
    from app import db
    importlib.reload(db)
    db.init_db()
    db.init_db()  # idempotent
    with db.connect() as c:
        source = c.execute('SELECT selection_mode FROM sources WHERE id=1').fetchone()
        c.execute("INSERT INTO channels(source_id,stable_key,name,stream_url,selected,channel_number) VALUES(1,'tvg:old','Old','https://example.test/old',1,15)")
        channel = c.execute('SELECT selected,channel_number FROM channels WHERE source_id=1').fetchone()
    assert source['selection_mode'] == 'manual'
    assert (channel['selected'],channel['channel_number']) == (1,15)


def test_switching_mode_via_api_is_immediate(installed):
    """Exercise the actual HTTP route, scheduler lifecycle, and isolated workers."""
    from fastapi.testclient import TestClient
    db, iptv, td = installed
    sid, src, epg = create_source(db, td, 'changing', ['one', 'two'])
    asyncio.run(iptv.refresh_source(sid))
    assert not any(ch['selected'] for ch in get_channels(db, sid).values())

    from app import main
    importlib.reload(main)
    with TestClient(main.app) as client:
        result = client.patch(f'/api/sources/{sid}/selection-mode', json={'selection_mode':'all'})
        assert result.status_code == 200
        assert result.json()['output']['m3u_channels'] == 2
        assert sorted(ch['channel_number'] for ch in get_channels(db, sid).values()) == [1,2]
        assert all(ch['selected'] for ch in get_channels(db,sid).values())

        result = client.patch(f'/api/sources/{sid}/selection-mode', json={'selection_mode':'manual'})
        assert result.status_code == 200
        src.write_text(playlist(['one', 'two', 'three']))
        epg.write_text(guide(['one', 'two', 'three']))
        result = client.post(f'/api/sources/{sid}/refresh')
        assert result.status_code == 200
        assert result.json()['output']['m3u_channels'] == 2
    ch = get_channels(db,sid)
    assert ch['one']['selected'] and ch['two']['selected']
    assert ch['three']['selected'] == 0


def master_lineup(db, iptv, td):
    """Read the delivered M3U and cross-check each entry against SQLite order."""
    import re
    iptv.generate_outputs()
    lines = (td/'output'/'master.m3u').read_text().splitlines()
    actual = [(re.search(r'tvg-id="([^"]+)"', line)[1],
               int(re.search(r'tvg-chno="(\d+)"', line)[1]))
              for line in lines if line.startswith('#EXTINF:')]
    with db.connect() as conn:
        expected = [(r['tvg_id'], r['channel_number']) for r in conn.execute(
            """SELECT c.tvg_id,c.channel_number FROM channels c JOIN sources s ON s.id=c.source_id
               WHERE c.selected=1 AND c.is_active=1 AND s.enabled=1 ORDER BY c.sort_order,c.id""")]
    assert actual == expected
    return actual


def test_source_local_insert_41_plus_9_and_repeated_refresh(installed):
    db, iptv, td = installed
    a = [f'a{i}' for i in range(1, 42)]
    b = [f'b{i}' for i in range(1, 10)]
    sid_a, src_a, epg_a = create_source(db, td, 'A', a, mode='all')
    sid_b, src_b, epg_b = create_source(db, td, 'B', b, mode='all')
    asyncio.run(iptv.refresh_source(sid_a))
    asyncio.run(iptv.refresh_source(sid_b))
    assert master_lineup(db, iptv, td) == list(zip(a+b, range(1, 51)))
    before_b = get_channels(db, sid_b)
    with db.connect() as conn:
        conn.execute("UPDATE channels SET custom_name='Custom B',custom_group='Local' WHERE id=?", (before_b['b1']['id'],))
    a.append('a42')
    src_a.write_text(playlist(a))
    epg_a.write_text(guide(a))
    r = asyncio.run(iptv.refresh_source(sid_a))
    assert (r['new'], r['auto_included'], r['auto_numbered']) == (1, 1, 1)
    assert master_lineup(db, iptv, td) == list(zip(a+b, range(1, 52)))
    after_b = get_channels(db, sid_b)
    assert after_b['b1']['id'] == before_b['b1']['id']
    assert after_b['b1']['custom_name'] == 'Custom B'
    assert after_b['b1']['custom_group'] == 'Local'
    assert after_b['b1']['stream_url'] == before_b['b1']['stream_url']
    xml = etree.parse(str(td/'output'/'master.xml'))
    assert {e.get('id') for e in xml.getroot().findall('channel')} == set(a+b)
    assert gzip.decompress((td/'output'/'master.xml.gz').read_bytes()) == (td/'output'/'master.xml').read_bytes()
    both_before = [get_channels(db, sid) for sid in (sid_a, sid_b)]
    for sid in (sid_a, sid_b, sid_a):
        r = asyncio.run(iptv.refresh_source(sid))
        assert (r['new'], r['auto_included'], r['auto_numbered']) == (0, 0, 0)
    assert master_lineup(db, iptv, td) == list(zip(a+b, range(1, 52)))
    for sid, snapshot in zip((sid_a, sid_b), both_before):
        assert [(r['sort_order'], r['channel_number']) for r in get_channels(db, sid).values()] == [
            (r['sort_order'], r['channel_number']) for r in snapshot.values()]


def test_multiple_additions_middle_playlist_and_manual_tail(installed):
    db, iptv, td = installed
    a, sa, ea = create_source(db, td, 'A', ['a1','a2'], mode='all')
    b, sb, eb = create_source(db, td, 'B', ['b1','b2'], mode='all')
    c, sc, ec = create_source(db, td, 'C', ['c1','c2'], mode='manual')
    for sid in (a,b,c):
        asyncio.run(iptv.refresh_source(sid))
    with db.connect() as conn:
        conn.execute("UPDATE channels SET selected=1,channel_number=CASE tvg_id WHEN 'c1' THEN 5 ELSE 6 END WHERE source_id=?", (c,))
    # Multiple additions and reordering use the exact updated provider sequence.
    sb.write_text(playlist(['b3','b2','b4','b1']))
    eb.write_text(guide(['b1','b2','b3','b4']))
    assert asyncio.run(iptv.refresh_source(b))['auto_numbered'] == 2
    assert master_lineup(db, iptv, td) == list(zip(['a1','a2','b3','b2','b4','b1','c1','c2'],range(1,9)))
    sa.write_text(playlist(['a1','a2','a3','a4']))
    ea.write_text(guide(['a1','a2','a3','a4']))
    asyncio.run(iptv.refresh_source(a))
    assert master_lineup(db, iptv, td) == list(zip(['a1','a2','a3','a4','b3','b2','b4','b1','c1','c2'],range(1,11)))
    sc.write_text(playlist(['c1','c2','c3']))
    ec.write_text(guide(['c1','c2','c3']))
    asyncio.run(iptv.refresh_source(c))
    assert get_channels(db,c)['c3']['selected'] == 0
    assert get_channels(db,c)['c3']['channel_number'] is None


def test_removed_number_compacts_and_channel_can_return(installed):
    db, iptv, td = installed
    a, sa, ea = create_source(db, td, 'A', ['a1','a2'], mode='all')
    b, sb, eb = create_source(db, td, 'B', ['b1','b2'], mode='all')
    for sid in (a,b):
        asyncio.run(iptv.refresh_source(sid))
    sb.write_text(playlist(['b2']))
    eb.write_text(guide(['b2']))
    asyncio.run(iptv.refresh_source(b))
    assert get_channels(db,b)['b1']['channel_number'] is None
    sa.write_text(playlist(['a1','a2','a3']))
    ea.write_text(guide(['a1','a2','a3']))
    asyncio.run(iptv.refresh_source(a))
    assert master_lineup(db, iptv, td) == [('a1',1),('a2',2),('a3',3),('b2',4)]
    assert not get_channels(db,b)['b1']['is_active']
    assert get_channels(db,b)['b1']['channel_number'] is None
    before=[get_channels(db,sid) for sid in (a,b)]
    for sid in (b,a,b,a):
        assert asyncio.run(iptv.refresh_source(sid))['feeds_skipped']==2
    assert [get_channels(db,sid) for sid in (a,b)]==before
    sb.write_text(playlist(['b1','b2']))
    eb.write_text(guide(['b1','b2']))
    asyncio.run(iptv.refresh_source(b))
    assert master_lineup(db, iptv, td) == [('a1',1),('a2',2),('a3',3),('b1',4),('b2',5)]


def test_tied_sort_orders_and_custom_numbers_compact(installed):
    db, iptv, td = installed
    a, sa, ea = create_source(db, td, 'A', ['a1','a2'], mode='all')
    b, sb, eb = create_source(db, td, 'B', ['b1','b2'], mode='all')
    for sid in (a,b):
        asyncio.run(iptv.refresh_source(sid))
    with db.connect() as conn:
        conn.execute("UPDATE channels SET sort_order=20 WHERE tvg_id IN ('a2','b1')")
        conn.execute("UPDATE channels SET channel_number=CASE tvg_id WHEN 'a1' THEN 100 WHEN 'a2' THEN 110 WHEN 'b1' THEN 200 ELSE 210 END")
    sa.write_text(playlist(['a1','a2','a3']))
    ea.write_text(guide(['a1','a2','a3']))
    asyncio.run(iptv.refresh_source(a))
    assert master_lineup(db, iptv, td) == [('a1',1),('a2',2),('a3',3),('b1',4),('b2',5)]


def test_including_existing_manual_source_fills_its_block(installed):
    db, iptv, td = installed
    a, sa, ea = create_source(db, td, 'A', ['a1','a2','a3'], mode='manual')
    b, sb, eb = create_source(db, td, 'B', ['b1','b2'], mode='all')
    asyncio.run(iptv.refresh_source(a))
    with db.connect() as conn:
        conn.execute("UPDATE channels SET selected=1,channel_number=1 WHERE tvg_id='a1'")
    asyncio.run(iptv.refresh_source(b))
    assert master_lineup(db, iptv, td) == [('a1',1),('b1',2),('b2',3)]
    with db.connect() as conn:
        conn.execute("UPDATE sources SET selection_mode='all' WHERE id=?", (a,))
        assert db.sync_include_all(conn,a) == (2,2)
    assert master_lineup(db, iptv, td) == [('a1',1),('a2',2),('a3',3),('b1',4),('b2',5)]


def test_worker_refresh_and_generate_with_persistent_database(installed):
    import json
    import subprocess
    import sys
    db, iptv, td = installed
    a, sa, ea = create_source(db, td, 'WorkerA', ['a1','a2'], mode='all')
    b, sb, eb = create_source(db, td, 'WorkerB', ['b1','b2'], mode='all')

    def worker(*args):
        output = subprocess.run([sys.executable, '-m', 'app.worker', *map(str,args)],
                                cwd=Path(__file__).resolve().parents[1], check=True,
                                capture_output=True, text=True)
        return json.loads(output.stdout)['result']

    worker('refresh',a)
    worker('refresh',b)
    assert worker('generate')['m3u_channels'] == 4
    sa.write_text(playlist(['a1','a2','a3']))
    ea.write_text(guide(['a1','a2','a3']))
    assert worker('refresh',a)['auto_numbered'] == 1
    assert worker('generate')['m3u_channels'] == 5
    actual = [(r['tvg_id'],r['channel_number']) for r in sorted(
        [*get_channels(db,a).values(),*get_channels(db,b).values()], key=lambda r:(r['sort_order'],r['id']))]
    assert actual == [('a1',1),('a2',2),('a3',3),('b1',4),('b2',5)]
    master=(td/'output'/'master.m3u').read_text()
    assert master.index('tvg-id="a3"') < master.index('tvg-id="b1"')
    assert 'tvg-id="a3" tvg-name="a3" group-title="Sports" tvg-chno="3"' in master
    assert 'tvg-id="b1" tvg-name="b1" group-title="Sports" tvg-chno="4"' in master


def test_provider_middle_insertion_41_plus_9_and_ignored_provider_numbers(installed):
    db, iptv, td = installed
    a_names=[f'a{i}' for i in range(1,42)]
    b_names=[f'b{i}' for i in range(1,10)]
    a, sa, ea=create_source(db,td,'A',a_names,mode='all')
    b, sb, eb=create_source(db,td,'B',b_names,mode='all')
    for sid in (a,b): asyncio.run(iptv.refresh_source(sid))
    original=get_channels(db,a)
    with db.connect() as c:
        c.execute("UPDATE channels SET custom_name='Custom 10',custom_logo='https://example.test/logo',custom_tvg_id='custom-a10' WHERE id=?", (original['a10']['id'],))
    a_names.insert(9,'new')
    raw=playlist(a_names)
    # Provider chno values intentionally unrelated to sequential master.
    lines=raw.splitlines()
    provider_no=100
    for i,line in enumerate(lines):
        if line.startswith('#EXTINF'):
            lines[i]=line.replace('#EXTINF:-1 ',f'#EXTINF:-1 tvg-chno="{provider_no}" ',1)
            provider_no+=5
    sa.write_text('\n'.join(lines)+'\n')
    asyncio.run(iptv.refresh_source(a))
    # Master TVG-ID is overridden for one row, so read actual source ID and
    # emitted number separately in the lineup to verify all channels.
    with db.connect() as c:
        active=[(r['tvg_id'],r['channel_number']) for r in c.execute(
            """SELECT c.tvg_id,c.channel_number FROM channels c JOIN sources s ON s.id=c.source_id
               WHERE c.selected=1 AND c.is_active=1 AND s.enabled=1 ORDER BY c.sort_order,c.id""")]
    assert active==list(zip(a_names+b_names,range(1,52)))
    updated=get_channels(db,a)
    assert updated['a10']['id']==original['a10']['id']
    assert updated['a10']['custom_name']=='Custom 10'
    assert updated['a10']['custom_logo']=='https://example.test/logo'
    assert updated['a10']['custom_tvg_id']=='custom-a10'
    iptv.generate_outputs(smart=True)
    master=(td/'output'/'master.m3u').read_text()
    assert 'tvg-id="new" tvg-name="new" group-title="Sports" tvg-chno="10"' in master
    assert 'tvg-id="b1" tvg-name="b1" group-title="Sports" tvg-chno="43"' in master
    assert 'tvg-chno="100"' not in master


def test_pure_provider_reorder_only_updates_m3u(installed):
    db, iptv, td=installed
    a, sa, ea=create_source(db,td,'A',['a1','a2','a3'],mode='all')
    b, sb, eb=create_source(db,td,'B',['b1','b2'],mode='all')
    for sid in (a,b): asyncio.run(iptv.refresh_source(sid))
    first=iptv.generate_outputs(smart=True)
    xml_stamp=(td/'output'/'master.xml').stat().st_mtime_ns
    original=get_channels(db,a)
    sa.write_text(playlist(['a3','a1','a2']))
    r=asyncio.run(iptv.refresh_source(a))
    assert r['m3u_state']=='updated' and r['xml_state']=='unchanged'
    assert r['new']==r['removed']==r['changed']==0
    assert r['provider_positions_changed']==3
    result=iptv.generate_outputs(smart=True)
    assert (result['m3u_state'],result['xml_state'])==('regenerated','skipped')
    assert (td/'output'/'master.xml').stat().st_mtime_ns==xml_stamp
    assert master_lineup(db,iptv,td)==[('a3',1),('a1',2),('a2',3),('b1',4),('b2',5)]
    assert {k:v['id'] for k,v in get_channels(db,a).items()}=={k:v['id'] for k,v in original.items()}
    # Repeated successful smart refresh must be idempotent.
    r=asyncio.run(iptv.refresh_source(a))
    assert r['feeds_skipped']==2
    assert iptv.generate_outputs(smart=True)['m3u_state']=='skipped'


def test_v054_fingerprint_migration_refreshes_provider_order_once(installed):
    db, iptv, td=installed
    a, sa, ea=create_source(db,td,'A',['a3','a1','a2'],mode='all')
    b, sb, eb=create_source(db,td,'B',['b1','b2'],mode='all')
    for sid in (a,b): asyncio.run(iptv.refresh_source(sid))
    # Simulate the pre-v0.5.5 layout and existing trusted v0.5.4 feed hashes.
    with db.connect() as c:
        c.execute('ALTER TABLE channels DROP COLUMN provider_order')
        c.execute("UPDATE channels SET sort_order=CASE tvg_id WHEN 'a1' THEN 10 WHEN 'a2' THEN 20 WHEN 'b1' THEN 30 WHEN 'b2' THEN 40 ELSE 50 END")
        c.execute("UPDATE channels SET channel_number=sort_order/10")
        assert c.execute('SELECT COUNT(*) FROM source_fingerprints').fetchone()[0]==4
    db.init_db(); db.init_db()
    with db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM source_fingerprints WHERE feed='m3u'").fetchone()[0]==0
        assert c.execute("SELECT COUNT(*) FROM source_fingerprints WHERE feed='xml'").fetchone()[0]==2
    r=asyncio.run(iptv.refresh_source(a))
    assert (r['m3u_state'],r['xml_state'])==('updated','unchanged')
    assert master_lineup(db,iptv,td)==[('a3',1),('a1',2),('a2',3),('b1',4),('b2',5)]
    r=asyncio.run(iptv.refresh_source(a))
    assert r['feeds_skipped']==2


def test_manual_order_only_used_when_switching_to_include_all(installed):
    db, iptv, td=installed
    a, sa, ea=create_source(db,td,'A',['a1','a2','a3'],mode='manual')
    b, sb, eb=create_source(db,td,'B',['b1','b2'],mode='all')
    asyncio.run(iptv.refresh_source(a))
    with db.connect() as c:
        c.execute("UPDATE channels SET selected=1,sort_order=CASE tvg_id WHEN 'a2' THEN 10 ELSE 20 END WHERE tvg_id IN ('a1','a2')")
    asyncio.run(iptv.refresh_source(b))
    assert master_lineup(db,iptv,td)==[('a2',1),('a1',2),('b1',3),('b2',4)]
    sa.write_text(playlist(['a3','a1','a2']))
    asyncio.run(iptv.refresh_source(a))
    assert master_lineup(db,iptv,td)==[('a2',1),('a1',2),('b1',3),('b2',4)]
    with db.connect() as c:
        c.execute("UPDATE sources SET selection_mode='all' WHERE id=?",(a,))
        db.sync_include_all(c,a)
    assert master_lineup(db,iptv,td)==[('a3',1),('a1',2),('a2',3),('b1',4),('b2',5)]


def test_manual_selected_channel_disappears_and_returns_with_auto_lineup(installed):
    db,iptv,td=installed
    a,sa,ea=create_source(db,td,'A',['a1','a2'],mode='all')
    b,sb,eb=create_source(db,td,'B',['b1','b2'],mode='manual')
    asyncio.run(iptv.refresh_source(a)); asyncio.run(iptv.refresh_source(b))
    with db.connect() as c:
        c.execute("UPDATE channels SET selected=1,channel_number=CASE tvg_id WHEN 'b1' THEN 3 ELSE 4 END WHERE source_id=?",(b,))
    sb.write_text(playlist(['b2']))
    asyncio.run(iptv.refresh_source(b))
    assert master_lineup(db,iptv,td)==[('a1',1),('a2',2),('b2',3)]
    sa.write_text(playlist(['a1','new','a2']))
    asyncio.run(iptv.refresh_source(a))
    assert master_lineup(db,iptv,td)==[('a1',1),('new',2),('a2',3),('b2',4)]
    sb.write_text(playlist(['b2','b1']))
    asyncio.run(iptv.refresh_source(b))
    assert master_lineup(db,iptv,td)==[('a1',1),('new',2),('a2',3),('b1',4),('b2',5)]


def test_full_block_replacement_uses_original_anchor(installed):
    db,iptv,td=installed
    a,sa,ea=create_source(db,td,'A',['a1','a2'],mode='all')
    b,sb,eb=create_source(db,td,'B',['b1','b2'],mode='all')
    c,sc,ec=create_source(db,td,'C',['c1','c2'],mode='all')
    for sid in (a,b,c): asyncio.run(iptv.refresh_source(sid))
    sb.write_text(playlist(['replacement2','replacement1']))
    eb.write_text(guide(['replacement2','replacement1']))
    r=asyncio.run(iptv.refresh_source(b))
    assert (r['new'],r['removed'])==(2,2)
    assert master_lineup(db,iptv,td)==[('a1',1),('a2',2),('replacement2',3),('replacement1',4),('c1',5),('c2',6)]
