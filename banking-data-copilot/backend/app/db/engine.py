"""Connections to the analytics database: an admin engine for loading, a read-only one for the API."""
from datetime import date
from functools import lru_cache

import pandas as pd
from sqlalchemy import Engine, create_engine, event, text

from app.config import get_settings


def sa_url(url: str) -> str:
    """Use the psycopg 3 driver for plain postgres URLs."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def make_admin_engine(url: str | None = None) -> Engine:
    engine = create_engine(sa_url(url or get_settings().db_url))
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", lambda c, _: c.execute("PRAGMA foreign_keys=ON"))
    return engine


@lru_cache
def ro_engine() -> Engine:
    """Read-only engine used by dashboards and analytics."""
    s = get_settings()
    engine = create_engine(sa_url(s.ro_url), pool_pre_ping=True)

    @event.listens_for(engine, "connect")
    def _read_only(conn, _):
        if engine.dialect.name == "sqlite":
            conn.execute("PRAGMA query_only=ON")
        else:
            conn.execute("SET default_transaction_read_only = on")
            conn.commit()

    return engine


def read_df(sql: str, **params) -> pd.DataFrame:
    """Run trusted, parameterised application SQL and return a DataFrame with plain floats."""
    with ro_engine().connect() as conn:
        df = pd.read_sql(text(sql), conn, params=params, coerce_float=True)
    return df


@lru_cache
def as_of_date() -> date:
    """Last day covered by the loaded data. Relative dates ("last month") are resolved against it."""
    return date.fromisoformat(read_df("SELECT value FROM dataset_meta WHERE key = 'as_of'")["value"][0])


def reset_caches() -> None:
    if ro_engine.cache_info().currsize:
        ro_engine().dispose()
    ro_engine.cache_clear()
    as_of_date.cache_clear()
