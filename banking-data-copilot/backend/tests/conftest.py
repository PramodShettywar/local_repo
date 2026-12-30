"""Builds a small synthetic bank once per run. Set DATABASE_URL and READONLY_* to run the same tests on PostgreSQL."""
import os
import tempfile
from types import SimpleNamespace

os.environ |= {"VAR_DIR": tempfile.mkdtemp(prefix="copilot-tests-"), "DATA_CUSTOMERS": "1200", "LOAD_PUBLIC_DATASETS": "false", "WARM_MODELS": "false",
               "SECRET_KEY": "test-only", "RATE_LIMIT_PER_MINUTE": "100000", "CHAT_RATE_LIMIT_PER_MINUTE": "100000", "LOG_LEVEL": "WARNING"}

from app.config import Settings, get_settings  # noqa: I001

Settings.model_config["env_file"] = None  # a developer's .env must never make tests call a paid LLM
for k in ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(k, None)
get_settings.cache_clear()

import pandas as pd
import pytest

from app.agents.service import Copilot
from app.data.seed import seed
from app.db.appdb import AppDB
from app.db.engine import make_admin_engine
from app.llm.client import LLM


@pytest.fixture(scope="session", autouse=True)
def seeded():
    engine = make_admin_engine()
    out = seed(engine)
    (get_settings().var_dir / "reports").mkdir(exist_ok=True)
    yield SimpleNamespace(engine=engine, **out)
    engine.dispose()


@pytest.fixture(scope="session")
def raw(seeded):
    """Raw tables as pandas frames. Expected answers are computed from these, never through the app's SQL layer."""
    f = {t: pd.read_sql(f"SELECT * FROM {t}", seeded.engine) for t in ("branches", "products", "customers", "accounts", "credit_cards", "loans", "deposits", "transactions")}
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


@pytest.fixture
def make_copilot(tmp_path):
    """A copilot on its own app database. Pass a fake provider to simulate an LLM."""
    made = []

    def make(provider=None, **settings):
        s = get_settings().model_copy(update=settings)
        db = AppDB(tmp_path / f"app{len(made)}.db")
        cp = Copilot(db, LLM(settings=s, provider=provider, recorder=db.record_llm))
        made.append(cp)
        cp.new = lambda user="u": db.create_conversation(user)["id"]
        cp.say = lambda q, cid=None, user="u", **kw: cp.ask(user, cid or cp.new(user), q, **kw)["payload"]
        return cp

    yield make
    for cp in made:
        cp.memory.conn.close()


@pytest.fixture(scope="session")
def client(seeded):
    from fastapi.testclient import TestClient

    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def login(client):
    client.app.state.limiter.hits.clear()  # tests open more sessions a minute than one address may
    return lambda: {"Authorization": "Bearer " + client.post("/api/session").json()["token"]}
