"""Compile an Intent into SQL for SQLite or PostgreSQL."""
from datetime import date, timedelta

from app.sql.intent import Intent
from app.sql.semantic import ALIAS, ASSUMPTIONS, BASES, DIMENSIONS, DISTRIBUTIONS, METRICS


class CompileError(Exception):
    """The intent cannot be expressed. The message is shown to the user."""


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return date(y, m + 1, min(d.day, 28) if d.day > 28 else d.day)


def lit(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


class Compiler:
    def __init__(self, dialect: str, as_of: date):
        self.pg = dialect == "postgres"
        self.as_of = as_of

    # Dialect helpers
    def period(self, col: str, grain: str) -> str:
        if self.pg:
            return f"TO_CHAR({col}, '{ {'month': 'YYYY-MM', 'quarter': 'YYYY-\"Q\"Q', 'year': 'YYYY'}[grain] }')"
        if grain == "quarter":
            return f"STRFTIME('%Y', {col}) || '-Q' || ((CAST(STRFTIME('%m', {col}) AS INTEGER) + 2) / 3)"
        return f"STRFTIME('{'%Y-%m' if grain == 'month' else '%Y'}', {col})"

    def part(self, col: str, grain: str) -> str:
        """Month or quarter number without the year, to line up two years."""
        if self.pg:
            return f"TO_CHAR({col}, '{'MM' if grain == 'month' else 'Q'}')"
        return f"STRFTIME('%m', {col})" if grain == "month" else f"CAST((CAST(STRFTIME('%m', {col}) AS INTEGER) + 2) / 3 AS TEXT)"

    def hour(self, col: str) -> str:
        return f"CAST(TO_CHAR({col}, 'HH24') AS INTEGER)" if self.pg else f"CAST(STRFTIME('%H', {col}) AS INTEGER)"

    def rnd(self, x: str, n=2) -> str:
        return f"ROUND(CAST({x} AS NUMERIC), {n})" if self.pg else f"ROUND({x}, {n})"

    # Building blocks
    def _joins(self, base: str, aliases) -> str:
        frm, joins = BASES[base]
        out, done = [f"FROM {frm}"], set()

        def need(a):
            if a in done or ALIAS[a] == base:
                return
            if a not in joins:
                raise CompileError(f"{ALIAS[a]} cannot be combined with {base}")
            for dep in joins[a][1]:
                need(dep)
            done.add(a)
            out.append(joins[a][0])

        for a in aliases:
            need(a)
        return "\n".join(out)

    def _filters(self, it: Intent, base: str) -> tuple[list[str], set[str]]:
        cond, alias = [], set()
        for f in it.filters:
            d = DIMENSIONS[f.dimension]
            vals = ", ".join(lit(v) for v in f.values)
            cond.append(f"{d.expr} {'NOT ' if f.exclude else ''}IN ({vals})")
            alias.add(d.alias)
        amount = {"transactions": "t.amount", "loans": "l.principal_amount", "accounts": "a.balance"}.get(base)
        for v, op in ((it.min_amount, ">"), (it.max_amount, "<")):
            if v is not None:
                if not amount:
                    raise CompileError(f"An amount filter does not apply to {base}.")
                cond.append(f"{amount} {op} {v:g}")
        return cond, alias

    def last_month_end(self, end: date | None) -> date:
        """Latest month end before `end` (exclusive), capped at the as-of date."""
        end = min(end or self.as_of + timedelta(days=1), self.as_of + timedelta(days=1))
        first = end.replace(day=1)
        return first - timedelta(days=1)

    def value(self, key: str, start: date | None = None, end: date | None = None, inline_where=False) -> str:
        """Aggregate for one metric. With start/end the period is applied inside the aggregate."""
        m = METRICS[key]
        if key == "churn_rate":
            s, e = lit(start), lit(end)
            num = f"SUM(CASE WHEN c.churn_date >= {s} AND c.churn_date < {e} AND c.join_date < {s} THEN 1 ELSE 0 END)"
            den = f"SUM(CASE WHEN c.join_date < {s} AND (c.churn_date IS NULL OR c.churn_date >= {s}) THEN 1 ELSE 0 END)"
            return self.rnd(f"100.0 * {num} / NULLIF({den}, 0)")
        cond = []
        if start and m.stock:
            cond.append(f"{m.date} = {lit(self.last_month_end(end))}")
        elif start and m.date:
            cond.append(f"{m.date} >= {lit(start)} AND {m.date} < {lit(end)}")
        if inline_where and m.where:
            cond.append(m.where)

        def total(expr):
            return f"SUM(CASE WHEN {' AND '.join(cond)} THEN {expr} ELSE 0 END)" if cond else ("COUNT(*)" if expr == "1" else f"SUM({expr})")

        if m.den is None:
            return total(m.num) if m.unit == "count" else self.rnd(total(m.num))
        scale = f"{m.scale:.1f} * " if m.scale != 1 else "1.0 * "
        return self.rnd(f"{scale}{total(m.num)} / NULLIF({total(m.den)}, 0)")

    # Entry point
    def compile(self, it: Intent) -> str:
        if it.kind == "sql":
            return it.raw_sql or ""
        fn = {"metric": self.metric, "compare": self.compare, "drivers": self.drivers, "profitability": self.profitability,
              "adoption": self.adoption, "anomaly": self.anomaly, "distribution": self.distribution}.get(it.kind)
        if not fn:
            raise CompileError(it.message or "I could not turn this into a query.")
        return fn(it)

    def metric(self, it: Intent) -> str:
        groups: dict[str, list[str]] = {}
        for k in it.metrics:
            own = k if METRICS[k].stock or k == "churn_rate" else METRICS[k].base
            groups.setdefault(own, []).append(k)
        if len(groups) == 1:
            return self._single(it, it.metrics) + self._order(it, it.metrics[0]) + (f"\nLIMIT {it.limit}" if it.limit else "")
        # Metrics from different tables: aggregate each separately, then join on the shared keys
        keys = (["period"] if it.grain else []) + it.dimensions
        parts = list(groups.values())
        if not keys:
            return "SELECT\n" + ",\n".join(f"({self._single(it, [k])}) AS {k}" for k in it.metrics)
        ctes = ",\n".join(f"m{i} AS (\n{self._single(it, g)}\n)" for i, g in enumerate(parts))
        cols = ", ".join([f"m0.{k}" for k in keys] + [f"m{i}.{k}" for i, g in enumerate(parts) for k in g])
        joins = "\n".join(f"LEFT JOIN m{i} ON " + " AND ".join(f"m{i}.{k} = m0.{k}" for k in keys) for i in range(1, len(parts)))
        return f"WITH {ctes}\nSELECT {cols}\nFROM m0\n{joins}" + self._order(it, it.metrics[0], "m0.") + (f"\nLIMIT {it.limit}" if it.limit else "")

    def _order(self, it: Intent, key: str, prefix="") -> str:
        if it.grain and not it.order:
            return "\nORDER BY " + ", ".join(f"{prefix}{k}" for k in ["period", *it.dimensions])
        if not it.dimensions and not it.grain:
            return ""
        if not it.order and it.dimensions[0] in ("age_band", "credit_band"):
            return f"\nORDER BY {prefix}{it.dimensions[0]}"
        return f"\nORDER BY {key} {(it.order or 'desc').upper()}" + (" NULLS LAST" if self.pg else "")

    def _single(self, it: Intent, keys: list[str]) -> str:
        m = METRICS[keys[0]]
        if keys[0] == "churn_rate":
            return self._churn(it)
        where, alias = self._filters(it, m.base)
        dims = [DIMENSIONS[d] for d in it.dimensions]
        alias |= {d.alias for d in dims}
        sel, grp = [], []
        date_col = m.date
        if it.grain:
            if not date_col:
                raise CompileError(f"{m.label} is only known at the as-of date, so it has no history over time.")
            e = self.period(date_col, it.grain)
            sel.append(f"{e} AS period")
            grp.append(e)
        for name, d in zip(it.dimensions, dims):
            sel.append(f"{d.expr} AS {name}")
            grp.append(d.expr)
        many = len(keys) > 1 and len({METRICS[k].where for k in keys}) > 1
        for k in keys:
            sel.append(f"{self.value(k, inline_where=many)} AS {k}")
        if len(keys) == 1 and dims and m.unit == "%" and m.den and m.base in ("loans", "transactions") and keys[0] != "avg_loan_rate":
            sel.append(f"{'COUNT(*)' if m.den == '1' else f'SUM({m.den})'} AS sample_size")  # lets the analysis judge reliability
        if m.where and not many:
            where.insert(0, m.where)
        if m.stock and not it.grain:
            where.append(f"{date_col} = {lit(self.last_month_end(it.end))}")
        elif date_col and it.start:
            where += [f"{date_col} >= {lit(it.start)}", f"{date_col} < {lit(it.end)}"]
        elif date_col == "l.default_date" or (it.grain and date_col in ("c.churn_date",)):
            where.append(f"{date_col} IS NOT NULL")
        if m.stock and it.grain and it.grain != "month":
            # Read the balance at the last month end of each quarter or year
            where.append(f"d.month_end IN (SELECT MAX(x.month_end) FROM deposits x GROUP BY {self.period('x.month_end', it.grain)})")
        sql = "SELECT " + ", ".join(sel) + "\n" + self._joins(m.base, sorted(alias, key="cbakpltd".index))
        if where:
            sql += "\nWHERE " + " AND ".join(where)
        return sql + ("\nGROUP BY " + ", ".join(grp) if grp else "")

    def _churn(self, it: Intent) -> str:
        """Churn rate needs customers active at the start of each period, so it has its own shape."""
        where, alias = self._filters(it, "customers")
        dims = [DIMENSIONS[d] for d in it.dimensions]
        alias |= {d.alias for d in dims}
        sel = [f"{d.expr} AS {n}" for n, d in zip(it.dimensions, dims)]
        grp = [d.expr for d in dims]
        if not it.grain:
            s = lit(it.start)
            size = [f"SUM(CASE WHEN c.join_date < {s} AND (c.churn_date IS NULL OR c.churn_date >= {s}) THEN 1 ELSE 0 END) AS sample_size"] if dims else []
            sql = "SELECT " + ", ".join([*sel, f"{self.value('churn_rate', it.start, it.end)} AS churn_rate", *size]) + "\n" + self._joins("customers", alias)
        else:
            if it.grain != "month":
                raise CompileError("Churn rate over time is available by month.")
            first = "CAST(DATE_TRUNC('month', m.month_end) AS DATE)" if self.pg else "DATE(m.month_end, 'start of month')"
            num = f"SUM(CASE WHEN c.churn_date >= {first} AND c.churn_date <= m.month_end THEN 1 ELSE 0 END)"
            per = self.period("m.month_end", "month")
            joins = self._joins("customers", alias).replace("FROM customers c", "", 1)
            sql = ("SELECT " + ", ".join([f"{per} AS period", *sel, f"{self.rnd(f'100.0 * {num} / NULLIF(COUNT(*), 0)')} AS churn_rate"])
                   + f"\nFROM (SELECT DISTINCT month_end FROM deposits WHERE month_end >= {lit(it.start)} AND month_end < {lit(it.end)}) m"
                   + f"\nJOIN customers c ON c.join_date < {first} AND (c.churn_date IS NULL OR c.churn_date >= {first}){joins}")
            grp = [per, *grp]
        if where:
            sql += "\nWHERE " + " AND ".join(where)
        return sql + ("\nGROUP BY " + ", ".join(grp) if grp else "")

    def baseline(self, it: Intent) -> tuple[date, date]:
        """Start and end of the comparison period."""
        months = (it.end.year - it.start.year) * 12 + it.end.month - it.start.month
        if it.baseline == "previous_period" and it.start.day == 1 and it.end.day == 1:
            return add_months(it.start, -months), it.start
        if it.baseline == "previous_period":
            return it.start - (it.end - it.start), it.start
        return add_months(it.start, -12), add_months(it.end, -12)

    def compare(self, it: Intent) -> str:
        key = it.metrics[0]
        m = METRICS[key]
        if not m.date and key != "churn_rate":
            raise CompileError(f"{m.label} is only known at the as-of date, so two periods cannot be compared.")
        s0, e0 = self.baseline(it)
        where, alias = self._filters(it, m.base)
        alias |= {DIMENSIONS[d].alias for d in it.dimensions}
        if m.where:
            where.insert(0, m.where)
        lo = min(s0, it.start)
        if m.stock:
            where.append(f"d.month_end IN ({lit(self.last_month_end(e0))}, {lit(self.last_month_end(it.end))})" if not it.grain else f"d.month_end >= {lit(lo)} AND d.month_end < {lit(it.end)}")
        elif m.date:
            where += [f"{m.date} >= {lit(lo)}", f"{m.date} < {lit(it.end)}"]
        joins = self._joins(m.base, sorted(alias, key="cbakpltd".index))
        sel, grp, order = [], [], ""
        if it.grain and it.grain != "year" and it.baseline == "previous_year" and key != "churn_rate" and not it.dimensions:
            p = self.part(m.date, it.grain)
            sel, grp = [f"{p} AS {it.grain}_of_year"], [p]
            order = f"\nORDER BY MAX({m.date})"
            if m.stock:  # one month end per row, so sum by date range instead of a single snapshot
                cur, prev = (f"SUM(CASE WHEN d.month_end >= {lit(a)} AND d.month_end < {lit(b)} THEN d.closing_balance ELSE 0 END)" for a, b in ((it.start, it.end), (s0, e0)))
                if it.grain == "quarter":
                    raise CompileError("Compare deposit balances by month rather than by quarter.")
            else:
                cur, prev = self.value(key, it.start, it.end), self.value(key, s0, e0)
        else:
            sel = [f"{DIMENSIONS[d].expr} AS {d}" for d in it.dimensions]
            grp = [DIMENSIONS[d].expr for d in it.dimensions]
            cur, prev = self.value(key, it.start, it.end), self.value(key, s0, e0)
        inner = "SELECT " + ", ".join([*sel, f"{prev} AS previous_{key}", f"{cur} AS current_{key}", *([f"MAX({m.date}) AS sort_key"] if order else [])]) + f"\n{joins}" + ("\nWHERE " + " AND ".join(where) if where else "") + ("\nGROUP BY " + ", ".join(grp) if grp else "")
        names = [x.split(" AS ")[-1] for x in sel]
        c, p_ = f"current_{key}", f"previous_{key}"
        change = f"{self.rnd(f'{c} - {p_}')} AS change"
        pct = "" if m.unit == "%" else f", {self.rnd(f'100.0 * ({c} - {p_}) / NULLIF({p_}, 0)')} AS change_pct"
        sql = f"WITH periods AS (\n{inner}\n)\nSELECT {', '.join([*names, p_, c, change])}{pct}\nFROM periods"
        if it.direction and it.dimensions:
            sql += f"\nWHERE {c} {'<' if it.direction == 'decline' else '>'} {p_}"
        if order:
            sql += "\nORDER BY sort_key"
        elif it.dimensions:
            asc = it.direction == "decline" or (it.order == "asc" and not it.direction)
            sql += f"\nORDER BY {'change' if m.unit == '%' else 'change_pct' if it.direction else 'change'} {'ASC' if asc else 'DESC'}"
        return sql + (f"\nLIMIT {it.limit}" if it.limit else "")

    def drivers(self, it: Intent) -> str:
        """Split a metric's change across several dimensions, so contributions can be ranked."""
        key = it.metrics[0]
        m = METRICS[key]
        if not m.additive or not m.date:
            raise CompileError(f"{m.label} cannot be split into additive contributions.")
        s0, e0 = self.baseline(it)
        dims = {"deposits": ["region", "branch", "segment", "account_type"], "loans": ["region", "segment", "loan_type"],
                "transactions": ["region", "segment", "category", "channel"], "customers": ["region", "segment"]}[m.base]
        parts = []
        for d in dims:
            dim = DIMENSIONS[d]
            where, alias = self._filters(it, m.base)
            alias |= {dim.alias}
            if m.where:
                where.insert(0, m.where)
            if m.stock:
                where.append(f"d.month_end IN ({lit(self.last_month_end(e0))}, {lit(self.last_month_end(it.end))})")
            parts.append(f"SELECT {lit(dim.label)} AS dimension, {dim.expr} AS value, {self.value(key, s0, e0)} AS previous_{key}, {self.value(key, it.start, it.end)} AS current_{key}\n"
                         f"{self._joins(m.base, sorted(alias, key='cbakpltd'.index))}" + ("\nWHERE " + " AND ".join(where) if where else "") + f"\nGROUP BY {dim.expr}")
        c, p = f"current_{key}", f"previous_{key}"
        return ("WITH contributions AS (\n" + "\nUNION ALL\n".join(parts) + f"\n)\nSELECT dimension, value, {p}, {c}, {self.rnd(f'{c} - {p}')} AS change, "
                f"{self.rnd(f'100.0 * ({c} - {p}) / NULLIF({p}, 0)')} AS change_pct\nFROM contributions\nORDER BY dimension, change")

    def profitability(self, it: Intent) -> str:
        """Contribution margin per customer group over the last 12 months. Uses the stated assumptions."""
        a = ASSUMPTIONS
        end, start = self.as_of + timedelta(days=1), add_months(self.as_of + timedelta(days=1), -12)
        dims = [d for d in it.dimensions if DIMENSIONS[d].alias in "cb"] or ["segment"]
        where, alias = self._filters(it, "customers")
        if alias - {"c", "b"}:
            raise CompileError("Profitability can be split or filtered by customer and branch attributes only.")
        alias |= {DIMENSIONS[d].alias for d in dims}
        active = "SUM(CASE WHEN c.is_churned = 0 THEN 1 ELSE 0 END)"
        ftp = a["funds_transfer_rate"]
        margin = "(deposit_margin + loan_margin + card_income + fee_income - credit_losses - service_cost)"
        clv = "clv" in it.metrics
        churn = self.value("churn_rate", start, end)
        sql = f"""WITH dep AS (
SELECT d.customer_id, SUM(d.closing_balance * ({ftp} - p.interest_rate) / 1200.0) AS v
FROM deposits d JOIN accounts a ON a.account_id = d.account_id JOIN products p ON p.product_id = a.product_id
WHERE d.month_end >= {lit(start)} AND d.month_end < {lit(end)} GROUP BY d.customer_id
), lns AS (
SELECT l.customer_id, SUM(CASE WHEN l.status IN ('Current', 'Delinquent') THEN l.outstanding_balance * (l.interest_rate - {ftp}) / 100.0 ELSE 0 END) AS v,
SUM(CASE WHEN l.default_date >= {lit(start)} THEN l.outstanding_balance * {a['loss_given_default'] / 100} ELSE 0 END) AS loss
FROM loans l GROUP BY l.customer_id
), crd AS (
SELECT k.customer_id, SUM(k.current_balance * p.interest_rate / 100.0 * {a['revolving_share'] / 100}) AS v
FROM credit_cards k JOIN products p ON p.product_id = k.product_id GROUP BY k.customer_id
), txn AS (
SELECT t.customer_id, SUM(CASE WHEN t.transaction_type = 'Card Purchase' THEN t.amount * {a['interchange_rate'] / 100} ELSE 0 END) AS inter,
SUM(CASE WHEN t.transaction_type = 'Fee' THEN t.amount ELSE 0 END) AS fees
FROM transactions t WHERE t.status = 'Completed' AND t.transaction_type IN ('Card Purchase', 'Fee') AND t.transaction_date >= {lit(start)} AND t.transaction_date < {lit(end)} GROUP BY t.customer_id
), grp AS (
SELECT {', '.join(f'{DIMENSIONS[d].expr} AS {d}' for d in dims)}, {active} AS active_customers,
{self.rnd('SUM(COALESCE(dep.v, 0))')} AS deposit_margin, {self.rnd('SUM(COALESCE(lns.v, 0))')} AS loan_margin,
{self.rnd('SUM(COALESCE(crd.v, 0) + COALESCE(txn.inter, 0))')} AS card_income, {self.rnd('SUM(COALESCE(txn.fees, 0))')} AS fee_income,
{self.rnd('SUM(COALESCE(lns.loss, 0))')} AS credit_losses, {active} * {a['service_cost']} AS service_cost{f', {churn} AS churn_rate' if clv else ''}
{self._joins('customers', sorted(alias))}
LEFT JOIN dep ON dep.customer_id = c.customer_id LEFT JOIN lns ON lns.customer_id = c.customer_id
LEFT JOIN crd ON crd.customer_id = c.customer_id LEFT JOIN txn ON txn.customer_id = c.customer_id
{'WHERE ' + ' AND '.join(where) if where else ''}
GROUP BY {', '.join(DIMENSIONS[d].expr for d in dims)}
)
"""
        per = f"{margin} / NULLIF(active_customers, 0)"
        if clv:  # margin x r / (1 + d - r), the standard constant-retention formula
            r = "(1 - churn_rate / 100.0)"
            sql += f"SELECT {', '.join(dims)}, {self.rnd(f'{per} * {r} / ({1 + a['discount_rate'] / 100} - {r})', 0)} AS lifetime_value, {self.rnd(per)} AS margin_per_customer, churn_rate, active_customers\nFROM grp\nORDER BY lifetime_value "
        else:
            key = "margin_per_customer" if "margin_per_customer" in it.metrics else "contribution_margin"
            sql += f"SELECT {', '.join(dims)}, {self.rnd(margin)} AS contribution_margin, {self.rnd(per)} AS margin_per_customer, active_customers, deposit_margin, loan_margin, card_income, fee_income, credit_losses, service_cost\nFROM grp\nORDER BY {key} "
        return sql + (it.order or "desc").upper() + (f"\nLIMIT {it.limit}" if it.limit else "")

    def adoption(self, it: Intent) -> str:
        hold = ("WITH holdings AS (\nSELECT customer_id, product_id FROM accounts WHERE status <> 'Closed'\nUNION\nSELECT customer_id, product_id FROM credit_cards WHERE status = 'Active'\n"
                "UNION\nSELECT customer_id, product_id FROM loans WHERE status <> 'Closed'\n)\n")
        where, alias = self._filters(it, "customers")
        dims = [d for d in it.dimensions if d != "product"]
        if (alias | {DIMENSIONS[d].alias for d in dims}) - {"c", "b"}:
            raise CompileError("Product adoption can be split or filtered by customer and branch attributes only.")
        where = " AND ".join(["c.is_churned = 0", *where])
        joins = self._joins("customers", sorted(alias | {DIMENSIONS[d].alias for d in dims}))
        if dims:
            e = ", ".join(DIMENSIONS[d].expr for d in dims)
            return (hold + f"SELECT {', '.join(f'{DIMENSIONS[d].expr} AS {d}' for d in dims)}, {self.rnd('1.0 * COUNT(h.product_id) / COUNT(DISTINCT c.customer_id)')} AS products_per_customer, "
                    f"COUNT(DISTINCT c.customer_id) AS active_customers\n{joins}\nLEFT JOIN holdings h ON h.customer_id = c.customer_id\nWHERE {where}\nGROUP BY {e}\nORDER BY products_per_customer {(it.order or 'desc').upper()}")
        b = " JOIN branches b ON b.branch_id = c.branch_id" if "b" in alias else ""
        return (hold + f"SELECT p.product_name AS product, p.category AS product_category, COUNT(DISTINCT c.customer_id) AS holders, "
                f"{self.rnd(f'100.0 * COUNT(DISTINCT c.customer_id) / (SELECT COUNT(*) FROM customers c{b} WHERE {where})')} AS adoption_rate\n"
                f"{joins}\nJOIN holdings h ON h.customer_id = c.customer_id\nJOIN products p ON p.product_id = h.product_id\nWHERE {where}\nGROUP BY p.product_name, p.category\nORDER BY adoption_rate {(it.order or 'desc').upper()}")

    def anomaly(self, it: Intent) -> str:
        """Card purchases more than four standard deviations above the card's own norm, or made between 0:00 and 5:00."""
        where, alias = self._filters(it, "transactions")
        if alias - {"t", "c", "b", "k"}:
            raise CompileError("Unusual-transaction search covers card purchases only.")
        h = self.hour("t.transaction_date")
        big = "(t.amount > n.mean_amount AND (t.amount - n.mean_amount) * (t.amount - n.mean_amount) > 16 * n.variance)"
        cond = " AND ".join(["t.status = 'Completed'", "t.transaction_type = 'Card Purchase'", f"t.transaction_date >= {lit(it.start)}", f"t.transaction_date < {lit(it.end)}", *where])
        return (f"WITH norms AS (\nSELECT card_id, AVG(amount) AS mean_amount, AVG(amount * amount) - AVG(amount) * AVG(amount) AS variance\nFROM transactions\n"
                f"WHERE status = 'Completed' AND transaction_type = 'Card Purchase'\nGROUP BY card_id\nHAVING COUNT(*) >= 10\n)\n"
                f"SELECT t.transaction_id, t.customer_id, t.transaction_date, t.category, t.channel, t.amount, {self.rnd('n.mean_amount')} AS card_average, {self.rnd('t.amount / n.mean_amount', 1)} AS times_average, "
                f"CASE WHEN {big} AND {h} < 5 THEN 'Large amount at night' WHEN {big} THEN 'Large amount' ELSE 'Night-time purchase' END AS reason\n"
                f"{self._joins('transactions', sorted(alias - {'t'}, key='cbk'.index))}\nJOIN norms n ON n.card_id = t.card_id\nWHERE {cond} AND ({big} OR {h} < 5)\nORDER BY times_average DESC, t.transaction_id\nLIMIT {it.limit or 200}")

    def distribution(self, it: Intent) -> str:
        label, frm, expr, width, _, cap = DISTRIBUTIONS[it.field]
        x = f"CASE WHEN {expr} >= {cap} THEN {cap} ELSE {expr} END" if cap else expr
        b = f"CAST(FLOOR(({x}) / {width}.0) * {width} AS INTEGER)"
        where, alias = self._filters(it, "")
        base_alias = expr[0]
        if alias - {base_alias}:
            raise CompileError(f"The {label.lower()} distribution cannot be filtered that way.")
        extra = "".join(f" AND {w}" for w in where)
        return f"SELECT {b} AS bin_start, COUNT(*) AS frequency\nFROM {frm}{extra}\nGROUP BY {b}\nORDER BY bin_start"
