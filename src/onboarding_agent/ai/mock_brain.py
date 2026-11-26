"""A rule-based stand-in for the AI, used by MockLLM (tests and offline demos).

It is NOT meant to be smart: it maps columns by spelling (like the baseline), reads the date
and cents evidence straight from the profile, and returns a fixed code template. Its job is to
exercise every step of the pipeline without an API key, for free, in a second.
"""

from __future__ import annotations

import json

from onboarding_agent.profiler import profile_table
from onboarding_agent.systems import fuzzy_mapping


def plan(prompt: str, ctx: dict) -> str:
    messy, schema = ctx["messy"], ctx["schema"]
    out = {"mapping": {}, "ignored_columns": {}, "settings": {"date_order": {}}, "questions": [], "warnings": []}
    cents = False
    for table, tspec in schema["tables"].items():
        cols = list(messy[table].columns)
        m = fuzzy_mapping(cols, list(tspec["fields"]))
        out["mapping"][table] = {f: {"columns": c, "confidence": 0.6, "reason": "name similarity"} for f, c in m.items()}
        used = {c for cs in m.values() for c in cs}
        out["ignored_columns"][table] = [c for c in cols if c not in used]
        profiles = {p["name"]: p for p in profile_table(messy[table], table)["column_profiles"]}
        for f, spec in tspec["fields"].items():
            src = m[f][0] if m[f] else None
            p = profiles.get(src, {})
            if spec["type"] == "date":
                sd = p.get("slash_dates")
                order = "NONE"
                if sd:
                    order = "DMY" if sd["only_day_first"] > sd["only_month_first"] else \
                        "MDY" if sd["only_month_first"] > sd["only_day_first"] else "UNSURE"
                out["settings"]["date_order"][f"{table}.{f}"] = order
            if spec["type"] == "money" and (nm := p.get("numbers")):
                cents = nm["all_whole_numbers"] and nm["median"] > 1000
            if spec.get("required") and not m[f]:
                out["questions"].append({"type": "missing_field", "target": f"{table}.{f}",
                                         "question": f"I can't find {table}.{f}. Is it in the file?", "why": "no match"})
    out["settings"]["amount_in_cents"] = cents
    out["settings"]["decimal_comma"] = "UNSURE"
    return json.dumps(out)


CODE_TEMPLATE = '''
import pandas as pd
from onboarding_agent import cleaners as C

PLAN = __PLAN__
SCHEMA = __SCHEMA__


def _one(table, field, spec, df, country):
    cols = PLAN["mapping"][table][field]["columns"]
    if not cols:
        return [""] * len(df)
    if spec["type"] == "name" and len(cols) == 2:
        vals = [C.join_name(a, b) for a, b in zip(df[cols[0]], df[cols[1]])]
        return [v or "" for v in vals]
    s = df[cols[0]].tolist()
    t = spec["type"]
    order = PLAN["settings"]["date_order"].get(table + "." + field, "NONE")
    cents = PLAN["settings"].get("amount_in_cents") is True
    dcomma = PLAN["settings"].get("decimal_comma")
    dcomma = dcomma if isinstance(dcomma, bool) else None
    if t == "id":
        vals = [C.normalize_id(v, spec["prefix"]) for v in s]
    elif t == "name":
        vals = [C.normalize_name(v) for v in s]
    elif t == "email":
        vals = [C.normalize_email(v) for v in s]
    elif t == "phone":
        vals = [C.normalize_phone(v, c) for v, c in zip(s, country)]
    elif t == "date":
        vals = [C.parse_date(v, {"DMY": True, "MDY": False}.get(order)) for v in s]
    elif t == "country":
        vals = [C.normalize_country(v) for v in s]
    elif t == "bool":
        vals = [None if C.parse_bool(v) is None else str(C.parse_bool(v)) for v in s]
    elif t == "money":
        vals = [C.parse_money(v, cents, dcomma) for v in s]
        vals = [None if v is None else "%.2f" % v for v in vals]
    elif field == "currency":
        vals = [C.normalize_currency(v) for v in s]
    elif field == "status":
        vals = [C.normalize_status(v) for v in s]
    else:
        vals = s
    return [v or "" for v in vals]


def clean(tables):
    out, report = {}, {}
    for table, tspec in SCHEMA["tables"].items():
        df = tables[table]
        fields = tspec["fields"]
        cleaned = {}
        for f in sorted(fields, key=lambda f: fields[f]["type"] != "country"):
            cleaned[f] = _one(table, f, fields[f], df, cleaned.get("country_code", [None] * len(df)))
        res = pd.DataFrame({f: cleaned[f] for f in fields})
        pk = tspec["primary_key"]
        before = len(res)
        res = res.replace("", pd.NA).groupby(pk, sort=False, dropna=False).first().reset_index().fillna("")[list(fields)]
        out[table] = res.astype(str)
        report[table] = {"rows_in": len(df), "rows_out": len(res), "dropped": {"duplicate id": before - len(res)}}
    return out, report
'''


def code(prompt: str, ctx: dict) -> str:
    p = {k: ctx["plan"][k] for k in ("mapping", "settings")}
    body = CODE_TEMPLATE.replace("__PLAN__", repr(p)).replace("__SCHEMA__", repr(ctx["schema"]))
    return "```python\n" + body + "\n```"


def repair(prompt: str, ctx: dict) -> str:
    """The mock can't really fix anything: it returns the same code."""
    return "```python\n" + ctx["code"] + "\n```"


HANDLERS = {"plan": plan, "code": code, "repair": repair}
