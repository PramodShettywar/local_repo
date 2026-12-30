"""Schema catalog: business descriptions of every authorised table, used for retrieval and prompts."""
import re
from functools import lru_cache

from app.db.models import AUTHORISED_TABLES, REF_TABLES, RESTRICTED_COLUMNS, metadata

TABLE_DOCS = {
    "branches": "Bank branches with location, type, headcount and running cost. One row per branch.",
    "products": "Product catalogue: checking, savings, term deposit, loan and credit card products.",
    "customers": "Customer master: segment, income, credit score, satisfaction, home branch and churn status. One row per customer.",
    "accounts": "Deposit accounts (Checking, Savings, Term Deposit) with status and current balance.",
    "credit_cards": "Credit cards with type, limit, balance and status.",
    "transactions": "Account and card transactions. Exactly one of account_id / card_id is set. Exclude status 'Failed' for volumes.",
    "loans": "Loans with principal, rate, status, days past due and default date. One row per loan.",
    "deposits": "Month-end balance snapshot per deposit account. closing_balance is a stock: never sum it across months.",
    "ref_bank_marketing": "REAL public data (UCI, Portuguese bank 2008-2010): phone campaign outcomes. Not linked to other tables.",
    "ref_german_credit": "REAL public data (UCI Statlog): 1,000 German credit applicants and their risk label. Not linked to other tables.",
    "ref_card_default": "REAL public data (UCI, Taiwan 2005): 30,000 credit card clients and next-month default. Not linked to other tables.",
}
COLUMN_DOCS = {
    "branches.branch_type": "Urban, Suburban or Rural", "branches.region": "North, South, East, West or Central",
    "branches.annual_operating_cost": "USD per year", "branches.employee_count": "Headcount",
    "products.category": "Checking, Savings, Term Deposit, Loan or Credit Card", "products.interest_rate": "Percent per year",
    "products.annual_fee": "USD per year", "products.is_active": "1 if on sale",
    "customers.segment": "Mass Market, Affluent, Private, Student or Small Business", "customers.annual_income": "USD per year",
    "customers.age": "Age in years at the as-of date", "customers.credit_score": "300 to 850", "customers.satisfaction_score": "Latest survey, 1 to 10",
    "customers.digital_active": "1 if the customer uses the mobile or online channel", "customers.branch_id": "Home branch",
    "customers.join_date": "Date the customer joined", "customers.is_churned": "1 if the customer has left the bank",
    "customers.churn_date": "Date of leaving, NULL if active", "customers.occupation": "Occupation group",
    "accounts.account_type": "Checking, Savings or Term Deposit", "accounts.status": "Active, Dormant or Closed",
    "accounts.balance": "Current balance, USD", "credit_cards.card_type": "Classic, Gold, Platinum or Business",
    "credit_cards.credit_limit": "USD", "credit_cards.current_balance": "Amount owed, USD", "credit_cards.status": "Active or Closed",
    "transactions.transaction_date": "Timestamp", "transactions.amount": "USD, always positive", "transactions.direction": "Credit or Debit",
    "transactions.transaction_type": "Card Purchase, Salary, Deposit, Transfer, Bill Payment, Withdrawal or Fee",
    "transactions.category": "Spending or payment category", "transactions.channel": "Mobile, Online, Branch, ATM, POS or System",
    "transactions.status": "Completed or Failed", "transactions.account_id": "NULL for card transactions", "transactions.card_id": "NULL for account transactions",
    "loans.loan_type": "Personal, Home, Auto, Business or Education", "loans.principal_amount": "Amount disbursed, USD",
    "loans.interest_rate": "Percent per year", "loans.status": "Current, Delinquent, Default or Closed",
    "loans.outstanding_balance": "USD still owed (balance at default for defaulted loans)", "loans.days_past_due": "0 if up to date",
    "loans.disbursement_date": "Date the loan was paid out", "loans.default_date": "NULL unless defaulted",
    "deposits.month_end": "Last day of the month", "deposits.opening_balance": "USD", "deposits.inflow": "USD credited in the month",
    "deposits.outflow": "USD debited in the month", "deposits.closing_balance": "USD at month end (stock, not a flow)",
    "ref_bank_marketing.balance_eur": "Average yearly balance, EUR", "ref_bank_marketing.subscribed": "1 if the client opened a term deposit",
    "ref_german_credit.is_bad_credit": "1 if classed as bad credit risk", "ref_german_credit.credit_amount": "Deutsche Mark",
    "ref_card_default.credit_limit_twd": "New Taiwan dollars", "ref_card_default.defaulted": "1 if defaulted the next month",
    "ref_card_default.last_repay_status": "-1/0 paid, 1+ months late",
}
KEYWORDS = {
    "branches": "branch branches region regional city location", "products": "product products adoption offering rate",
    "customers": "customer customers client segment churn attrition income credit score satisfaction age gender occupation",
    "accounts": "account accounts checking savings balance dormant", "credit_cards": "card cards credit limit utilisation utilization",
    "transactions": "transaction transactions spending spend purchase payment volume channel category fee transfer withdrawal unusual fraud",
    "loans": "loan loans default lending disbursement delinquent mortgage credit portfolio interest",
    "deposits": "deposit deposits balance inflow outflow withdrawals savings", "ref_bank_marketing": "marketing campaign portuguese subscribed",
    "ref_german_credit": "german", "ref_card_default": "taiwan taiwanese",
}


def is_restricted(table: str, column: str) -> bool:
    return (table, column) in RESTRICTED_COLUMNS


@lru_cache
def schema() -> dict[str, dict[str, str]]:
    """{table: {column: type}} for authorised tables, restricted columns left out."""
    return {t: {c.name: str(c.type) for c in metadata.tables[t].columns if not is_restricted(t, c.name)} for t in AUTHORISED_TABLES}


def relationships(tables) -> list[str]:
    """Foreign keys whose two ends are both in the given tables."""
    out = []
    for t in tables:
        for fk in metadata.tables[t].foreign_keys:
            if fk.column.table.name in tables:
                out.append(f"{t}.{fk.parent.name} = {fk.column.table.name}.{fk.column.name}")
    return sorted(out)


def retrieve(question: str, hinted=(), k: int = 5) -> list[str]:
    """Rank tables by keyword overlap with the question. Hinted tables always come first."""
    words = set(re.findall(r"[a-z]+", question.lower()))
    words |= {w[:-1] for w in words if w.endswith("s")}
    score = {t: 2 * len(words & set(KEYWORDS[t].split())) + len(words & set(re.findall(r"[a-z]+", " ".join(schema()[t])))) for t in AUTHORISED_TABLES}
    ranked = [t for t in sorted(score, key=lambda t: -score[t]) if score[t] > 0 and (t not in REF_TABLES or words & set(KEYWORDS[t].split()))]
    out = list(dict.fromkeys([*hinted, *ranked]))
    return out[: max(k, len(hinted))] or ["customers", "transactions"]


def describe(tables) -> str:
    """Compact schema text for an LLM prompt."""
    lines = []
    for t in tables:
        lines.append(f"{t} -- {TABLE_DOCS[t]}")
        for c, typ in schema()[t].items():
            doc = COLUMN_DOCS.get(f"{t}.{c}", "")
            lines.append(f"  {c} {typ}" + (f" -- {doc}" if doc else ""))
    rel = relationships(tables)
    return "\n".join(lines) + ("\nJoins:\n  " + "\n  ".join(rel) if rel else "")
