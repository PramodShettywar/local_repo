"""Data analysis agent logic. Pure calculation on the returned rows; no LLM involved.

Every finding is typed: "observed" (read straight from the data), "estimate" (statistical inference)
or "hypothesis" (a possible explanation that the data does not prove).
"""
from datetime import date, timedelta

import numpy as np
import pandas as pd
from scipy import stats

from app.agents.columns import fmt
from app.sql.intent import Intent
from app.sql.semantic import METRICS

MONTH = dict(zip([f"{i:02d}" for i in range(1, 13)], "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()))


def obs(t):
    return {"type": "observed", "text": t}


def est(t):
    return {"type": "estimate", "text": t}


def plain(v):
    """Turn numpy values into plain Python so results can be stored as JSON and in the checkpoint."""
    if isinstance(v, dict):
        return {str(k): plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, np.generic):
        v = v.item()
    return None if isinstance(v, float) and not np.isfinite(v) else v


def pval(p: float) -> str:
    return "p < 0.001" if p < .001 else f"p = {p:.3f}"


def plural(label: str) -> str:
    w = label.lower()
    return w + "es" if w.endswith(("ch", "s")) else w[:-1] + "ies" if w.endswith("y") else w + "s"


def wilson(rate_pct: float, n: int, z=1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion, in percent."""
    p = rate_pct / 100
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, (c - h) * 100), min(100.0, (c + h) * 100)


def additive(name: str, unit: str) -> bool:
    if name in METRICS:
        return METRICS[name].additive and not METRICS[name].stock
    return unit in ("USD", "count") and not any(w in name for w in ("avg", "average", "mean", "median", "per_", "min", "max", "limit", "lifetime"))


def summarise(df: pd.DataFrame, cols: list[dict]) -> list[dict]:
    out = []
    for c in cols:
        if c["kind"] != "measure":
            continue
        s = pd.to_numeric(df[c["name"]], errors="coerce").dropna()
        if s.empty:
            continue
        row = dict(column=c["name"], label=c["label"], unit=c["unit"], count=int(s.size), mean=float(s.mean()), median=float(s.median()), min=float(s.min()), max=float(s.max()),
                   std=float(s.std(ddof=1)) if s.size > 1 else None, total=float(s.sum()) if additive(c["name"], c["unit"]) else None)
        out.append(row)
    return out


def outliers(s: pd.Series) -> pd.Series:
    """Robust z-score above 3.5 (median absolute deviation)."""
    med = s.median()
    mad = (s - med).abs().median()
    if len(s) < 6 or mad == 0:
        return s[[False] * len(s)]
    return s[(0.6745 * (s - med) / mad).abs() > 3.5]


def trend(y: np.ndarray) -> dict | None:
    if len(y) < 6 or np.allclose(y, y[0]):
        return None
    r = stats.linregress(np.arange(len(y)), y)
    return dict(slope=float(r.slope), p_value=float(r.pvalue), r_squared=float(r.rvalue ** 2), significant=bool(r.pvalue < 0.05))


def analyse(columns: list[str], rows: list[list], cols: list[dict], it: Intent, as_of: date | None = None) -> dict:
    return plain(_analyse(columns, rows, cols, it, as_of))


def partial_periods(labels, it: Intent, as_of: date | None) -> list[str]:
    """Quarters and years that the data or the date filter covers only in part, so their totals cannot be compared."""
    ends = [e for e in (it.end, as_of + timedelta(days=1) if as_of else None) if e]
    if it.grain not in ("quarter", "year") or not ends:
        return []
    out = []
    for x in map(str, labels):
        p = pd.Period(x.replace("-", ""), freq="Q" if it.grain == "quarter" else "Y")
        if (it.start and p.start_time.date() < it.start) or p.end_time.date() >= min(ends):
            out.append(x)
    return out


def _analyse(columns: list[str], rows: list[list], cols: list[dict], it: Intent, as_of: date | None) -> dict:
    df = pd.DataFrame(rows, columns=columns)
    out = {"summary": summarise(df, cols), "findings": [], "facts": {}}
    if df.empty:
        out["findings"].append(obs("The query returned no rows, so there is nothing to analyse."))
        return out
    F, facts = out["findings"], out["facts"]
    time = next((c for c in cols if c["kind"] == "time"), None)
    dims = [c for c in cols if c["kind"] == "dimension"]
    meas = [c for c in cols if c["kind"] == "measure" and c["name"] != "sample_size"]
    if not meas or all(df[c["name"]].isna().all() for c in meas):
        F.append(obs(f"The query returned {len(df)} rows." if not meas else "No records match these conditions."))
        return out
    m = meas[0]
    k, u, lab = m["name"], m["unit"], m["label"]

    if it.kind == "drivers":
        _drivers(df, it, F, facts)
    elif it.kind == "compare":
        _compare(df, it, dims, F, facts)
    elif it.kind == "anomaly":
        n = df["reason"].value_counts()
        F.append(obs(f"{len(df)} card purchases were flagged" + (" (the list is capped, so there may be more)" if len(df) >= (it.limit or 200) else "") + ": " + ", ".join(f"{v} {a.lower()}" for a, v in n.items()) + "."))
        t = df.iloc[0]
        F.append(obs(f"The most extreme is transaction {t.transaction_id}: {fmt(t.amount, 'USD')} in {t.category}, {t.times_average:.0f} times that card's average."))
        rep = df.customer_id.value_counts()
        if rep.iloc[0] > 2:
            F.append(obs(f"Customer {rep.index[0]} accounts for {rep.iloc[0]} of the flagged purchases."))
        F.append(est("The flag means more than four standard deviations above the card's own average, or a purchase between midnight and 5:00. It is a screening rule, not proof of fraud."))
        facts["flagged"] = len(df)
    elif it.kind == "distribution":
        w = float(df.bin_start.diff().dropna().mode().iloc[0]) if len(df) > 1 else 0
        total, top = df.frequency.sum(), df.loc[df.frequency.idxmax()]
        cum = df.frequency.cumsum() / total
        md = df.bin_start[(cum >= .5).idxmax()]
        unit = cols[0]["unit"]
        F.append(obs(f"{total:,} records. The most common range starts at {fmt(top.bin_start, unit)} ({top.frequency / total:.0%} of records)."))
        F.append(obs(f"The median falls between {fmt(md, unit)} and {fmt(md + w, unit)}."))
        skew = (np.average(df.bin_start, weights=df.frequency) + w / 2) - (md + w / 2)
        facts["skew"] = "right" if skew > w * .5 else "left" if skew < -w * .5 else "none"
        if facts["skew"] != "none":
            F.append(est(f"The distribution leans {'towards high values, so the average overstates a typical case' if skew > 0 else 'towards low values, so the average understates a typical case'}."))
    elif time and len(df) > 1:
        part = partial_periods(df[time["name"]].unique(), it, as_of) if m["name"] in METRICS and not METRICS[m["name"]].stock else []
        full = df[~df[time["name"]].astype(str).isin(part)]
        if part and full[time["name"]].nunique() < 2:
            part, full = [], df
        _series(full, time, dims, m, F, facts)
        if part:
            F.append(obs(f"{' and '.join(part)} {'is' if len(part) == 1 else 'are'} incomplete, so {'it is' if len(part) == 1 else 'they are'} shown but left out of the comparison."))
    elif len(df) == 1 and not dims:
        for c in meas:
            F.append(obs(f"{c['label']}: {fmt(df[c['name']].iloc[0], c['unit'])}" + (f" ({it.time_label})." if it.time_label else ".")))
    elif dims:
        _ranking(df, dims, m, F, facts, it)
        if len(meas) > 1 and len(df) >= 8 and it.kind == "metric":
            a, b = df[k].astype(float), df[meas[1]["name"]].astype(float)
            if a.std() and b.std():
                r, p = stats.pearsonr(a, b)
                facts["correlation"] = float(r)
                F.append(est(f"{lab} and {meas[1]['label'].lower()} have a correlation of {r:.2f} across {len(df)} groups ({pval(p)}), {'which is unlikely to be chance' if p < .05 else 'which could be chance'}."))
    facts.update(metric=k, unit=u, label=lab)
    return out


def _ranking(df, dims, m, F, facts, it):
    k, u, lab = m["name"], m["unit"], m["label"]
    name = df[[d["name"] for d in dims if d["name"] != "product_category"]].astype(str).agg(", ".join, axis=1)
    v = df[k].astype(float)
    hi, lo = v.idxmax(), v.idxmin()
    facts.update(top=name[hi], top_value=float(v[hi]), bottom=name[lo], bottom_value=float(v[lo]))
    if len(df) == 1:
        F.append(obs(f"{name[hi]}: {lab.lower()} is {fmt(v[hi], u)}."))
        return
    if it.limit and len(df) >= it.limit:  # a cut-off list says nothing about the groups that were left out
        a, b, w = (lo, hi, "lowest") if it.order == "asc" else (hi, lo, "highest")
        F.append(obs(f"{name[a]} has the {w} {lab.lower()} at {fmt(v[a], u)}. The last of the {len(df)} shown is {name[b]} at {fmt(v[b], u)}."))
    else:
        F.append(obs(f"{name[hi]} has the highest {lab.lower()} at {fmt(v[hi], u)}; {name[lo]} has the lowest at {fmt(v[lo], u)}."))
    if additive(k, u) or k in ("deposit_balance", "loan_outstanding", "contribution_margin"):
        if (v >= 0).all() and v.sum() > 0:
            facts["top_share"] = float(v[hi] / v.sum())
            F.append(obs(f"{name[hi]} makes up {v[hi] / v.sum():.0%} of the total shown ({fmt(v.sum(), u)})."))
    if "sample_size" in df:
        n = df.sample_size.astype(float)
        if n[hi] > 0 and n[lo] > 0:
            a, b = wilson(v[hi], n[hi])
            F.append(est(f"With {n[hi]:,.0f} records, the 95% range for {name[hi]} is {a:.1f}% to {b:.1f}%."))
            x = np.array([[v[hi] * n[hi] / 100, n[hi] * (1 - v[hi] / 100)], [v[lo] * n[lo] / 100, n[lo] * (1 - v[lo] / 100)]]).round()
            p = stats.fisher_exact(x)[1]
            facts["gap_significant"] = bool(p < .05)
            F.append(est(f"The gap between {name[hi]} and {name[lo]} is {'unlikely to be chance' if p < .05 else 'small enough to be chance'} (Fisher exact test, {pval(p)})."))
        small = name[n < 30].tolist()
        if small:
            F.append(est(f"Fewer than 30 records sit behind {', '.join(small[:4])}{' and others' if len(small) > 4 else ''}, so read those rates with care."))
    odd = outliers(v)
    if len(odd) and len(df) >= 6:
        F.append(est(f"{', '.join(name[i] for i in odd.index[:3])} stand{'s' if len(odd) == 1 else ''} well apart from the rest of the group."))


def _series(df, time, dims, m, F, facts):
    k, u, lab, t = m["name"], m["unit"], m["label"], time["name"]
    if dims:
        d = dims[0]["name"]
        piv = df.pivot_table(index=t, columns=d, values=k, aggfunc="sum" if additive(k, u) else "mean")
        ch = ((piv.iloc[-1] - piv.iloc[0])).dropna()
        if len(ch):
            cu = "pp" if u == "%" else u
            F.append(obs(f"From {piv.index[0]} to {piv.index[-1]}, {ch.idxmax()} {'rose the most' if ch.max() > 0 else 'fell the least'} ({fmt(ch.max(), cu)}) and {ch.idxmin()} {'fell the most' if ch.min() < 0 else 'rose the least'} ({fmt(ch.min(), cu)})."))
        avg = piv.mean()
        F.append(obs(f"{avg.idxmax()} has the highest average {lab.lower()} per period ({fmt(avg.max(), u)})."))
        facts.update(top=str(avg.idxmax()), bottom=str(avg.idxmin()))
        return
    s = df.set_index(t)[k].astype(float).dropna()
    if len(s) < 2:
        return
    first, last = s.iloc[0], s.iloc[-1]
    diff = last - first
    pct = f" ({diff / first:+.1%})" if first > 0 and last >= 0 and u != "%" else ""
    facts.update(first=float(first), last=float(last), change=float(diff))
    F.append(obs(f"{lab} went from {fmt(first, u)} in {s.index[0]} to {fmt(last, u)} in {s.index[-1]}, a change of {fmt(diff, 'pp' if u == '%' else u)}{pct}."))
    F.append(obs(f"The peak was {fmt(s.max(), u)} in {s.idxmax()} and the low was {fmt(s.min(), u)} in {s.idxmin()}."))
    tr = trend(s.to_numpy())
    if tr:
        facts["trend"] = tr
        d = "upward" if tr["slope"] > 0 else "downward"
        F.append(est(f"A straight-line fit shows {'a clear ' + d if tr['significant'] else 'no clear'} trend" + (f" of about {fmt(abs(tr['slope']), 'pp' if u == '%' else u)} per period" if tr["significant"] else "") + f" ({pval(tr['p_value'])}, R² = {tr['r_squared']:.2f})."))
    odd = outliers(s)
    if len(odd):
        F.append(est(f"Unusual periods: {', '.join(map(str, odd.index[:4]))}."))


def _compare(df, it, dims, F, facts):
    key = it.metrics[0]
    met = METRICS[key]
    u, cu = met.unit, "pp" if met.unit == "%" else met.unit
    p, c = df[f"previous_{key}"].astype(float), df[f"current_{key}"].astype(float)
    ref = "the previous year" if it.baseline == "previous_year" else "the previous period"
    if met.additive and len(df):
        P, C = p.sum(), c.sum()
        grouped = "month_of_year" in df or "quarter_of_year" in df
        if not (it.direction and dims) and not (grouped and met.stock):
            facts.update(previous=P, current=C, change=C - P)
            F.append(obs(f"{met.label}: {fmt(C, u)} in the current period against {fmt(P, u)} in {ref}" + (f", {'up' if C >= P else 'down'} {abs(C - P) / P:.1%}." if P else ".")))
    elif len(df) == 1:
        facts.update(previous=p[0], current=c[0], change=c[0] - p[0])
        F.append(obs(f"{met.label}: {fmt(c[0], u)} against {fmt(p[0], u)} in {ref}, a change of {fmt(c[0] - p[0], cu)}."))
    if len(df) < 2:
        return
    if dims:
        name = df[dims[0]["name"]].astype(str)
    else:
        col = df.columns[0]
        name = df[col].astype(str).map(lambda x: MONTH.get(x, f"Q{x}"))
    ch = c - p
    up, dn = ch.idxmax(), ch.idxmin()
    if it.direction == "decline":
        F.append(obs(f"{len(df)} {plural(dims[0]['label']) if len(df) > 1 else dims[0]['label'].lower()} declined, losing {fmt(abs(ch.sum()), cu)} in total. {name[dn]} lost the most: {fmt(abs(ch[dn]), cu)}" + (f" ({ch[dn] / p[dn]:+.1%})." if p[dn] and u != '%' else ".")))
        facts.update(top=name[dn], n_decline=len(df))
        if met.additive and len(df) > 3:
            top3 = ch.nsmallest(3)
            facts["top3_share"] = float(top3.sum() / ch.sum())
            F.append(obs(f"{', '.join(name[i] for i in top3.index)} account for {top3.sum() / ch.sum():.0%} of that loss."))
    else:
        F.append(obs(f"The largest increase is {name[up]} ({fmt(ch[up], cu)}); the {'largest decrease' if ch[dn] < 0 else 'smallest increase'} is {name[dn]} ({fmt(ch[dn], cu)})."))
        facts.update(top=name[up], bottom=name[dn])
        n_up = int((ch > 0).sum())
        F.append(obs(f"{n_up} of {len(df)} {plural(dims[0]['label']) if dims else 'periods'} are above {ref}."))
        if not dims and len(df) >= 6:
            w = stats.wilcoxon(c, p)
            F.append(est(f"A paired test across periods suggests the difference is {'unlikely to be chance' if w.pvalue < .05 else 'within normal variation'} (Wilcoxon, {pval(w.pvalue)})."))


def _drivers(df, it, F, facts):
    key = it.metrics[0]
    met = METRICS[key]
    one = df[df.dimension == df.dimension.iloc[0]]
    P, C = one[f"previous_{key}"].sum(), one[f"current_{key}"].sum()
    total = C - P
    facts.update(previous=float(P), current=float(C), change=float(total))
    word = "fell" if total < 0 else "rose"
    F.append(obs(f"{met.label} {word} from {fmt(P, met.unit)} to {fmt(C, met.unit)}, a change of {fmt(total, met.unit)}" + (f" ({total / P:+.1%})." if P else ".")))
    if it.direction and (it.direction == "decline") != (total < 0):
        facts["premise_false"] = True
        F.append(obs(f"The question assumes a {it.direction}, but the total {word} over this period."))
    # A dimension explains the move when a small part of the book carries a large part of the change
    best, best_gap, parts = None, 0, []
    for d, g in df.groupby("dimension", sort=False):
        moved = g[np.sign(g.change) == np.sign(total)]
        if moved.empty or not total:
            continue
        top = moved.loc[moved.change.abs().idxmax()]
        share, size = top.change / total, top[f"previous_{key}"] / P if P else 0
        parts.append(dict(dimension=d, value=top["value"], share=float(share), size=float(size), change=float(top.change)))
        k3 = moved.reindex(moved.change.abs().sort_values(ascending=False).index).head(3)
        gap = k3.change.sum() / total - k3[f"previous_{key}"].sum() / P if P else 0
        if gap > best_gap:
            best, best_gap = d, gap
    for x in sorted(parts, key=lambda x: x["size"] - x["share"])[:4]:
        F.append(obs(f"{x['dimension']}: {x['value']} contributed {fmt(x['change'], met.unit)}, equal to {x['share']:.0%} of the net change while holding {x['size']:.0%} of the starting balance."))
    if any(x["share"] > 1 for x in parts):
        F.append(obs("Shares above 100% mean that other groups moved the opposite way and offset part of the change."))
    facts.update(parts=parts, focus=best or (parts[0]["dimension"] if parts else None))
