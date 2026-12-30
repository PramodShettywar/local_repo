"""Dashboards, data science, charts and reports."""
import csv
import io
import json

import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader

from app.analytics import modules
from app.ds import models as ds
from app.reports.builder import query_report, to_csv
from app.viz.render import render_png as render
from tests.question_bank import churn

CHARTS = {"bar", "line", "pie", "histogram", "scatter", "heatmap"}


def check(p):
    json.dumps(p, allow_nan=False)
    for c in p["charts"]:
        assert c["type"] in CHARTS and c["title"] and c["data"] and c["series"]
        assert c["type"] in ("pie", "heatmap") or c["y"]["label"]
        for s in c["series"]:
            assert any(s["key"] in row for row in c["data"]), (c["title"], s)
    for t in p["tables"]:
        assert all(len(r) == len(t["columns"]) for r in t["rows"])


@pytest.mark.parametrize("name", modules.MODULES)
def test_module(name):
    p = modules.MODULES[name](12, None)
    check(p)
    assert p["charts"] or p["tables"]


@pytest.mark.parametrize("page", modules.PAGES)
@pytest.mark.parametrize("months,region", [(12, None), (3, "North"), (36, None), (1, "South")])
def test_page(page, months, region):
    check(modules.PAGES[page](months, region))


def test_dashboard_and_copilot_agree(make_copilot, raw):
    kpi = {k["label"]: k["value"] for k in modules.churn(12, None)["kpis"]}
    rate = next(v for k, v in kpi.items() if "churn rate" in k.lower())
    want = churn(raw.customers, pd.Timestamp("2025-12-01"), pd.Timestamp("2026-12-01"))
    assert rate == pytest.approx(want, abs=.01)
    assert make_copilot().say("What is the customer churn rate?")["rows"][0][0] == pytest.approx(rate, abs=.01)


def test_region_filter_changes_the_numbers():
    a, b = modules.deposits(12, None)["kpis"][0]["value"], [modules.deposits(12, r)["kpis"][0]["value"] for r in ("North", "South", "East", "West", "Central")]
    assert sum(b) == pytest.approx(a, abs=.1)


def test_churn_model_is_honest():
    m = ds.churn_model()["metrics"]
    assert .4 < m["roc_auc"] < .95 and 0 < m["base_rate"] < .3  # near-perfect scores would mean leakage
    assert m["train_rows"] > m["test_rows"] > 0


@pytest.mark.parametrize("series", ["deposit_balance", "transaction_volume", "card_spend", "loan_disbursements"])
def test_forecast(series):
    p = ds.forecast(series)
    check(p)
    assert np.isfinite(p["metrics"]["mape"]) and p["metrics"]["mape"] >= 0


def test_other_models():
    for fn in (ds.eda, ds.clusters, ds.anomalies):
        check(fn())
    a = ds.anomalies()["metrics"]
    assert a["precision"] > 10 * a["base_rate"]
    assert ds.clusters()["metrics"]["clusters"] >= 2


@pytest.mark.parametrize("q", ["Show monthly deposits by region", "Transaction volume by channel as a pie chart", "Distribution of credit scores", "Transaction volume by segment and channel",
                               "Average income and average credit score by branch", "Which branches have declining deposits?"])
def test_chart_spec_and_image(q, make_copilot):
    c = make_copilot().say(q)["chart"]
    assert c["title"] and c["type"] in CHARTS and len(c["series"]) <= 8
    assert render(c)[:4] == b"\x89PNG"


def test_pdf_report_holds_the_answer(make_copilot, tmp_path):
    p = make_copilot().say("Which loan categories have the highest default rates?")
    text = "\n".join(x.extract_text() for x in PdfReader(query_report(p, tmp_path)).pages)
    for part in ("Which loan categories have the highest default rates?", "SELECT", "Education", "Limitations", "Recommend"):
        assert part in text, part


def test_csv_is_safe_for_spreadsheets():
    rows = list(csv.reader(io.StringIO(to_csv(["a", "b"], [["=1+1", -5.5], ["@x", None], ["ok, fine", 3]]).lstrip("\ufeff"))))
    assert rows[1][0].startswith("'=") and rows[1][1] == "-5.5" and rows[2][0].startswith("'@") and rows[3][0] == "ok, fine"
