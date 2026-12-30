"""SQL validation. Nothing runs unless it passes here, and what runs is the re-rendered parse tree,
never the original text, so the validated statement and the executed statement cannot differ."""
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import traverse_scope

from app.config import get_settings
from app.db.models import AUTHORISED_TABLES
from app.sql.catalog import schema

BLOCKED_NODES = tuple(
    getattr(exp, n) for n in (
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "TruncateTable", "Command", "Copy", "Set", "Use", "Pragma",
        "Attach", "Detach", "Transaction", "Commit", "Rollback", "Grant", "Revoke", "Into", "Lock", "Analyze", "Describe", "Show", "Kill",
        "Placeholder", "Parameter", "SessionParameter", "SessionUser", "CurrentUser", "CurrentSchema", "CurrentCatalog", "CurrentDatabase", "CurrentRole",
    ) if hasattr(exp, n)
)
# Functions sqlglot does not model are refused unless listed here
ALLOWED_ANONYMOUS = {"strftime", "date", "datetime", "julianday", "to_char", "floor", "printf", "age", "total", "width_bucket", "percentile_cont"}
BLOCKED_FUNCTIONS = {"GENERATESERIES", "GENERATE_SERIES", "REPEAT", "RANDOMBLOB", "ZEROBLOB", "RPAD", "LPAD", "PAD", "XMLTABLE", "READCSV", "VERSION", "CURRENTVERSION"}


@dataclass
class Validation:
    ok: bool
    sql: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)

    def dict(self):
        return self.__dict__.copy()


def _fail(*errors, tables=()) -> Validation:
    return Validation(False, errors=list(errors), tables=list(tables))


def validate(sql: str, dialect: str | None = None) -> Validation:
    s = get_settings()
    dialect = dialect or s.dialect
    if not sql or not sql.strip():
        return _fail("The query is empty.")
    if len(sql) > s.sql_max_length:
        return _fail(f"The query is longer than {s.sql_max_length} characters.")
    try:
        statements = [x for x in sqlglot.parse(sql, read=dialect) if x is not None]
    except (SqlglotError, RecursionError) as exc:
        return _fail(f"Syntax error: {str(exc).splitlines()[0]}")
    if len(statements) != 1:
        return _fail("Only one statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        return _fail(f"Only SELECT queries are allowed, not {tree.key.upper()}.")

    # Walk the whole tree: no writes, no locks, no unapproved functions, no recursion
    for node in tree.walk():
        if isinstance(node, BLOCKED_NODES):
            return _fail(f"{node.key.upper()} is not allowed in a read-only query.")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            return _fail("Recursive queries are not allowed.")
        if isinstance(node, exp.Anonymous) and node.name.lower() not in ALLOWED_ANONYMOUS:
            return _fail(f"Function {node.name}() is not allowed.")
        if isinstance(node, exp.Func) and not isinstance(node, exp.Anonymous) and {type(node).__name__.upper(), node.sql_name().upper()} & BLOCKED_FUNCTIONS:
            return _fail(f"Function {node.sql_name()}() is not allowed.")

    # Resolve every scope so a CTE name in one place cannot hide a real table in another
    tables: set[str] = set()
    try:
        scopes = traverse_scope(tree)
    except SqlglotError as exc:
        return _fail(f"Could not resolve the query: {exc}")
    seen = set()
    for scope in scopes:
        for src in scope.sources.values():
            if isinstance(src, exp.Table):
                seen.add(id(src))
                if src.args.get("db") or src.args.get("catalog"):
                    return _fail(f"Schema-qualified table {src.sql(dialect=dialect)} is not allowed.")
                name = src.name.lower()
                if name not in AUTHORISED_TABLES:
                    return _fail(f"Table {src.name or src.sql(dialect=dialect)} is not authorised.")
                tables.add(name)
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for t in tree.find_all(exp.Table):
        if id(t) not in seen and t.name.lower() not in cte_names and t.name.lower() not in AUTHORISED_TABLES:
            return _fail(f"Table {t.name or t.sql(dialect=dialect)} is not authorised.")
    if not tables:
        return _fail("The query does not read any authorised table.")

    # Check columns against the catalog. Restricted (personal) columns are absent from it.
    try:
        q = qualify(tree.copy(), schema=schema(), dialect=dialect, quote_identifiers=False, identify=False)
    except (SqlglotError, RecursionError) as exc:
        return _fail(f"Unknown or restricted column: {str(exc).splitlines()[0]}", tables=sorted(tables))
    if any(isinstance(n, (exp.TableColumn, exp.Dot)) for n in q.walk()):
        return _fail("Selecting a whole row as one value is not allowed. List the columns you need.", tables=sorted(tables))
    if any(isinstance(p, exp.Star) for sel in tree.find_all(exp.Select) for e in sel.expressions for p in ([e] if isinstance(e, exp.Star) else [e.this] if isinstance(e, exp.Column) else [])) and "customers" in tables:
        return _fail("SELECT * is not allowed on customers because it holds personal data. List the columns you need.", tables=sorted(tables))

    # Cost guards
    warnings = []
    joins = list(tree.find_all(exp.Join))
    if len(joins) > s.sql_max_joins:
        return _fail(f"The query has {len(joins)} joins; the limit is {s.sql_max_joins}.", tables=sorted(tables))
    for j in joins:
        if not (j.args.get("on") or j.args.get("using")):
            sel = j.find_ancestor(exp.Select)
            small = isinstance(j.this, exp.Table) and j.this.name.lower() in cte_names or isinstance(j.this, exp.Subquery)
            if not small and not (sel and sel.args.get("where")):
                return _fail("Join without a condition would build a cross product.", tables=sorted(tables))
            warnings.append("A join has no explicit condition.")
    if "transactions" in tables and not any(tree.find_all(exp.Where)) and not any(tree.find_all(exp.AggFunc)):
        warnings.append("The query scans all transactions without a filter; the row limit applies.")

    # Row limit: keep a smaller literal limit, otherwise cap
    limit = tree.args.get("limit")
    current = None
    if limit is not None:
        try:
            current = int(limit.expression.name)
        except (AttributeError, ValueError):
            return _fail("LIMIT must be a plain number.")
    if current is None or current > s.sql_max_rows:
        tree = tree.limit(s.sql_max_rows, copy=False)
        if current:
            warnings.append(f"The row limit was reduced to {s.sql_max_rows}.")
    columns = sorted({c.name for c in q.find_all(exp.Column)})
    return Validation(True, sql=tree.sql(dialect=dialect, pretty=True, comments=False), warnings=sorted(set(warnings)), tables=sorted(tables), columns=columns)
