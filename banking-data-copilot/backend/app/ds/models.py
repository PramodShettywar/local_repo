"""Data science layer: exploration, clustering, churn prediction, forecasting and anomaly detection.
Every score returned here is computed on held-out data at run time; nothing is hardcoded."""
import warnings
from functools import lru_cache

import numpy as np
import pandas as pd
import shap
from sklearn.cluster import KMeans
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, precision_recall_fscore_support, roc_auc_score, silhouette_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from app.agents.analysis import plain
from app.agents.columns import fmt
from app.analytics.core import frame, table
from app.db.engine import read_df
from app.ds.features import FEATURES, _base, churned_within, snapshot, today

SEED = 42
UNITS = {"annual_income": "USD", "balance": "USD", "card_spend_per_month": "USD"}


def _bar(title, rows, ylabel, unit="", label="Value"):
    return dict(type="bar", title=title, data=rows, x={"key": "name", "label": "", "unit": ""}, y={"label": ylabel, "unit": unit}, series=[{"key": "value", "label": label}], horizontal=True)


@lru_cache
def eda() -> dict:
    """Profile of every core table, plus Spearman correlations between customer features."""
    prof = []
    for t, cols in {"customers": ["age", "annual_income", "credit_score", "satisfaction_score"], "accounts": ["balance"], "credit_cards": ["credit_limit", "current_balance"], "loans": ["principal_amount", "interest_rate", "outstanding_balance", "days_past_due"], "transactions": ["amount"]}.items():
        d = read_df(f"SELECT {', '.join(cols)} FROM {t}")
        for c in cols:
            s = d[c].astype(float)
            prof.append(dict(field=f"{t}.{c}", n=len(s), missing=float(s.isna().mean() * 100), mean=s.mean(), median=s.median(), std=s.std(), p5=s.quantile(.05), p95=s.quantile(.95), skew=s.skew()))
    f = snapshot(today())
    corr = f.corr(method="spearman")
    names = list(FEATURES)
    cells = [{"x": FEATURES[a], "y": FEATURES[b], "r": round(float(corr.loc[b, a]), 2)} for b in names for a in names]
    pairs = sorted(((abs(corr.loc[a, b]), a, b) for i, a in enumerate(names) for b in names[i + 1:]), reverse=True)[:3]
    heat = dict(type="heatmap", title="Correlation between customer features (Spearman)", data=cells, x={"key": "x", "label": "", "unit": ""}, y={"key": "y", "label": "", "unit": ""}, series=[{"key": "r", "label": "Correlation"}], value_unit="", diverging=True)
    num = ("mean", "median", "std", "p5", "p95", "skew")
    return plain({"charts": [heat], "tables": [table(pd.DataFrame(prof).round(2), {"field": ("Field", ""), "n": ("Rows", "count"), "missing": ("Missing", "%"), **{k: ({"p5": "5th percentile", "p95": "95th percentile", "std": "Std. deviation", "skew": "Skew"}.get(k, k.capitalize()), "number") for k in num}}, "Numeric fields")],
                  "findings": [f"{FEATURES[a]} and {FEATURES[b].lower()} are correlated at {corr.loc[a, b]:.2f}." for _, a, b in pairs] + ["Correlation shows that two measures move together. It does not show that one causes the other."]})


@lru_cache
def clusters() -> dict:
    """K-Means on scaled behaviour features; k is chosen by silhouette score."""
    f = snapshot(today())
    cols = ["annual_income", "balance", "card_spend_per_month", "txn_per_month", "n_products", "tenure_months", "age"]
    x = f[cols].copy()
    for c in ("annual_income", "balance", "card_spend_per_month"):
        x[c] = np.log1p(x[c])
    z = StandardScaler().fit_transform(x)
    fits = {k: KMeans(k, n_init=10, random_state=SEED).fit(z) for k in range(3, 8)}
    sil = {k: float(silhouette_score(z, m.labels_)) for k, m in fits.items()}
    k = max(sil, key=sil.get)
    order = pd.Series(fits[k].labels_).map(f.balance.groupby(fits[k].labels_).mean().rank(ascending=False).astype(int)).to_numpy()
    zs = pd.DataFrame(z, columns=cols, index=f.index).groupby(order).mean()
    names = {}
    for g, r in zs.iterrows():
        top = r.abs().sort_values(ascending=False).index[:2]
        names[g] = f"{g}. " + ", ".join(f"{'high' if r[c] > 0 else 'low'} {FEATURES[c].lower().replace(' per month', '')}" for c in top)
    prof = f[cols].groupby(order).mean()
    prof.insert(0, "customers", pd.Series(order).value_counts().sort_index())
    prof.insert(0, "cluster", pd.Series(names))
    cells = [{"x": FEATURES[c], "y": names[g], "z": round(float(zs.loc[g, c]), 2)} for g in zs.index for c in cols]
    return plain({"metrics": {"clusters": k, "silhouette": sil[k], "customers": len(f)},
                  "charts": [dict(type="heatmap", title="Cluster profile: distance from the average customer", data=cells, x={"key": "x", "label": "", "unit": ""}, y={"key": "y", "label": "", "unit": ""}, series=[{"key": "z", "label": "Standard deviations"}], value_unit="", diverging=True),
                             dict(type="line", title="Silhouette score by number of clusters", data=[{"k": str(a), "s": round(b, 3)} for a, b in sil.items()], x={"key": "k", "label": "Number of clusters", "unit": ""}, y={"label": "Silhouette score", "unit": ""}, series=[{"key": "s", "label": "Silhouette"}])],
                  "tables": [table(prof.round(1), {"cluster": ("Cluster", ""), "customers": ("Customers", "count"), **{c: (FEATURES[c], UNITS.get(c, "number")) for c in cols}}, "Average customer in each cluster")],
                  "findings": [f"{k} clusters give the best silhouette score, {sil[k]:.2f}. " + ("Values this low mean the groups overlap, so treat them as a guide rather than fixed types." if sil[k] < .35 else "The groups are reasonably distinct.")]})


@lru_cache
def churn_model() -> dict:
    """Predict who leaves in the next six months.

    Out-of-time design: models learn from earlier snapshots, are picked on a later one, and are scored once
    on a final period none of them has seen.
    """
    H, now = 6, today()
    test_at, val_at = now - pd.offsets.MonthEnd(H), now - pd.offsets.MonthEnd(2 * H)
    train_at = [val_at - pd.offsets.MonthEnd(H + 2 * i) for i in range(4)]

    def data(dates):
        xs = [snapshot(d) for d in dates]
        return pd.concat(xs), pd.concat([churned_within(x.index, d, H) for x, d in zip(xs, dates)]).to_numpy()

    (xt, yt), (xv, yv), (xe, ye) = data(train_at), data([val_at]), data([test_at])
    cand = {"Logistic regression": lambda: make_pipeline(StandardScaler(), LogisticRegression(alpha=2.0, max_iter=1000)),
            "Random forest": lambda: RandomForestClassifier(400, min_samples_leaf=15, max_features=.5, n_jobs=-1, random_state=SEED)}
    val = {n: float(average_precision_score(yv, mk().fit(xt, yt).predict_proba(xv)[:, 1])) for n, mk in cand.items()}
    best = max(val, key=val.get)
    model = cand[best]().fit(pd.concat([xt, xv]), np.concatenate([yt, yv]))
    p = model.predict_proba(xe)[:, 1]
    top = np.argsort(-p)[: len(p) // 10]
    base = float(ye.mean())
    metrics = dict(model=best, roc_auc=float(roc_auc_score(ye, p)), pr_auc=float(average_precision_score(ye, p)), base_rate=base, brier=float(brier_score_loss(ye, p)), brier_baseline=base * (1 - base),
                   precision_top_decile=float(ye[top].mean()), recall_top_decile=float(ye[top].sum() / ye.sum()), lift_top_decile=float(ye[top].mean() / base), train_rows=len(xt) + len(xv), test_rows=len(xe), test_churners=int(ye.sum()),
                   validation_pr_auc=val, test_period=f"{test_at + pd.Timedelta(days=1):%b %Y} to {now:%b %Y}")

    # Score today's customers, and explain each score with SHAP
    cur = snapshot(now)
    pc = model.predict_proba(cur)[:, 1]
    if best == "Random forest":
        sv = shap.TreeExplainer(model).shap_values(cur, check_additivity=False)
        sv = sv[1] if isinstance(sv, list) else sv[..., 1] if sv.ndim == 3 else sv
    else:
        sc, lr = model[0], model[1]
        sv = shap.LinearExplainer(lr, shap.maskers.Independent(sc.transform(pd.concat([xt, xv])), max_samples=1000)).shap_values(sc.transform(cur))
    imp = pd.Series(np.abs(sv).mean(0), index=cur.columns).sort_values(ascending=False)
    perm = permutation_importance(model, xe, ye, scoring="roc_auc", n_repeats=10, random_state=SEED, n_jobs=1)
    pi = pd.Series(perm.importances_mean, index=xe.columns).sort_values(ascending=False)
    rows = []
    for i in np.argsort(-pc)[:15]:
        push = np.argsort(-sv[i])[:3]
        rows.append(dict(customer_id=int(cur.index[i]), segment=_segment()[cur.index[i]], risk=round(float(pc[i]) * 100, 1), reasons="; ".join(f"{FEATURES[cur.columns[j]].lower()}: {fmt(round(cur.iloc[i, j], 2), UNITS.get(cur.columns[j], ''))}" for j in push if sv[i][j] > 0)))
    order = pd.qcut(pd.Series(p).rank(method="first"), 10, labels=False)
    dec = pd.Series(ye).groupby(9 - order).mean() * 100
    return plain({"metrics": metrics, "charts": [_bar("What drives predicted churn (mean absolute SHAP value)", [{"name": FEATURES[a], "value": round(float(b), 4)} for a, b in imp.head(10).items()], "Mean absolute SHAP value"),
                                                 _bar("Loss of ROC AUC when a feature is shuffled", [{"name": FEATURES[a], "value": round(float(b), 4)} for a, b in pi.head(10).items()], "Drop in ROC AUC on test data"),
                                                 dict(type="bar", title="Actual churn by predicted risk group, test period", data=[{"g": "Highest 10%" if i == 0 else "Lowest 10%" if i == 9 else str(i + 1), "v": round(float(v), 1)} for i, v in dec.items()], x={"key": "g", "label": "Customers sorted by predicted risk, in tenths", "unit": ""}, y={"label": "Customers who left (%)", "unit": "%"}, series=[{"key": "v", "label": "Churned"}])],
                  "tables": [table(pd.DataFrame(rows), {"customer_id": ("Customer ID", ""), "segment": ("Segment", ""), "risk": ("Risk of leaving in 6 months", "%"), "reasons": ("Main reasons for the score", "")}, "Customers most likely to leave")],
                  "findings": [f"On customers from {metrics['test_period']}, which the model had not seen, ROC AUC is {metrics['roc_auc']:.2f} (0.5 is guessing).", f"The 10% of customers rated riskiest left {metrics['lift_top_decile']:.1f} times as often as average.",
                               "SHAP values show what moved the model's score. They do not prove what made a customer leave."]})


@lru_cache
def _segment() -> dict:
    return _base()[0].set_index("customer_id").segment.to_dict()


SERIES = {"deposit_balance": ("Deposit balance", "USD"), "transaction_volume": ("Transaction volume", "USD"), "card_spend": ("Credit card spend", "USD"), "loan_disbursements": ("Loan disbursements", "USD")}


def _naive(y, h):
    return np.repeat(y[-1], h).astype(float)


def _seasonal(y, h):
    """Same month last year, scaled by the growth of the last 12 months over the 12 before."""
    g = y[-12:].sum() / y[-24:-12].sum() if len(y) >= 24 else 1.0
    return np.array([y[len(y) - 12 + i % 12] * g for i in range(h)])


def _hw(y, h, seasonal):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="add" if seasonal else None, seasonal_periods=12 if seasonal else None, initialization_method="estimated").fit()
    return np.asarray(m.forecast(h))


METHODS = {"Last value": _naive, "Seasonal with growth": _seasonal, "Damped trend": lambda y, h: _hw(y, h, False), "Holt-Winters seasonal": lambda y, h: _hw(y, h, True)}


@lru_cache
def forecast(series: str = "deposit_balance", horizon: int = 6) -> dict:
    """Pick a method by rolling-origin backtest, then forecast with a range taken from backtest errors."""
    label, unit = SERIES[series]
    d = frame(series, months=36, grain="month")
    y, period = d[series].to_numpy(float), d.period.tolist()
    errs = {m: [] for m in METHODS}
    for cut in range(len(y) - horizon - 5, len(y) - horizon + 1):  # six origins, all scored on later months
        for m, fn in METHODS.items():
            errs[m].append(fn(y[:cut], horizon) / y[cut:cut + horizon] - 1)
    mape = {m: float(np.mean(np.abs(e)) * 100) for m, e in errs.items()}
    best = min(mape, key=mape.get)
    f = METHODS[best](y, horizon)
    e = np.array(errs[best])
    spread = np.maximum.accumulate(np.sqrt((e ** 2).mean(0))) * 1.96
    last = pd.Period(period[-1], "M")
    data = [{"period": a, "actual": float(b)} for a, b in zip(period, y)]
    data[-1]["forecast"] = float(y[-1])
    data += [{"period": str(last + i + 1), "forecast": round(float(v), 2), "low": round(float(v * (1 - s)), 2), "high": round(float(v * (1 + s)), 2)} for i, (v, s) in enumerate(zip(f, spread))]
    chart = dict(type="line", title=f"{label}: history and {horizon}-month forecast", data=data, x={"key": "period", "label": "Month", "unit": ""}, y={"label": f"{label} ({unit})", "unit": unit}, series=[{"key": "actual", "label": "Actual"}, {"key": "forecast", "label": "Forecast"}], band={"low": "low", "high": "high", "label": "Approximate 95% range"})
    mt = pd.DataFrame([{"method": m, "mape": round(v, 2), "chosen": "Yes" if m == best else ""} for m, v in sorted(mape.items(), key=lambda t: t[1])])
    return plain({"metrics": {"method": best, "mape": mape[best], "mape_last_value": mape["Last value"], "horizon": horizon, "origins": 6}, "charts": [chart], "tables": [table(mt, {"method": ("Method", ""), "mape": ("Average error (MAPE)", "%"), "chosen": ("Chosen", "")}, "Backtest of forecasting methods")],
                  "findings": [f"{best} had the lowest average error over six backtests: {mape[best]:.1f}%" + ("." if best != "Last value" else ". No trend or seasonal method beat simply repeating the latest month.") + (f" Repeating the last value gave {mape['Last value']:.1f}%." if best != "Last value" else ""), f"{label} forecast for {last + horizon}: {fmt(f[-1], unit)}, with a range of {fmt(data[-1]['low'], unit)} to {fmt(data[-1]['high'], unit)}.",
                               "The range comes from six overlapping backtests, so it is approximate. The method was picked on the same backtests, so its error is slightly flattering."]})


@lru_cache
def anomalies() -> dict:
    """Isolation Forest on card purchases, scored against the anomalies planted in the synthetic data."""
    d = read_df("SELECT transaction_id, card_id, customer_id, transaction_date, category, channel, amount FROM transactions WHERE card_id IS NOT NULL AND status = 'Completed'")
    ts = pd.to_datetime(d.transaction_date)
    g = d.groupby("card_id").amount
    med = g.transform("median")
    x = pd.DataFrame({"ratio": np.log(d.amount / med), "z": ((d.amount - g.transform("mean")) / g.transform("std").fillna(1).clip(lower=1)).clip(-5, 40), "night": (ts.dt.hour < 5).astype(float),
                      "same_day": d.groupby(["card_id", ts.dt.date]).amount.transform("size").clip(upper=12), "category_ratio": np.log(d.amount / d.groupby("category").amount.transform("median"))})
    m = IsolationForest(n_estimators=200, max_samples=4096, random_state=SEED, n_jobs=-1).fit(x)
    score = -m.score_samples(x)
    truth = d.transaction_id.isin(read_df("SELECT transaction_id FROM anomaly_labels").transaction_id).to_numpy()
    rate = 0.002  # share flagged for review: a capacity choice, not tuned on the labels
    flag = score >= np.quantile(score, 1 - rate)
    pr, rc, f1, _ = precision_recall_fscore_support(truth, flag, average="binary", zero_division=0)
    top = d.assign(score=score.round(3), typical=med, night=np.where(x.night > 0, "Yes", "No"), when=ts.dt.strftime("%Y-%m-%d %H:%M"))[flag].nlargest(25, "score")
    pts = d.assign(typical=med)[flag].nlargest(150, "amount")
    return plain({"metrics": dict(scored=len(d), flagged=int(flag.sum()), planted=int(truth.sum()), precision=float(pr), recall=float(rc), f1=float(f1), pr_auc=float(average_precision_score(truth, score)), base_rate=float(truth.mean())),
                  "charts": [dict(type="scatter", title="Flagged purchases against each card's typical purchase", data=pts[["typical", "amount", "transaction_id"]].to_dict("records"), x={"key": "typical", "label": "Card's median purchase (USD)", "unit": "USD"}, y={"label": "Purchase amount (USD)", "unit": "USD"}, series=[{"key": "amount", "label": "Flagged purchase"}], label_key="transaction_id")],
                  "tables": [table(top, {"transaction_id": ("Transaction", ""), "customer_id": ("Customer ID", ""), "when": ("Time", ""), "category": ("Category", ""), "channel": ("Channel", ""), "amount": ("Amount", "USD"), "typical": ("Card's median", "USD"), "night": ("Night", ""), "score": ("Anomaly score", "number")}, "Highest anomaly scores")],
                  "findings": [f"Of {int(flag.sum())} purchases flagged, {pr:.0%} are anomalies that were planted in the synthetic data. The model found {rc:.0%} of all planted ones.", "Real fraud is more varied than planted anomalies, so expect weaker results on real data."]})


def clear():
    for f in (_base, eda, clusters, churn_model, _segment, forecast, anomalies):
        f.cache_clear()
