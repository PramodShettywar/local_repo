"""End-to-end answers: right tables, right SQL shape, and numbers equal to an independent pandas calculation."""
import pandas as pd
import pytest

from tests.question_bank import BANK, NOT_ANSWERED, check


@pytest.mark.parametrize("q", BANK, ids=lambda q: q.question)
def test_answer(q, make_copilot, raw):
    p = make_copilot().say(q.question)
    check(q, p, raw)


@pytest.mark.parametrize("question,status", NOT_ANSWERED.items())
def test_declines(question, status, make_copilot):
    p = make_copilot().say(question)
    assert p["status"] == status and not p.get("rows") and p["answer"]


def test_unknown_words_are_disclosed_in_the_answer(make_copilot):
    assert "'left-handed'" in make_copilot().say("transaction volume for left-handed customers")["answer"]


def test_profitability_matches_pandas(make_copilot, raw):
    """Contribution margin recomputed from the documented assumptions."""
    from app.sql.semantic import ASSUMPTIONS as A
    p = make_copilot().say("Which customer segments are most profitable?")
    cols, a, z = [c["name"] for c in p["columns"]], pd.Timestamp("2025-12-01"), pd.Timestamp("2026-12-01")
    pr = raw.products.set_index("product_id").interest_rate
    acc = raw.accounts.set_index("account_id").product_id
    d = raw.deposits[raw.deposits.month_end >= a]
    dm = (d.closing_balance * (A["funds_transfer_rate"] - d.account_id.map(acc).map(pr)) / 1200).groupby(d.segment).sum()
    ln = raw.loans[raw.loans.status.isin(["Current", "Delinquent"])]
    lm = (ln.outstanding_balance * (ln.interest_rate - A["funds_transfer_rate"]) / 100).groupby(ln.segment).sum()
    df = raw.loans[raw.loans.default_date >= a]
    loss = (df.outstanding_balance * A["loss_given_default"] / 100).groupby(df.segment).sum()
    k = raw.credit_cards
    rev = (k.current_balance * k.product_id.map(pr) / 100 * A["revolving_share"] / 100).groupby(k.segment).sum()
    t = raw.transactions[(raw.transactions.status == "Completed") & (raw.transactions.transaction_date >= a) & (raw.transactions.transaction_date < z)]
    ic = t[t.transaction_type == "Card Purchase"].groupby("segment").amount.sum() * A["interchange_rate"] / 100
    fee = t[t.transaction_type == "Fee"].groupby("segment").amount.sum()
    cost = raw.customers[raw.customers.is_churned == 0].groupby("segment").size() * A["service_cost"]
    want = pd.concat([dm, lm, rev, ic, fee, -loss, -cost], axis=1).fillna(0).sum(axis=1)
    for r in p["rows"]:
        assert r[cols.index("contribution_margin")] == pytest.approx(want[r[0]], abs=.1)


def test_drivers_add_up(make_copilot):
    """Each split of the change must add up to the same total."""
    p = make_copilot().say("What factors are driving the decline in deposits?")
    c = [x["name"] for x in p["columns"]]
    df = pd.DataFrame(p["rows"], columns=c)
    totals = df.groupby(c[0])["change"].sum()
    assert len(totals) >= 3 and totals.max() - totals.min() < 1


class TestFollowUps:
    def test_card_chain(self, make_copilot):
        cp = make_copilot()
        cid = cp.new()
        p = [cp.say(q, cid) for q in ("Show monthly credit card transactions.", "Compare them with the previous year.", "Only for affluent customers", "break it down by region", "What about deposits?")]
        assert [x["intent"]["kind"] for x in p] == ["metric", "compare", "compare", "compare", "metric"]
        assert "2024-12-01" in p[1]["sql"] and p[1]["intent"]["is_followup"]
        assert "'Affluent'" in p[2]["sql"] and "2024-12-01" in p[2]["sql"]
        assert p[3]["intent"]["dimensions"] == ["region"] and "'Affluent'" in p[3]["sql"]
        assert p[4]["intent"]["metrics"] == ["deposit_balance"] and "'Affluent'" in p[4]["sql"]

    def test_year_on_year_numbers(self, make_copilot, raw):
        cp = make_copilot()
        cid = cp.new()
        cp.say("Show monthly credit card transactions.", cid)
        p = cp.say("Compare them with the previous year.", cid)
        c, t = [x["name"] for x in p["columns"]], raw.transactions
        t = t[(t.status == "Completed") & (t.transaction_type == "Card Purchase")].transaction_date
        assert sum(r[c.index("previous_card_transactions")] for r in p["rows"]) == ((t >= "2024-12-01") & (t < "2025-12-01")).sum()
        assert sum(r[c.index("current_card_transactions")] for r in p["rows"]) == ((t >= "2025-12-01") & (t < "2026-12-01")).sum()

    def test_why(self, make_copilot):
        cp = make_copilot()
        cid = cp.new()
        cp.say("Which branches have declining deposits?", cid)
        p = cp.say("Why?", cid)
        assert p["intent"]["kind"] == "drivers" and p["intent"]["metrics"] == ["deposit_balance"]

    def test_new_topic_drops_old_context(self, make_copilot):
        cp = make_copilot()
        cid = cp.new()
        cp.say("Card spend for affluent customers", cid)
        assert "Affluent" not in cp.say("What is the churn rate?", cid)["sql"]

    def test_same_conversation_id_never_shares_memory_between_users(self, make_copilot):
        cp = make_copilot()
        cid = cp.new("alice")
        cp.say("Card spend for affluent customers", cid, "alice")
        p = cp.say("break it down by region", cid, "bob")
        assert p["status"] == "clarify" and "Affluent" not in (p.get("sql") or "")


class TestHeadlines:
    """The first sentence must stay true when a list is cut short, a period is unfinished or a value changes sign."""

    def first(self, make_copilot, q):
        p = make_copilot().say(q)
        return p["answer"], " ".join(f["text"] for f in p["analysis"]["findings"])

    def test_a_cut_off_list_claims_no_lowest(self, make_copilot):
        answer, _ = self.first(make_copilot, "Top 5 branches by deposits")
        assert "highest" in answer and "lowest" not in answer and "last of the 5 shown" in answer

    def test_unfinished_quarter_is_not_compared(self, make_copilot):
        answer, all_ = self.first(make_copilot, "New customers per quarter in 2026")
        assert "2026-Q3" in answer and "2026-Q4" not in answer
        assert "2026-Q4 is incomplete" in all_

    def test_full_quarters_are_compared(self, make_copilot):
        answer, all_ = self.first(make_copilot, "New customers per quarter in 2025")
        assert "2025-Q1" in answer and "2025-Q4" in answer and "incomplete" not in all_

    def test_no_percentage_across_zero(self, make_copilot):
        answer, _ = self.first(make_copilot, "Net deposit flow by month")
        assert "%" not in answer
