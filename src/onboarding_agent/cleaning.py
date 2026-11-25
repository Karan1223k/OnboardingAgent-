"""The cleaning engine: messy tables + a mapping + a few settings -> tables in our schema.

It is deliberately generic. What makes a cleaner good or bad is the INPUT it gets:
  - the no-AI baseline gives it a fuzzy-matched mapping and naive settings
    (dates are month-first, amounts are not in cents, only exact duplicate rows are removed);
  - the oracle gives it the answer key's mapping and the true settings (should score ~100%);
  - in Chunk 2, the AI decides the mapping and settings (and can write extra code).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from onboarding_agent import cleaners as C


@dataclass
class CleanOptions:
    # "customers.date_of_birth" -> True (day-first) / False (month-first) / None (only if certain)
    dayfirst: dict[str, bool | None] = field(default_factory=dict)
    default_dayfirst: bool | None = False
    cents: bool = False
    decimal_comma: bool | None = None
    dedupe: str = "exact"   # "exact": drop identical rows only | "by_key": one row per primary key


def _fmt_money(x):
    return "" if x is None else f"{x:.2f}"


def _clean_field(table: str, name: str, spec: dict, values: list, opts: CleanOptions, country: list | None):
    t = spec["type"]
    if t == "id":
        return [C.normalize_id(v, spec["prefix"]) for v in values]
    if t == "name":
        return [C.normalize_name(v) for v in values]
    if t == "email":
        return [C.normalize_email(v) for v in values]
    if t == "phone":
        country = country or [None] * len(values)
        return [C.normalize_phone(v, c) for v, c in zip(values, country)]
    if t == "date":
        dayfirst = opts.dayfirst.get(f"{table}.{name}", opts.default_dayfirst)
        return [C.parse_date(v, dayfirst) for v in values]
    if t == "country":
        return [C.normalize_country(v) for v in values]
    if t == "bool":
        return [None if (b := C.parse_bool(v)) is None else str(b) for v in values]
    if t == "money":
        return [_fmt_money(C.parse_money(v, opts.cents, opts.decimal_comma)) for v in values]
    if t == "category":
        if name == "currency":
            return [C.normalize_currency(v) for v in values]
        if name == "status":
            return [C.normalize_status(v) for v in values]
        allowed = {a.lower(): a for a in spec.get("allowed", [])}
        return [allowed.get(str(v).strip().lower()) for v in values]
    raise ValueError(f"unknown type {t}")


def clean_table(table: str, messy: pd.DataFrame, mapping: dict[str, list[str]], schema: dict,
                opts: CleanOptions) -> pd.DataFrame:
    fields = schema["tables"][table]["fields"]
    out: dict[str, list] = {}
    n = len(messy)

    def source(f):
        cols = [c for c in mapping.get(f, []) if c in messy.columns]
        return cols

    # country first: phone numbers like 07700 900123 need it
    order = sorted(fields, key=lambda f: 0 if fields[f]["type"] == "country" else 1)
    for f in order:
        spec, cols = fields[f], source(f)
        if not cols:
            out[f] = [None] * n
        elif spec["type"] == "name" and len(cols) == 2:
            out[f] = [C.join_name(a, b) for a, b in zip(messy[cols[0]], messy[cols[1]])]
        else:
            country = out.get("country_code")
            out[f] = _clean_field(table, f, spec, messy[cols[0]].tolist(), opts, country)

    df = pd.DataFrame({f: out[f] for f in fields}).fillna("").astype(str)
    return df


def dedupe(table: str, df: pd.DataFrame, schema: dict, how: str) -> pd.DataFrame:
    if how == "exact":
        return df.drop_duplicates().reset_index(drop=True)
    pk = schema["tables"][table]["primary_key"]
    has_key = df[df[pk] != ""]
    # one row per key: for each column keep the first non-empty value (merges near-duplicates)
    merged = has_key.replace("", pd.NA).groupby(pk, sort=False).first().reset_index().fillna("")
    return pd.concat([merged[df.columns], df[df[pk] == ""]], ignore_index=True)


def clean_all(messy: dict[str, pd.DataFrame], mapping: dict, schema: dict, opts: CleanOptions):
    """Clean every table. Returns (clean tables, row accounting)."""
    clean, accounting = {}, {}
    for table in schema["tables"]:
        df = clean_table(table, messy[table], mapping.get(table, {}), schema, opts)
        before = len(df)
        df = dedupe(table, df, schema, opts.dedupe)
        clean[table] = df
        accounting[table] = {"rows_in": len(messy[table]), "rows_out": len(df),
                             "dropped": {"duplicate": before - len(df)}}
    return clean, accounting
