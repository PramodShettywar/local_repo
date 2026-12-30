"""Database, generator and loading."""
import pandas as pd
import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, inspect

from app.config import get_settings
from app.data import public_datasets
from app.data.generate import generate
from app.data.quality import run_checks
from app.data.seed import _rows, is_loaded
from app.db.engine import as_of_date
from app.db.models import CORE_TABLES, metadata


def test_all_tables_loaded(seeded):
    names = inspect(seeded.engine).get_table_names()
    assert set(CORE_TABLES) <= set(names) and is_loaded(seeded.engine)
    assert seeded.rows["transactions"] >= 50_000 and all(seeded.rows[t] > 0 for t in CORE_TABLES)
    assert as_of_date().isoformat() == "2026-11-30"


def test_quality_checks_pass(seeded):
    checks = run_checks(seeded.engine)
    assert len(checks) >= 30 and all(c["passed"] for c in checks), [c for c in checks if not c["passed"]]


def test_quality_checks_can_fail(raw, tmp_path):
    """A check that cannot fail proves nothing: break a copy of the data and expect a violation."""
    from sqlalchemy import create_engine
    e = create_engine(f"sqlite:///{tmp_path}/bad.db")
    metadata.create_all(e)
    for t in CORE_TABLES:
        df = pd.DataFrame({c.name: [] for c in metadata.tables[t].columns}) if not hasattr(raw, t) else getattr(raw, t)[[c.name for c in metadata.tables[t].columns]].head(50).copy()
        if t == "loans":
            df["principal_amount"] = -1
        df.to_sql(t, e, if_exists="append", index=False)
    failed = [c["check"] for c in run_checks(e) if not c["passed"]]
    assert any("Volume" in c for c in failed) and len(failed) >= 2


def test_generator_is_deterministic():
    a, b, c = generate(200, 1).tables, generate(200, 1).tables, generate(200, 2).tables
    for t in ("customers", "transactions", "loans"):
        pd.testing.assert_frame_equal(a[t], b[t])
    assert not a["customers"].equals(c["customers"])


def test_emails_cannot_reach_anyone(raw):
    assert raw.customers.email.str.endswith(("example.com", "example.org", "example.net")).all()


def test_integers_survive_float_columns(monkeypatch):
    """Regression: PostgreSQL rejected '58.0' for an integer column."""
    m = MetaData()
    Table("x", m, Column("n", Integer), Column("s", String))
    monkeypatch.setattr("app.data.seed.metadata", m)
    assert list(_rows(pd.DataFrame({"n": [58.0, None], "s": ["a", None]}), "x")) == [(58, "a"), (None, None)]


def test_public_downloads_that_fail_are_skipped(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise public_datasets.httpx.ConnectError("offline")
    for name in ("get", "stream"):
        monkeypatch.setattr(public_datasets.httpx, name, boom)
    assert public_datasets.load_public(tmp_path) == {}


@pytest.mark.skipif(get_settings().dialect != "postgresql", reason="PostgreSQL only")
def test_postgres_role_cannot_read_personal_data():
    from sqlalchemy import text

    from app.db.engine import ro_engine
    with ro_engine().connect() as c, pytest.raises(Exception, match="permission denied"):
        c.execute(text("SELECT email FROM customers"))
