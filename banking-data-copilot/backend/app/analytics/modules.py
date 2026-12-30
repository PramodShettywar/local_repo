"""Ten reusable analytics modules. Each returns {"kpis", "charts", "tables", "findings"}."""
import pandas as pd

from app.agents.analysis import plain
from app.agents.columns import fmt
from app.analytics.core import chart, flow_kpi, frame, kpi, make, run, scalar, table, window
from app.sql.compiler import add_months
from app.sql.semantic import ASSUMPTIONS


def pack(kpis=(), charts=(), tables=(), findings=()) -> dict:
    return plain({"kpis": list(kpis), "charts": [c for c in charts if c], "tables": list(tables), "findings": list(findings)})


def segmentation(months=12, region=None) -> dict:
    n = frame("customer_count", "segment", region=region)
    spend = frame("card_spend", "segment", months=months, region=region)
    d = n.merge(spend, on="segment", how="left").fillna({"card_spend": 0})
    d["spend_per_customer"] = d.card_spend / d.customer_count
    top = d.loc[d.spend_per_customer.idxmax()]
    return pack([kpi("Active customers", int(n.customer_count.sum()), "count"), flow_kpi("new_customers", months, region)],
                [chart("customer_count", "segment", region=region), chart("card_spend", "segment", months=months, region=region), chart("customer_count", "age_band", region=region)],
                [table(d.sort_values("card_spend", ascending=False), {"segment": ("Segment", ""), "customer_count": ("Active customers", "count"), "card_spend": ("Card spend", "USD"), "spend_per_customer": ("Spend per customer", "USD")}, "Segments")],
                [f"{top.segment} customers spend the most on cards per head: {fmt(top.spend_per_customer, 'USD')} in the last {months} months."])


def churn(months=12, region=None) -> dict:
    s, e = window(months)
    now, prev = scalar("churn_rate", start=s, end=e, region=region), scalar("churn_rate", start=add_months(s, -months), end=s, region=region) if months <= 12 else None
    d = frame("churn_rate", "segment", start=s, end=e, region=region)
    return pack([kpi("Churn rate", now, "%", previous=prev, good="down", note=f"Last {months} months" + (", against the period before" if prev else "")), flow_kpi("churned_customers", months, region)],
                [chart("churn_rate", "segment", months=months, region=region), chart("churn_rate", months=max(months, 12), grain="month", region=region, title="Monthly churn rate"), chart("churn_rate", "digital", months=months, region=region)],
                findings=[f"{d.segment[0]} has the highest churn rate at {fmt(d.churn_rate[0], '%')}." if len(d) else "No churn data."])


def transactions(months=12, region=None) -> dict:
    t = frame("transaction_volume", "transaction_type", months=months, region=region)
    return pack([flow_kpi("transaction_volume", months, region), flow_kpi("transaction_count", months, region), flow_kpi("avg_transaction", months, region), flow_kpi("failure_rate", months, region)],
                [chart("transaction_volume", months=max(months, 6), grain="month", region=region), chart("transaction_count", "channel", months=max(months, 6), grain="month", region=region, title="Transactions by channel per month"),
                 chart("transaction_volume", "transaction_type", months=months, region=region), chart("transaction_count", ["channel", "segment"], months=months, region=region)],
                findings=[f"{t.transaction_type[0]} is the largest type by value at {fmt(t.transaction_volume[0], 'USD')}." if len(t) else "No transactions."])


def cards(months=12, region=None) -> dict:
    return pack([flow_kpi("card_spend", months, region), kpi("Active cards", scalar("card_count", region=region), "count"), kpi("Limit in use", scalar("card_utilisation", region=region), "%", note="Balance owed as a share of limits"), flow_kpi("avg_card_purchase", months, region)],
                [chart("card_spend", "category", months=months, region=region), chart("card_spend", months=max(months, 6), grain="month", region=region), chart("card_utilisation", "card_type", region=region)])


def loans(months=12, region=None) -> dict:
    d = frame("default_rate", "loan_type", region=region)
    return pack([kpi("Outstanding loans", scalar("loan_outstanding", region=region), "USD"), flow_kpi("loan_disbursements", months, region), kpi("Default rate", scalar("default_rate", region=region), "%", note="Share of all loans issued"),
                 kpi("Delinquency rate", scalar("delinquency_rate", region=region), "%", note="Share of open loans")],
                [chart("loan_disbursements", months=max(months, 6), grain="month", region=region), chart("loan_outstanding", "loan_type", region=region), chart("default_rate", "loan_type", region=region), chart("default_rate", "credit_band", region=region),
                 chart("default_count", months=max(months, 12), grain="quarter", region=region, title="Loans entering default per quarter"), chart("loan_count", "loan_status", region=region, title="Loans by status")],
                findings=[f"{d.loan_type[0]} loans have the highest default rate at {fmt(d.default_rate[0], '%')}." if len(d) else "No loans."])


def deposits(months=12, region=None) -> dict:
    s, e = window(months)
    now, prev = scalar("deposit_balance", end=e, region=region), scalar("deposit_balance", end=s, region=region) if months < 36 else None
    return pack([kpi("Deposit balance", now, "USD", previous=prev, note=f"Against {months} months ago" if prev else ""), flow_kpi("net_deposit_flow", months, region)],
                [chart("deposit_balance", months=max(months, 6), grain="month", region=region), chart(["deposit_inflow", "deposit_outflow"], months=max(months, 6), grain="month", region=region, title="Deposit inflow and outflow"), chart("deposit_balance", "account_type", region=region),
                 chart("deposit_balance", "branch", months=min(months, 24), region=region, kind="compare", baseline="previous_period", direction="decline", title=f"Branches losing deposits, last {min(months, 24)} months")],
                findings=[f"Deposits {'rose' if now >= prev else 'fell'} {abs(now / prev - 1):.1%} over {months} months." if prev and now else "No earlier balance to compare with."])


def branches(months=12, region=None) -> dict:
    m = min(months, 24)
    g = frame("deposit_balance", "branch", months=m, region=region, kind="compare", baseline="previous_period").rename(columns={"current_deposit_balance": "deposits", "change_pct": "growth"})[["branch", "deposits", "growth"]]
    p = frame("contribution_margin", "branch", region=region, kind="profitability")[["branch", "contribution_margin", "active_customers"]]
    c = frame("churn_rate", "branch", months=months, region=region)[["branch", "churn_rate"]]
    x = frame("default_rate", "branch", region=region)[["branch", "default_rate"]]
    d = p.merge(g, on="branch", how="left").merge(c, on="branch", how="left").merge(x, on="branch", how="left")
    # Score: average percentile rank over five measures, equally weighted
    ranks = pd.concat([d.contribution_margin.rank(pct=True), d.growth.rank(pct=True), d.deposits.rank(pct=True), d.churn_rate.rank(pct=True, ascending=False), d.default_rate.rank(pct=True, ascending=False)], axis=1)
    d["score"] = (ranks.mean(axis=1) * 100).round(0)
    d = d.sort_values("score", ascending=False)
    return pack(tables=[table(d, {"branch": ("Branch", ""), "score": ("Score", "points"), "deposits": ("Deposits", "USD"), "growth": (f"Deposit growth, {m} months", "%"), "contribution_margin": ("Contribution margin", "USD"), "churn_rate": ("Churn rate", "%"), "default_rate": ("Default rate", "%"), "active_customers": ("Customers", "count")}, "Branch performance")],
                findings=[f"{d.branch.iloc[0]} ranks first and {d.branch.iloc[-1]} last. The score is the average percentile rank over margin, deposits, deposit growth, churn and defaults."])


def profitability(months=12, region=None) -> dict:
    c, r = run(make("contribution_margin", "segment", region=region, kind="profitability"))
    d = pd.DataFrame(r, columns=c)
    parts = [("deposit_margin", "Deposit margin", 1), ("loan_margin", "Loan margin", 1), ("card_income", "Card income", 1), ("fee_income", "Fee income", 1), ("credit_losses", "Credit losses", -1), ("service_cost", "Service cost", -1)]
    mix = [{"component": lab, "amount": round(float(d[k].sum()) * s, 2)} for k, lab, s in parts]
    spec = dict(type="bar", title="Where the margin comes from, last 12 months", data=mix, x={"key": "component", "label": "Component", "unit": ""}, y={"label": "Amount (USD)", "unit": "USD"}, series=[{"key": "amount", "label": "Amount"}], horizontal=True)
    a = ASSUMPTIONS
    return pack([kpi("Contribution margin", float(d.contribution_margin.sum()), "USD", note="Last 12 months, estimated")], [chart("contribution_margin", "segment", region=region, kind="profitability", months=12), spec],
                findings=[f"Estimated with a {a['funds_transfer_rate']:g}% funding rate, {a['interchange_rate']:g}% interchange, {a['loss_given_default']:g}% loss given default and ${a['service_cost']:g} service cost per customer."])


def lifetime_value(months=12, region=None) -> dict:
    d = frame("clv", "segment", region=region, kind="profitability")
    return pack(charts=[chart("clv", "segment", region=region, kind="profitability", title="Estimated customer lifetime value by segment")],
                tables=[table(d, {"segment": ("Segment", ""), "lifetime_value": ("Lifetime value", "USD"), "margin_per_customer": ("Yearly margin per customer", "USD"), "churn_rate": ("Yearly churn", "%"), "active_customers": ("Customers", "count")}, "Customer lifetime value")],
                findings=["Lifetime value = yearly margin × r / (1 + d − r), with retention r from last year's churn and discount rate d of 10%."])


def adoption(months=12, region=None) -> dict:
    d = frame(kind="adoption", by="segment", region=region)
    avg = (d.products_per_customer * d.active_customers).sum() / d.active_customers.sum()
    return pack([kpi("Products per customer", round(float(avg), 2), "x")], [chart(kind="adoption", region=region, title="Share of active customers holding each product"), chart(kind="adoption", by="segment", region=region)])


MODULES = {"segmentation": segmentation, "churn": churn, "transactions": transactions, "loans": loans, "deposits": deposits, "cards": cards, "branches": branches,
           "profitability": profitability, "lifetime_value": lifetime_value, "adoption": adoption}


def overview(months=12, region=None) -> dict:
    dep, prof, tx, ln = deposits(months, region), profitability(12, region), transactions(months, region), loans(months, region)
    br = branches(months, region)
    return pack([kpi("Active customers", scalar("customer_count", region=region), "count"), kpi("Open accounts", scalar("account_count", region=region), "count"), tx["kpis"][1], dep["kpis"][0], ln["kpis"][0], churn(months, region)["kpis"][0], ln["kpis"][2], prof["kpis"][0]],
                [dep["charts"][0], tx["charts"][0], prof["charts"][0], dep["charts"][3] if len(dep["charts"]) > 3 else None], br["tables"], dep["findings"] + br["findings"])


def customers_page(months=12, region=None) -> dict:
    s, c, p, v, a = segmentation(months, region), churn(months, region), profitability(12, region), lifetime_value(12, region), adoption(12, region)
    return pack([*s["kpis"], *c["kpis"], *a["kpis"], kpi("Average satisfaction", scalar("avg_satisfaction", region=region), "points", note="Score from 1 to 10")],
                [s["charts"][0], s["charts"][1], c["charts"][0], c["charts"][1], p["charts"][0], v["charts"][0], a["charts"][0], s["charts"][2]], [s["tables"][0], v["tables"][0]], s["findings"] + c["findings"])


def transactions_page(months=12, region=None) -> dict:
    t, c = transactions(months, region), cards(months, region)
    return pack([*t["kpis"], *c["kpis"]], [*t["charts"], *c["charts"]], [], t["findings"])


PAGES = {"overview": overview, "customers": customers_page, "loans": loans, "transactions": transactions_page}
