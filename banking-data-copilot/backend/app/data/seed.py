"""Build and load the analytics database: python -m app.data.seed [--if-missing] [--no-public]"""
import argparse
import json
import logging
import os
import time

import numpy as np
import pandas as pd
from sqlalchemy import Engine, Integer, inspect, text

from app.config import get_settings
from app.data.generate import generate
from app.data.public_datasets import load_public
from app.data.quality import run_checks
from app.db.engine import make_admin_engine, reset_caches
from app.db.models import AUTHORISED_TABLES, RESTRICTED_COLUMNS, metadata

log = logging.getLogger("seed")


def _rows(df: pd.DataFrame, table: str):
    """Convert a frame to plain Python rows with ISO dates and None for missing values."""
    whole = {c.name for c in metadata.tables[table].columns if isinstance(c.type, Integer)}
    cols = []
    for c in df.columns:
        s = df[c]
        if pd.api.types.is_datetime64_any_dtype(s):
            text_ = np.datetime_as_string(s.to_numpy(), unit="s" if c == "transaction_date" else "D")
            cols.append([None if v == "NaT" else v for v in np.char.replace(text_, "T", " ").tolist()] if c == "transaction_date"
                        else [None if v == "NaT" else v for v in text_.tolist()])
        else:
            cast = int if c in whole else (lambda v: v)
            cols.append([None if m else cast(v) for v, m in zip(s.tolist(), s.isna().tolist())])
    return zip(*cols)


def bulk_insert(engine: Engine, table: str, df: pd.DataFrame) -> None:
    """Fast load: COPY on PostgreSQL, executemany on SQLite."""
    cols = ", ".join(df.columns)
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        if engine.dialect.name == "sqlite":
            cur.executemany(f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(df.columns))})", _rows(df, table))
        else:
            with cur.copy(f"COPY {table} ({cols}) FROM STDIN") as copy:
                for row in _rows(df, table):
                    copy.write_row(row)
        raw.commit()
    finally:
        raw.close()


def grant_readonly(engine: Engine) -> None:
    """Create the least-privilege PostgreSQL role the API connects with."""
    s = get_settings()
    if engine.dialect.name != "postgresql" or not s.readonly_db_password:
        return
    from psycopg import sql
    raw = engine.raw_connection()
    try:
        cur, role = raw.cursor(), sql.Identifier(s.readonly_db_user)
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (s.readonly_db_user,))
        verb = "ALTER" if cur.fetchone() else "CREATE"
        cur.execute(sql.SQL(verb + " ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(role, sql.Literal(s.readonly_db_password)))
        cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        for t in [*AUTHORISED_TABLES, "anomaly_labels", "dataset_meta"]:
            # Column-level grants keep personal data unreadable even if the SQL validator is bypassed
            cols = sql.SQL(", ").join(sql.Identifier(c.name) for c in metadata.tables[t].columns if (t, c.name) not in RESTRICTED_COLUMNS)
            cur.execute(sql.SQL("GRANT SELECT ({}) ON {} TO {}").format(cols, sql.Identifier(t), role))
        raw.commit()
    finally:
        raw.close()


def is_loaded(engine: Engine) -> bool:
    if not inspect(engine).has_table("dataset_meta"):
        return False
    with engine.connect() as c:
        return c.execute(text("SELECT COUNT(*) FROM dataset_meta WHERE key = 'loaded'")).scalar() == 1


def seed(engine: Engine | None = None, customers: int | None = None, public: bool | None = None) -> dict:
    s = get_settings()
    engine = engine or make_admin_engine()
    start = time.time()
    bank = generate(customers or s.data_customers, s.data_seed)
    tables = dict(bank.tables)
    if s.load_public_datasets if public is None else public:
        tables |= load_public(s.var_dir / "public_cache")
    metadata.drop_all(engine)
    metadata.create_all(engine)
    counts = {}
    for t in metadata.sorted_tables:
        if t.name in tables:
            bulk_insert(engine, t.name, tables[t.name])
            counts[t.name] = len(tables[t.name])
    checks = run_checks(engine)
    failed = [c for c in checks if not c["passed"]]
    if failed:
        raise RuntimeError(f"Data quality checks failed: {failed}")
    with engine.begin() as c:
        c.execute(text("INSERT INTO dataset_meta (key, value) VALUES ('loaded', '1')"))
        if engine.dialect.name == "sqlite":
            c.execute(text("ANALYZE"))
    grant_readonly(engine)
    if engine.dialect.name == "postgresql":
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text("ANALYZE"))
    reset_caches()
    return {"rows": counts, "checks": checks, "seconds": round(time.time() - start, 1)}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--if-missing", action="store_true", help="do nothing when data is already loaded")
    ap.add_argument("--no-public", action="store_true", help="skip downloading the public reference datasets")
    args = ap.parse_args()
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel("WARNING")
    engine = make_admin_engine()
    if args.if_missing and is_loaded(engine):
        log.info("Data already loaded")
        return
    out = seed(engine, public=False if args.no_public else None)
    log.info("Loaded in %ss: %s", out["seconds"], json.dumps(out["rows"]))
    log.info("Quality checks passed: %d of %d", sum(c["passed"] for c in out["checks"]), len(out["checks"]))


if __name__ == "__main__":
    main()
