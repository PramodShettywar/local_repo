"""Download real, public banking datasets from OpenML and map them to the ref_* tables."""
import hashlib
import io
import logging
from pathlib import Path

import httpx
import pandas as pd
from scipy.io import arff

log = logging.getLogger(__name__)

SOURCES = {
    "ref_bank_marketing": dict(
        openml_id=1461, url="https://www.openml.org/data/v1/download/1586218/bank-marketing.arff", md5="b29d2eb78e508569fd41172c97bda00e",
        title="Bank Marketing (UCI, Portuguese bank, 2008-2010)", cite="Moro, Laureano & Cortez, 2011"),
    "ref_german_credit": dict(
        openml_id=31, url="https://www.openml.org/data/v1/download/31/credit-g.arff", md5="9a475053fed0c26ee95cd4525e50074c",
        title="Statlog German Credit (UCI)", cite="Hofmann, 1994"),
    "ref_card_default": dict(
        openml_id=42477, url="https://www.openml.org/data/v1/download/21854402/default-of-credit-card-clients.arff", md5="4efbcc48d388c8cff428950006198b4e",
        title="Default of Credit Card Clients (UCI, Taiwan, 2005)", cite="Yeh & Lien, 2009"),
}


def _fetch(name: str, cache: Path) -> bytes:
    """Return the ARFF bytes, from cache when present. The published MD5 must match."""
    src, path = SOURCES[name], cache / f"{name}.arff"
    if not path.exists():
        r = httpx.get(src["url"], timeout=90, follow_redirects=True)
        r.raise_for_status()
        if hashlib.md5(r.content, usedforsecurity=False).hexdigest() != src["md5"]:
            raise ValueError(f"checksum mismatch for {name}")
        cache.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    return path.read_bytes()


def _parse(raw: bytes) -> pd.DataFrame:
    data, _ = arff.loadarff(io.StringIO(raw.decode("utf-8", "replace")))
    df = pd.DataFrame(data)
    for c in df.columns:
        if not pd.api.types.is_numeric_dtype(df[c]):
            df[c] = df[c].map(lambda v: v.decode() if isinstance(v, bytes) else v).str.strip("' ")
    return df


def _marketing(d):
    d.columns = ["age", "job", "marital", "education", "has_default", "balance_eur", "housing_loan", "personal_loan",
                 "contact", "day", "month", "call_duration_sec", "campaign_contacts", "pdays", "previous", "previous_outcome", "y"]
    d["subscribed"] = (d.y == "2").astype(int)
    return d.drop(columns=["day", "pdays", "previous", "y"])


def _german(d):
    d = d.rename(columns={"duration": "duration_months", "class": "cls"})
    d["is_bad_credit"] = (d.cls == "bad").astype(int)
    return d[["checking_status", "duration_months", "credit_history", "purpose", "credit_amount", "savings_status",
              "employment", "age", "housing", "job", "is_bad_credit"]]


def _cards(d):
    # OpenML names the columns x1..x23, y; order follows the UCI documentation
    d.columns = [c.lower() for c in d.columns]
    d = d.drop(columns=[c for c in d.columns if c == "id"])
    num = d.apply(pd.to_numeric)
    return pd.DataFrame({
        "credit_limit_twd": num["x1"], "sex": num["x2"].map({1: "Male", 2: "Female"}),
        "education": num["x3"].map({1: "Graduate school", 2: "University", 3: "High school"}).fillna("Other"),
        "marriage": num["x4"].map({1: "Married", 2: "Single"}).fillna("Other"), "age": num["x5"],
        "last_repay_status": num["x6"], "last_bill_twd": num["x12"], "last_payment_twd": num["x18"], "defaulted": num["y"],
    })


MAPPERS = {"ref_bank_marketing": _marketing, "ref_german_credit": _german, "ref_card_default": _cards}


def load_public(cache: Path) -> dict[str, pd.DataFrame]:
    """Fetch every reachable dataset. A failure is logged and skipped, never replaced by invented data."""
    out = {}
    for name, mapper in MAPPERS.items():
        try:
            df = mapper(_parse(_fetch(name, cache))).reset_index(drop=True)
            df.insert(0, "record_id", range(1, len(df) + 1))
            out[name] = df
        except Exception as exc:  # network, checksum or format problem
            log.warning("Public dataset %s not loaded: %s", name, exc)
    return out
