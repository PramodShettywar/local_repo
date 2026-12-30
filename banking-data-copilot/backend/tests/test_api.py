"""HTTP API: sessions, isolation, streaming, downloads, limits and errors."""
import json

import pytest

GETS = ["/api/meta", "/api/conversations", "/api/dashboard/overview", "/api/dashboard/customers", "/api/dashboard/loans", "/api/dashboard/transactions", "/api/analytics/profitability",
        "/api/ds/eda", "/api/ds/forecast", "/api/data/catalog", "/api/data/quality", "/api/history", "/api/audit", "/api/reports"]


def ask(client, h, q, cid=None, **kw):
    return client.post("/api/chat", json={"question": q, "conversation_id": cid, **kw}, headers=h)


def test_health_is_public_and_labels_demo_mode(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["llm"]["mode"] == "demo" and r.json()["data_as_of"] == "2026-11-30"
    assert r.headers["x-content-type-options"] == "nosniff" and "default-src 'self'" in r.headers["content-security-policy"]


@pytest.mark.parametrize("url", GETS)
def test_get_routes(client, login, url):
    assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer forged.token"}).status_code == 401
    assert client.get(url, headers=login()).status_code == 200


def test_chat_stream(client, login):
    with client.stream("POST", "/api/chat/stream", json={"question": "What is the customer churn rate?"}, headers=login()) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        ev = [json.loads(x[6:]) for x in r.iter_lines() if x.startswith("data: ")]
    assert ev[0]["type"] == "start" and ev[-1]["type"] == "result" and ev[-1]["message"]["status"] == "ok"
    agents = {e["agent"] for e in ev if e["type"] == "step"}
    assert {"understand", "discover", "generate", "validate", "analyse", "insight"} <= agents


def test_users_are_isolated(client, login):
    a, b = login(), login()
    m = ask(client, a, "Card spend for affluent customers", report=True).json()
    cid, mid = m["conversation_id"], m["id"]
    rid = client.get("/api/reports", headers=a).json()[0]["id"]
    urls = [f"/api/conversations/{cid}", f"/api/messages/{mid}/csv", f"/api/reports/{rid}/download"]
    for u in urls:
        assert client.get(u, headers=a).status_code == 200 and client.get(u, headers=b).status_code == 404
    assert ask(client, b, "break it down by region", cid).status_code == 404
    assert client.delete(f"/api/conversations/{cid}", headers=b).status_code == 404 and client.delete(f"/api/reports/{rid}", headers=b).status_code == 404
    assert client.post("/api/reports", json={"kind": "question", "message_id": mid}, headers=b).status_code == 404
    for u in ("/api/conversations", "/api/history", "/api/audit", "/api/reports"):
        assert client.get(u, headers=b).json() == []


def test_conversation_lifecycle(client, login):
    h = login()
    cid = ask(client, h, "Which branches have declining deposits?").json()["conversation_id"]
    assert ask(client, h, "Why?", cid).json()["payload"]["intent"]["kind"] == "drivers"
    assert len(client.get(f"/api/conversations/{cid}", headers=h).json()["messages"]) == 2
    assert client.delete(f"/api/conversations/{cid}", headers=h).status_code == 204
    assert client.get(f"/api/conversations/{cid}", headers=h).status_code == 404


def test_reports(client, login):
    h = login()
    mid = ask(client, h, "Deposit balance by segment").json()["id"]
    for body in ({"kind": "question", "message_id": mid}, {"kind": "portfolio", "months": 6, "region": "North"}):
        r = client.post("/api/reports", json=body, headers=h)
        assert r.status_code == 201
        d = client.get(f"/api/reports/{r.json()['id']}/download", headers=h)
        assert d.headers["content-type"] == "application/pdf" and d.content[:5] == b"%PDF-"
    assert client.delete(f"/api/reports/{r.json()['id']}", headers=h).status_code == 204
    assert client.get(f"/api/reports/{r.json()['id']}/download", headers=h).status_code == 404
    csv = client.get(f"/api/messages/{mid}/csv", headers=h)
    assert csv.headers["content-type"].startswith("text/csv") and len(csv.text.splitlines()) == 6


def test_sql_workbench_and_audit(client, login):
    h = login()
    assert client.post("/api/sql/run", json={"sql": "SELECT COUNT(*) AS n FROM loans"}, headers=h).json()["rows"][0][0] > 0
    r = client.post("/api/sql/run", json={"sql": "DROP TABLE loans"}, headers=h)
    assert r.status_code == 422 and "DROP" in r.json()["detail"]
    assert client.post("/api/sql/validate", json={"sql": "SELECT email FROM customers"}, headers=h).json()["ok"] is False
    log = client.get("/api/audit", headers=h).json()
    assert {"sql_run", "sql_validate"} <= {x["event"] for x in log} and "DROP TABLE loans" in [x["sql"] for x in log if x["status"] == "blocked"]


@pytest.mark.parametrize("method,url,body,code", [
    ("post", "/api/chat", {"question": "   "}, 422), ("post", "/api/chat", {"question": "x" * 2001}, 422), ("post", "/api/chat", {}, 422), ("post", "/api/chat", {"question": "hi", "conversation_id": "nope"}, 404),
    ("get", "/api/dashboard/nope", None, 422), ("get", "/api/dashboard/overview?months=0", None, 422), ("get", "/api/dashboard/overview?region=North' OR 1=1", None, 422),
    ("get", "/api/nope", None, 404), ("get", "/api/reports/..%2F..%2Fsecret/download", None, 404), ("post", "/api/reports", {"kind": "question"}, 404)])
def test_bad_requests(client, login, method, url, body, code):
    r = client.request(method, url, json=body, headers=login())
    assert r.status_code == code and isinstance(r.json()["detail"], str)


def test_rate_limit(client, login, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "chat_rate_limit_per_minute", 2)
    h, codes = login(), []
    codes = [client.post("/api/sql/run", json={"sql": "SELECT COUNT(*) AS n FROM loans"}, headers=h) for _ in range(3)]
    assert [r.status_code for r in codes] == [200, 200, 429] and int(codes[-1].headers["retry-after"]) > 0


def test_workflow_crash_is_reported_not_leaked(client, login, monkeypatch):
    monkeypatch.setattr("app.agents.graph.execute", lambda v: 1 / 0)
    p = ask(client, login(), "What is the customer churn rate?").json()
    assert p["status"] == "error" and "ZeroDivision" not in json.dumps(p)
