"""Governed business definitions. One place decides what 'default rate' or 'card spend' means."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    label: str
    base: str
    num: str  # per-row expression that is summed
    unit: str  # USD, count, %, points, x
    definition: str
    den: str | None = None  # per-row denominator, summed; None means a plain sum
    scale: float = 1
    where: str | None = None
    date: str | None = None  # date column that time filters apply to
    stock: bool = False  # month-end balance: never summed across months
    default_months: int | None = None  # window used when the question gives none
    good: str | None = None  # "up" or "down": which direction is favourable
    domain: str = "transactions"

    @property
    def additive(self) -> bool:
        return self.den is None


T, L, D, C = "t.transaction_date", "l.disbursement_date", "d.month_end", None
CARD = "t.transaction_type = 'Card Purchase'"
OK = "t.status = 'Completed'"
METRICS: dict[str, Metric] = {
    # Transactions
    "transaction_volume": Metric("Transaction volume", "transactions", "t.amount", "USD", "Sum of completed transaction amounts, credits and debits.", where=OK, date=T, default_months=12, good="up"),
    "transaction_count": Metric("Transactions", "transactions", "1", "count", "Number of completed transactions.", where=OK, date=T, default_months=12, good="up"),
    "avg_transaction": Metric("Average transaction value", "transactions", "t.amount", "USD", "Completed transaction amount divided by count.", den="1", where=OK, date=T, default_months=12),
    "failure_rate": Metric("Transaction failure rate", "transactions", "CASE WHEN t.status = 'Failed' THEN 1 ELSE 0 END", "%", "Failed transactions as a share of all attempts.", den="1", scale=100, date=T, default_months=12, good="down"),
    "fee_income": Metric("Fee income", "transactions", "t.amount", "USD", "Sum of account fees charged.", where=f"{OK} AND t.transaction_type = 'Fee'", date=T, default_months=12, good="up"),
    "card_spend": Metric("Credit card spend", "transactions", "t.amount", "USD", "Sum of completed credit card purchases.", where=f"{OK} AND {CARD}", date=T, default_months=12, good="up", domain="cards"),
    "card_transactions": Metric("Credit card transactions", "transactions", "1", "count", "Number of completed credit card purchases.", where=f"{OK} AND {CARD}", date=T, default_months=12, good="up", domain="cards"),
    "avg_card_purchase": Metric("Average card purchase", "transactions", "t.amount", "USD", "Card spend divided by number of purchases.", den="1", where=f"{OK} AND {CARD}", date=T, default_months=12, domain="cards"),
    # Loans
    "loan_disbursements": Metric("Loan disbursements", "loans", "l.principal_amount", "USD", "Principal paid out, by disbursement date.", date=L, default_months=12, good="up", domain="loans"),
    "loan_count": Metric("Loans issued", "loans", "1", "count", "Number of loans, by disbursement date.", date=L, good="up", domain="loans"),
    "loan_outstanding": Metric("Outstanding loan balance", "loans", "l.outstanding_balance", "USD", "Balance still owed at the as-of date. Time filters select by disbursement date.", date=L, domain="loans"),
    "default_rate": Metric("Loan default rate", "loans", "CASE WHEN l.status = 'Default' THEN 1 ELSE 0 END", "%", "Loans in default as a share of all loans issued. Over time this is by disbursement month, so recent months look low because defaults take time.", den="1", scale=100, date=L, good="down", domain="loans"),
    "default_count": Metric("Defaulted loans", "loans", "1", "count", "Loans in default, by default date.", where="l.status = 'Default'", date="l.default_date", good="down", domain="loans"),
    "delinquency_rate": Metric("Loan delinquency rate", "loans", "CASE WHEN l.status = 'Delinquent' THEN 1 ELSE 0 END", "%", "Delinquent loans as a share of open loans.", den="CASE WHEN l.status <> 'Closed' THEN 1 ELSE 0 END", scale=100, date=L, good="down", domain="loans"),
    "avg_loan_size": Metric("Average loan size", "loans", "l.principal_amount", "USD", "Principal divided by number of loans.", den="1", date=L, domain="loans"),
    "avg_loan_rate": Metric("Average loan interest rate", "loans", "l.interest_rate", "%", "Simple average of loan interest rates.", den="1", date=L, domain="loans"),
    # Deposits
    "deposit_balance": Metric("Deposit balance", "deposits", "d.closing_balance", "USD", "Month-end balance across deposit accounts. A stock, so it is read at a month end and never added across months.", date=D, stock=True, good="up", domain="deposits"),
    "deposit_inflow": Metric("Deposit inflow", "deposits", "d.inflow", "USD", "Money credited to deposit accounts.", date=D, default_months=12, good="up", domain="deposits"),
    "deposit_outflow": Metric("Deposit outflow", "deposits", "d.outflow", "USD", "Money debited from deposit accounts.", date=D, default_months=12, good="down", domain="deposits"),
    "net_deposit_flow": Metric("Net deposit flow", "deposits", "d.inflow - d.outflow", "USD", "Inflow minus outflow.", date=D, default_months=12, good="up", domain="deposits"),
    # Customers
    "customer_count": Metric("Active customers", "customers", "1", "count", "Customers who have not left the bank.", where="c.is_churned = 0", good="up", domain="customers"),
    "new_customers": Metric("New customers", "customers", "1", "count", "Customers by join date.", date="c.join_date", default_months=12, good="up", domain="customers"),
    "churned_customers": Metric("Churned customers", "customers", "1", "count", "Customers who left, by churn date.", where="c.is_churned = 1", date="c.churn_date", default_months=12, good="down", domain="customers"),
    "churn_rate": Metric("Customer churn rate", "customers", "", "%", "Customers who left in the period as a share of customers active when it started.", den="", scale=100, default_months=12, good="down", domain="customers"),
    "avg_income": Metric("Average annual income", "customers", "c.annual_income", "USD", "Mean annual income of active customers.", den="1", where="c.is_churned = 0", domain="customers"),
    "avg_credit_score": Metric("Average credit score", "customers", "c.credit_score", "points", "Mean credit score of active customers.", den="1", where="c.is_churned = 0", good="up", domain="customers"),
    "avg_satisfaction": Metric("Average satisfaction score", "customers", "c.satisfaction_score", "points", "Mean survey score (1 to 10) of active customers.", den="1", where="c.is_churned = 0", good="up", domain="customers"),
    "digital_share": Metric("Digital adoption", "customers", "c.digital_active", "%", "Active customers who use digital channels, as a share of active customers.", den="1", scale=100, where="c.is_churned = 0", good="up", domain="customers"),
    # Accounts and cards
    "account_count": Metric("Open accounts", "accounts", "1", "count", "Accounts that are not closed.", where="a.status <> 'Closed'", good="up", domain="accounts"),
    "avg_account_balance": Metric("Average account balance", "accounts", "a.balance", "USD", "Mean balance of open accounts.", den="1", where="a.status <> 'Closed'", good="up", domain="accounts"),
    "card_count": Metric("Active credit cards", "credit_cards", "1", "count", "Cards that are not closed.", where="k.status = 'Active'", good="up", domain="cards"),
    "card_utilisation": Metric("Credit card utilisation", "credit_cards", "k.current_balance", "%", "Balance owed as a share of credit limit on active cards.", den="k.credit_limit", scale=100, where="k.status = 'Active'", domain="cards"),
    "avg_credit_limit": Metric("Average credit limit", "credit_cards", "k.credit_limit", "USD", "Mean limit on active cards.", den="1", where="k.status = 'Active'", domain="cards"),
}

JB = "JOIN branches b ON b.branch_id = {}.branch_id"
JC = "JOIN customers c ON c.customer_id = {}.customer_id"
# base: (FROM clause, {alias: (join, aliases it needs first)})
BASES = {
    "transactions": ("transactions t", {"c": (JC.format("t"), ()), "b": (JB.format("c"), ("c",)), "a": ("JOIN accounts a ON a.account_id = t.account_id", ()),
                                        "k": ("JOIN credit_cards k ON k.card_id = t.card_id", ()), "p": ("JOIN products p ON p.product_id = k.product_id", ("k",))}),
    "loans": ("loans l", {"c": (JC.format("l"), ()), "b": (JB.format("l"), ()), "p": ("JOIN products p ON p.product_id = l.product_id", ())}),
    "deposits": ("deposits d", {"c": (JC.format("d"), ()), "b": (JB.format("d"), ()), "a": ("JOIN accounts a ON a.account_id = d.account_id", ()),
                                "p": ("JOIN products p ON p.product_id = a.product_id", ("a",))}),
    "customers": ("customers c", {"b": (JB.format("c"), ())}),
    "accounts": ("accounts a", {"c": (JC.format("a"), ()), "b": (JB.format("a"), ()), "p": ("JOIN products p ON p.product_id = a.product_id", ())}),
    "credit_cards": ("credit_cards k", {"c": (JC.format("k"), ()), "b": (JB.format("c"), ("c",)), "p": ("JOIN products p ON p.product_id = k.product_id", ())}),
}
ALIAS = {"t": "transactions", "l": "loans", "d": "deposits", "c": "customers", "a": "accounts", "k": "credit_cards", "b": "branches", "p": "products"}


@dataclass(frozen=True)
class Dimension:
    label: str
    alias: str
    expr: str
    values: tuple[str, ...] = ()
    order: str | None = None  # expression that gives a natural order


AGE = "CASE WHEN c.age < 25 THEN '18-24' WHEN c.age < 35 THEN '25-34' WHEN c.age < 45 THEN '35-44' WHEN c.age < 55 THEN '45-54' WHEN c.age < 65 THEN '55-64' ELSE '65+' END"
BAND = "CASE WHEN c.credit_score < 580 THEN '300-579' WHEN c.credit_score < 670 THEN '580-669' WHEN c.credit_score < 740 THEN '670-739' WHEN c.credit_score < 800 THEN '740-799' ELSE '800-850' END"
DIMENSIONS: dict[str, Dimension] = {
    "segment": Dimension("Customer segment", "c", "c.segment", ("Mass Market", "Affluent", "Private", "Student", "Small Business")),
    "region": Dimension("Region", "b", "b.region", ("North", "South", "East", "West", "Central")),
    "branch": Dimension("Branch", "b", "b.branch_name"),
    "city": Dimension("City", "b", "b.city"),
    "branch_type": Dimension("Branch type", "b", "b.branch_type", ("Urban", "Suburban", "Rural")),
    "gender": Dimension("Gender", "c", "c.gender", ("Female", "Male", "Non-binary")),
    "occupation": Dimension("Occupation", "c", "c.occupation"),
    "age_band": Dimension("Age band", "c", AGE),
    "credit_band": Dimension("Credit score band", "c", BAND),
    "digital": Dimension("Digital use", "c", "CASE WHEN c.digital_active = 1 THEN 'Digital' ELSE 'Non-digital' END", ("Digital", "Non-digital")),
    "customer": Dimension("Customer ID", "c", "c.customer_id"),
    "loan_type": Dimension("Loan type", "l", "l.loan_type", ("Personal", "Home", "Auto", "Business", "Education")),
    "loan_status": Dimension("Loan status", "l", "l.status", ("Current", "Delinquent", "Default", "Closed")),
    "account_type": Dimension("Account type", "a", "a.account_type", ("Checking", "Savings", "Term Deposit")),
    "card_type": Dimension("Card type", "k", "k.card_type", ("Classic", "Gold", "Platinum", "Business")),
    "product": Dimension("Product", "p", "p.product_name"),
    "transaction_type": Dimension("Transaction type", "t", "t.transaction_type", ("Card Purchase", "Salary", "Deposit", "Transfer", "Bill Payment", "Withdrawal", "Fee")),
    "category": Dimension("Category", "t", "t.category", ("Groceries", "Dining", "Fuel", "Shopping", "Travel", "Healthcare", "Entertainment", "Utilities", "Education", "Income", "Cash & Transfers", "Bank Fees", "Rent & Mortgage", "Insurance")),
    "channel": Dimension("Channel", "t", "t.channel", ("Mobile", "Online", "Branch", "ATM", "POS", "System")),
}

DISTRIBUTIONS = {  # field: label, FROM + WHERE, expression, bin width, unit, cap (last open-ended bin)
    "credit_score": ("Credit score", "customers c WHERE c.is_churned = 0", "c.credit_score", 25, "points", None),
    "annual_income": ("Annual income", "customers c WHERE c.is_churned = 0", "c.annual_income", 25_000, "USD", 400_000),
    "age": ("Customer age", "customers c WHERE c.is_churned = 0", "c.age", 5, "years", None),
    "satisfaction": ("Satisfaction score", "customers c WHERE c.is_churned = 0", "c.satisfaction_score", 1, "points", None),
    "card_purchase": ("Card purchase amount", f"transactions t WHERE {OK} AND {CARD}", "t.amount", 50, "USD", 1000),
    "loan_amount": ("Loan principal", "loans l WHERE l.principal_amount > 0", "l.principal_amount", 25_000, "USD", 600_000),
    "account_balance": ("Account balance", "accounts a WHERE a.status <> 'Closed'", "a.balance", 5_000, "USD", 100_000),
}

# Profitability assumptions. The bank data holds no cost of funds or servicing cost, so these are stated, not observed.
ASSUMPTIONS = {
    "funds_transfer_rate": 4.0,  # % a year: internal price of money between deposits and loans
    "interchange_rate": 1.5,  # % of card spend
    "revolving_share": 40.0,  # % of card balances that pay interest
    "loss_given_default": 45.0,  # %
    "service_cost": 180.0,  # USD per active customer per year
    "discount_rate": 10.0,  # % a year, for lifetime value
}


def supports(metric: str, dimension: str) -> bool:
    """Can this metric be split by this dimension?"""
    base = METRICS[metric].base
    d = DIMENSIONS[dimension]
    if ALIAS[d.alias] == base:
        return True
    if d.alias not in BASES[base][1]:
        return False
    if base == "transactions" and d.alias in ("k", "p"):
        return METRICS[metric].domain == "cards"
    if base == "transactions" and d.alias == "a":
        return METRICS[metric].domain != "cards"
    return True
