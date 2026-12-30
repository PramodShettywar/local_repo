"""Customer features as they were known on a given date. Nothing dated later is used."""
from functools import lru_cache

import numpy as np
import pandas as pd

from app.db.engine import as_of_date, read_df


@lru_cache
def _base():
    """Load monthly aggregates once; every snapshot is cut from them."""
    month = "SUBSTR(CAST({} AS VARCHAR(30)), 1, 7)"
    tx = read_df(f"""SELECT customer_id, {month.format('transaction_date')} AS month, COUNT(*) AS n, SUM(CASE WHEN card_id IS NOT NULL THEN amount ELSE 0 END) AS card_spend,
        SUM(CASE WHEN channel IN ('Mobile', 'Online') THEN 1 ELSE 0 END) AS digital_n FROM transactions WHERE status = 'Completed' AND transaction_type NOT IN ('Salary', 'Fee') GROUP BY customer_id, {month.format('transaction_date')}""")
    dep = read_df(f"SELECT customer_id, {month.format('month_end')} AS month, SUM(closing_balance) AS balance FROM deposits GROUP BY customer_id, {month.format('month_end')}")
    cust = read_df("SELECT customer_id, segment, age, annual_income, credit_score, satisfaction_score, digital_active, join_date, churn_date FROM customers", )
    acc = read_df("SELECT customer_id, open_date AS start_date FROM accounts UNION ALL SELECT customer_id, issue_date FROM credit_cards UNION ALL SELECT customer_id, disbursement_date FROM loans")
    for d, cols in ((cust, ["join_date", "churn_date"]), (acc, ["start_date"])):
        for c in cols:
            d[c] = pd.to_datetime(d[c])
    piv = {k: tx.pivot(index="customer_id", columns="month", values=k).fillna(0) for k in ("n", "card_spend", "digital_n")}
    piv["balance"] = dep.pivot(index="customer_id", columns="month", values="balance").fillna(0)
    return cust, acc, piv


FEATURES = {
    "tenure_months": "Months with the bank", "age": "Age", "annual_income": "Annual income", "credit_score": "Credit score", "satisfaction_score": "Satisfaction score", "digital_active": "Uses digital channels",
    "n_products": "Products held", "balance": "Deposit balance", "balance_change": "Balance change, 3 months", "txn_per_month": "Transactions per month", "activity_change": "Activity change, 3 months", "card_spend_per_month": "Card spend per month",
}


def snapshot(as_of: pd.Timestamp) -> pd.DataFrame:
    """One row per customer active on `as_of` with at least six months of history."""
    cust, acc, piv = _base()
    c = cust[(cust.join_date <= as_of - pd.DateOffset(months=6)) & (cust.churn_date.isna() | (cust.churn_date > as_of))].set_index("customer_id")
    months = [str(p) for p in pd.period_range(end=as_of.to_period("M"), periods=6, freq="M")]
    recent, before = months[3:], months[:3]

    def mean(k, ms):
        return piv[k].reindex(columns=ms, fill_value=0).mean(axis=1).reindex(c.index).fillna(0)

    n1, n0, b1, b0 = mean("n", recent), mean("n", before), mean("balance", recent[-1:]), mean("balance", before[-1:])
    return pd.DataFrame({
        "tenure_months": (as_of - c.join_date).dt.days / 30.44, "age": c.age, "annual_income": c.annual_income, "credit_score": c.credit_score, "satisfaction_score": c.satisfaction_score, "digital_active": c.digital_active,
        "n_products": acc[acc.start_date <= as_of].groupby("customer_id").size().reindex(c.index).fillna(0), "balance": b1, "balance_change": np.clip((b1 - b0) / (b0 + 500), -1, 3),
        "txn_per_month": mean("n", months), "activity_change": np.clip((n1 - n0) / (n0 + 1), -1, 3), "card_spend_per_month": mean("card_spend", months),
    }).astype(float)


def churned_within(ids: pd.Index, as_of: pd.Timestamp, months: int) -> pd.Series:
    cust = _base()[0].set_index("customer_id").churn_date.reindex(ids)
    return ((cust > as_of) & (cust <= as_of + pd.offsets.MonthEnd(months))).astype(int)


def today() -> pd.Timestamp:
    return pd.Timestamp(as_of_date())
