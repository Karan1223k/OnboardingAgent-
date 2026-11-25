"""Build the clean "truth" pool of customers and orders.

Real part (UCI Online Retail II, a UK online gift shop, Dec 2009 - Dec 2011):
  - which customer placed which order, when, for how much, from which country,
    and whether the order was cancelled.
Fake part (Faker, because the real data has no personal details):
  - names, emails, phones, birth dates, marketing opt-in.

Every client's data is a sample from this pool, so all 25 clients share one consistent world.
If the download isn't available, `synthetic_pool()` builds a fully fake pool with the same shape
(the tests use it too, so they run in a second without the 45 MB download).
"""

from __future__ import annotations

import urllib.request
import zipfile
from datetime import date, timedelta

import numpy as np
import pandas as pd
from faker import Faker

from onboarding_agent.cleaners import COUNTRIES, ascii_fold, normalize_country
from onboarding_agent.common import load_config, path

EURO_COUNTRIES = {"IE", "FR", "DE", "ES", "NL", "BE", "PT", "IT", "FI", "CY", "AT", "GR", "MT", "LT"}
# Fixed, made-up exchange rates: GBP prices are converted so some clients pay in EUR or USD.
RATES = {"GBP": 1.0, "EUR": 1.17, "USD": 1.27}
EMAIL_DOMAINS = ["gmail.com", "outlook.com", "yahoo.co.uk", "hotmail.com", "proton.me", "icloud.com"]


# ---------------------------------------------------------------------------
# Loading the real data
# ---------------------------------------------------------------------------

def load_retail() -> pd.DataFrame:
    """Read the UCI data, downloading and caching it as CSV the first time."""
    cfg = load_config()
    csv_path, xlsx_path, zip_path = path("raw_csv"), path("raw_xlsx"), path("raw_zip")
    if not csv_path.exists():
        if not xlsx_path.exists():
            if not zip_path.exists():
                zip_path.parent.mkdir(parents=True, exist_ok=True)
                print(f"Downloading {cfg['dataset_url']} ...")
                urllib.request.urlretrieve(cfg["dataset_url"], zip_path)
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(zip_path.parent)
        print("Converting Excel to CSV (one time, ~30 s) ...")
        sheets = pd.read_excel(xlsx_path, sheet_name=None, dtype={"Invoice": str, "StockCode": str})
        pd.concat(sheets.values(), ignore_index=True).to_csv(csv_path, index=False)
    return pd.read_csv(csv_path, dtype={"Invoice": str, "StockCode": str}, parse_dates=["InvoiceDate"])


def retail_to_orders(retail: pd.DataFrame) -> pd.DataFrame:
    """One row per invoice: customer, date, total amount, country, cancelled or not."""
    df = retail.dropna(subset=["Customer ID"]).copy()
    df["line_total"] = (df["Quantity"] * df["Price"]).abs()
    orders = (
        df.groupby("Invoice")
        .agg(
            customer_raw=("Customer ID", "first"),
            order_date=("InvoiceDate", "min"),
            amount_gbp=("line_total", "sum"),
            country_raw=("Country", "first"),
        )
        .reset_index()
    )
    orders["status"] = np.where(orders["Invoice"].str.startswith("C"), "cancelled", "completed")
    orders["order_id"] = "O" + orders["Invoice"].str.extract(r"(\d+)")[0].astype(int).astype(str)
    orders["customer_id"] = "C" + orders["customer_raw"].astype(int).astype(str)
    orders["order_date"] = orders["order_date"].dt.date
    orders = orders[orders["amount_gbp"] > 0]
    # a cancelled invoice C489449 and a normal 489449 would get the same id: keep one
    return orders.drop_duplicates("order_id")


# ---------------------------------------------------------------------------
# Fake personal details
# ---------------------------------------------------------------------------

def _person(fake: Faker, rng: np.random.Generator, customer_id: str, country: str) -> dict:
    first, last = fake.first_name(), fake.last_name()
    number = customer_id[1:]
    email = f"{ascii_fold(first)}.{ascii_fold(last)}{number}@{rng.choice(EMAIL_DOMAINS)}"
    email = email.lower().replace(" ", "").replace("'", "")
    cc = COUNTRIES[country][2]
    national = str(rng.integers(1, 10)) + "".join(str(d) for d in rng.integers(0, 10, size=9 if cc != "1" else 9))
    born = date(1940, 1, 1) + timedelta(days=int(rng.integers(0, (date(2006, 12, 31) - date(1940, 1, 1)).days)))
    return {
        "full_name": f"{first} {last}".title(),
        # optional fields are sometimes genuinely missing in the truth too
        "email": email if rng.random() > 0.04 else "",
        "phone": f"+{cc}{national}" if rng.random() > 0.08 else "",
        "date_of_birth": born.isoformat() if rng.random() > 0.10 else "",
        "marketing_opt_in": "True" if rng.random() < 0.4 else "False",
    }


def _finish(orders: pd.DataFrame, customer_country: pd.Series, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Shared last step: build the customers table and put orders in the final shape."""
    rng = np.random.default_rng(seed)
    fake = Faker("en_GB")
    fake.seed_instance(seed)

    first_order = orders.groupby("customer_id")["order_date"].min()
    rows = []
    for cid in sorted(customer_country.index, key=lambda c: int(c[1:])):
        country = customer_country[cid]
        signup = first_order[cid] - timedelta(days=int(rng.integers(0, 60)))
        signup = max(signup, date(2009, 1, 1))
        rows.append({"customer_id": cid, **_person(fake, rng, cid, country),
                     "country_code": country, "signup_date": signup.isoformat()})
    customers = pd.DataFrame(rows)[
        ["customer_id", "full_name", "email", "phone", "date_of_birth", "country_code", "signup_date", "marketing_opt_in"]
    ]

    currency = customer_country.map(lambda c: "EUR" if c in EURO_COUNTRIES else "USD" if c == "US" else "GBP")
    orders = orders.copy()
    orders["currency"] = orders["customer_id"].map(currency)
    orders["amount"] = (orders["amount_gbp"] * orders["currency"].map(RATES)).round(2).map(lambda x: f"{x:.2f}")
    orders["order_date"] = orders["order_date"].map(lambda d: d.isoformat())
    orders = orders[["order_id", "customer_id", "order_date", "amount", "currency", "status"]]
    return customers, orders.sort_values("order_id").reset_index(drop=True)


def build_pool_from_retail(retail: pd.DataFrame, seed: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    orders = retail_to_orders(retail)
    # each customer's country = the country on most of their orders; skip non-countries
    country = orders.groupby("customer_id")["country_raw"].agg(lambda s: s.mode().iloc[0]).map(normalize_country)
    country = country.dropna()
    orders = orders[orders["customer_id"].isin(country.index)]
    return _finish(orders, country, seed)


def synthetic_pool(n_customers: int = 1500, n_orders: int = 8000, seed: int = 0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """A fully fake pool with the same columns. Used by tests and if the download fails."""
    rng = np.random.default_rng(seed)
    codes = list(COUNTRIES)
    weights = np.array([30 if c == "GB" else 1 for c in codes], dtype=float)
    ids = [f"C{12000 + i}" for i in range(n_customers)]
    country = pd.Series(rng.choice(codes, size=n_customers, p=weights / weights.sum()), index=ids)
    start = date(2009, 12, 1)
    orders = pd.DataFrame({
        "order_id": [f"O{480000 + i}" for i in range(n_orders)],
        "customer_id": rng.choice(ids, size=n_orders),
        "order_date": [start + timedelta(days=int(d)) for d in rng.integers(0, 730, size=n_orders)],
        "amount_gbp": np.round(rng.lognormal(5, 1, size=n_orders), 2),
        "status": np.where(rng.random(n_orders) < 0.05, "cancelled", "completed"),
    })
    country = country[country.index.isin(orders["customer_id"])]
    return _finish(orders, country, seed)


def build_truth(synthetic: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build the pool and save it to data/truth/."""
    seed = load_config()["seed"]
    if synthetic:
        customers, orders = synthetic_pool(n_customers=6000, n_orders=40000, seed=seed)
    else:
        customers, orders = build_pool_from_retail(load_retail(), seed)
    out = path("truth_dir")
    out.mkdir(parents=True, exist_ok=True)
    customers.to_csv(out / "customers.csv", index=False)
    orders.to_csv(out / "orders.csv", index=False)
    return customers, orders


def load_truth() -> tuple[pd.DataFrame, pd.DataFrame]:
    from onboarding_agent.common import read_csv_raw
    out = path("truth_dir")
    return read_csv_raw(out / "customers.csv"), read_csv_raw(out / "orders.csv")


if __name__ == "__main__":  # pragma: no cover
    c, o = build_truth()
    print(len(c), "customers,", len(o), "orders")
