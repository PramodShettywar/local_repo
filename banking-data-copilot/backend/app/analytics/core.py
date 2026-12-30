"""Helpers shared by the analytics modules. They query through the same semantic layer as the copilot,
so a dashboard number and a copilot answer for the same question cannot disagree."""
from datetime import date, timedelta

import pandas as pd

from app.agents.columns import describe
from app.config import get_settings
from app.db.engine import as_of_date
from app.sql.compiler import Compiler, add_months
from app.sql.executor import execute
from app.sql.intent import Filter, Intent
from app.sql.validator import validate
from app.viz import charts


def window(months: int) -> tuple[date, date]:
    end = as_of_date() + timedelta(days=1)
    return add_months(end, -months), end


def make(metrics=(), by=(), months: int | None = None, region: str | None = None, **kw) -> Intent:
    it = Intent(metrics=[metrics] if isinstance(metrics, str) else list(metrics), dimensions=[by] if isinstance(by, str) else list(by), **kw)
    if months:
        it.start, it.end = window(months)
        it.time_label = f"last {months} months" if months > 1 else f"{it.start:%B %Y}"
    if region:
        it.filters = [*it.filters, Filter(dimension="region", values=[region])]
    return it


def run(it: Intent) -> tuple[list[str], list[list]]:
    v = validate(Compiler(get_settings().dialect, as_of_date()).compile(it))
    if not v.ok:
        raise RuntimeError(f"Dashboard query rejected: {v.errors}")
    r = execute(v, timeout=30)
    return r.columns, r.rows


def frame(*a, **kw) -> pd.DataFrame:
    c, r = run(make(*a, **kw))
    return pd.DataFrame(r, columns=c)


def chart(*a, title: str | None = None, **kw) -> dict | None:
    it = make(*a, **kw)
    c, r = run(it)
    spec, _ = charts.build(c, r, describe(c, r, it), it, {})
    if spec and title:
        spec["title"] = title
    return spec


def scalar(metric: str, **kw) -> float | None:
    v = run(make(metric, **kw))[1][0][0]
    return None if v is None else float(v)


def kpi(label: str, value, unit: str, *, previous=None, good="up", note="") -> dict:
    """One headline number. Rates change in percentage points, everything else in percent."""
    d = None
    if previous not in (None, 0) and value is not None:
        d = {"value": round(value - previous, 2), "unit": "pp"} if unit == "%" else {"value": round(100 * (value - previous) / abs(previous), 1), "unit": "%"}
        d["favourable"] = None if not good or d["value"] == 0 else (d["value"] > 0) == (good == "up")
        if abs(d["value"]) < .05:  # too small to call better or worse
            d["favourable"] = None
    return {"label": label, "value": value, "unit": unit, "delta": d, "note": note}


def flow_kpi(metric: str, months: int, region=None, label=None) -> dict:
    """Value over the window, against the same window a year earlier."""
    from app.sql.semantic import METRICS
    m, (s, e) = METRICS[metric], window(months)
    now = scalar(metric, region=region, start=s, end=e)
    prev = scalar(metric, region=region, start=add_months(s, -12), end=add_months(e, -12)) if months <= 24 else None
    return kpi(label or m.label, now, m.unit, previous=prev, good=m.good, note=f"Last {months} months" + (", against a year earlier" if prev else ""))


def table(df: pd.DataFrame, labels: dict[str, tuple[str, str]], title: str) -> dict:
    """Table payload: labels maps column to (header, unit)."""
    cols = [{"name": c, "label": lab, "unit": u} for c, (lab, u) in labels.items()]
    body = df[list(labels)].astype(object).where(df[list(labels)].notna(), None)
    return {"title": title, "columns": cols, "rows": [[v.item() if hasattr(v, "item") else v for v in r] for r in body.values.tolist()]}
