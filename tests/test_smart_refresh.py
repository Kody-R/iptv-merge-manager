"""Smart refresh, independent output invalidation, conditional GET and recovery."""
from __future__ import annotations

import asyncio
import gzip
import importlib
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from test_auto_sync import playlist, guide, create_source, get_channels


@pytest.fixture
def installed(tmp_path, monkeypatch):
    monkeypatch.setenv('IPTVMM_DATA_DIR', str(tmp_path/'data'))
    monkeypatch.setenv('IPTVMM_OUTPUT_DIR', str(tmp_path/'output'))
    from app import db, iptv, fingerprints
    importlib.reload(db)
    importlib.reload(fingerprints)
    importlib.reload(iptv)
    db.init_db()
    return db, iptv, fingerprints, tmp_path


def refresh(iptv, sid, force=False):
    return asyncio.run(iptv.refresh_source(sid, force=force))


def output_stamps(td):
    return {p.name:p.stat().st_mtime_ns for p in (td/'output').glob('master.*')}


def must_not_run(*args, **kwargs):
    raise AssertionError('Unchanged feed or output should not be parsed/generated')


def test_identical_feeds_skip_both_parsers_and_all_outputs(installed, monkeypatch):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a','b'], mode='all')
    first = refresh(iptv,sid)
    assert (first['m3u_state'],first['xml_state']) == ('updated','updated')
    initial = iptv.generate_outputs(smart=True)
    assert initial['m3u_state'] == initial['xml_state'] == 'regenerated'
    stamps = output_stamps(td)
    cache_stamps = [fp.file_identity(p) for p in sorted(iptv.CACHE_DIR.glob('source_*'))]
    channels = get_channels(db,sid)
    with db.connect() as c:
        guide_rows = [tuple(r) for r in c.execute('SELECT * FROM epg_channels ORDER BY tvg_id')]
        saved = [tuple(r) for r in c.execute('SELECT * FROM source_fingerprints ORDER BY feed')]
    monkeypatch.setattr(iptv,'iter_m3u',must_not_run)
    monkeypatch.setattr(iptv,'count_xml_channels',must_not_run)
    monkeypatch.setattr(iptv,'_rebuild_epg_index',must_not_run)
    monkeypatch.setattr(iptv,'generate_master_m3u',must_not_run)
    monkeypatch.setattr(iptv,'generate_master_xml',must_not_run)
    second = refresh(iptv,sid)
    assert second['m3u_state'] == second['xml_state'] == 'unchanged'
    assert second['feeds_skipped'] == 2
    assert second['channel_count'] == 2
    assert second['epg_channels'] == 2
    assert second['new'] == second['changed'] == second['removed'] == 0
    result = iptv.generate_outputs(smart=True)
    assert result['m3u_state'] == result['xml_state'] == 'skipped'
    assert (result['m3u_channels'],result['xml_channels'],result['programmes']) == (2,2,2)
    assert stamps == output_stamps(td)
    assert cache_stamps == [fp.file_identity(p) for p in sorted(iptv.CACHE_DIR.glob('source_*'))]
    assert get_channels(db,sid) == channels
    with db.connect() as c:
        assert [tuple(r) for r in c.execute('SELECT * FROM epg_channels ORDER BY tvg_id')] == guide_rows
        assert [tuple(r) for r in c.execute('SELECT * FROM source_fingerprints ORDER BY feed')] == saved
        log = c.execute('SELECT * FROM refresh_log ORDER BY id DESC LIMIT 1').fetchone()
        assert log['feeds_skipped'] == 2 and log['status'] == 'ok'
        assert 'unchanged (skipped)' in log['message']


def test_guide_only_change_preserves_master_playlist(installed, monkeypatch):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a','b'], mode='all')
    refresh(iptv,sid)
    iptv.generate_outputs(smart=True)
    stamps = output_stamps(td)
    epg.write_text(guide(['a','b']).replace('a show','Fresh programme'))
    monkeypatch.setattr(iptv,'iter_m3u',must_not_run)
    monkeypatch.setattr(iptv,'generate_master_m3u',must_not_run)
    r = refresh(iptv,sid)
    assert (r['m3u_state'],r['xml_state']) == ('unchanged','updated')
    result = iptv.generate_outputs(smart=True)
    assert (result['m3u_state'],result['xml_state']) == ('skipped','regenerated')
    new = output_stamps(td)
    assert new['master.m3u'] == stamps['master.m3u']
    assert new['master.xml'] != stamps['master.xml']
    assert 'Fresh programme' in (td/'output'/'master.xml').read_text()
    assert gzip.decompress((td/'output'/'master.xml.gz').read_bytes()) == (td/'output'/'master.xml').read_bytes()


def test_m3u_url_only_change_skips_epg_and_master_xml(installed, monkeypatch):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a','b'], mode='all')
    refresh(iptv,sid); iptv.generate_outputs(smart=True)
    stamps = output_stamps(td)
    src.write_text(playlist(['a','b']).replace('/a.m3u8','/a-new.m3u8'))
    monkeypatch.setattr(iptv,'count_xml_channels',must_not_run)
    monkeypatch.setattr(iptv,'_rebuild_epg_index',must_not_run)
    monkeypatch.setattr(iptv,'generate_master_xml',must_not_run)
    r = refresh(iptv,sid)
    assert (r['m3u_state'],r['xml_state'],r['changed']) == ('updated','unchanged',1)
    result = iptv.generate_outputs(smart=True)
    assert (result['m3u_state'],result['xml_state']) == ('regenerated','skipped')
    assert output_stamps(td)['master.xml'] == stamps['master.xml']
    assert '/a-new.m3u8' in (td/'output'/'master.m3u').read_text()


def test_new_channel_existing_guide_and_source_local_insertion(installed):
    db, iptv, fp, td = installed
    a, sa, ea = create_source(db,td,'A',['a1','a2'], mode='all')
    b, sb, eb = create_source(db,td,'B',['b1','b2'], mode='all')
    ea.write_text(guide(['a1','a2','a3'])) # Provider already lists the new channel in the EPG.
    refresh(iptv,a); refresh(iptv,b); iptv.generate_outputs(smart=True)
    sa.write_text(playlist(['a1','a2','a3']))
    r = refresh(iptv,a)
    assert (r['m3u_state'],r['xml_state']) == ('updated','unchanged')
    assert refresh(iptv,b)['feeds_skipped'] == 2
    result = iptv.generate_outputs(smart=True)
    assert (result['m3u_state'],result['xml_state']) == ('regenerated','regenerated')
    assert get_channels(db,a)['a3']['channel_number'] == 3
    assert get_channels(db,b)['b1']['channel_number'] == 4
    assert get_channels(db,b)['b2']['channel_number'] == 5
    assert 'a3 show' in (td/'output'/'master.xml').read_text()


def test_gzip_metadata_changes_do_not_rebuild_guide(installed):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a'], mode='all')
    xml = guide(['a']).encode()
    epg.write_bytes(gzip.compress(xml,mtime=1))
    refresh(iptv,sid); iptv.generate_outputs(smart=True)
    stamps = output_stamps(td)
    epg.write_bytes(gzip.compress(xml,mtime=2))
    assert refresh(iptv,sid)['xml_state'] == 'unchanged'
    assert iptv.generate_outputs(smart=True)['xml_state'] == 'skipped'
    assert output_stamps(td) == stamps


def test_force_refresh_and_missing_outputs(installed):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a'], mode='all')
    refresh(iptv,sid); iptv.generate_outputs(smart=True)
    assert refresh(iptv,sid,force=True)['feeds_skipped'] == 0
    assert iptv.generate_outputs()['m3u_state'] == 'regenerated'
    (td/'output'/'master.xml.gz').unlink()
    result = iptv.generate_outputs(smart=True)
    assert (result['m3u_state'],result['xml_state']) == ('skipped','regenerated')
    assert (td/'output'/'master.xml.gz').exists()
    (td/'output'/'master.m3u').write_text('corrupt')
    assert iptv.generate_outputs(smart=True)['m3u_state'] == 'regenerated'
    assert '#EXTM3U' in (td/'output'/'master.m3u').read_text()


def test_unchanged_include_all_still_reselects_and_renumbers(installed):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a','b'], mode='all')
    refresh(iptv,sid); iptv.generate_outputs(smart=True)
    with db.connect() as c:
        c.execute("UPDATE channels SET selected=0 WHERE tvg_id='a'")
        c.execute("UPDATE channels SET channel_number=NULL WHERE tvg_id='b'")
    iptv.generate_outputs(smart=True)
    r = refresh(iptv,sid)
    assert r['feeds_skipped'] == 2
    assert r['auto_included'] == r['auto_numbered'] == 1
    assert all(r['selected'] and r['channel_number'] for r in get_channels(db,sid).values())
    assert iptv.generate_outputs(smart=True)['m3u_state'] == 'regenerated'


def test_invalid_guide_does_not_commit_changed_playlist_or_fingerprints(installed):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a','b'], mode='all')
    refresh(iptv,sid); iptv.generate_outputs(smart=True)
    stamps = output_stamps(td)
    with db.connect() as c:
        prev = [tuple(r) for r in c.execute('SELECT * FROM source_fingerprints ORDER BY feed')]
    src.write_text(playlist(['a','b','c']))
    epg.write_text('<tv><channel id="Broken">')
    with pytest.raises(Exception):
        refresh(iptv,sid)
    assert set(get_channels(db,sid)) == {'a','b'}
    assert (iptv.CACHE_DIR/f'source_{sid}.m3u').read_text() == playlist(['a','b'])
    with db.connect() as c:
        assert [tuple(r) for r in c.execute('SELECT * FROM source_fingerprints ORDER BY feed')] == prev
    assert iptv.generate_outputs(smart=True)['m3u_state'] == 'skipped'
    assert output_stamps(td) == stamps
    epg.write_text(guide(['a','b','c']))
    assert refresh(iptv,sid)['new'] == 1


def test_conditional_get_and_http_304_per_feed(installed, monkeypatch):
    db, iptv, fp, td = installed
    last_modified = 'Wed, 01 Jan 2025 00:00:00 GMT'
    payload = {'/m3u':playlist(['a']).encode(), '/xml':guide(['a']).encode()}
    etags = {'/m3u':'"m1"', '/xml':'"x1"'}
    requests = []
    def handler(request):
        path=request.url.path
        requests.append((path,request.headers.get('If-None-Match'),request.headers.get('If-Modified-Since')))
        headers={'ETag':etags[path], 'Last-Modified':last_modified}
        if request.headers.get('If-None-Match') == etags[path]:
            return httpx.Response(304,headers=headers)
        return httpx.Response(200,headers=headers,content=payload[path])
    original = httpx.AsyncClient
    monkeypatch.setattr(fp.httpx,'AsyncClient',lambda **kw:original(**kw, transport=httpx.MockTransport(handler),trust_env=False))
    with db.connect() as c:
        sid=c.execute("""INSERT INTO sources(name,m3u_kind,m3u_value,xml_kind,xml_value,selection_mode)
                         VALUES('Remote','url','https://example.test/m3u','url','https://example.test/xml','all')""").lastrowid
    first=refresh(iptv,sid)
    assert first['downloaded_bytes'] == len(payload['/m3u'])+len(payload['/xml'])
    assert requests == [('/m3u',None,None),('/xml',None,None)]
    second=refresh(iptv,sid)
    assert (second['m3u_state'],second['xml_state'],second['downloaded_bytes']) == ('not_modified','not_modified',0)
    assert requests[-2:] == [('/m3u','"m1"',last_modified),('/xml','"x1"',last_modified)]
    etags['/xml']='"x2"'
    payload['/xml']=guide(['a']).replace('a show','New show').encode()
    third=refresh(iptv,sid)
    assert (third['m3u_state'],third['xml_state']) == ('not_modified','updated')
    # A new ETag with identical content is still skipped after downloading.
    etags['/m3u']='"m2"'
    fourth=refresh(iptv,sid)
    assert fourth['m3u_state']=='unchanged'
    assert refresh(iptv,sid)['m3u_state']=='not_modified'
    # Missing validated cache must not produce a conditional request or false skip.
    (iptv.CACHE_DIR/f'source_{sid}.m3u').unlink()
    assert refresh(iptv,sid)['m3u_state']=='updated'
    assert requests[-2]==('/m3u',None,None)
    assert refresh(iptv,sid,force=True)['feeds_skipped']==0
    assert requests[-2:]==[('/m3u',None,None),('/xml',None,None)]


def test_no_validator_still_hashes_http_body(installed, monkeypatch):
    db, iptv, fp, td = installed
    payload=playlist(['a']).encode()
    requests=[]
    def handler(req):
        requests.append(dict(req.headers))
        return httpx.Response(200, content=payload)
    original=httpx.AsyncClient
    monkeypatch.setattr(fp.httpx,'AsyncClient',lambda **kw:original(**kw, transport=httpx.MockTransport(handler),trust_env=False))
    with db.connect() as c:
        sid=c.execute("INSERT INTO sources(name,m3u_kind,m3u_value,selection_mode) VALUES('Remote','url','https://example.test/m3u','all')").lastrowid
    refresh(iptv,sid)
    result=refresh(iptv,sid)
    assert result['m3u_state']=='unchanged' and result['xml_state']=='not_configured'
    assert result['downloaded_bytes']==len(payload) and len(requests)==2
    assert 'if-none-match' not in requests[-1] and 'if-modified-since' not in requests[-1]


def test_actual_http_refresh_api_smart_and_force(installed):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a','b'], mode='all')
    from app import main
    importlib.reload(main)
    with TestClient(main.app) as client:
        first=client.post('/api/refresh').json()
        assert first['feeds_skipped']==0
        stamps=output_stamps(td)
        second=client.post('/api/refresh').json()
        assert second['feeds_skipped']==2 and second['output']['m3u_state']=='skipped' and second['output']['xml_state']=='skipped'
        assert stamps==output_stamps(td)
        source=client.get('/api/sources').json()[0]
        assert source['last_m3u_state']==source['last_xml_state']=='unchanged'
        assert client.get('/api/status').json()['optimization']['recent_feeds_skipped']>=2
        third=client.post(f'/api/sources/{sid}/refresh?force=true').json()
        assert third['refresh']['forced'] and third['refresh']['feeds_skipped']==0
        assert third['output']['m3u_state']==third['output']['xml_state']=='regenerated'


def test_last_modified_only_http_conditional_request(installed, monkeypatch):
    db, iptv, fp, td = installed
    payload = playlist(['a']).encode()
    modified = 'Wed, 01 Jan 2025 00:00:00 GMT'
    requests = []
    def handler(req):
        requests.append(req.headers.get('If-Modified-Since'))
        if req.headers.get('If-Modified-Since') == modified:
            return httpx.Response(304)
        return httpx.Response(200,headers={'Last-Modified': modified}, content=payload)
    original=httpx.AsyncClient
    monkeypatch.setattr(fp.httpx,'AsyncClient',lambda **kw:original(**kw,transport=httpx.MockTransport(handler),trust_env=False))
    with db.connect() as c:
        sid=c.execute("INSERT INTO sources(name,m3u_kind,m3u_value,selection_mode) VALUES('Remote','url','https://example.test/m3u','all')").lastrowid
    assert refresh(iptv,sid)['m3u_state']=='updated'
    assert refresh(iptv,sid)['m3u_state']=='not_modified'
    assert requests==[None,modified]


def test_changed_cache_during_second_feed_is_not_trusted(installed, monkeypatch):
    db, iptv, fp, td = installed
    sid, src, epg = create_source(db,td,'A',['a'],mode='all')
    refresh(iptv,sid)
    cache = iptv.CACHE_DIR/f'source_{sid}.m3u'
    original_stage=iptv.stage_feed
    async def stage(*args, **kwargs):
        staged = await original_stage(*args, **kwargs)
        if args[1]=='xml':
            cache.write_text('external modification')
        return staged
    monkeypatch.setattr(iptv,'stage_feed',stage)
    with pytest.raises(ValueError,match='cache changed'):
        refresh(iptv,sid)
    monkeypatch.setattr(iptv,'stage_feed',original_stage)
    assert refresh(iptv,sid)['m3u_state']=='updated'
    assert cache.read_text()==playlist(['a'])
