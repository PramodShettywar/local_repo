"""Data quality checks. Each check is a SQL count of violations; zero means pass."""
from sqlalchemy import Engine, text

CHECKS = {
    "Volume: at least 50,000 transactions": "SELECT CASE WHEN COUNT(*) >= 50000 THEN 0 ELSE 1 END FROM transactions",
    "Reconciliation: opening + inflow - outflow = closing": "SELECT COUNT(*) FROM deposits WHERE ABS(opening_balance + inflow - outflow - closing_balance) > 0.011",
    "Reconciliation: snapshots continue from the previous month": """SELECT COUNT(*) FROM (SELECT opening_balance, LAG(closing_balance) OVER (PARTITION BY account_id ORDER BY month_end) AS prev FROM deposits) x WHERE prev IS NOT NULL AND ABS(prev - opening_balance) > 0.011""",
    "Reconciliation: total inflow equals completed credits": """SELECT CASE WHEN ABS((SELECT SUM(inflow) FROM deposits) - (SELECT SUM(amount) FROM transactions WHERE direction = 'Credit' AND status = 'Completed')) < 1 THEN 0 ELSE 1 END""",
    "Reconciliation: total outflow equals completed account debits": """SELECT CASE WHEN ABS((SELECT SUM(outflow) FROM deposits) - (SELECT SUM(amount) FROM transactions WHERE direction = 'Debit' AND account_id IS NOT NULL AND status = 'Completed')) < 1 THEN 0 ELSE 1 END""",
    "Reconciliation: account balance equals last snapshot": """SELECT COUNT(*) FROM accounts a JOIN deposits d ON d.account_id = a.account_id WHERE d.month_end = (SELECT MAX(month_end) FROM deposits) AND ABS(d.closing_balance - a.balance) > 0.011""",
    "Range: no negative balances": "SELECT COUNT(*) FROM deposits WHERE closing_balance < 0",
    "Range: loan outstanding within principal": "SELECT COUNT(*) FROM loans WHERE outstanding_balance < 0 OR outstanding_balance > principal_amount",
    "Range: card balance within limit": "SELECT COUNT(*) FROM credit_cards WHERE current_balance < 0 OR current_balance > credit_limit",
    "Range: no transaction after the as-of date": "SELECT COUNT(*) FROM transactions WHERE transaction_date >= '2026-12-01'",
    "Consistency: churn flag matches churn date": "SELECT COUNT(*) FROM customers WHERE (is_churned = 1) <> (churn_date IS NOT NULL)",
    "Consistency: churn after joining": "SELECT COUNT(*) FROM customers WHERE churn_date < join_date",
    "Consistency: defaulted loans have a default date": "SELECT COUNT(*) FROM loans WHERE (status = 'Default') <> (default_date IS NOT NULL)",
    "Consistency: transaction owner matches account owner": "SELECT COUNT(*) FROM transactions t JOIN accounts a ON a.account_id = t.account_id WHERE a.customer_id <> t.customer_id",
    "Consistency: transaction owner matches card owner": "SELECT COUNT(*) FROM transactions t JOIN credit_cards k ON k.card_id = t.card_id WHERE k.customer_id <> t.customer_id",
    "Consistency: no account activity after closure": "SELECT COUNT(*) FROM transactions t JOIN accounts a ON a.account_id = t.account_id WHERE a.closed_date IS NOT NULL AND SUBSTR(CAST(t.transaction_date AS VARCHAR(30)), 1, 10) > CAST(a.closed_date AS VARCHAR(10))",
}
FKS = [("customers", "branch_id", "branches"), ("accounts", "customer_id", "customers"), ("accounts", "branch_id", "branches"),
       ("accounts", "product_id", "products"), ("credit_cards", "customer_id", "customers"), ("credit_cards", "product_id", "products"),
       ("transactions", "customer_id", "customers"), ("transactions", "account_id", "accounts"), ("transactions", "card_id", "credit_cards"),
       ("loans", "customer_id", "customers"), ("loans", "branch_id", "branches"), ("loans", "product_id", "products"), ("deposits", "account_id", "accounts"),
       ("deposits", "customer_id", "customers"), ("deposits", "branch_id", "branches")]


def run_checks(engine: Engine) -> list[dict]:
    checks = dict(CHECKS)
    for child, col, parent in FKS:
        checks[f"Foreign key: {child}.{col} exists in {parent}"] = (
            f"SELECT COUNT(*) FROM {child} x WHERE x.{col} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {parent} p WHERE p.{col} = x.{col})")
    with engine.connect() as conn:
        res = [{"check": k, "violations": int(conn.execute(text(q)).scalar())} for k, q in checks.items()]
    return [{**r, "passed": r["violations"] == 0} for r in res]
