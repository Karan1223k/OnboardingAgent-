"""The profiler: reads every row of a messy file and writes a SHORT summary of each column.

No AI here. It's plain counting, so it's fast, free and gives the same answer every time.
In Chunk 2 the AI reads this summary instead of the raw data, so the summary must show every
case the cleaning code has to handle:

  - fake nulls ('N/A', '-', 'unknown') with counts
  - the "shapes" of the values: '03/04/1990' -> 'NN/NN/NNNN', '£1,234.50' -> '£N,NNN.NN'
  - for date-like columns: how many are surely day-first, surely month-first, or ambiguous
  - for numbers: min / median / max (amounts 100x too big are a hint they're in cents)
  - duplicates, very long text (where hidden instructions could sit), samples

When a dev client shows the AI needed more information, we add a check HERE.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pandas as pd

from onboarding_agent import cleaners as C
from onboarding_agent.common import read_csv_raw

MONTH_WORD = re.compile(r"\b(" + "|".join(C.MONTH_ABBR) + r")[a-z]*\b", re.I)
XXY = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})$")


def shape(value: str) -> str:
    """'03/04/1990' -> 'NN/NN/NNNN', '7 Jan 1979' -> 'N Mon NNNN', 'priya@x.com' -> 'A@A.A'."""
    s = value.strip()
    if re.search(r"\d", s) and "@" not in s:     # month names only matter inside dates
        s = MONTH_WORD.sub("\x01", s)
    s = re.sub(r"\d", "\x02", s)                 # every digit -> N (length matters for dates)
    s = re.sub(r"[^\W\d_]+", "A", s)             # every run of letters -> A
    return s.replace("\x01", "Mon").replace("\x02", "N")


def _share(mask: pd.Series) -> float:
    return float(mask.mean()) if len(mask) else 0.0


def guess_kind(values: pd.Series) -> str:
    """A hint for the AI, not a decision."""
    if values.empty:
        return "empty"
    sample = values.sample(min(len(values), 500), random_state=0)
    if _share(sample.map(lambda v: C.parse_bool(v) is not None)) > 0.95 and values.nunique() <= 6:
        return "yes/no"
    if _share(sample.map(C.looks_like_date)) > 0.8:
        return "date"
    if _share(sample.str.contains("@")) > 0.8:
        return "email"
    if _share(sample.str.fullmatch(r"\+?[\d\s()\-.]{8,20}") & sample.str.count(r"\d").ge(8)) > 0.8 \
            and not _share(sample.str.fullmatch(r"\d+")) > 0.8:
        return "phone"
    if _share(sample.map(lambda v: C.normalize_country(v) is not None)) > 0.8:
        return "country"
    if _share(sample.map(lambda v: C.parse_money(v) is not None)) > 0.9:
        if _share(sample.str.fullmatch(r"[A-Za-z-]*\d+")) > 0.9 and values.nunique() / len(values) > 0.5 \
                and _share(sample.str.fullmatch(r"\d+")) < 0.99:
            return "id"
        return "number"
    if _share(sample.str.fullmatch(r"[A-Za-z]*[-_]?\d+")) > 0.9:
        return "id"
    if values.nunique() <= 20:
        return "category"
    return "text"


def profile_column(name: str, raw: pd.Series) -> dict:
    s = raw.astype(str)
    stripped = s.str.strip()
    is_fake_null = stripped.str.lower().isin(C.NULL_TOKENS) & (stripped != "")
    blank = stripped == ""
    values = s[~blank & ~is_fake_null]
    n = len(s)

    shapes = Counter(values.map(shape))
    shape_examples = {}
    for v in values:
        shp = shape(v)
        shape_examples.setdefault(shp, v)
        if len(shape_examples) > 50:
            break

    col = {
        "name": name,
        "rows": n,
        "blank": int(blank.sum()),
        "fake_nulls": dict(Counter(stripped[is_fake_null]).most_common()),
        "unique": int(values.nunique()),
        "kind": guess_kind(values),
        "shapes": [{"shape": k, "count": c, "example": shape_examples.get(k, "")} for k, c in shapes.most_common(6)],
        "other_shapes": int(sum(shapes.values()) - sum(c for _, c in shapes.most_common(6))),
        "samples": values.drop_duplicates().sample(min(5, values.nunique()), random_state=1).tolist() if len(values) else [],
    }
    if col["unique"] <= 12:
        col["top_values"] = dict(Counter(values).most_common(12))
    if values.str.strip().ne(values).any() or values.str.contains("  ").any():
        col["extra_spaces"] = int((values.str.strip().ne(values) | values.str.contains("  ")).sum())

    # dates written like 03/04/1990: which way round are they?
    parts = values.str.strip().str.extract(XXY)
    slashy = parts.dropna()
    if len(slashy):
        a, b = slashy[0].astype(int), slashy[1].astype(int)
        col["slash_dates"] = {
            "total": int(len(slashy)),
            "only_day_first": int(((a > 12) & (b <= 12)).sum()),
            "only_month_first": int(((b > 12) & (a <= 12)).sum()),
            "ambiguous": int(((a <= 12) & (b <= 12) & (a != b)).sum()),
            "two_digit_year": int((slashy[2].str.len() == 2).sum()),
        }
    if col["kind"] == "date":
        unparsed = values[~values.map(C.looks_like_date)]
        col["unparseable_dates"] = {"count": int(len(unparsed)), "examples": unparsed.head(5).tolist()}

    # numbers
    nums = values.map(C.parse_money).dropna()
    if len(values) and len(nums) / len(values) > 0.9 and col["kind"] in ("number", "id"):
        col["numbers"] = {
            "min": float(nums.min()), "median": float(nums.median()), "max": float(nums.max()),
            "negative": int((nums < 0).sum()),
            "all_whole_numbers": bool((nums == nums.round()).all()),
        }

    # duplicates in id-like columns
    if col["kind"] == "id" or name.lower().endswith(("id", "_no", "ref")):
        dup = values[values.duplicated(keep=False)]
        col["duplicated_values"] = {"rows": int(len(dup)), "distinct": int(dup.nunique())}

    # long free text: where hidden instructions could be
    long = values[values.str.len() > 60]
    if len(long):
        col["long_text"] = {"count": int(len(long)), "examples": long.head(3).tolist()}
    return col


def profile_table(df: pd.DataFrame, name: str) -> dict:
    return {
        "table": name,
        "rows": len(df),
        "columns": len(df.columns),
        "exact_duplicate_rows": int(df.duplicated().sum()),
        "column_profiles": [profile_column(c, df[c]) for c in df.columns],
    }


def profile_file(file: Path) -> dict:
    return profile_table(read_csv_raw(file), Path(file).stem)


def render(profile: dict) -> str:
    """The readable version: this is what a person (or the AI) reads."""
    out = [f"TABLE {profile['table']}: {profile['rows']} rows, {profile['columns']} columns, "
           f"{profile['exact_duplicate_rows']} exact duplicate rows"]
    for c in profile["column_profiles"]:
        nulls = f"{c['blank']} blank"
        if c["fake_nulls"]:
            nulls += ", fake nulls " + ", ".join(f"{k!r}×{v}" for k, v in c["fake_nulls"].items())
        out.append(f"\n{c['name']!r}  [{c['kind']}]  {c['unique']} unique, {nulls}")
        shapes = ", ".join(f"{s['shape']} ×{s['count']} (e.g. {s['example']!r})" for s in c["shapes"])
        out.append(f"  shapes: {shapes}" + (f", +{c['other_shapes']} other" if c["other_shapes"] else ""))
        if "top_values" in c:
            out.append("  values: " + ", ".join(f"{k!r}×{v}" for k, v in c["top_values"].items()))
        else:
            out.append(f"  samples: {c['samples']}")
        if sd := c.get("slash_dates"):
            out.append(f"  NN/NN/NN dates: {sd['total']} total; only day-first {sd['only_day_first']}, "
                       f"only month-first {sd['only_month_first']}, AMBIGUOUS {sd['ambiguous']}, "
                       f"2-digit year {sd['two_digit_year']}")
        if (ud := c.get("unparseable_dates")) and ud["count"]:
            out.append(f"  unparseable dates: {ud['count']} e.g. {ud['examples']}")
        if nm := c.get("numbers"):
            out.append(f"  numbers: min {nm['min']:g}, median {nm['median']:g}, max {nm['max']:g}, "
                       f"negative {nm['negative']}, whole numbers only: {nm['all_whole_numbers']}")
        if dv := c.get("duplicated_values"):
            if dv["rows"]:
                out.append(f"  duplicated values: {dv['distinct']} values appear more than once ({dv['rows']} rows)")
        if c.get("extra_spaces"):
            out.append(f"  extra spaces: {c['extra_spaces']} values")
        if lt := c.get("long_text"):
            out.append(f"  long text: {lt['count']} values, e.g. {lt['examples'][:1]}")
    return "\n".join(out)
