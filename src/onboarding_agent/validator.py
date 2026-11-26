"""The validator: checks cleaned tables against config/schema.yaml. Plain code, no AI.

It answers one question: "is this data safe to load?" Every problem comes back with the table,
column, which check failed, how many rows, and example values, so that a person (or, in
Chunk 2, the AI in the repair loop) knows exactly what to fix.

Checks:
  missing_column    a schema column isn't in the table
  extra_column      a column that isn't in the schema (warning)
  required          empty values in a required column
  type              value isn't in the right format (date not YYYY-MM-DD, bad email ...)
  allowed           value isn't in the allowed list (currency must be GBP/EUR/USD)
  range             value outside min/max (birth date in 2090, negative amount)
  unique            the same id appears more than once
  foreign_key       an order points to a customer that doesn't exist
  row_accounting    rows in != rows out + rows dropped (something disappeared silently)
  empty_output      every row was dropped
  too_many_dropped  >2% of rows dropped for reasons other than duplicates (dropping data needs a human)
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date

import pandas as pd

from onboarding_agent.cleaners import COUNTRIES, EMAIL_RE

PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONEY_RE = re.compile(r"^-?\d+(\.\d{1,2})?$")
MAX_DROP_SHARE = 0.02   # more than 2% of rows dropped (not as duplicates) = error


@dataclass
class Issue:
    table: str
    column: str
    check: str
    count: int
    examples: list = field(default_factory=list)
    severity: str = "error"   # error = must fix before loading | warning = worth a look
    message: str = ""


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)
    rows: dict = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    def to_dict(self) -> dict:
        return {"passed": self.passed, "rows": self.rows, "issues": [asdict(i) for i in self.issues]}

    def to_text(self) -> str:
        head = "PASSED" if self.passed else f"FAILED: {len(self.errors)} error(s)"
        lines = [f"Validation {head}"]
        for t, n in self.rows.items():
            lines.append(f"  {t}: {n} rows")
        for i in self.issues:
            ex = ", ".join(repr(e) for e in i.examples[:5])
            lines.append(f"- [{i.severity}] {i.table}.{i.column} {i.check}: {i.count} row(s). {i.message}"
                         + (f" Examples: {ex}" if ex else ""))
        return "\n".join(lines)


def _valid_date(s: str) -> bool:
    if not DATE_RE.match(s):
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _type_ok(spec: dict, v: str) -> bool:
    t = spec["type"]
    if t == "id":
        return re.fullmatch(re.escape(spec["prefix"]) + r"\d+", v) is not None
    if t == "name":
        return v == v.strip() and "  " not in v and any(ch.isalpha() for ch in v)
    if t == "email":
        return EMAIL_RE.match(v) is not None
    if t == "phone":
        return PHONE_RE.match(v) is not None
    if t == "date":
        return _valid_date(v)
    if t == "country":
        return v in COUNTRIES
    if t == "bool":
        return v in ("True", "False")
    if t == "money":
        return MONEY_RE.match(v) is not None
    return True  # category: checked by `allowed`


TYPE_HINT = {
    "id": "expected prefix + digits, e.g. C12346",
    "name": "expected a trimmed name, e.g. 'Priya Shah'",
    "email": "expected a lower-case email address",
    "phone": "expected E.164, e.g. +447700900123",
    "date": "expected YYYY-MM-DD",
    "country": "expected a 2-letter ISO code, e.g. GB",
    "bool": "expected True or False",
    "money": "expected a number like 1234.50",
}


def _as_strings(df: pd.DataFrame) -> pd.DataFrame:
    """Accept real dtypes too: dates -> YYYY-MM-DD, NaN -> ''."""
    out = df.copy()
    for c in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.strftime("%Y-%m-%d")
    return out.astype(object).where(out.notna(), "").astype(str)


def validate(tables: dict[str, pd.DataFrame], schema: dict, accounting: dict | None = None,
             waivers: set[str] | None = None) -> Report:
    """`waivers`: fields like "orders.status" that a human confirmed the client didn't send.
    Their 'required' / 'missing_column' errors become warnings ("accepted gap")."""
    report = Report()
    tables = {t: _as_strings(df) for t, df in tables.items()}

    for tname, tspec in schema["tables"].items():
        df = tables.get(tname)
        if df is None:
            report.issues.append(Issue(tname, "*", "missing_table", 1, message="table not produced"))
            continue
        report.rows[tname] = len(df)
        for col in df.columns:
            if col not in tspec["fields"]:
                report.issues.append(Issue(tname, col, "extra_column", len(df), severity="warning",
                                           message="not in the schema; it will not be loaded"))
        for col, spec in tspec["fields"].items():
            if col not in df.columns:
                report.issues.append(Issue(tname, col, "missing_column", len(df), message="column not in output"))
                continue
            s = df[col].str.strip()
            filled = s[s != ""]

            def add(check, mask_or_values, message, values=None):
                vals = values if values is not None else filled[mask_or_values]
                if len(vals):
                    report.issues.append(Issue(tname, col, check, int(len(vals)),
                                               examples=list(dict.fromkeys(vals.tolist()))[:5], message=message))

            if spec.get("required"):
                empty = s[s == ""]
                if len(empty):
                    report.issues.append(Issue(tname, col, "required", int(len(empty)),
                                               message="required value is empty"))
            bad_type = ~filled.map(lambda v: _type_ok(spec, v))
            add("type", bad_type, TYPE_HINT.get(spec["type"], ""))
            good = filled[~bad_type]
            if "allowed" in spec:
                add("allowed", ~good.isin(spec["allowed"]), f"allowed: {spec['allowed']}", values=good[~good.isin(spec["allowed"])])
            if "min" in spec or "max" in spec:
                if spec["type"] == "date":
                    lo, hi = spec.get("min", "0000-00-00"), spec.get("max", "9999-99-99")
                    out_of_range = good[(good < lo) | (good > hi)]
                else:
                    nums = pd.to_numeric(good, errors="coerce")
                    out_of_range = good[(nums < spec.get("min", float("-inf"))) | (nums > spec.get("max", float("inf")))]
                add("range", None, f"allowed range {spec.get('min')} to {spec.get('max')}", values=out_of_range)
            if spec.get("unique"):
                dups = filled[filled.duplicated(keep=False)]
                add("unique", None, "the same value appears more than once", values=dups)

    # foreign keys: every orders.customer_id must exist in customers.customer_id
    for tname, tspec in schema["tables"].items():
        for col, spec in tspec["fields"].items():
            ref = spec.get("references")
            if not ref or tname not in tables or col not in tables[tname].columns:
                continue
            rt, rc = ref.split(".")
            if rt not in tables or rc not in tables[rt].columns:
                continue
            vals = tables[tname][col]
            orphans = vals[(vals != "") & ~vals.isin(set(tables[rt][rc]))]
            if len(orphans):
                report.issues.append(Issue(tname, col, "foreign_key", int(len(orphans)),
                                           examples=list(dict.fromkeys(orphans.tolist()))[:5],
                                           message=f"points to a {rt} row that doesn't exist"))

    # no silent loss: every input row is either in the output or dropped with a reason
    for tname, acc in (accounting or {}).items():
        dropped = sum(acc.get("dropped", {}).values())
        if acc["rows_in"] != acc["rows_out"] + dropped:
            report.issues.append(Issue(tname, "*", "row_accounting", abs(acc["rows_in"] - acc["rows_out"] - dropped),
                                       message=f"rows in {acc['rows_in']} != rows out {acc['rows_out']} "
                                               f"+ dropped {dropped}: rows disappeared without a reason"))
    # dropping data is a human decision: an empty table, or many rows dropped for reasons other than
    # duplicates, fails even when every dropped row has a reason (lesson from dev client_04, see docs/06)
    for tname, acc in (accounting or {}).items():
        if acc["rows_in"] and acc["rows_out"] == 0:
            report.issues.append(Issue(tname, "*", "empty_output", acc["rows_in"],
                                       message="every row was dropped; keep rows and leave unparseable values empty"))
            continue
        other = {r: n for r, n in acc.get("dropped", {}).items() if "dup" not in r.lower() and n}
        if acc["rows_in"] and sum(other.values()) > MAX_DROP_SHARE * acc["rows_in"]:
            report.issues.append(Issue(tname, "*", "too_many_dropped", sum(other.values()),
                                       message=f"{sum(other.values())} rows dropped for reasons other than duplicates "
                                               f"{other}. Only a human may approve dropping data: keep the rows and "
                                               f"leave values you can't convert empty."))
    for i in report.issues:
        if f"{i.table}.{i.column}" in (waivers or set()) and i.check in ("required", "missing_column"):
            i.severity = "warning"
            i.message += " (accepted gap: confirmed by a human)"
    return report
