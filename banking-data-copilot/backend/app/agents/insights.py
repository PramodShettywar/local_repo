"""Business insight agent logic: a deterministic narrative, plus an optional LLM rewrite that must
only use numbers present in the results."""
import json
import re

from pydantic import BaseModel, Field

from app.agents.columns import fmt
from app.sql.intent import Intent
from app.sql.semantic import ASSUMPTIONS, METRICS


class Narrative(BaseModel):
    """Structured output requested from the LLM."""
    headline: str = Field(description="One or two sentences that answer the question directly.")
    hypotheses: list[str] = Field(description="Up to three possible business drivers, phrased as possibilities.")
    recommendations: list[str] = Field(description="Up to three specific next steps supported by the evidence.")


SYSTEM = """You are a banking analyst writing for branch, product and risk managers.
Use only the figures supplied. Never invent or extrapolate a number. Keep observed facts apart from possible causes: a cause is a
hypothesis unless the figures prove it. If the result is empty or the sample is small, say so. Write plain, short sentences."""


def headline(it: Intent, analysis: dict) -> str:
    f = analysis["findings"]
    if not f:
        return "The query ran, but there is nothing to summarise."
    if it.kind == "drivers" and len(f) > 1:
        return f[0]["text"] + " " + f[1]["text"]
    if it.kind == "metric" and not it.dimensions and not it.grain:
        return " ".join(x["text"] for x in f[: len(it.metrics)])
    return f[0]["text"]


def narrative(it: Intent, analysis: dict) -> Narrative:
    """Rules keyed on the metric and on what the analysis actually found."""
    x, hyp, rec = analysis["facts"], [], []
    key = it.metrics[0] if it.metrics else ""
    dom = METRICS[key].domain if key in METRICS else ""
    top = x.get("top")
    falling = it.direction == "decline" and not x.get("premise_false") or (x.get("change") or 0) < 0
    if not x:
        return Narrative(headline=headline(it, analysis), hypotheses=[], recommendations=[])

    if it.kind == "drivers":
        parts = sorted(x.get("parts", []), key=lambda p: p["size"] - p["share"])
        if parts and falling:
            a = parts[0]
            hyp.append(f"The fall is concentrated in {a['value']}, so a local or product-specific cause is more likely than a bank-wide one.")
            hyp.append("Customers may be moving balances to better-paying alternatives. The data has no competitor rates, so this cannot be confirmed here.")
            rec.append(f"Start with {a['value']}: list the accounts with the largest outflows and contact their owners.")
            if len(parts) > 1:
                rec.append(f"Check whether {parts[1]['value']} ({parts[1]['dimension'].lower()}) lost the same customers, to avoid treating one problem as two.")
        elif parts:
            rec.append(f"Growth comes mainly from {parts[0]['value']}. Check whether it is spread over many customers or a few large ones.")
    elif it.kind == "anomaly" and x.get("flagged"):
        hyp.append("Large night-time purchases can indicate card misuse, but travel and one-off purchases produce the same pattern.")
        rec += ["Review the purchases flagged as large amounts at night first, as they meet both conditions.", "Confirm with the cardholders before blocking any card."]
    elif it.kind == "profitability":
        hyp.append("The ranking depends on assumed funding, loss and servicing rates, so a different cost allocation could change it.")
        if top and "clv" in it.metrics:
            rec.append(f"Use lifetime value to cap how much is spent on retaining a customer; {top} supports the highest spend.")
        elif top:
            rec.append(f"Protect {top} first: it earns the most in total. Compare margin per customer before setting acquisition targets.")
    elif it.kind == "adoption":
        if x.get("bottom"):
            rec.append(f"{x['bottom']} has the lowest figure. Check eligibility before treating it as a cross-sell gap.")
    elif it.kind == "distribution":
        if x.get("skew") == "right":
            rec.append("Use the median rather than the average when describing a typical case.")
    elif dom == "deposits" and falling and top:
        hyp += ["Branch-specific causes, such as local competition or service changes, would fit a loss this concentrated.", "Rate-sensitive customers may be moving term and savings balances."]
        rec += [f"Review {top} first and call its largest depositors.", "Ask the copilot “What factors are driving the decline in deposits?” to see the split by segment and account type."]
    elif dom == "loans" and key in ("default_rate", "delinquency_rate", "default_count") and top and it.dimensions:
        if x.get("gap_significant") is False:
            rec.append("The gap between groups could be chance. Collect more data before changing credit policy.")
        else:
            hyp.append(f"Weaker borrower profiles in {top} could explain the difference. Splitting by credit score band would test this.")
            rec.append(f"Review approval limits and pricing for {top}, and check the split by credit score band.")
    elif key in ("churn_rate", "churned_customers") and top:
        if x.get("gap_significant") is False:
            rec.append("The gap between groups could be chance, so avoid targeting one group on this evidence alone.")
        else:
            hyp.append(f"Low satisfaction or few products per customer could be behind churn in {top}. The churn model on the Data science page tests these factors.")
            rec.append(f"Pilot a retention offer in {top} and measure it against a control group.")
    elif dom == "cards" and top and it.dimensions:
        rec.append(f"{top} leads. Compare spend per card before shifting rewards budget, since group sizes differ.")
    elif x.get("trend", {}).get("significant"):
        rec.append(f"The trend is {'upward' if x['trend']['slope'] > 0 else 'downward'} and steady. The Data science page has a forecast with an error estimate.")
    elif it.kind == "compare" and x.get("change"):
        rec.append("Split the change by region or segment to see where it comes from.")
    return Narrative(headline=headline(it, analysis), hypotheses=hyp[:3], recommendations=rec[:3])


def limitations(it: Intent, truncated: bool, as_of) -> list[str]:
    out = [f"The figures come from a synthetic bank, not real customers. Data ends on {as_of:%d %b %Y}."]
    if it.kind == "sql" and "ref_" in (it.raw_sql or ""):
        out = ["The ref_ tables hold real public research data that is not linked to the synthetic bank."]
    if it.time_assumed:
        out.append(f"The question gave no period, so {it.time_label} was used.")
    if it.kind == "profitability":
        a = ASSUMPTIONS
        out.append(f"Assumed, not observed: {a['funds_transfer_rate']:g}% funding rate, {a['interchange_rate']:g}% interchange, {a['revolving_share']:g}% of card balances revolving, "
                   f"{a['loss_given_default']:g}% loss given default, ${a['service_cost']:g} yearly service cost per customer" + (f", {a['discount_rate']:g}% discount rate." if "clv" in it.metrics else "."))
    if it.metrics and it.metrics[0] == "default_rate" and it.grain:
        out.append("Recent loans have had little time to default, so their rates will rise.")
    if truncated:
        out.append("The result reached the row limit, so totals over the rows shown are incomplete.")
    return out + it.notes


def numbers(text: str) -> list[float]:
    out = []
    for m in re.finditer(r"(\d[\d,]*\.?\d*)\s*(%|[KMB]\b|thousand|million|billion)?", text):
        v = float(m[1].replace(",", "").rstrip("."))
        out.append(v * {"K": 1e3, "thousand": 1e3, "M": 1e6, "million": 1e6, "B": 1e9, "billion": 1e9}.get(m[2] or "", 1))
    return out


def grounded(n: Narrative, evidence: str, rows: list[list]) -> bool:
    """Every number in the headline and hypotheses must appear in the evidence, within rounding."""
    known = numbers(evidence) + [abs(float(v)) for r in rows for v in r if isinstance(v, (int, float))]
    known += [v for r in rows for c in r if isinstance(c, str) for v in numbers(c)]
    text = " ".join([n.headline, *n.hypotheses])
    return all(v <= 12 and v == int(v) or any(abs(v - k) <= max(abs(k) * .006, .051) for k in known) for v in numbers(text))


def prompt(question: str, sql: str, analysis: dict, cols: list[dict], rows: list[list]) -> str:
    head = {"question": question, "sql": sql, "columns": [{k: c[k] for k in ("name", "label", "unit")} for c in cols], "rows": rows[:40], "rows_total": len(rows),
            "calculated_findings": [f"[{f['type']}] {f['text']}" for f in analysis["findings"]],
            "summary": [{k: (fmt(v, s["unit"]) if isinstance(v, float) else v) for k, v in s.items()} for s in analysis["summary"]]}
    return json.dumps(head, default=str)
