"""Choose a chart from the shape of the result. The same spec drives the web chart and the PDF chart."""
from app.agents.analysis import MONTH, additive
from app.sql.intent import Intent
from app.sql.semantic import DIMENSIONS, METRICS

MAX_SERIES, MAX_BARS = 6, 25


def _axis(c: dict) -> str:
    unit = {"USD": "USD", "%": "%", "count": "count", "points": "points", "x": "ratio", "pp": "percentage points"}.get(c["unit"], "")
    return f"{c['label']} ({unit})" if unit and unit != "count" else c["label"]


def _spec(kind, title, data, x, y, series, **kw) -> dict:
    return dict(type=kind, title=title, data=data, x=x, y=y, series=series, **kw)


def build(columns: list[str], rows: list[list], cols: list[dict], it: Intent, facts: dict) -> tuple[dict | None, list[str]]:
    """Return (chart spec or None, notes). None means a number or a table says it better."""
    notes: list[str] = []
    if not rows or it.chart == "table":
        return None, notes
    recs = [dict(zip(columns, r)) for r in rows]
    by = {c["name"]: c for c in cols}
    time = next((c for c in cols if c["kind"] == "time"), None)
    dims = [c for c in cols if c["kind"] == "dimension" and c["name"] != "product_category"]
    meas = [c for c in cols if c["kind"] == "measure" and c["name"] != "sample_size"]
    if not meas:
        return None, notes
    m = meas[0]
    when = f", {it.time_label}" if it.time_label else ""
    want = it.chart

    def xa(c, label=None):
        return {"key": c["name"], "label": label or c["label"], "unit": c["unit"]}

    def ya(c, label=None):
        return {"label": label or _axis(c), "unit": c["unit"]}

    if it.kind == "distribution":
        c = by["bin_start"]
        w = min((b["bin_start"] - a["bin_start"] for a, b in zip(recs, recs[1:])), default=1)
        return _spec("histogram", f"Distribution of {c['label'].lower()}", recs, xa(c, _axis(c)), {"label": "Number of records", "unit": "count"}, [{"key": "frequency", "label": "Records"}], bin_width=w), notes
    if it.kind == "anomaly":
        return _spec("scatter", f"Flagged purchases against each card's average{when}", recs, xa(by["card_average"], _axis(by["card_average"])), ya(by["amount"], "Purchase amount (USD)"), [{"key": "amount", "label": "Flagged purchase"}], label_key="transaction_id"), notes
    if it.kind == "drivers":
        focus = facts.get("focus")
        data = sorted((r for r in recs if r["dimension"] == focus), key=lambda r: r["change"])
        lab = METRICS[it.metrics[0]].label.lower()
        return _spec("bar", f"Change in {lab} by {str(focus).lower()}{when}", data, {"key": "value", "label": focus, "unit": ""}, {"label": f"Change in {lab} (USD)", "unit": "USD"}, [{"key": "change", "label": "Change"}], horizontal=True), notes
    if it.kind == "compare":
        key = it.metrics[0]
        met, c, p = METRICS[key], f"current_{key}", f"previous_{key}"
        ref = "previous year" if it.baseline == "previous_year" else "previous period"
        two = [{"key": p, "label": ref.capitalize()}, {"key": c, "label": "Current period"}]
        if time and len(recs) > 1:
            data = [{**r, time["name"]: MONTH.get(r[time["name"]], f"Q{r[time['name']]}")} for r in recs]
            return _spec("bar" if want == "bar" else "line", f"{met.label}: current period and {ref}", data, xa(time), ya(by[c], _axis({**by[c], "label": met.label})), two), notes
        if dims and len(recs) > 1:
            if it.direction:
                return _spec("bar", f"Change in {met.label.lower()} by {dims[0]['label'].lower()}{when}", sorted(recs, key=lambda r: r["change"] or 0, reverse=it.direction == "growth")[:MAX_BARS], xa(dims[0]), ya(by["change"], f"Change ({'percentage points' if met.unit == '%' else met.unit})"), [{"key": "change", "label": "Change"}], horizontal=True), notes
            return _spec("bar", f"{met.label} by {dims[0]['label'].lower()}: current period and {ref}", recs[:MAX_BARS], xa(dims[0]), ya(by[c], _axis({**by[c], "label": met.label})), two, horizontal=len(recs) > 8), notes
        return None, notes

    name = m["label"]
    if time and len({r[time["name"]] for r in recs}) > 1:
        if dims and dims[0]["name"] in DIMENSIONS or dims and len({r[dims[0]["name"]] for r in recs}) <= 25 and not dims[0]["name"].endswith("_id"):
            d = dims[0]["name"]
            size: dict = {}
            for r in recs:
                size[r[d]] = size.get(r[d], 0) + (r[m["name"]] or 0)
            keep = sorted(size, key=lambda s: -size[s])[:MAX_SERIES]
            if len(size) > len(keep):
                notes.append(f"The chart shows the {len(keep)} largest of {len(size)} groups. The table has all of them.")
            # Natural order keeps a group's colour the same from one chart to the next
            order = [v for v in (DIMENSIONS[d].values if d in DIMENSIONS else ()) if v in keep] or sorted(map(str, keep))
            data: dict = {}
            for r in recs:
                if r[d] in keep:
                    data.setdefault(r[time["name"]], {time["name"]: r[time["name"]]})[str(r[d])] = r[m["name"]]
            return _spec("line", f"{name} by {dims[0]['label'].lower()}{when}", list(data.values()), xa(time), ya(m), [{"key": str(s), "label": str(s)} for s in order]), notes
        same = [c for c in meas if c["unit"] == m["unit"]][:4]
        if want == "pie":
            notes.append("A pie chart cannot show change over time, so a line chart is used.")
        return _spec("bar" if want == "bar" else "line", f"{name}{when}" if len(same) == 1 else f"{', '.join(c['label'] for c in same)}{when}", recs, xa(time), ya(m, None if len(same) == 1 else _axis({**m, "label": "Value"})), [{"key": c["name"], "label": c["label"]} for c in same]), notes
    if not dims or len(recs) < 2:
        return None, notes
    d = dims[0]
    if len(dims) >= 2 and len({r[d["name"]] for r in recs}) <= 25 and len({r[dims[1]["name"]] for r in recs}) <= 15 and len(recs) > 4 and not d["name"].endswith("_id"):
        return _spec("heatmap", f"{name} by {d['label'].lower()} and {dims[1]['label'].lower()}{when}", recs, xa(dims[1]), {"key": d["name"], "label": d["label"], "unit": ""}, [{"key": m["name"], "label": name}], value_unit=m["unit"]), notes
    if len(meas) == 2 and meas[1]["unit"] != m["unit"] and len(recs) >= 8 and want != "bar" and it.kind == "metric" and not {m["unit"], meas[1]["unit"]} == {"USD", "count"} or want == "scatter" and len(meas) > 1:
        return _spec("scatter", f"{name} and {meas[1]['label'].lower()} by {d['label'].lower()}", recs, xa(m, _axis(m)), ya(meas[1]), [{"key": meas[1]["name"], "label": d["label"]}], label_key=d["name"]), notes
    if want == "pie":
        ok = (additive(m["name"], m["unit"]) or m["name"] in ("deposit_balance", "loan_outstanding")) and all((r[m["name"]] or 0) >= 0 for r in recs)
        if ok and 2 <= len(recs) <= 6:
            return _spec("pie", f"Share of {name.lower()} by {d['label'].lower()}{when}", recs, xa(d), ya(m), [{"key": m["name"], "label": name}]), notes
        notes.append("A pie chart needs two to six parts of one total, so a bar chart is used.")
    data = recs[:MAX_BARS]
    if len(recs) > MAX_BARS:
        notes.append(f"The chart shows the first {MAX_BARS} of {len(recs)} groups. The table has all of them.")
    ordered = d["name"] in ("age_band", "credit_band")
    same = [c for c in meas if c["unit"] == m["unit"]] if it.kind == "metric" and len(it.metrics) > 1 else [m]
    label = " and ".join(c["label"] if i == 0 else c["label"].lower() for i, c in enumerate(same))
    return _spec("bar", f"{label} by {d['label'].lower()}{when}", data, xa(d), ya(m, None if len(same) == 1 else _axis({**m, "label": "Value"})), [{"key": c["name"], "label": c["label"]} for c in same],
                 horizontal=not ordered and (len(data) > 6 or max(len(str(r[d["name"]])) for r in data) > 14)), notes
