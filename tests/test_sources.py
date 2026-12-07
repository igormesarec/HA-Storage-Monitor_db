from ha_storage_monitor.sources import (
    HOME_ENERGY_INTELLIGENCE_SOURCE,
    collect_local,
)
from ha_storage_monitor.supervisor import extract_addon_usage
from ha_storage_monitor.writers import collect_writer_window
from pathlib import Path
from dataclasses import dataclass
import pytest
import sqlite3


@dataclass(frozen=True)
class FakeDiskUsage:
    """Strict attribute-only stand-in for aiohasupervisor.models.DiskUsage."""

    id: str
    used_bytes: int
    children: list["FakeDiskUsage"] | None = None


def test_local_files_and_missing_sidecars(tmp_path):
    (tmp_path/'home-assistant_v2.db').write_bytes(b'12345')
    samples=collect_local(str(tmp_path),3600,3610)
    m={s.source:s for s in samples}
    assert m['recorder_main'].size==5
    assert m['recorder_wal'].size==0
    assert m['recorder_shm'].size==0
    assert m['recorder_total'].size==5
    assert m['disk_free'].size is not None

def test_readonly_generic_sqlite_discovery(tmp_path):
    storage=tmp_path/'.storage';storage.mkdir()
    (tmp_path/'home-assistant_v2.db').write_bytes(b'12345')
    (storage/'energy_history.db').write_bytes(b'12')
    samples=collect_local(str(tmp_path),3600,3610)
    assert {s.source:s.size for s in samples}['database:.storage/energy_history.db']==2
    assert {s.source:s.size for s in samples}['database_total']==2


def test_permission_scope_influx_exact_subtree():
    payload=FakeDiskUsage("default",1000,[
        FakeDiskUsage("addons_data",1000,[
            FakeDiskUsage("a0d7b954_influxdb",301),
            FakeDiskUsage("different_addon",699)])])
    x=extract_addon_usage(payload,'a0d7b954_influxdb')
    assert x.size==301 and x.status=='ok'
    assert extract_addon_usage(payload,'unknown').size is None
    assert extract_addon_usage(
        FakeDiskUsage("default",1000,[FakeDiskUsage("addons_data",1000)]),
        'a0d7b954_influxdb').status=='unavailable'
    assert extract_addon_usage(
        FakeDiskUsage("default",1000,None),
        'a0d7b954_influxdb').status=='unavailable'


def test_writer_query_uses_index_and_returns_counts(tmp_path):
    dbp=tmp_path/'home-assistant_v2.db'
    with sqlite3.connect(dbp) as db:
        db.execute('CREATE TABLE states(state_id INTEGER PRIMARY KEY, metadata_id INTEGER, last_updated_ts REAL)')
        db.execute('CREATE TABLE states_meta(metadata_id INTEGER PRIMARY KEY, entity_id TEXT)')
        db.execute('CREATE INDEX ix_states_last_updated_ts ON states(last_updated_ts)')
        db.executemany('INSERT INTO states_meta VALUES(?,?)',[(1,'sensor.a'),(2,'sensor.b')])
        db.executemany('INSERT INTO states(metadata_id,last_updated_ts) VALUES(?,?)',[(1,10000),(1,10001),(2,10002),(1,10003)])
    result=collect_writer_window(str(dbp),10000,10020)
    assert result['status']=='ok'
    assert result['counts']['sensor.a']==3
    assert result['total_rows']==4


def test_missing_index_refuses_expensive_full_scan(tmp_path):
    dbp=tmp_path/'home-assistant_v2.db'
    with sqlite3.connect(dbp) as db:
        db.execute('CREATE TABLE states(state_id INTEGER PRIMARY KEY, metadata_id INTEGER, last_updated_ts REAL)')
    assert collect_writer_window(str(dbp),9999,10000)['status']=='unavailable'


def test_new_supervisor_v2_apps_data_key():
    data=FakeDiskUsage("default",9876,[FakeDiskUsage(
        "apps_data",9876,[FakeDiskUsage("a0d7b954_influxdb",9876)])])
    assert extract_addon_usage(data,'a0d7b954_influxdb').size==9876


def test_supervisor_malformed_or_ambiguous_usage_fails_closed():
    slug='a0d7b954_influxdb'
    assert extract_addon_usage(FakeDiskUsage("default",1,None),slug).status=='unavailable'
    malformed=FakeDiskUsage("default",1,[FakeDiskUsage("apps_data",1,None)])
    assert extract_addon_usage(malformed,slug).status=='unavailable'
    boolean=FakeDiskUsage("default",1,[FakeDiskUsage(
        "apps_data",1,[FakeDiskUsage(slug,True)])])
    assert extract_addon_usage(boolean,slug).size is None
    duplicate=FakeDiskUsage("default",3,[FakeDiskUsage("apps_data",3,[
        FakeDiskUsage(slug,1),FakeDiskUsage('path/'+slug,2)])])
    assert extract_addon_usage(duplicate,slug).status=='unavailable'
    duplicate_groups=FakeDiskUsage("default",3,[
        FakeDiskUsage("apps_data",2,[FakeDiskUsage(slug,2)]),
        FakeDiskUsage("addons_data",1,[FakeDiskUsage(slug,1)])])
    assert extract_addon_usage(duplicate_groups,slug).status=='unavailable'
    assert extract_addon_usage(None,slug).status=='unavailable'


def test_generic_sqlite_wal_shm_are_included(tmp_path):
    (tmp_path / "home-assistant_v2.db").write_bytes(b"recorder")
    (tmp_path / "other.sqlite3").write_bytes(b"abc")
    (tmp_path / "other.sqlite3-wal").write_bytes(b"12345")
    (tmp_path / "other.sqlite3-shm").write_bytes(b"12")
    samples = {s.source:s for s in collect_local(str(tmp_path),3600,3610)}
    assert samples["database:other.sqlite3"].size == 10
    assert samples["database_total"].size == 10
    assert "database:home-assistant_v2.db" not in samples


def test_home_energy_intelligence_exact_path_includes_wal_shm_without_double_count(
        tmp_path):
    (tmp_path / "home-assistant_v2.db").write_bytes(b"recorder")
    store = tmp_path / ".storage"
    store.mkdir()
    hei = store / "home_energy_intelligence"
    hei.mkdir()
    database = hei / "home_energy_intelligence.sqlite3"
    database.write_bytes(b"abc")
    Path(str(database) + "-wal").write_bytes(b"12345")
    Path(str(database) + "-shm").write_bytes(b"12")
    (hei / "unrelated.sqlite3").write_bytes(b"must not be discovered")
    (store / "another.db").write_bytes(b"other")

    rows = collect_local(str(tmp_path), 3600, 3610)
    samples = {sample.source: sample for sample in rows}

    assert sum(row.source == HOME_ENERGY_INTELLIGENCE_SOURCE for row in rows) == 1
    assert samples[HOME_ENERGY_INTELLIGENCE_SOURCE].size == 10
    assert samples[HOME_ENERGY_INTELLIGENCE_SOURCE].method == \
        "sqlite_main_wal_shm_file_stat"
    assert "database:.storage/home_energy_intelligence/unrelated.sqlite3" \
        not in samples
    assert samples["database_total"].size == 5


def test_home_energy_intelligence_missing_is_not_configured_but_inaccessible_is_unavailable(
        tmp_path, monkeypatch):
    (tmp_path / "home-assistant_v2.db").write_bytes(b"recorder")
    (tmp_path / ".storage").mkdir()
    missing = {sample.source: sample for sample in collect_local(
        str(tmp_path), 3600, 3610)}
    assert missing[HOME_ENERGY_INTELLIGENCE_SOURCE].status == "not_configured"
    assert missing[HOME_ENERGY_INTELLIGENCE_SOURCE].size is None
    assert missing[HOME_ENERGY_INTELLIGENCE_SOURCE].measured_at is None
    assert missing["database_total"].status == "ok"
    assert missing["database_total"].size == 0

    folder = tmp_path / ".storage" / "home_energy_intelligence"
    folder.mkdir()
    database = folder / "home_energy_intelligence.sqlite3"
    database.write_bytes(b"data")
    real_stat = Path.stat

    def denied_stat(path, *args, **kwargs):
        if path == database:
            raise PermissionError("denied for test")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", denied_stat)
    inaccessible = {sample.source: sample for sample in collect_local(
        str(tmp_path), 7200, 7210)}
    assert inaccessible[HOME_ENERGY_INTELLIGENCE_SOURCE].status == "unavailable"
    assert inaccessible[HOME_ENERGY_INTELLIGENCE_SOURCE].size is None


def test_home_energy_intelligence_rejects_symlinked_exact_file(tmp_path):
    (tmp_path / "home-assistant_v2.db").write_bytes(b"recorder")
    folder = tmp_path / ".storage" / "home_energy_intelligence"
    folder.mkdir(parents=True)
    outside = tmp_path / "outside.sqlite3"
    outside.write_bytes(b"not authorized")
    database = folder / "home_energy_intelligence.sqlite3"
    try:
        database.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks requires an extra privilege on this host")

    samples = {sample.source: sample for sample in collect_local(
        str(tmp_path), 3600, 3610)}
    assert samples[HOME_ENERGY_INTELLIGENCE_SOURCE].status == "unavailable"
    assert samples[HOME_ENERGY_INTELLIGENCE_SOURCE].size is None


def test_excludes_own_monitor_history(tmp_path):
    (tmp_path / "home-assistant_v2.db").write_bytes(b"r")
    store = tmp_path / ".storage"
    store.mkdir()
    (store / "ha_storage_monitor_history.sqlite3").write_bytes(b"a" * 100)
    (store / "another.db").write_bytes(b"b" * 7)
    samples = {s.source:s for s in collect_local(str(tmp_path),3600,3610)}
    assert "database:.storage/ha_storage_monitor_history.sqlite3" not in samples
    assert samples["database_total"].size == 7


def test_protects_from_symlinked_database(tmp_path):
    (tmp_path / "home-assistant_v2.db").write_bytes(b"r")
    outside = tmp_path / "real.db"
    outside.write_bytes(b"123")
    try:
        (tmp_path / "link.db").symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks requires an extra privilege on this host")
    samples = {s.source:s for s in collect_local(str(tmp_path),3600,3610)}
    assert samples["database:link.db"].status == "unavailable"
    assert samples["database_total"].status == "unavailable"


def test_generic_sqlite_total_zero_when_directories_scanned_and_empty(tmp_path):
    (tmp_path/'home-assistant_v2.db').write_bytes(b'recorder')
    (tmp_path/'.storage').mkdir()
    data={s.source:s for s in collect_local(str(tmp_path),3600,3610)}
    assert data['database_total'].status=='ok'
    assert data['database_total'].size==0


def test_generic_sqlite_total_never_reports_truncated_scan_as_exact(tmp_path):
    (tmp_path/'home-assistant_v2.db').write_bytes(b'recorder')
    for i in range(65):
        (tmp_path/f'other{i:03}.db').write_bytes(b'x')
    data={s.source:s for s in collect_local(str(tmp_path),3600,3610)}
    assert data['database_total'].status=='unavailable'
    assert data['database_total'].size is None
    generic = [s for s in data.values()
               if s.source.startswith('database:') and
               s.source != HOME_ENERGY_INTELLIGENCE_SOURCE]
    assert len(generic)<=64


def test_generic_sqlite_directory_symlink_not_traversed(tmp_path):
    (tmp_path/'home-assistant_v2.db').write_bytes(b'recorder')
    other=tmp_path/'external';other.mkdir()
    (other/'data.db').write_bytes(b'abc')
    try:
        (tmp_path/'.storage').symlink_to(other,target_is_directory=True)
    except OSError:
        pytest.skip("Creating directory symlinks requires an extra privilege on this host")
    data={s.source:s for s in collect_local(str(tmp_path),3600,3610)}
    assert data['database_total'].status=='unavailable'
    assert 'database:.storage/data.db' not in data
