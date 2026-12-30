"""LLM behaviour with a scripted provider. No network, no key: this tests our handling, not a model's quality."""
import pytest

from app.agents.graph import LLMSql, LLMUnderstanding
from app.agents.insights import Narrative
from app.llm.client import LLM, LLMError, Usage

HARD = "How do zorblax customers split by region?"  # words the rules cannot use, so the LLM is asked
GOOD = "SELECT b.region, COUNT(*) AS customers FROM customers c JOIN branches b ON b.branch_id = c.branch_id GROUP BY b.region"


class Fake:
    """Returns queued answers per schema; an exception in the queue is raised."""

    def __init__(self, sql=(), headline="Customers are spread over five regions.", in_scope=True, understanding=None):
        self.sql, self.headline, self.in_scope, self.understanding, self.seen = list(sql), headline, in_scope, understanding, []

    def parse(self, system, user, schema):
        self.seen.append((schema, system, user))
        if schema is LLMUnderstanding:
            if self.understanding:
                raise self.understanding
            return LLMUnderstanding(in_scope=self.in_scope, standalone_question="Customers by region", metrics=[], dimensions=[], clarification="" if self.in_scope else "No such data."), Usage(100, 10)
        if schema is LLMSql:
            x = self.sql.pop(0) if len(self.sql) > 1 else self.sql[0]
            if isinstance(x, Exception):
                raise x
            return LLMSql(sql=x, explanation="Counts customers."), Usage(200, 20)
        return Narrative(headline=self.headline, hypotheses=["Branch density may explain it."], recommendations=[]), Usage(300, 30)


CFG = {"llm_provider": "anthropic", "llm_model": "test-model"}


def test_llm_sql_is_validated_run_and_metered(make_copilot):
    cp = make_copilot(Fake([GOOD]), llm_price_input_per_mtok=1.0, llm_price_output_per_mtok=2.0, **CFG)
    p = cp.say(HARD)
    assert p["status"] == "ok" and p["sql_source"] == "llm" and p["validation"]["ok"] and len(p["rows"]) == 5
    assert p["narrative_source"] == "llm" and [c["purpose"] for c in p["llm_calls"]] == ["understand", "generate_sql", "insight"]
    u = cp.db.usage("u")
    assert (u["calls"], u["input_tokens"], u["output_tokens"]) == (3, 600, 60) and u["cost_usd"] == pytest.approx(.00072)


def test_simple_questions_cost_nothing_in_hybrid_mode(make_copilot):
    f = Fake([GOOD])
    p = make_copilot(f, llm_share_results=False, **CFG).say("What is the customer churn rate?")
    assert p["sql_source"] == "rules" and f.seen == []


def test_model_corrects_its_own_sql(make_copilot):
    f = Fake(["SELECT nope FROM customers", GOOD])
    p = make_copilot(f, **CFG).say(HARD)
    assert p["status"] == "ok" and p["sql_source"] == "llm" and len(p["corrections"]) == 1 and p["corrections"][0]["stage"] == "validate"
    retry = [u for s, _, u in f.seen if s is LLMSql][1]
    assert "SELECT nope FROM customers" in retry and "column" in retry.lower()


@pytest.mark.parametrize("evil", ["DELETE FROM loans", "SELECT email FROM customers", "SELECT 1; DROP TABLE loans"])
def test_unsafe_model_sql_never_runs(make_copilot, evil):
    p = make_copilot(Fake([evil]), **CFG).say(HARD)
    assert p["sql"] != evil and p["sql_source"] == "rules" and len(p["corrections"]) == 3
    assert all(c["stage"] == "validate" for c in p["corrections"])


def test_falls_back_when_the_provider_fails(make_copilot):
    p = make_copilot(Fake([GOOD], understanding=LLMError("The provider could not be reached.")), **CFG).say("transaction volume for zorblax customers")
    assert p["status"] == "ok" and p["sql_source"] == "rules" and "could not be reached" in p["llm_error"]


def test_invented_numbers_are_rejected(make_copilot):
    p = make_copilot(Fake([GOOD], headline="The North holds 87.3% of customers."), **CFG).say(HARD)
    assert p["narrative_source"] == "rules" and "87.3" not in p["answer"] and any("not in the results" in x for x in p["limitations"])


def test_out_of_scope(make_copilot):
    p = make_copilot(Fake([GOOD], in_scope=False), **CFG).say(HARD)
    assert p["status"] == "clarify" and p["answer"] == "No such data."


def test_personal_columns_are_never_sent_to_the_provider(make_copilot):
    f = Fake([GOOD])
    make_copilot(f, **CFG).say(HARD)
    sent = " ".join(s + u for _, s, u in f.seen).replace("phone campaign", "")  # wording in a table description
    assert not any(c in sent for c in ("first_name", "last_name", "date_of_birth", "phone", "email"))


def test_results_stay_local_when_sharing_is_off(make_copilot):
    f = Fake([GOOD])
    p = make_copilot(f, llm_share_results=False, **CFG).say(HARD)
    assert p["narrative_source"] == "rules" and Narrative not in [s for s, *_ in f.seen]


def test_limits(make_copilot):
    cp = make_copilot(Fake([GOOD]), llm_calls_per_minute=1, **CFG)
    cp.llm.ask("x", "", "", LLMSql)
    with pytest.raises(LLMError, match="per minute"):
        cp.llm.ask("x", "", "", LLMSql)
    cp = make_copilot(Fake([GOOD]), llm_daily_token_budget=200, **CFG)
    cp.llm.ask("x", "", "", LLMSql)
    with pytest.raises(LLMError, match="budget"):
        cp.llm.ask("x", "", "", LLMSql)


@pytest.mark.parametrize("cfg,reason", [({}, "No LLM provider"), ({"llm_provider": "anthropic"}, "ANTHROPIC_API_KEY"), ({"llm_provider": "openai", "openai_api_key": "k"}, "LLM_MODEL"), ({"llm_provider": "nope"}, "Unknown")])
def test_demo_mode_is_labelled(cfg, reason):
    from app.config import get_settings
    st = LLM(settings=get_settings().model_copy(update=cfg)).status()
    assert st["mode"] == "demo" and reason in st["reason"]
