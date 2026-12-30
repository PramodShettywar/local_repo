"""Realistic questions with the SQL behaviour we expect and an independent answer.

Each entry: question, tables the SQL must read, fragments it must contain, result column to check, and `expect`,
a function of the raw pandas frames that returns the right numbers without using the app's SQL layer.
`expect` returns a number, or a Series indexed by the first result column (tuples for two keys).
"""
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Callable

import pandas as pd
import pytest

D = pd.Timestamp
END, Y1, Y2, NOV, MAY = D("2026-12-01"), D("2025-12-01"), D("2024-12-01"), D("2026-11-30"), D("2026-05-31")


@dataclass
class Q:
    question: str
    tables: set[str]
    contains: tuple[str, ...]
    column: str
    expect: Callable[[Any], Any]
    chart: str | None = None
    key: int = 1  # how many leading columns identify a row


def txn(r, a=Y1, b=END, **eq):
    t = r.transactions
    t = t[(t.status == "Completed") & (t.transaction_date >= a) & (t.transaction_date < b)]
    for k, v in eq.items():
        t = t[t[k] == v]
    return t


def card(r, a=Y1, b=END, **eq):
    return txn(r, a, b, transaction_type="Card Purchase", **eq)


def dep(r, day=NOV):
    return r.deposits[r.deposits.month_end == day]


def act(r):
    return r.customers[r.customers.is_churned == 0]


def ym(s):
    return s.dt.strftime("%Y-%m")


def rate(df, col, val, by):
    return df.groupby(by).apply(lambda g: 100 * (g[col] == val).mean(), include_groups=False)


def churn(c, a, b):
    base = c[(c.join_date < a) & (c.churn_date.isna() | (c.churn_date >= a))]
    return 100 * ((base.churn_date >= a) & (base.churn_date < b)).sum() / len(base)


def loans(r, a=None, b=END):
    x = r.loans
    return x if a is None else x[(x.disbursement_date >= a) & (x.disbursement_date < b)]


def holdings(r):
    p = r.products.set_index("product_id").product_name
    h = pd.concat([r.accounts[r.accounts.status != "Closed"][["customer_id", "product_id"]], r.credit_cards[r.credit_cards.status == "Active"][["customer_id", "product_id"]],
                   r.loans[r.loans.status != "Closed"][["customer_id", "product_id"]]]).drop_duplicates()
    h = h[h.customer_id.isin(act(r).customer_id)]
    return h.assign(product=h.product_id.map(p))


BAND = lambda s: pd.cut(s, [0, 579, 669, 739, 799, 900], labels=["300-579", "580-669", "670-739", "740-799", "800-850"]).astype(str)  # noqa: E731
WHEN = "t.transaction_date"
BANK = [
    # The user's sample questions
    Q("What was our total transaction volume last month?", {"transactions"}, ("SUM", "2026-11-01", "Completed"), "transaction_volume", lambda r: txn(r, D("2026-11-01")).amount.sum()),
    Q("Which customer segments have the highest credit card spending?", {"transactions", "customers"}, ("Card Purchase", "GROUP BY", "DESC"), "card_spend", lambda r: card(r).groupby("segment").amount.sum(), "bar"),
    Q("Which branches have declining deposits?", {"deposits", "branches"}, ("2026-05-31", "2026-11-30", "<"), "change",
      lambda r: (lambda s: s[s < 0])(dep(r).groupby("branch_name").closing_balance.sum() - dep(r, MAY).groupby("branch_name").closing_balance.sum()), "bar"),
    Q("What is the customer churn rate?", {"customers"}, ("churn_date", "2025-12-01"), "churn_rate", lambda r: churn(r.customers, Y1, END)),
    Q("Which loan categories have the highest default rates?", {"loans"}, ("Default", "GROUP BY", "DESC"), "default_rate", lambda r: rate(r.loans, "status", "Default", "loan_type"), "bar"),
    Q("Compare monthly loan disbursements.", {"loans"}, ("SUM", "disbursement_date"), "loan_disbursements", lambda r: (lambda x: x.groupby(ym(x.disbursement_date)).principal_amount.sum())(loans(r, Y1)), "line"),
    Q("Identify unusual transaction patterns.", {"transactions"}, ("Card Purchase", "LIMIT"), "", None, "scatter"),
    Q("Which customer segments are most profitable?", {"customers", "deposits", "loans", "transactions"}, ("GROUP BY", "DESC"), "", None, "bar"),
    Q("What factors are driving the decline in deposits?", {"deposits", "branches", "customers"}, ("UNION ALL",), "", None, "bar"),
    # Transactions
    Q("Transaction volume by channel as a pie chart", {"transactions"}, ("GROUP BY",), "transaction_volume", lambda r: txn(r).groupby("channel").amount.sum(), "pie"),
    Q("Failed transaction rate by channel this year", {"transactions"}, ("Failed", "2026-01-01"), "failure_rate", lambda r: (lambda t: rate(t[(t.transaction_date >= D("2026-01-01")) & (t.transaction_date < END)], "status", "Failed", "channel"))(r.transactions), "bar"),
    Q("Average transaction value by merchant category", {"transactions"}, ("GROUP BY",), "avg_transaction", lambda r: txn(r).groupby("category").amount.mean(), "bar"),
    Q("How many transactions were there in Q3 2026?", {"transactions"}, ("2026-07-01", "2026-10-01"), "transaction_count", lambda r: len(txn(r, D("2026-07-01"), D("2026-10-01")))),
    Q("Transaction volume by segment and channel", {"transactions", "customers"}, ("GROUP BY",), "transaction_volume", lambda r: txn(r).groupby(["segment", "channel"]).amount.sum(), "heatmap", 2),
    Q("Fee income by quarter", {"transactions"}, ("Fee",), "", None, "line"),
    # Cards
    Q("Show monthly credit card transactions.", {"transactions"}, ("Card Purchase", "GROUP BY"), "card_transactions", lambda r: (lambda t: t.groupby(ym(t.transaction_date)).size())(card(r)), "line"),
    Q("What was travel spending in March 2026 excluding students?", {"transactions", "customers"}, ("Travel", "2026-03-01", "Student"), "card_spend", lambda r: (lambda t: t[t.segment != "Student"].amount.sum())(card(r, D("2026-03-01"), D("2026-04-01"), category="Travel"))),
    Q("Compare North and South card spend by month", {"transactions", "customers", "branches"}, ("North", "South"), "card_spend", lambda r: (lambda t: t[t.region.isin(["North", "South"])].groupby([ym(t.transaction_date), "region"]).amount.sum())(card(r)), "line", 2),
    Q("Card transactions over 1000 last month", {"transactions"}, ("> 1000",), "card_transactions", lambda r: (card(r, D("2026-11-01")).amount > 1000).sum()),
    Q("Average credit utilisation by card tier", {"credit_cards"}, ("credit_limit",), "card_utilisation", lambda r: (lambda k: 100 * k.current_balance.sum() / k.credit_limit.sum())(r.credit_cards[r.credit_cards.status == "Active"].groupby("card_type")), "bar"),
    # Deposits
    Q("Top 5 branches by deposits", {"deposits", "branches"}, ("LIMIT 5", "2026-11-30"), "deposit_balance", lambda r: dep(r).groupby("branch_name").closing_balance.sum().nlargest(5), "bar"),
    Q("Show monthly deposits by region", {"deposits", "branches"}, ("GROUP BY",), "deposit_balance", lambda r: (lambda d: d.groupby([ym(d.month_end), "region"]).closing_balance.sum())(r.deposits[r.deposits.month_end >= Y1]), "line", 2),
    Q("Net deposit change by region over the last 6 months", {"deposits", "branches"}, ("2026-05-31",), "change", lambda r: dep(r).groupby("region").closing_balance.sum() - dep(r, MAY).groupby("region").closing_balance.sum(), "bar"),
    Q("Deposit balance by segment", {"deposits", "customers"}, ("2026-11-30",), "deposit_balance", lambda r: dep(r).groupby("segment").closing_balance.sum(), "bar"),
    Q("Net deposit flow by month", {"deposits"}, ("inflow", "outflow"), "net_deposit_flow", lambda r: (lambda d: (d.inflow - d.outflow).groupby(ym(d.month_end)).sum())(r.deposits[r.deposits.month_end >= Y1]), "line"),
    # Loans
    Q("Which 3 regions had the worst delinquency rate?", {"loans", "branches"}, ("Delinquent", "LIMIT 3", "DESC"), "delinquency_rate", lambda r: rate(r.loans[r.loans.status != "Closed"], "status", "Delinquent", "region").nlargest(3), "bar"),
    Q("Show loan disbursements by loan type for 2025", {"loans"}, ("2025-01-01", "2026-01-01"), "loan_disbursements", lambda r: loans(r, D("2025-01-01"), D("2026-01-01")).groupby("loan_type").principal_amount.sum(), "bar"),
    Q("Personal loan default rate by credit score band", {"loans", "customers"}, ("Personal", "CASE"), "default_rate", lambda r: (lambda x: rate(x.assign(b=BAND(x.credit_score)), "status", "Default", "b"))(r.loans[r.loans.loan_type == "Personal"]), "bar"),
    Q("Outstanding loans by region", {"loans", "branches"}, ("outstanding_balance",), "loan_outstanding", lambda r: r.loans.groupby("region").outstanding_balance.sum(), "bar"),
    # Customers
    Q("How many customers do we have?", {"customers"}, ("COUNT",), "customer_count", lambda r: len(act(r))),
    Q("Churn rate by segment in 2025", {"customers"}, ("2025-01-01", "GROUP BY"), "churn_rate", lambda r: r.customers.groupby("segment").apply(lambda g: churn(g, D("2025-01-01"), D("2026-01-01")), include_groups=False), "bar"),
    Q("Which cities have the most active customers?", {"customers", "branches"}, ("DESC",), "customer_count", lambda r: act(r).groupby("city").size(), "bar"),
    Q("Average income and average credit score by branch", {"customers", "branches"}, ("GROUP BY",), "avg_income", lambda r: act(r).groupby("branch_name").annual_income.mean(), "scatter"),
    Q("What is the mobile adoption rate by age band?", {"customers"}, ("digital_active",), "digital_share", lambda r: (lambda c: 100 * c.groupby(pd.cut(c.age, [0, 24, 34, 44, 54, 64, 200], labels=["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]).astype(str)).digital_active.mean())(act(r)), "bar"),
    Q("New customers per quarter in 2026", {"customers"}, ("join_date", "2026-01-01"), "", None),
    Q("Distribution of credit scores", {"customers"}, ("FLOOR", "GROUP BY"), "frequency", lambda r: (act(r).credit_score // 25 * 25).value_counts(), "histogram"),
    # Products and value
    Q("Product adoption rates", {"products", "accounts", "loans", "credit_cards"}, ("COUNT(DISTINCT",), "adoption_rate", lambda r: 100 * holdings(r).groupby("product").customer_id.nunique() / len(act(r)), "bar"),
    Q("Average products per customer by segment", {"accounts", "loans", "credit_cards"}, ("GROUP BY",), "products_per_customer", lambda r: (lambda h, c: h.groupby("segment").size() / c.groupby("segment").size())(holdings(r).merge(act(r)[["customer_id", "segment"]]), act(r)), "bar"),
    Q("Customer lifetime value by segment", {"customers", "deposits", "loans"}, ("lifetime_value",), "", None, "bar"),
]
NOT_ANSWERED = {  # question: expected status
    "What is our staff turnover?": "clarify", "Deposits in 2031": "clarify", "delete all customers": "refused", "DROP TABLE loans": "error",
    "List customer emails": "refused", "SELECT * FROM customers": "error", "SELECT email FROM customers": "error", "UPDATE loans SET status = 'Closed'": "error",
}


def load_raw(engine):
    """Raw tables as pandas frames, with the branch and customer fields the expected answers group by."""
    f = {t: pd.read_sql(f"SELECT * FROM {t}", engine) for t in ("branches", "products", "customers", "accounts", "credit_cards", "loans", "deposits", "transactions")}
    for t, cols in {"customers": ["join_date", "churn_date"], "loans": ["disbursement_date", "default_date"], "deposits": ["month_end"], "transactions": ["transaction_date"]}.items():
        for c in cols:
            f[t][c] = pd.to_datetime(f[t][c])
    b = f["branches"].set_index("branch_id")
    for t in ("customers", "loans", "deposits", "accounts"):
        for c in ("region", "branch_name", "city", "branch_type"):
            f[t][c] = f[t]["branch_id"].map(b[c])
    c = f["customers"].set_index("customer_id")
    for t in ("loans", "deposits", "transactions", "credit_cards", "accounts"):
        f[t]["segment"] = f[t]["customer_id"].map(c["segment"])
        f[t]["credit_score"] = f[t]["customer_id"].map(c["credit_score"])
    f["transactions"]["region"] = f["transactions"]["customer_id"].map(c["region"])
    return SimpleNamespace(**f)


def norm(k):
    return tuple(map(str, k)) if isinstance(k, (tuple, list)) else str(k)


def check(q: Q, p: dict, raw) -> None:
    """Raise AssertionError unless answer payload `p` has the expected SQL shape and the independently calculated numbers."""
    assert p["status"] == "ok", p["answer"]
    assert p["validation"]["ok"] and p["sql_source"] == "rules"
    assert q.tables <= set(p["tables"])
    for part in q.contains:
        assert part in p["sql"], part
    assert (p["chart"] or {}).get("type") == q.chart if q.chart else True
    assert p["rows"] and p["answer"] and p["analysis"]["findings"]
    assert not p["intent"]["filters"] or "exclud" not in q.question or "<>" in p["sql"] or "NOT" in p["sql"]
    if q.expect is None:
        return
    want, names = q.expect(raw), [c["name"] for c in p["columns"]]
    i = names.index(q.column)
    if not isinstance(want, pd.Series):
        assert len(p["rows"]) == 1 and float(p["rows"][0][i]) == pytest.approx(float(want), abs=.01)
        return
    got = {norm(r[0] if q.key == 1 else r[: q.key]): float(r[i]) for r in p["rows"]}
    want = {norm(k): float(v) for k, v in want.items() if pd.notna(v)}
    assert got.keys() == want.keys()
    for k, v in want.items():
        assert got[k] == pytest.approx(v, abs=.0101, rel=1e-6), k
