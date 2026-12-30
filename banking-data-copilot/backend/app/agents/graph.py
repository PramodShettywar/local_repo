"""LangGraph workflow: seven agents over a shared state, with conditional routing, retries and tracing.

understand -> discover -> generate -> validate -> execute -> analyse -> insight -> [report] -> respond
                             ^            |           |
                             +--- retry --+-----------+
"""
import logging
import time
from typing import Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field
from sqlglot import exp, parse_one

from app.agents import analysis, columns, insights
from app.config import get_settings
from app.db.engine import as_of_date, read_df
from app.llm.client import LLM, LLMError
from app.sql import catalog
from app.sql.compiler import CompileError, Compiler
from app.sql.executor import QueryError, execute
from app.sql.intent import Intent
from app.sql.nlu import SUGGESTIONS, Parser
from app.sql.semantic import ALIAS, BASES, DIMENSIONS, METRICS
from app.sql.validator import Validation, validate
from app.viz import charts

log = logging.getLogger(__name__)
HISTORY_TURNS = 6


class State(TypedDict, total=False):
    question: str
    user_id: str
    want_report: bool
    history: list[dict]  # previous turns; the only part that carries over between questions
    intent: dict
    standalone: str
    tables: list[str]
    sql: str
    sql_source: str  # rules, llm or user
    sql_explanation: str
    use_llm: bool
    attempts: int
    error: str
    retry: bool
    validation: dict
    columns: list[dict]
    rows: list[list]
    truncated: bool
    elapsed_ms: float
    analysis: dict
    narrative: dict
    narrative_source: str
    chart: dict | None
    limitations: list[str]
    report_pdf: str | None
    status: str  # ok, clarify, refused, error
    answer: str
    suggestions: list[str]
    corrections: list[dict]
    llm_calls: list[dict]
    llm_error: str
    trace: list[dict]


class LLMUnderstanding(BaseModel):
    in_scope: bool = Field(description="True if the question can be answered from the tables described.")
    standalone_question: str = Field(description="The question rewritten so it needs no earlier context.")
    metrics: list[str] = Field(description="Business measures requested.")
    dimensions: list[str] = Field(description="Attributes to split by.")
    clarification: str = Field(description="If out of scope or ambiguous, what to tell the user; otherwise empty.")


class LLMSql(BaseModel):
    sql: str = Field(description="One read-only SELECT statement.")
    explanation: str = Field(description="Two or three plain sentences on what the query does.")


def explain(it: Intent, sql: str, tables: list[str]) -> str:
    """Plain-language explanation of a rule-compiled or user-written query."""
    if it.kind == "sql":
        t = parse_one(sql, read=get_settings().dialect)
        bits = [f"Your own SQL, run as written after validation. It reads {', '.join(tables)}"]
        if any(t.find_all(exp.Group)):
            bits.append("groups rows")
        if any(t.find_all(exp.Where)):
            bits.append("applies a filter")
        return ", ".join(bits) + "."
    out = [f"Reads {', '.join(tables)}."]
    if it.kind == "profitability":
        out.append("Adds up deposit margin, loan margin, card income and fees per customer, then subtracts credit losses and servicing cost." + (" Lifetime value = margin × r / (1 + d − r), where r is the yearly retention rate and d the discount rate." if "clv" in it.metrics else ""))
    elif it.kind == "adoption":
        out.append("Counts active customers holding each product across open accounts, cards and loans.")
    elif it.kind == "anomaly":
        out.append("Compares each card purchase with that card's own average and spread, and keeps those over four standard deviations above it or made between midnight and 5:00.")
    elif it.kind == "distribution":
        out.append("Counts records in equal-width ranges.")
    else:
        out += [f"{METRICS[k].label}: {METRICS[k].definition}" for k in it.metrics]
    c = Compiler("sqlite", as_of_date())
    if it.kind in ("compare", "drivers") and it.start:
        s0, e0 = c.baseline(it)
        if METRICS[it.metrics[0]].stock:
            out.append(f"Compares {c.last_month_end(e0):%d %b %Y} with {c.last_month_end(it.end):%d %b %Y}." if not it.grain else f"Lines up each month from {it.start:%b %Y} with the same month a year earlier.")
        else:
            out.append(f"Compares {it.start:%d %b %Y} onwards ({it.time_label}) with the period starting {s0:%d %b %Y}.")
    elif it.time_label:
        out.append(f"Period: {it.time_label}.")
    if it.filters:
        out.append("Filters: " + "; ".join(f"{DIMENSIONS[f.dimension].label.lower()} {'is not' if f.exclude else 'is'} {' or '.join(f.values)}" for f in it.filters) + ".")
    if it.dimensions:
        out.append("Split by " + " and ".join(DIMENSIONS[d].label.lower() for d in it.dimensions) + ".")
    return " ".join(out)


class Agents:
    def __init__(self, llm: LLM):
        self.llm, self.s = llm, llm.s
        self.parser = Parser(as_of_date(), read_df("SELECT branch_name FROM branches")["branch_name"].tolist(), sorted(read_df("SELECT DISTINCT city FROM branches")["city"]))
        self.compiler = Compiler(self.s.dialect, as_of_date())

    def _llm(self, state: State, purpose: str, system: str, user: str, schema):
        out, usage = self.llm.ask(purpose, system, user, schema, state.get("user_id", ""))
        return out, [*state.get("llm_calls", []), usage]

    # A. Query understanding
    def understand(self, st: State) -> dict:
        prev = next((Intent(**h["intent"]) for h in reversed(st.get("history") or []) if h.get("intent")), None)
        it = self.parser.parse(st["question"], prev)
        out: dict[str, Any] = {"standalone": st["question"], "use_llm": False}
        unsure = it.kind not in ("refuse", "sql") and (self.s.llm_strategy == "always" or it.kind == "clarify" or it.confidence < 0.8 or it.unused_words)
        if self.llm.available and unsure:
            past = "\n".join(f"Q: {h['standalone']}\nSQL: {h['sql']}" for h in (st.get("history") or [])[-3:])
            try:
                u, out["llm_calls"] = self._llm(st, "understand", "You interpret questions for a banking analytics database. Decide whether the question can be answered from these tables, and rewrite follow-ups as standalone questions.\n\n"
                                                + catalog.describe(catalog.schema()), f"Earlier turns:\n{past or 'none'}\n\nQuestion: {st['question']}", LLMUnderstanding)
                if not u.in_scope:
                    it = Intent(kind="clarify", message=u.clarification or "That question cannot be answered from this data.")
                else:
                    out |= {"use_llm": True, "standalone": u.standalone_question}
            except LLMError as exc:
                out["llm_error"] = str(exc)
        it.wants_report = it.wants_report or st.get("want_report", False)
        out["intent"] = it.model_dump(mode="json")
        if it.kind in ("clarify", "refuse") and not out["use_llm"]:
            out |= {"status": "refused" if it.kind == "refuse" else "clarify", "answer": it.message, "suggestions": SUGGESTIONS if it.kind == "clarify" else []}
        return out

    # B. Schema discovery
    def discover(self, st: State) -> dict:
        it = Intent(**st["intent"])
        if it.kind == "sql":
            return {"tables": []}
        hinted = {"profitability": ["customers", "deposits", "accounts", "products", "loans", "credit_cards", "transactions"], "adoption": ["customers", "accounts", "credit_cards", "loans", "products"], "anomaly": ["transactions"]}.get(it.kind, [])
        for k in it.metrics:
            if k in METRICS:
                hinted.append(METRICS[k].base)
        for d in [*it.dimensions, *(f.dimension for f in it.filters)]:
            a = DIMENSIONS[d].alias
            for k in it.metrics:
                if k in METRICS and a in BASES[METRICS[k].base][1]:
                    hinted += [ALIAS[x] for x in BASES[METRICS[k].base][1][a][1]]
            hinted.append(ALIAS[a])
        hinted = list(dict.fromkeys(hinted))
        # The rule compiler needs exactly its own tables; the LLM benefits from a few more candidates
        return {"tables": catalog.retrieve(st["standalone"], hinted) if st["use_llm"] or not hinted else hinted}

    # C. SQL generation
    def generate(self, st: State) -> dict:
        it, n = Intent(**st["intent"]), st.get("attempts", 0) + 1
        out: dict[str, Any] = {"attempts": n, "error": "", "retry": False}
        if it.kind == "sql":
            return out | {"sql": it.raw_sql, "sql_source": "user"}
        if st["use_llm"]:
            system = (f"You write {self.s.dialect} SQL for a bank's read-only analytics database.\nRules: one SELECT statement; only the tables below; name every column; never SELECT *; no personal data; give every computed column a clear snake_case alias; "
                      f"round to 2 decimals; exclude Failed transactions from volumes; closing_balance is a stock, so read it at one month_end. The latest data is {as_of_date()}; resolve relative dates against it with literal dates.\n\n"
                      + catalog.describe(st["tables"]) + "\n\nBusiness definitions:\n" + "\n".join(f"{m.label}: {m.definition}" for m in METRICS.values()))
            user = f"Question: {st['standalone']}" + (f"\n\nYour previous SQL failed.\nSQL: {st['sql']}\nError: {st['error']}\nReturn a corrected query." if st.get("error") else "")
            try:
                r, calls = self._llm(st, "generate_sql", system, user, LLMSql)
                return out | {"sql": r.sql, "sql_source": "llm", "sql_explanation": r.explanation, "llm_calls": calls}
            except LLMError as exc:
                out["llm_error"] = str(exc)
        # Deterministic path, also the fallback when the LLM is unavailable or keeps failing
        out["use_llm"] = False
        try:
            if it.kind == "clarify":
                raise CompileError(it.message)
            return out | {"sql": self.compiler.compile(it), "sql_source": "rules"}
        except CompileError as exc:
            return out | {"sql": "", "error": str(exc), "status": "clarify", "answer": str(exc), "suggestions": SUGGESTIONS}

    def _failed(self, st: State, error: str, retryable: bool, stage: str) -> dict:
        """Shared retry policy: the LLM may correct itself, then the rules get one try, then we stop."""
        fix = [*st.get("corrections", []), {"stage": stage, "attempt": st["attempts"], "sql": st["sql"], "error": error}]
        out = {"error": error, "corrections": fix}
        if retryable and st["sql_source"] == "llm":
            return out | {"retry": True, "use_llm": st["attempts"] < self.s.sql_max_attempts}
        return out | {"retry": False, "status": "error", "answer": f"The query was {'blocked' if stage == 'validate' else 'stopped'}: {error}"}

    # D. SQL validation
    def validate(self, st: State) -> dict:
        v = validate(st["sql"], self.s.dialect)
        if not v.ok:
            return {"validation": v.dict(), **self._failed(st, " ".join(v.errors), True, "validate")}
        it = Intent(**st["intent"])
        why = st["sql_explanation"] if st["sql_source"] == "llm" else explain(it, v.sql, v.tables)
        return {"validation": v.dict(), "sql": v.sql, "tables": v.tables, "sql_explanation": why, "retry": False, "error": ""}

    def execute(self, st: State) -> dict:
        try:
            r = execute(Validation(**st["validation"]))
        except QueryError as exc:
            return self._failed(st, str(exc), exc.retryable, "execute")
        it = Intent(**st["intent"]) if st["sql_source"] == "rules" else Intent(kind="sql", raw_sql=st["sql"], chart=st["intent"].get("chart"), wants_report=st["intent"].get("wants_report", False), confidence=1)
        return {"columns": columns.describe(r.columns, r.rows, it), "rows": r.rows, "truncated": r.truncated, "elapsed_ms": r.elapsed_ms, "retry": False, "error": "", "intent": it.model_dump(mode="json")}

    # E. Data analysis
    def analyse(self, st: State) -> dict:
        it, names = Intent(**st["intent"]), [c["name"] for c in st["columns"]]
        res = analysis.analyse(names, st["rows"], st["columns"], it, as_of_date())
        chart, notes = charts.build(names, st["rows"], st["columns"], it, res["facts"])
        return {"analysis": res, "chart": chart, "limitations": insights.limitations(it, st["truncated"], as_of_date()) + notes}

    # F. Business insight
    def insight(self, st: State) -> dict:
        it = Intent(**st["intent"])
        n, source, extra = insights.narrative(it, st["analysis"]), "rules", {}
        if self.llm.available and self.s.llm_share_results and st["rows"]:
            body = insights.prompt(st["standalone"], st["sql"], st["analysis"], st["columns"], st["rows"])
            try:
                m, calls = self._llm(st, "insight", insights.SYSTEM, body, insights.Narrative)
                extra["llm_calls"] = calls
                if insights.grounded(m, body, st["rows"]):
                    n, source = m, "llm"
                else:
                    extra["limitations"] = [*st["limitations"], "The LLM's summary cited a figure that is not in the results, so the calculated summary is shown instead."]
            except LLMError as exc:
                extra["llm_error"] = str(exc)
        answer = n.headline
        if it.unused_words and st["sql_source"] == "rules":  # say it in the answer itself, not only in the notes
            answer = f"I did not understand {', '.join(repr(w) for w in it.unused_words)}, so this answer ignores it. {answer}"
        return {"narrative": n.model_dump(), "narrative_source": source, "answer": answer, "status": "ok", **extra}

    # G. Report generation
    def report(self, st: State) -> dict:
        from app.reports.builder import query_report
        path = query_report(payload(st), self.s.var_dir / "reports")
        return {"report_pdf": path.name}

    def respond(self, st: State) -> dict:
        """Close the turn: remember what a follow-up question needs, and nothing else."""
        hist = st.get("history") or []
        if st.get("status") == "ok":
            it = st["intent"] if st["sql_source"] == "rules" else None
            hist = [*hist, {"standalone": st["standalone"], "sql": st["sql"], "intent": it}][-HISTORY_TURNS:]
        return {"history": hist}


def payload(st: State) -> dict:
    """The part of the state that is stored with the message and sent to the client."""
    keys = ("question", "status", "answer", "sql", "sql_source", "sql_explanation", "tables", "columns", "rows", "truncated", "elapsed_ms", "analysis", "narrative",
            "narrative_source", "chart", "limitations", "suggestions", "corrections", "llm_calls", "llm_error", "trace", "report_pdf", "standalone")
    out = {k: st.get(k) for k in keys}
    out["validation"] = {k: (st.get("validation") or {}).get(k) for k in ("ok", "errors", "warnings")}
    out["row_count"] = len(st["rows"]) if st.get("rows") is not None else None
    it = st.get("intent") or {}
    out["intent"] = {k: it.get(k) for k in ("kind", "metrics", "dimensions", "grain", "time_label", "filters", "is_followup", "confidence")}
    return out


LABELS = {"understand": "Query understanding", "discover": "Schema discovery", "generate": "SQL generation", "validate": "SQL validation", "execute": "Query execution",
          "analyse": "Data analysis", "insight": "Business insight", "report": "Report generation"}


def _detail(name: str, out: dict) -> str:
    """One line for the trace."""
    if name == "understand":
        i = out["intent"]
        return i["message"] if i["kind"] in ("clarify", "refuse") else ", ".join([*(i["metrics"] or [i["kind"]]), *(f"by {d}" for d in i["dimensions"]), *([i["time_label"]] if i["time_label"] else [])])
    if name == "discover":
        return ", ".join(out["tables"]) or "Tables are read from the SQL"
    if name == "generate":
        return out.get("error") or f"Attempt {out['attempts']}, written by {out['sql_source']}"
    if name == "validate":
        return out.get("error") or "Passed" + (f" with {len(out['validation']['warnings'])} warning(s)" if out["validation"]["warnings"] else "")
    if name == "execute":
        return out.get("error") or f"{len(out['rows'])} rows in {out['elapsed_ms']:.0f} ms"
    if name == "analyse":
        return f"{len(out['analysis']['findings'])} findings, " + (f"{out['chart']['type']} chart" if out["chart"] else "no chart needed")
    if name == "insight":
        return f"Narrative by {out['narrative_source']}"
    return ""


def traced(name: str, fn):
    """Time a node, stream its progress and append it to the execution trace."""
    def run(state: State) -> dict:
        w = get_stream_writer()
        w({"agent": name, "label": LABELS[name], "status": "running"})
        t = time.perf_counter()
        out = fn(state)
        bad = bool(out.get("error"))
        step = {"agent": name, "label": LABELS[name], "status": "failed" if bad else "done", "ms": round((time.perf_counter() - t) * 1000, 1), "detail": _detail(name, out)}
        w(step)
        return {**out, "trace": [*state.get("trace", []), step]}
    return run


def build_graph(llm: LLM, checkpointer=None):
    a = Agents(llm)
    g = StateGraph(State)
    for name in LABELS:
        g.add_node(name, traced(name, getattr(a, name)))
    g.add_node("respond", a.respond)

    def ended(st):
        return bool(st.get("status"))

    def after_check(nxt):
        return lambda st: "respond" if ended(st) else "generate" if st.get("retry") else nxt

    g.add_edge(START, "understand")
    g.add_conditional_edges("understand", lambda st: "respond" if ended(st) else "discover", ["respond", "discover"])
    g.add_edge("discover", "generate")
    g.add_conditional_edges("generate", lambda st: "respond" if ended(st) else "validate", ["respond", "validate"])
    g.add_conditional_edges("validate", after_check("execute"), ["respond", "generate", "execute"])
    g.add_conditional_edges("execute", after_check("analyse"), ["respond", "generate", "analyse"])
    g.add_edge("analyse", "insight")
    g.add_conditional_edges("insight", lambda st: "report" if st["intent"].get("wants_report") else "respond", ["report", "respond"])
    g.add_edge("report", "respond")
    g.add_edge("respond", END)
    return g.compile(checkpointer=checkpointer)


def fresh_turn(question: str, user_id: str, want_report: bool = False) -> State:
    """Per-turn input. Everything except `history` is reset so no result leaks into the next question."""
    return State(question=question, user_id=user_id, want_report=want_report, intent={}, standalone="", tables=[], sql="", sql_source="", sql_explanation="", use_llm=False, attempts=0, error="", retry=False,
                 validation={}, columns=[], rows=None, truncated=False, elapsed_ms=None, analysis=None, narrative=None, narrative_source="", chart=None, limitations=[], report_pdf=None, status="", answer="",
                 suggestions=[], corrections=[], llm_calls=[], llm_error="", trace=[])
