from astral_agents.companion import StoryStore
from astral_agents.companion_models import IngestEvent


def _store(tmp_path):
    store = StoryStore(tmp_path / "companion.sqlite")
    store.ingest(IngestEvent(source="t", event_id="1", timeline="a", title="开场", text="三月七：出发吧。", cast="三月七"))
    return store


def test_a_backup_is_a_readable_copy_and_old_ones_are_pruned(tmp_path):
    store = _store(tmp_path)
    folder = tmp_path / "backups"
    for stamp in ("20260101-000000", "20260102-000000", "20260103-000000"):
        (folder / f"companion-{stamp}.sqlite").parent.mkdir(exist_ok=True)
        (folder / f"companion-{stamp}.sqlite").write_bytes(b"")
    copy = store.backup(folder, keep=2)
    assert [n["title"] for n in StoryStore(copy).nodes()] == ["开场"]
    assert sorted(p.name for p in folder.iterdir()) == ["companion-20260103-000000.sqlite", copy.name]


def test_the_daily_backup_runs_once_a_day(tmp_path):
    store = _store(tmp_path)
    assert store.backup_daily(tmp_path / "b") is not None
    assert store.backup_daily(tmp_path / "b") is None


def test_failed_backup_leaves_no_partial_file_or_tmp(tmp_path, monkeypatch):
    import sqlite3

    store = _store(tmp_path)
    folder = tmp_path / "backups"
    folder.mkdir()
    existing = folder / "companion-20260101-000000.sqlite"
    existing.write_bytes(b"ok")

    real_connect = sqlite3.connect

    class FailingConn:
        def __init__(self, inner):
            self._inner = inner

        def backup(self, target):
            raise OSError("disk full")

        def close(self):
            self._inner.close()

    calls = {"n": 0}

    def fake_connect(*args, **kwargs):
        calls["n"] += 1
        conn = real_connect(*args, **kwargs)
        return FailingConn(conn) if calls["n"] == 1 else conn

    monkeypatch.setattr(sqlite3, "connect", fake_connect)
    try:
        store.backup(folder, keep=1)
    except OSError:
        pass
    else:
        raise AssertionError("expected OSError")
    assert [p.name for p in folder.iterdir()] == ["companion-20260101-000000.sqlite"]
