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
