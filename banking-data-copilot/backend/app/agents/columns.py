"""Work out what each result column means: time, dimension or measure, with label and unit."""
import re
from numbers import Real

from app.sql.intent import Intent
from app.sql.semantic import DIMENSIONS, DISTRIBUTIONS, METRICS

EXTRA = {  # columns produced by the compiler that are not plain metrics
    "contribution_margin": ("Contribution margin", "USD"), "margin_per_customer": ("Margin per customer", "USD"), "lifetime_value": ("Lifetime value", "USD"),
    "deposit_margin": ("Deposit margin", "USD"), "loan_margin": ("Loan margin", "USD"), "card_income": ("Card income", "USD"), "credit_losses": ("Credit losses", "USD"),
    "service_cost": ("Service cost", "USD"), "active_customers": ("Active customers", "count"), "holders": ("Customers holding it", "count"), "adoption_rate": ("Adoption rate", "%"),
    "products_per_customer": ("Products per customer", "x"), "amount": ("Amount", "USD"), "card_average": ("Card's average purchase", "USD"), "times_average": ("Times the average", "x"),
    "frequency": ("Count", "count"), "sample_size": ("Sample size", "count"), "change_pct": ("Change, percent", "%"),
}
TIME_NAMES = {"period": "Period", "month_of_year": "Month", "quarter_of_year": "Quarter", "transaction_date": "Date", "month_end": "Month end"}


def title(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def guess_unit(name: str) -> str:
    n = name.lower()
    if re.search(r"rate|pct|percent|share|ratio|utili[sz]ation", n):
        return "%"
    if re.search(r"count|number|^n$|customers|transactions|loans$|accounts$|cards$|size|frequency|days|months|age", n):
        return "count"
    if re.search(r"amount|balance|volume|spend|income|principal|value|total|limit|cost|flow|fee|deposit|margin|revenue|profit", n):
        return "USD"
    return ""


def describe(columns: list[str], rows: list[list], it: Intent) -> list[dict]:
    out = []
    for i, c in enumerate(columns):
        vals = [r[i] for r in rows if r[i] is not None]
        numeric = bool(vals) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals)
        base = re.sub(r"^(previous|current)_", "", c)
        if c in TIME_NAMES or vals and all(isinstance(v, str) and re.match(r"^(19|20)\d\d(-(\d\d|Q\d)(-\d\d)?)?( \d\d:\d\d:\d\d)?$", v) for v in vals):
            out.append(dict(name=c, label=TIME_NAMES.get(c, title(c)), kind="time", unit=""))
        elif c == "bin_start":
            out.append(dict(name=c, label=DISTRIBUTIONS[it.field][0], kind="dimension", unit=DISTRIBUTIONS[it.field][4]))
        elif c in DIMENSIONS or c in ("dimension", "value", "product_category", "reason") or c.endswith("_id") or not numeric and vals:
            out.append(dict(name=c, label=DIMENSIONS[c].label if c in DIMENSIONS else title(c), kind="dimension", unit=""))
        else:
            if base in METRICS:
                label, unit = METRICS[base].label, METRICS[base].unit
                if base != c:
                    label = f"{label}, {c.split('_')[0]}"
            elif c == "change" and it.metrics:
                label, unit = "Change", {"%": "pp"}.get(METRICS[it.metrics[0]].unit, METRICS[it.metrics[0]].unit)
            elif c in EXTRA:
                label, unit = EXTRA[c]
            else:
                label, unit = title(c), guess_unit(c)
            out.append(dict(name=c, label=label, kind="measure", unit=unit))
    return out


def fmt(v, unit: str = "") -> str:
    """Compact number for prose."""
    if v is None:
        return "no value"
    if not isinstance(v, Real):
        return str(v)
    a, sign = abs(v), "-" if v < 0 else ""
    if unit == "%":
        return f"{v:.1f}%"
    if unit == "pp":
        return f"{v:.1f} percentage points"
    body = f"{a / 1e9:.2f}B" if a >= 1e9 else f"{a / 1e6:.2f}M" if a >= 1e6 else f"{a:,.0f}" if unit in ("USD", "count") and a >= 100 or a == int(a) else f"{a:,.2f}"
    return f"{sign}${body}" if unit == "USD" else f"{sign}{body}" + ("x" if unit == "x" else "")
