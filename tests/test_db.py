import pytest

from evalcore import db
from evalcore.models import Case


@pytest.fixture
def engine(tmp_path):
    return db.get_engine(f"sqlite:///{tmp_path / 't.db'}")


def test_save_and_load_published_set(engine, publish_set):
    ts = publish_set("s", "p", [Case(id="a", input={"q": 1})])
    db.save_testset(engine, ts)
    db.save_testset(engine, ts)  # idempotent
    assert [r.version for r in db.list_testsets(engine)] == [1]
    loaded = db.load_testset(engine, "s", 1)
    assert loaded.checksum == ts.checksum and loaded.cases[0].input == {"q": 1}


def test_same_version_different_checksum_is_refused(engine, publish_set):
    ts = publish_set("s", "p", [Case(id="a")])
    db.save_testset(engine, ts)
    forged = ts.model_copy(update={"checksum": "0" * 64})
    with pytest.raises(db.ChecksumConflict):
        db.save_testset(engine, forged)


def test_drafts_are_not_stored(engine):
    from evalcore.models import TestSet

    with pytest.raises(ValueError):
        db.save_testset(engine, TestSet(name="s", plugin="p"))


def test_postgres_url_is_normalised():
    assert db.normalize_url("postgres://u:p@h/d") == "postgresql+psycopg://u:p@h/d"
    assert db.normalize_url("sqlite:///x.db") == "sqlite:///x.db"
