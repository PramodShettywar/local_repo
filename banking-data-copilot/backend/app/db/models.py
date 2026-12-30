"""Relational schema of the synthetic bank (8 core tables) plus reference and support tables."""
from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Table,
    UniqueConstraint,
)

metadata = MetaData()


def money(name, **kw):
    """Currency column (USD)."""
    return Column(name, Numeric(14, 2, asdecimal=False), nullable=kw.pop("nullable", False), **kw)


def flag(name):
    """0/1 integer flag: portable across SQLite and PostgreSQL and safe to SUM()."""
    return Column(name, SmallInteger, CheckConstraint(f"{name} IN (0, 1)"), nullable=False)


branches = Table(
    "branches", metadata,
    Column("branch_id", Integer, primary_key=True),
    Column("branch_name", String(60), nullable=False, unique=True),
    Column("city", String(60), nullable=False),
    Column("region", String(20), nullable=False),
    Column("branch_type", String(20), nullable=False),
    Column("opened_date", Date, nullable=False),
    Column("employee_count", Integer, nullable=False),
    money("annual_operating_cost"),
)

products = Table(
    "products", metadata,
    Column("product_id", Integer, primary_key=True),
    Column("product_name", String(60), nullable=False, unique=True),
    Column("category", String(20), nullable=False),
    Column("interest_rate", Numeric(6, 3, asdecimal=False), nullable=False),
    money("annual_fee"),
    Column("launch_date", Date, nullable=False),
    flag("is_active"),
)

customers = Table(
    "customers", metadata,
    Column("customer_id", Integer, primary_key=True),
    Column("first_name", String(40), nullable=False),
    Column("last_name", String(40), nullable=False),
    Column("email", String(120), nullable=False),
    Column("phone", String(24), nullable=False),
    Column("date_of_birth", Date, nullable=False),
    Column("age", Integer, CheckConstraint("age BETWEEN 18 AND 110"), nullable=False),
    Column("gender", String(12), nullable=False),
    Column("segment", String(20), nullable=False, index=True),
    Column("occupation", String(30), nullable=False),
    money("annual_income"),
    Column("credit_score", Integer, CheckConstraint("credit_score BETWEEN 300 AND 850"), nullable=False),
    Column("satisfaction_score", Integer, CheckConstraint("satisfaction_score BETWEEN 1 AND 10"), nullable=False),
    flag("digital_active"),
    Column("branch_id", ForeignKey("branches.branch_id"), nullable=False, index=True),
    Column("join_date", Date, nullable=False),
    flag("is_churned"),
    Column("churn_date", Date),
)

accounts = Table(
    "accounts", metadata,
    Column("account_id", Integer, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False, index=True),
    Column("product_id", ForeignKey("products.product_id"), nullable=False),
    Column("branch_id", ForeignKey("branches.branch_id"), nullable=False, index=True),
    Column("account_type", String(20), nullable=False),
    Column("open_date", Date, nullable=False),
    Column("status", String(12), nullable=False),
    Column("closed_date", Date),
    money("balance"),
)

credit_cards = Table(
    "credit_cards", metadata,
    Column("card_id", Integer, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False, index=True),
    Column("product_id", ForeignKey("products.product_id"), nullable=False),
    Column("card_type", String(20), nullable=False),
    Column("issue_date", Date, nullable=False),
    money("credit_limit"),
    money("current_balance"),
    Column("status", String(12), nullable=False),
)

transactions = Table(
    "transactions", metadata,
    Column("transaction_id", Integer, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False, index=True),
    Column("account_id", ForeignKey("accounts.account_id"), index=True),
    Column("card_id", ForeignKey("credit_cards.card_id"), index=True),
    Column("transaction_date", DateTime, nullable=False, index=True),
    Column("amount", Numeric(14, 2, asdecimal=False), CheckConstraint("amount > 0"), nullable=False),
    Column("direction", String(6), nullable=False),
    Column("transaction_type", String(20), nullable=False),
    Column("category", String(30), nullable=False),
    Column("channel", String(12), nullable=False),
    Column("status", String(12), nullable=False),
    CheckConstraint("(account_id IS NULL) <> (card_id IS NULL)", name="ck_txn_one_source"),
    Index("ix_transactions_type_date", "transaction_type", "transaction_date"),
)

loans = Table(
    "loans", metadata,
    Column("loan_id", Integer, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False, index=True),
    Column("branch_id", ForeignKey("branches.branch_id"), nullable=False),
    Column("product_id", ForeignKey("products.product_id"), nullable=False),
    Column("loan_type", String(20), nullable=False),
    money("principal_amount"),
    Column("interest_rate", Numeric(6, 3, asdecimal=False), nullable=False),
    Column("term_months", Integer, nullable=False),
    Column("disbursement_date", Date, nullable=False, index=True),
    money("outstanding_balance"),
    Column("status", String(12), nullable=False),
    Column("days_past_due", Integer, nullable=False),
    Column("default_date", Date),
)

deposits = Table(
    "deposits", metadata,
    Column("deposit_id", Integer, primary_key=True),
    Column("account_id", ForeignKey("accounts.account_id"), nullable=False),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False, index=True),
    Column("branch_id", ForeignKey("branches.branch_id"), nullable=False),
    Column("month_end", Date, nullable=False, index=True),
    money("opening_balance"),
    money("inflow"),
    money("outflow"),
    money("closing_balance"),
    UniqueConstraint("account_id", "month_end", name="uq_deposit_account_month"),
)

# Ground truth for evaluating the anomaly detector. Never exposed to the copilot.
anomaly_labels = Table(
    "anomaly_labels", metadata,
    Column("transaction_id", ForeignKey("transactions.transaction_id"), primary_key=True),
    Column("anomaly_type", String(30), nullable=False),
)

dataset_meta = Table(
    "dataset_meta", metadata,
    Column("key", String(40), primary_key=True),
    Column("value", String(400), nullable=False),
)

# Real, public reference datasets. They share no keys with the synthetic bank.
ref_bank_marketing = Table(
    "ref_bank_marketing", metadata,
    Column("record_id", Integer, primary_key=True),
    Column("age", Integer), Column("job", String(30)), Column("marital", String(20)),
    Column("education", String(20)), Column("has_default", String(5)), Column("balance_eur", Float),
    Column("housing_loan", String(5)), Column("personal_loan", String(5)), Column("contact", String(20)),
    Column("month", String(5)), Column("call_duration_sec", Integer), Column("campaign_contacts", Integer),
    Column("previous_outcome", String(20)), Column("subscribed", SmallInteger),
)
ref_german_credit = Table(
    "ref_german_credit", metadata,
    Column("record_id", Integer, primary_key=True),
    Column("checking_status", String(30)), Column("duration_months", Integer),
    Column("credit_history", String(40)), Column("purpose", String(30)), Column("credit_amount", Float),
    Column("savings_status", String(30)), Column("employment", String(20)), Column("age", Integer),
    Column("housing", String(20)), Column("job", String(40)), Column("is_bad_credit", SmallInteger),
)
ref_card_default = Table(
    "ref_card_default", metadata,
    Column("record_id", Integer, primary_key=True),
    Column("credit_limit_twd", Float), Column("sex", String(10)), Column("education", String(20)),
    Column("marriage", String(12)), Column("age", Integer), Column("last_repay_status", Integer),
    Column("last_bill_twd", Float), Column("last_payment_twd", Float), Column("defaulted", SmallInteger),
)

CORE_TABLES = ["branches", "products", "customers", "accounts", "credit_cards", "transactions", "loans", "deposits"]
REF_TABLES = ["ref_bank_marketing", "ref_german_credit", "ref_card_default"]
AUTHORISED_TABLES = CORE_TABLES + REF_TABLES  # the only tables the copilot may read
RESTRICTED_COLUMNS = {("customers", c) for c in ("first_name", "last_name", "email", "phone", "date_of_birth")}
