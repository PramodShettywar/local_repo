"""Sandboxed execution of validated SQL: read-only connection, table allowlist, timeout, row cap."""
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from app.config import get_settings
from app.db.engine import ro_engine
from app.db.models import AUTHORISED_TABLES, RESTRICTED_COLUMNS
from app.sql.validator import Validation


class QueryError(Exception):
    """Execution failed. `retryable` tells the workflow whether new SQL could help."""

    def __init__(self, message: str, retryable: bool = True):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Result:
    columns: list[str]
    rows: list[list]
    elapsed_ms: float
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)


def _plain(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.isoformat(sep=" ", timespec="seconds")
    if isinstance(v, date):
        return v.isoformat()
    return v


SQLITE_FUNCTIONS = {
    "count", "sum", "avg", "min", "max", "total", "round", "abs", "coalesce", "ifnull", "nullif", "strftime", "date", "datetime", "julianday", "substr",
    "substring", "upper", "lower", "trim", "ltrim", "rtrim", "length", "like", "floor", "ceil", "ceiling", "sqrt", "power", "pow", "ln", "log", "exp", "sign", "mod", "row_number",
    "rank", "dense_rank", "ntile", "lag", "lead", "first_value", "last_value", "percent_rank", "cume_dist", "replace", "instr", "iif", "printf", "format", "group_concat", "median",
    "current_date", "current_timestamp",
}


def _authorizer(action, a1, a2, db, _trigger):
    """SQLite's own per-operation gate: a second allowlist below the parser."""
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        return sqlite3.SQLITE_OK if (a2 or "").lower() in SQLITE_FUNCTIONS else sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_READ:
        # CTEs and subqueries appear with no database name or an empty column
        ok = a1 in AUTHORISED_TABLES and (a1, a2) not in RESTRICTED_COLUMNS or db is None
        return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY


def _run_sqlite(sql: str, timeout: float, cap: int):
    path = ro_engine().url.database
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
    try:
        conn.execute("PRAGMA query_only=ON")
        deadline = time.monotonic() + timeout
        conn.set_progress_handler(lambda: time.monotonic() > deadline, 20_000)
        conn.set_authorizer(_authorizer)
        cur = conn.execute(sql)
        return [d[0] for d in cur.description], cur.fetchmany(cap + 1)
    except sqlite3.OperationalError as exc:
        if "interrupted" in str(exc):
            raise QueryError(f"The query exceeded the {timeout:g} second limit and was stopped.", retryable=False) from exc
        raise QueryError(str(exc)) from exc
    except sqlite3.Error as exc:
        raise QueryError(str(exc)) from exc
    finally:
        conn.close()


def _run_postgres(sql: str, timeout: float, cap: int):
    import psycopg
    raw = ro_engine().raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(f"SET LOCAL statement_timeout = {int(timeout * 1000)}")
        cur.execute(sql)
        return [d.name for d in cur.description], cur.fetchmany(cap + 1)
    except psycopg.errors.QueryCanceled as exc:
        raise QueryError(f"The query exceeded the {timeout:g} second limit and was stopped.", retryable=False) from exc
    except psycopg.Error as exc:
        raise QueryError(str(exc).splitlines()[0]) from exc
    finally:
        raw.rollback()
        raw.close()


def execute(v: Validation, timeout: float | None = None) -> Result:
    """Run a query that passed validation. Raw strings are not accepted by design."""
    if not isinstance(v, Validation) or not v.ok:
        raise QueryError("Refusing to run SQL that has not passed validation.", retryable=False)
    s = get_settings()
    start = time.perf_counter()
    run = _run_sqlite if ro_engine().dialect.name == "sqlite" else _run_postgres
    columns, rows = run(v.sql, timeout or s.sql_timeout_seconds, s.sql_max_rows)
    truncated = len(rows) > s.sql_max_rows or len(rows) == s.sql_max_rows and f"LIMIT {s.sql_max_rows}" in v.sql
    return Result(columns, [[_plain(x) for x in r] for r in rows[: s.sql_max_rows]], round((time.perf_counter() - start) * 1000, 1), truncated)
