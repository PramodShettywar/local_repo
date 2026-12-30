"""Synthetic retail bank generator.

Everything here is invented. Balances, transactions and deposit snapshots are simulated together so
they reconcile: for each account and month, opening + inflow - outflow = closing, and inflow/outflow
equal the sum of that month's completed transactions.

Planted signals (so the analytics have something real to find) are listed in DATA_DICTIONARY.md.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

AS_OF = pd.Timestamp("2026-11-30")
N_MONTHS = 36
MONTHS = pd.period_range(end=AS_OF.to_period("M"), periods=N_MONTHS, freq="M")
WINDOW_START = MONTHS[0].start_time

BRANCHES = [  # name, city, region, type
    ("Harborview Main", "Harborview", "East", "Urban"), ("Harborview Docks", "Harborview", "East", "Urban"),
    ("Eastmere", "Eastmere", "East", "Suburban"), ("Saltmarsh", "Saltmarsh", "East", "Rural"),
    ("Northgate Central", "Northgate", "North", "Urban"), ("Northgate Hill", "Northgate", "North", "Suburban"),
    ("Pinecrest", "Pinecrest", "North", "Suburban"), ("Frostford", "Frostford", "North", "Rural"),
    ("Southport Plaza", "Southport", "South", "Urban"), ("Southport Bay", "Southport", "South", "Suburban"),
    ("Magnolia Park", "Magnolia", "South", "Suburban"), ("Redclay", "Redclay", "South", "Rural"),
    ("Westfield Tower", "Westfield", "West", "Urban"), ("Westfield Garden", "Westfield", "West", "Suburban"),
    ("Canyon Ridge", "Canyon Ridge", "West", "Suburban"), ("Dry Creek", "Dry Creek", "West", "Rural"),
    ("Midtown Exchange", "Midtown", "Central", "Urban"), ("Midtown Station", "Midtown", "Central", "Urban"),
    ("Oakfield", "Oakfield", "Central", "Suburban"), ("Millbrook", "Millbrook", "Central", "Rural"),
]
STRESSED = [9, 10, 11, 14, 20]  # branch ids with a planted deposit run-off from STRESS_FROM onwards
STRESS_FROM = 26  # month index: February 2026

PRODUCTS = [  # name, category, rate %, annual fee, launch
    ("Everyday Checking", "Checking", 0.10, 60, "2010-01-04"), ("Premier Checking", "Checking", 0.50, 180, "2014-03-03"),
    ("Smart Saver", "Savings", 2.10, 0, "2011-06-01"), ("High-Yield Saver", "Savings", 3.40, 0, "2019-09-02"),
    ("12-Month Term Deposit", "Term Deposit", 4.10, 0, "2012-02-01"),
    ("Personal Loan", "Loan", 12.50, 0, "2010-01-04"), ("Home Loan", "Loan", 6.40, 0, "2010-01-04"),
    ("Auto Loan", "Loan", 7.90, 0, "2011-05-02"), ("Business Loan", "Loan", 9.60, 0, "2012-08-01"),
    ("Education Loan", "Loan", 5.80, 0, "2013-07-01"),
    ("Classic Card", "Credit Card", 22.90, 0, "2010-01-04"), ("Gold Card", "Credit Card", 20.90, 95, "2012-04-02"),
    ("Platinum Card", "Credit Card", 18.90, 295, "2015-10-01"), ("Business Card", "Credit Card", 19.90, 150, "2016-02-01"),
]
PID = {p[0]: i + 1 for i, p in enumerate(PRODUCTS)}

SEGMENTS = ["Mass Market", "Affluent", "Private", "Student", "Small Business"]
SEG_P = [0.48, 0.21, 0.05, 0.14, 0.12]
SEG = {  # median income, savings/term/loan/card ownership, card spend multiplier
    "Mass Market": dict(inc=48_000, sav=.55, term=.10, loan=.38, card=.50, spend=1.0),
    "Affluent": dict(inc=125_000, sav=.80, term=.30, loan=.42, card=.75, spend=2.3),
    "Private": dict(inc=390_000, sav=.90, term=.50, loan=.30, card=.85, spend=5.0),
    "Student": dict(inc=17_000, sav=.40, term=.02, loan=.35, card=.32, spend=.45),
    "Small Business": dict(inc=98_000, sav=.50, term=.15, loan=.52, card=.60, spend=2.0),
}
CATS = {  # merchant category: probability, median ticket
    "Groceries": (.24, 62), "Dining": (.19, 38), "Fuel": (.12, 45), "Shopping": (.15, 84), "Travel": (.06, 310),
    "Healthcare": (.06, 95), "Entertainment": (.09, 41), "Utilities": (.05, 110), "Education": (.04, 190),
}
FIRST = "Ada Ben Cora Dev Elin Farid Gia Hugo Ines Jonas Kira Liam Mina Noor Omar Petra Quinn Ravi Sana Theo Uma Viktor Wren Yusuf Zoe".split()
LAST = "Abara Brandt Castell Dorsey Eriksen Falk Garnet Holm Ibarra Joshi Kestrel Lindqvist Marsh Novak Okafor Pryce Quill Rosen Sato Tamm Usman Vance Whitlock Yates Zeller".split()


@dataclass
class Bank:
    tables: dict[str, pd.DataFrame]


def _days(rng, start, end):
    """Uniform random day between two datetime arrays (inclusive)."""
    span = np.maximum((end - start) / np.timedelta64(1, "D"), 0)
    return start + (rng.random(len(span)) * (span + 1)).astype(int).astype("timedelta64[D]")


def _sigmoid(x):
    return 1 / (1 + np.exp(-x))


def _d(values):
    """Day-precision numpy dates."""
    return np.asarray(values, dtype="datetime64[D]")


def generate(n: int = 3000, seed: int = 42) -> Bank:
    rng = np.random.default_rng(seed)
    as_of, win = np.datetime64(AS_OF.date()), np.datetime64(WINDOW_START.date())
    m_start = _d([m.start_time for m in MONTHS])
    m_end = _d([m.end_time for m in MONTHS])

    # Branches and products
    br = pd.DataFrame(BRANCHES, columns=["branch_name", "city", "region", "branch_type"])
    br.insert(0, "branch_id", range(1, len(br) + 1))
    size = br.branch_type.map({"Urban": 6, "Suburban": 4, "Rural": 3}).to_numpy()
    br["opened_date"] = _days(rng, np.full(len(br), np.datetime64("1995-01-01")), np.full(len(br), np.datetime64("2013-12-31")))
    br["employee_count"] = size + rng.integers(-1, 2, len(br))
    br["annual_operating_cost"] = (br.employee_count * rng.normal(36_000, 2_000, len(br))).round(2)
    pr = pd.DataFrame(PRODUCTS, columns=["product_name", "category", "interest_rate", "annual_fee", "launch_date"])
    pr.insert(0, "product_id", range(1, len(pr) + 1))
    pr["launch_date"] = _d(pr.launch_date)
    pr["is_active"] = 1

    # Customers
    seg = rng.choice(SEGMENTS, n, p=SEG_P)
    inc = np.array([SEG[s]["inc"] for s in seg]) * rng.lognormal(0, .35, n)
    age = np.select([seg == "Student", seg == "Private"], [rng.integers(18, 27, n), rng.integers(38, 78, n)], rng.integers(23, 76, n))
    weight = br.branch_type.map({"Urban": 3.0, "Suburban": 2.0, "Rural": 1.0}).to_numpy()
    branch = rng.choice(br.branch_id, n, p=weight / weight.sum())
    pre = rng.random(n) < .75
    join = np.where(pre, _days(rng, np.full(n, np.datetime64("2014-01-01")), np.full(n, win)),
                    _days(rng, np.full(n, win), np.full(n, np.datetime64("2026-10-31"))))
    occ = np.select(
        [seg == "Student", seg == "Small Business", age >= 66], ["Student", "Business Owner", "Retired"],
        rng.choice(["Salaried", "Professional", "Self-Employed", "Public Sector"], n, p=[.45, .25, .15, .15]))
    score = np.clip(rng.normal(668, 62, n) + 22 * np.log(inc / 50_000) + (age - 40) * .5, 320, 845).astype(int)
    sat = np.clip(np.round(rng.normal(7, 1.8, n)), 1, 10).astype(int)
    digital = (rng.random(n) < np.clip(.95 - (age - 20) * .009, .3, .95)).astype(int)

    own = {k: rng.random(n) < np.array([SEG[s][k] for s in seg]) for k in ("sav", "term", "loan", "card")}
    n_prod = 1 + sum(v.astype(int) for v in own.values())

    # Churn: monthly hazard driven by satisfaction, digital use, product depth, segment and branch stress
    z = (-4.45 - .42 * (sat - 7) - .75 * digital - .45 * (n_prod - 2.5) + .5 * (seg == "Student") - .5 * (seg == "Private"))
    join_idx = ((join.astype("datetime64[M]") - win.astype("datetime64[M]")).astype(int))
    churn_idx = np.full(n, 999)
    stressed_c = np.isin(branch, STRESSED)
    for m in range(1, N_MONTHS):
        p = _sigmoid(z + .7 * (stressed_c & (m >= STRESS_FROM)))
        hit = (churn_idx == 999) & (m >= join_idx + 6) & (rng.random(n) < p)
        churn_idx[hit] = m
    churned = churn_idx < 999
    ci = np.where(churned, churn_idx, 0)
    churn_date = np.where(churned, _days(rng, m_start[ci] + 5, m_end[ci]), np.datetime64("NaT"))

    fn, ln = rng.choice(FIRST, n), rng.choice(LAST, n)
    cid = np.arange(1, n + 1)
    cust = pd.DataFrame({
        "customer_id": cid, "first_name": fn, "last_name": ln,
        "email": [f"{a}.{b}.{i}@example.com".lower() for a, b, i in zip(fn, ln, cid)],
        "phone": [f"555-01{i % 100:02d}" for i in cid],
        "date_of_birth": as_of - (age * 365.25 + rng.integers(0, 365, n)).astype(int).astype("timedelta64[D]"),
        "age": age, "gender": rng.choice(["Female", "Male", "Non-binary"], n, p=[.495, .49, .015]),
        "segment": seg, "occupation": occ, "annual_income": inc.round(2), "credit_score": score,
        "satisfaction_score": sat, "digital_active": digital, "branch_id": branch, "join_date": join,
        "is_churned": churned.astype(int), "churn_date": churn_date,
    })

    # Engagement multiplier per customer and month: churners fade out, some loyal customers dip too
    act = np.ones((n, N_MONTHS))
    for lag, f in enumerate([.35, .45, .60, .75, .90]):
        idx = np.where(churned & (churn_idx - lag >= 0))[0]
        act[idx, churn_idx[idx] - lag] = np.clip(f + rng.normal(0, .15, len(idx)), .1, 1.2)
    for i in rng.choice(n, int(n * .15), replace=False):
        s = rng.integers(0, N_MONTHS - 3)
        act[i, s:s + 3] *= rng.uniform(.4, .8)

    # Accounts
    prem = np.isin(seg, ["Affluent", "Private"])
    parts = [
        pd.DataFrame({"c": cid, "account_type": "Checking", "product_id": np.where(prem, PID["Premier Checking"], PID["Everyday Checking"]), "open_date": join}),
    ]
    for key, typ in (("sav", "Savings"), ("term", "Term Deposit")):
        c = cid[own[key]]
        delay = rng.exponential(150, len(c)).astype(int).astype("timedelta64[D]")
        last = np.where(churned[c - 1], churn_date[c - 1] - 60, np.datetime64("2026-11-15"))
        od = join[c - 1] + delay
        prod = np.where(rng.random(len(c)) < .45, PID["High-Yield Saver"], PID["Smart Saver"]) if key == "sav" else PID["12-Month Term Deposit"]
        d = pd.DataFrame({"c": c, "account_type": typ, "product_id": prod, "open_date": od})
        parts.append(d[od <= last])
    acc = pd.concat(parts, ignore_index=True).sort_values(["open_date", "c"], ignore_index=True)
    na, ac = len(acc), acc.c.to_numpy() - 1
    typ, a_open = acc.account_type.to_numpy(), _d(acc.open_date)
    chk, sav, term = typ == "Checking", typ == "Savings", typ == "Term Deposit"
    a_open_idx = (a_open.astype("datetime64[M]") - win.astype("datetime64[M]")).astype(int)
    a_end_idx = churn_idx[ac]
    a_inc = inc[ac]
    target = np.select([chk, sav], [a_inc * .09, a_inc * .22], a_inc * .42) * rng.lognormal(0, .5, na)
    a_branch = branch[ac]
    stress = np.isin(a_branch, STRESSED)
    rate_seek = np.isin(seg[ac], ["Affluent", "Private"]) & (sav | term)

    # Month-by-month balance simulation (vectorised over accounts)
    bal = np.where(a_open_idx < 0, target * rng.uniform(.6, 1.2, na), 0.0).round(2)
    pay = rng.uniform(.75, 1.0, na)
    snaps, tx = [], []
    t_target = target.copy()
    for m in range(N_MONTHS):
        live = (a_open_idx <= m) & (a_end_idx >= m)
        i = np.where(live)[0]
        k, opened, closing = len(i), a_open_idx[i] == m, a_end_idx[i] == m
        t_target[i] *= 1.002
        if m >= STRESS_FROM:
            t_target[i] *= np.where(stress[i], .945, 1.0) * np.where(rate_seek[i], .972, 1.0)
        a = act[ac[i], m]
        noise = rng.lognormal(0, .18, k)
        inflow = np.select([chk[i], sav[i]], [a_inc[i] / 12 * .72 * pay[i], a_inc[i] / 12 * .16], 0.0) * noise * a
        inflow = np.where(opened, t_target[i] * np.where(chk[i], .5, .9), inflow)
        gap = bal[i] + inflow - t_target[i]
        speed = np.where(term[i], .12, .22)
        outflow = np.select([chk[i], sav[i]], [inflow * .93, inflow * .75], 0.0) * rng.lognormal(0, .12, k) + np.maximum(gap, 0) * speed
        outflow = np.where(opened, inflow * .1 * chk[i], outflow)
        outflow = np.minimum(outflow, (bal[i] + inflow) * .92)
        inflow = np.where(inflow < 1, 0, inflow).round(2)
        fee = np.where(chk[i] & ~opened & (bal[i] > 200), np.where(prem[ac[i]], 15.0, 5.0), 0.0)
        out = np.where(outflow < 1, 0, outflow).round(2)
        total_out = np.where(closing, (bal[i] + inflow).round(2), (out + fee).round(2))
        fee = np.where(closing, 0, fee)
        close = np.maximum((bal[i] + inflow - total_out).round(2), 0)
        snaps.append(pd.DataFrame({"a": i, "month_end": m_end[m], "opening_balance": bal[i], "inflow": inflow, "outflow": total_out, "closing_balance": close}))

        lo = np.where(opened, a_open[i], m_start[m])
        hi = np.where(closing, churn_date[ac[i]], m_end[m])
        hi = np.maximum(hi, lo)
        # One credit, one fee, and one to three debits per account-month
        j = np.where(inflow > 0)[0]
        credit_type = np.where(chk[i][j] & ~opened[j], "Salary", "Deposit")
        tx.append(pd.DataFrame({"a": i[j], "amount": inflow[j], "transaction_type": credit_type, "lo": lo[j], "hi": np.where(opened[j], lo[j], hi[j]), "dir": "Credit"}))
        j = np.where(fee > 0)[0]
        tx.append(pd.DataFrame({"a": i[j], "amount": fee[j], "transaction_type": "Fee", "lo": hi[j], "hi": hi[j], "dir": "Debit"}))
        rest = (total_out - fee).round(2)
        j = np.where(rest > 0)[0]
        pieces = np.where(chk[i][j] & (rest[j] > 50), rng.choice([1, 2, 3], len(j), p=[.35, .4, .25]), 1)
        w = rng.uniform(.2, 1, (len(j), 3)) * (np.arange(3) < pieces[:, None])
        amt = np.floor(rest[j][:, None] * w / w.sum(1, keepdims=True) * 100) / 100
        amt[:, 0] = (rest[j] - amt[:, 1:].sum(1)).round(2)
        for c_ in range(3):
            q = amt[:, c_] > 0
            tx.append(pd.DataFrame({"a": i[j][q], "amount": amt[q, c_], "transaction_type": "OUT", "lo": lo[j][q], "hi": hi[j][q], "dir": "Debit"}))
        bal[i] = close

    acc.insert(0, "account_id", range(1, na + 1))
    closed = churned[ac]
    dormant = ~closed & (rng.random(na) < .04)
    accounts = pd.DataFrame({
        "account_id": acc.account_id, "customer_id": acc.c, "product_id": acc.product_id, "branch_id": a_branch,
        "account_type": typ, "open_date": a_open, "status": np.select([closed, dormant], ["Closed", "Dormant"], "Active"),
        "closed_date": np.where(closed, churn_date[ac], np.datetime64("NaT")), "balance": bal.round(2),
    })
    dep = pd.concat(snaps, ignore_index=True)
    dep.insert(0, "deposit_id", range(1, len(dep) + 1))
    a = dep.pop("a").to_numpy()
    dep.insert(1, "account_id", a + 1)
    dep.insert(2, "customer_id", accounts.customer_id.to_numpy()[a])
    dep.insert(3, "branch_id", a_branch[a])

    # Account transactions
    t = pd.concat(tx, ignore_index=True)
    k = len(t)
    is_out = (t.transaction_type == "OUT").to_numpy()
    ttype = t.transaction_type.to_numpy().astype(object)
    ttype[is_out] = rng.choice(["Transfer", "Bill Payment", "Withdrawal"], is_out.sum(), p=[.40, .35, .25])
    cat = np.select([ttype == "Salary", ttype == "Deposit", ttype == "Fee", ttype == "Transfer", ttype == "Withdrawal"],
                    ["Income", "Cash & Transfers", "Bank Fees", "Cash & Transfers", "Cash & Transfers"],
                    rng.choice(["Rent & Mortgage", "Utilities", "Insurance"], k, p=[.45, .35, .20]))
    # Mobile share grows over time at the expense of branches
    days = _days(rng, _d(t.lo), _d(t.hi))
    prog = np.clip((days - win).astype(int) / 1095, 0, 1)
    u = rng.random(k)
    chan = np.select([ttype == "Withdrawal", u < .30 + .25 * prog, u < .62 + .15 * prog], [np.where(u < .8, "ATM", "Branch"), "Mobile", "Online"], "Branch")
    chan = np.where(np.isin(ttype, ["Fee", "Salary"]), "System", chan)
    at = pd.DataFrame({"customer_id": accounts.customer_id.to_numpy()[t.a], "account_id": t.a.to_numpy() + 1, "card_id": np.nan,
                       "day": days, "amount": t.amount, "direction": t.dir, "transaction_type": ttype, "category": cat, "channel": chan, "status": "Completed", "label": None})
    # Failed attempts are recorded but never touch a balance
    f = at[(at.direction == "Debit") & (at.transaction_type != "Fee")].sample(frac=.025, random_state=seed).assign(status="Failed")

    # Credit cards
    c = cid[own["card"]]
    issue = join[c - 1] + rng.exponential(220, len(c)).astype(int).astype("timedelta64[D]")
    ok = issue <= np.where(churned[c - 1], churn_date[c - 1] - 90, np.datetime64("2026-11-01"))
    c, issue = c[ok], issue[ok]
    s = seg[c - 1]
    ctype = np.select([s == "Small Business", s == "Private", s == "Affluent"],
                      ["Business Card", "Platinum Card", np.where(rng.random(len(c)) < .3, "Platinum Card", "Gold Card")],
                      np.where(rng.random(len(c)) < .15, "Gold Card", "Classic Card"))
    limit = np.round(np.clip(inc[c - 1] * .18 * (score[c - 1] / 680) ** 2, 500, 100_000), -2)
    util = np.clip(rng.beta(2, 4, len(c)) + (680 - score[c - 1]) / 700, .01, .98)
    card_closed = churned[c - 1]
    cards = pd.DataFrame({
        "card_id": range(1, len(c) + 1), "customer_id": c, "product_id": [PID[x] for x in ctype],
        "card_type": [x.replace(" Card", "") for x in ctype], "issue_date": issue, "credit_limit": limit,
        "current_balance": np.where(card_closed, 0, limit * util).round(2), "status": np.where(card_closed, "Closed", "Active"),
    })
    season = {1: .88, 2: .90, 11: 1.18, 12: 1.32, 7: 1.08}
    i_idx = (issue.astype("datetime64[M]") - win.astype("datetime64[M]")).astype(int)
    spend = np.array([SEG[x]["spend"] for x in s])
    names, probs, med = list(CATS), [v[0] for v in CATS.values()], np.array([v[1] for v in CATS.values()])
    parts = []
    for m in range(N_MONTHS):
        i = np.where((i_idx <= m) & (churn_idx[c - 1] >= m))[0]
        seas = season.get(MONTHS[m].month, 1.0)
        cnt = rng.poisson(2.7 * seas * (1 + .0045 * m) * act[c[i] - 1, m] * np.where(spend[i] > 1.5, 1.25, 1))
        r = np.repeat(i, cnt)
        cx = rng.choice(len(names), len(r), p=probs)
        amt = med[cx] * spend[r] ** .8 * rng.lognormal(0, .55, len(r)) * (1 + .003 * m)
        lo = np.maximum(m_start[m], issue[r])
        hi = np.maximum(np.where(churn_idx[c[r] - 1] == m, churn_date[c[r] - 1], m_end[m]), lo)
        u = rng.random(len(r))
        parts.append(pd.DataFrame({"customer_id": c[r], "account_id": np.nan, "card_id": r + 1, "day": _days(rng, lo, hi),
                                   "amount": np.maximum(amt, 1).round(2), "direction": "Debit", "transaction_type": "Card Purchase",
                                   "category": np.array(names)[cx], "channel": np.where(u < .30 + .004 * m, "Online", "POS"),
                                   "status": np.where(rng.random(len(r)) < .02, "Failed", "Completed"), "label": None}))
    ct = pd.concat(parts, ignore_index=True)

    # Planted anomalies: very large purchases, and night-time bursts on one card
    big = ct[(ct.status == "Completed")].sample(frac=.0012, random_state=seed + 1).index
    ct.loc[big, "amount"] = (ct.loc[big, "amount"] * rng.uniform(9, 22, len(big))).round(2)
    ct.loc[big, "label"] = "Large amount"
    bursts = []
    for r in rng.choice(ct.index, 14, replace=False):
        b = pd.concat([ct.loc[[r]]] * int(rng.integers(5, 9)), ignore_index=True)
        b["amount"], b["channel"], b["category"] = rng.uniform(180, 900, len(b)).round(2), "Online", "Shopping"
        b["status"], b["label"] = "Completed", "Night burst"
        bursts.append(b)
    trx = pd.concat([at, f, ct, *bursts], ignore_index=True)

    # Time of day: normal activity 7:00-22:59, planted bursts and half the large ones 1:00-3:59
    hour = np.clip(rng.normal(14.5, 3.6, len(trx)), 7, 22.99)
    lab = trx.label.fillna("").to_numpy()
    night = (lab == "Night burst") | ((lab == "Large amount") & (rng.random(len(trx)) < .5))
    hour = np.where(night, rng.uniform(1, 4, len(trx)), hour)
    trx["transaction_date"] = _d(trx.pop("day")).astype("datetime64[s]") + (hour * 3600).astype(int).astype("timedelta64[s]")
    trx = trx.sort_values(["transaction_date", "customer_id", "amount"], ignore_index=True)
    trx.insert(0, "transaction_id", range(1, len(trx) + 1))
    labels = trx.loc[trx.label.notna(), ["transaction_id", "label"]].rename(columns={"label": "anomaly_type"})
    trx = trx.drop(columns="label")
    for col in ("account_id", "card_id"):
        trx[col] = trx[col].astype("Int64")

    # Loans
    c = np.concatenate([cid[own["loan"]], cid[own["loan"] & (rng.random(n) < .30)]])
    s = seg[c - 1]
    mix = {"Mass Market": [.42, .22, .28, .02, .06], "Affluent": [.18, .47, .25, .07, .03], "Private": [.12, .55, .10, .23, 0],
           "Student": [.15, 0, .10, 0, .75], "Small Business": [.10, .15, .15, .60, 0]}
    types = np.array(["Personal", "Home", "Auto", "Business", "Education"])
    lt = np.array([types[rng.choice(5, p=mix[x])] for x in s])
    y = pd.Series(lt)
    med_p = y.map({"Personal": 11_000, "Home": 235_000, "Auto": 24_000, "Business": 70_000, "Education": 21_000}).to_numpy(float)
    principal = np.round(med_p * rng.lognormal(0, .45, len(c)) * np.clip(inc[c - 1] / 70_000, .6, 2.2) ** .4, -2)
    termm = y.map({"Personal": 48, "Home": 300, "Auto": 60, "Business": 72, "Education": 96}).to_numpy(int)
    lo = np.maximum(join[c - 1] + 30, np.datetime64("2020-01-01"))
    hi = np.where(churned[c - 1], churn_date[c - 1] - 30, np.datetime64("2026-11-27"))
    keep = lo < hi
    c, s, lt, principal, termm, lo, hi = (v[keep] for v in (c, s, lt, principal, termm, lo, hi))
    y = pd.Series(lt)
    recent = np.maximum(lo, win)
    lo = np.where((rng.random(len(c)) < .6) & (recent < hi), recent, lo)
    disb = _days(rng, lo, hi)
    sc = score[c - 1]
    base = y.map({"Personal": 12.5, "Home": 6.4, "Auto": 7.9, "Business": 9.6, "Education": 5.8}).to_numpy(float)
    rate = np.clip(base + (690 - sc) * .012 + rng.normal(0, .4, len(c)), 2.5, 29).round(3)
    pd_ = _sigmoid(-2.25 + y.map({"Personal": .75, "Home": -1.1, "Auto": -.25, "Business": 1.35, "Education": .15}).to_numpy(float) + (675 - sc) / 62)
    dd = disb + rng.integers(120, 1100, len(c)).astype("timedelta64[D]")
    dflt = (rng.random(len(c)) < pd_) & (dd <= as_of) & (dd < np.where(churned[c - 1], churn_date[c - 1], as_of + 1))
    age_m = ((np.where(dflt, dd, as_of) - disb).astype(int) / 30.44)
    r = rate / 1200
    left = np.clip(1 - ((1 + r) ** np.minimum(age_m, termm) - 1) / ((1 + r) ** termm - 1), 0, 1)
    done = ~dflt & ((age_m >= termm) | churned[c - 1])
    delinq = ~dflt & ~done & (rng.random(len(c)) < np.clip(pd_ * .45, .01, .25))
    loans = pd.DataFrame({
        "customer_id": c, "branch_id": branch[c - 1], "product_id": [PID[f"{x} Loan"] for x in lt], "loan_type": lt,
        "principal_amount": principal, "interest_rate": rate, "term_months": termm, "disbursement_date": disb,
        "outstanding_balance": np.where(done, 0, principal * left).round(2),
        "status": np.select([dflt, done, delinq], ["Default", "Closed", "Delinquent"], "Current"),
        "days_past_due": np.select([dflt, delinq], [np.maximum((as_of - dd).astype(int), 0) + 90, rng.integers(5, 89, len(c))], 0),
        "default_date": np.where(dflt, dd, np.datetime64("NaT")),
    }).sort_values(["disbursement_date", "customer_id"], ignore_index=True)
    loans.insert(0, "loan_id", range(1, len(loans) + 1))

    order = ["transaction_id", "customer_id", "account_id", "card_id", "transaction_date", "amount", "direction", "transaction_type", "category", "channel", "status"]
    meta = pd.DataFrame({"key": ["as_of", "window_start", "origin", "seed", "currency"],
                         "value": [str(AS_OF.date()), str(WINDOW_START.date()), "synthetic", str(seed), "USD"]})
    return Bank({"branches": br, "products": pr, "customers": cust, "accounts": accounts, "credit_cards": cards,
                 "transactions": trx[order], "loans": loans, "deposits": dep, "anomaly_labels": labels, "dataset_meta": meta})
