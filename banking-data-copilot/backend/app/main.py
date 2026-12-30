"""FastAPI application."""
import json
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from app.agents.columns import describe
from app.agents.service import Copilot
from app.analytics import modules
from app.api.security import RateLimiter, Tokens, chat_limit, client_ip, current_user
from app.config import get_settings
from app.data.public_datasets import SOURCES
from app.data.quality import run_checks
from app.data.seed import is_loaded, seed
from app.db.appdb import AppDB
from app.db.engine import as_of_date, make_admin_engine, read_df, ro_engine
from app.db.models import AUTHORISED_TABLES, REF_TABLES
from app.ds import models as ds
from app.reports import builder
from app.sql import catalog
from app.sql.executor import QueryError, execute
from app.sql.intent import Intent
from app.sql.nlu import SUGGESTIONS
from app.sql.validator import validate

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel("WARNING")
log = logging.getLogger("api")
Region = Literal["North", "South", "East", "West", "Central"]
Months = Annotated[int, Query(ge=1, le=36)]


def _warm():
    """Train models in the background so the first visit to the Data science page is quick."""
    for fn in (ds.eda, ds.clusters, ds.churn_model, ds.forecast, ds.anomalies):
        try:
            fn()
        except Exception:
            log.exception("Warm-up failed for %s", fn.__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.readonly_database_url:  # local mode: build the database on first start
        engine = make_admin_engine()
        if not is_loaded(engine):
            log.info("No data found, building the synthetic bank")
            seed(engine)
        engine.dispose()
    (settings.var_dir / "reports").mkdir(exist_ok=True)
    app.state.db = AppDB(settings.var_dir / "app.db")
    app.state.copilot = Copilot(app.state.db)
    app.state.tokens, app.state.limiter = Tokens(), RateLimiter()
    if settings.warm_models:
        threading.Thread(target=_warm, daemon=True).start()
    st = app.state.copilot.llm.status()
    log.info("Ready. Mode: %s%s", st["mode"], f" ({st['reason']})" if st["reason"] else "")
    yield
    app.state.copilot.memory.conn.close()


app = FastAPI(title="Banking Data Copilot API", version="1.0.0", lifespan=lifespan, description="Natural-language analytics over a synthetic bank. Get a token from POST /api/session and send it as a bearer token.")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()], allow_methods=["GET", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"])
User = Annotated[str, Depends(current_user)]


@app.middleware("http")
async def observe(request: Request, call_next):
    """Request id, timing log and security headers."""
    rid, t = uuid.uuid4().hex[:12], time.perf_counter()
    response = await call_next(request)
    if request.url.path.startswith("/api"):
        log.info("%s %s %s %.0fms rid=%s", request.method, request.url.path, response.status_code, (time.perf_counter() - t) * 1000, rid)
        response.headers["Cache-Control"] = "no-store"
    response.headers.update({"X-Request-ID": rid, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"})
    if not request.url.path.startswith(("/docs", "/redoc")):
        response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; frame-ancestors 'none'"
    return response


@app.exception_handler(RequestValidationError)
async def bad_request(_: Request, exc: RequestValidationError):
    e = exc.errors()[0]
    return JSONResponse({"detail": f"{'.'.join(str(x) for x in e['loc'][1:]) or 'body'}: {e['msg']}"}, 422)


@app.exception_handler(Exception)
async def crash(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path, exc_info=exc)
    return JSONResponse({"detail": "Something went wrong on the server. The error was logged."}, 500)


# Request bodies
class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(None, max_length=36)
    report: bool = False

    @field_validator("question")
    @classmethod
    def clean(cls, v: str) -> str:
        v = "".join(ch for ch in v if ch.isprintable() or ch in "\n\t").strip()
        if not v:
            raise ValueError("Please type a question.")
        return v


class Sql(BaseModel):
    sql: str = Field(min_length=1, max_length=8000)


class NewReport(BaseModel):
    kind: Literal["question", "portfolio"]
    message_id: str | None = Field(None, max_length=36)
    months: int = Field(12, ge=1, le=36)
    region: Region | None = None


# System
@app.post("/api/session", tags=["system"])
def session(request: Request):
    """Create an anonymous workspace. Conversations, history and reports belong to it."""
    app.state.limiter.check(f"session:{client_ip(request)}", 30)
    token, uid = app.state.tokens.issue()
    return {"token": token, "workspace": uid[:8]}


@app.get("/api/health", tags=["system"])
def health():
    try:
        as_of, ok = read_df("SELECT value FROM dataset_meta WHERE key = 'as_of'")["value"][0], True
    except Exception:
        log.exception("Database health check failed")
        as_of, ok = None, False
    return JSONResponse({"status": "ok" if ok else "degraded", "database": ro_engine().dialect.name, "data_as_of": as_of, "llm": app.state.copilot.llm.status()}, 200 if ok else 503)


@app.get("/api/meta", tags=["system"])
def meta(user: User):
    return {"as_of": as_of_date().isoformat(), "suggestions": SUGGESTIONS, "llm": app.state.copilot.llm.status(), "usage": app.state.db.usage(user), "limits": {"rows": settings.sql_max_rows, "timeout_seconds": settings.sql_timeout_seconds}}


# Copilot
def _conversation(user: str, cid: str | None) -> str:
    db = app.state.db
    if cid is None:
        return db.create_conversation(user)["id"]
    if not db.conversation(user, cid):
        raise HTTPException(404, "Conversation not found.")
    return cid


@app.post("/api/chat", tags=["copilot"])
def chat(body: Ask, request: Request, user: User):
    """Ask a question and wait for the full answer."""
    chat_limit(request, user)
    return app.state.copilot.ask(user, _conversation(user, body.conversation_id), body.question, body.report)


@app.post("/api/chat/stream", tags=["copilot"])
def chat_stream(body: Ask, request: Request, user: User):
    """Ask a question and receive agent progress as server-sent events, then the answer."""
    chat_limit(request, user)
    cid = _conversation(user, body.conversation_id)

    def events():
        yield f"data: {json.dumps({'type': 'start', 'conversation_id': cid})}\n\n"
        for e in app.state.copilot.stream(user, cid, body.question, body.report):
            yield f"data: {json.dumps(e)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@app.get("/api/conversations", tags=["copilot"])
def conversations(user: User):
    return app.state.db.list_conversations(user)


@app.get("/api/conversations/{cid}", tags=["copilot"])
def conversation(cid: str, user: User):
    c = app.state.db.conversation(user, cid)
    if not c:
        raise HTTPException(404, "Conversation not found.")
    return {**c, "messages": app.state.db.messages(user, cid)}


@app.delete("/api/conversations/{cid}", status_code=204, tags=["copilot"])
def drop_conversation(cid: str, user: User):
    if not app.state.db.delete_conversation(user, cid):
        raise HTTPException(404, "Conversation not found.")
    app.state.copilot.forget(user, cid)
    return Response(status_code=204)


# SQL workbench
@app.post("/api/sql/validate", tags=["sql"])
def sql_validate(body: Sql, user: User):
    """Check SQL without running it."""
    v = validate(body.sql, settings.dialect)
    app.state.db.log(user, "sql_validate", "ok" if v.ok else "blocked", sql=body.sql, detail=" ".join(v.errors) or None)
    return v.dict()


@app.post("/api/sql/run", tags=["sql"])
def sql_run(body: Sql, request: Request, user: User):
    """Validate, then run, read-only SQL."""
    chat_limit(request, user)
    v = validate(body.sql, settings.dialect)
    if not v.ok:
        app.state.db.log(user, "sql_run", "blocked", sql=body.sql, detail=" ".join(v.errors))
        raise HTTPException(422, " ".join(v.errors))
    try:
        r = execute(v)
    except QueryError as exc:
        app.state.db.log(user, "sql_run", "error", sql=v.sql, detail=str(exc))
        raise HTTPException(422, str(exc)) from exc
    app.state.db.log(user, "sql_run", "ok", sql=v.sql, row_count=len(r.rows), elapsed_ms=r.elapsed_ms)
    return {"sql": v.sql, "warnings": v.warnings, "columns": describe(r.columns, r.rows, Intent(kind="sql", raw_sql=v.sql)), "rows": r.rows, "truncated": r.truncated, "elapsed_ms": r.elapsed_ms}


# Dashboards and analytics
@lru_cache(maxsize=256)
def _panel(kind: str, name: str, months: int, region: str | None) -> dict:
    """The bank data does not change while the API runs, so each view is calculated once."""
    return (modules.PAGES if kind == "page" else modules.MODULES)[name](months, region)


@app.get("/api/dashboard/{page}", tags=["analytics"])
def dashboard(page: Literal["overview", "customers", "loans", "transactions"], user: User, months: Months = 12, region: Region | None = None):
    return _panel("page", page, months, region)


@app.get("/api/analytics/{module}", tags=["analytics"])
def analytics(module: Literal["segmentation", "churn", "transactions", "loans", "deposits", "cards", "branches", "profitability", "lifetime_value", "adoption"], user: User, months: Months = 12, region: Region | None = None):
    return _panel("module", module, months, region)


@app.get("/api/ds/forecast", tags=["data science"])
def ds_forecast(user: User, series: Literal["deposit_balance", "transaction_volume", "card_spend", "loan_disbursements"] = "deposit_balance"):
    return ds.forecast(series)


@app.get("/api/ds/{model}", tags=["data science"])
def ds_model(model: Literal["eda", "clusters", "churn", "anomalies"], user: User):
    return {"eda": ds.eda, "clusters": ds.clusters, "churn": ds.churn_model, "anomalies": ds.anomalies}[model]()


# Data catalogue
@app.get("/api/data/catalog", tags=["data"])
def data_catalog(user: User):
    out = []
    for t in AUTHORISED_TABLES:
        out.append({"table": t, "origin": "public" if t in REF_TABLES else "synthetic", "source": SOURCES[t]["title"] if t in REF_TABLES else "Generated by this project", "description": catalog.TABLE_DOCS[t],
                    "rows": int(read_df(f"SELECT COUNT(*) AS n FROM {t}")["n"][0]), "columns": [{"name": c, "type": ty, "description": catalog.COLUMN_DOCS.get(f"{t}.{c}", "")} for c, ty in catalog.schema()[t].items()], "relationships": catalog.relationships(AUTHORISED_TABLES) if t == "branches" else []})
    return out


@app.get("/api/data/quality", tags=["data"])
def data_quality(user: User):
    """Run the data quality checks now."""
    return run_checks(ro_engine())


# History, audit and reports
@app.get("/api/history", tags=["reports"])
def history(user: User, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    return app.state.db.history(user, limit)


@app.get("/api/audit", tags=["reports"])
def audit(user: User, limit: Annotated[int, Query(ge=1, le=500)] = 100):
    return app.state.db.audit_trail(user, limit)


@app.get("/api/messages/{mid}/csv", tags=["reports"])
def message_csv(mid: str, user: User):
    """Rows behind an answer, as CSV."""
    m = app.state.db.message(user, mid)
    if not m or m["payload"].get("rows") is None or m["status"] != "ok":
        raise HTTPException(404, "There is no result to download for this message.")
    app.state.db.log(user, "export_csv", "ok", question=m["question"], row_count=len(m["payload"]["rows"]))
    return Response(builder.to_csv([c["name"] for c in m["payload"]["columns"]], m["payload"]["rows"]), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="result-{mid[:8]}.csv"'})


def _portfolio(months: int, region: str | None):
    """Sections of the executive report, taken from the analytics modules."""
    m = modules
    sections = []
    for title, r, keep in (("Deposits", m.deposits(months, region), 0), ("Customers", m.churn(months, region), 0), ("Loans", m.loans(months, region), 2), ("Profitability", m.profitability(12, region), 0)):
        facts = [f"{k['label']}: {builder.fmt(k['value'], k['unit'])}" + (f" ({k['delta']['value']:+.1f}{'%' if k['delta']['unit'] == '%' else ' points'}). {k['note']}." if k["delta"] else f". {k['note']}." if k["note"] else ".") for k in r["kpis"]]
        sections.append({"title": title, "findings": facts + r["findings"], "chart": r["charts"][keep] if len(r["charts"]) > keep else None})
    b = m.branches(months, region)
    t = b["tables"][0]
    sections.append({"title": "Branches", "findings": b["findings"], "table": ([c["label"] for c in t["columns"]], [[builder.fmt(v, c["unit"]) if c["unit"] else str(v) for v, c in zip(row, t["columns"])] for row in t["rows"]])})
    return sections


@app.post("/api/reports", status_code=201, tags=["reports"])
def create_report(body: NewReport, request: Request, user: User):
    """Create a PDF from an answered question, or an executive report on the whole bank."""
    chat_limit(request, user)
    folder, db = settings.var_dir / "reports", app.state.db
    if body.kind == "question":
        m = db.message(user, body.message_id or "")
        if not m or m["status"] != "ok":
            raise HTTPException(404, "There is no answer to report on for this message.")
        path, title = builder.query_report(m["payload"], folder), m["question"]
    else:
        path = builder.portfolio_report(_portfolio(body.months, body.region), as_of_date(), folder)
        title = f"Bank performance report, last {body.months} months" + (f", {body.region}" if body.region else "")
    db.log(user, "report", "ok", question=title)
    return db.add_report(user_id=user, title=title[:200], kind=body.kind, format="pdf", filename=path.name, size_bytes=path.stat().st_size, message_id=body.message_id)


@app.get("/api/reports", tags=["reports"])
def reports(user: User):
    return app.state.db.list_reports(user)


@app.get("/api/reports/{rid}/download", tags=["reports"])
def download(rid: str, user: User):
    r = app.state.db.report(user, rid)
    path = settings.var_dir / "reports" / r["filename"] if r else None
    if not path or not path.is_file():
        raise HTTPException(404, "Report not found.")
    return FileResponse(path, media_type="application/pdf", filename=f"report-{rid[:8]}.pdf")


@app.delete("/api/reports/{rid}", status_code=204, tags=["reports"])
def drop_report(rid: str, user: User):
    r = app.state.db.delete_report(user, rid)
    if not r:
        raise HTTPException(404, "Report not found.")
    (settings.var_dir / "reports" / r["filename"]).unlink(missing_ok=True)
    return Response(status_code=204)


@app.api_route("/api/{path:path}", methods=["GET", "POST", "DELETE"], include_in_schema=False)
def unknown(path: str):
    raise HTTPException(404, "Unknown API route.")


# Built frontend, when present. Unknown paths fall back to index.html so page links work.
if (settings.frontend_dist / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=settings.frontend_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (settings.frontend_dist / path).resolve()
        inside = f.is_relative_to(settings.frontend_dist.resolve())
        return FileResponse(f if path and inside and f.is_file() else settings.frontend_dist / "index.html")
