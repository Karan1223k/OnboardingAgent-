"""Score a system's cleaned output against the clean truth, cell by cell.

For every cell of the truth (except the primary key, used to line rows up), the output is:
  correct       same value (both empty also counts as correct)
  silent error  the output has a value, but it's WRONG   <- the worst outcome: bad data, no warning
  blank         the output is empty where the truth has a value (lost, but at least not wrong)
Rows the output doesn't have at all count as blank. Extra rows (duplicates left in, or ids that
don't exist) are counted separately.

Columns the client never sent (answer key "unrecoverable") are left out of cell accuracy: no
system can recover them. The right behaviour there is to ask a human (scored in Chunk 2).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from onboarding_agent.cleaners import parse_bool, parse_money
from onboarding_agent.common import load_schema, path, read_csv_raw, read_json, write_json


def _canon(value: str, ftype: str) -> str:
    """Make equal values compare equal: '1234.5' == '1234.50', 'true' == 'True'."""
    v = str(value).strip()
    if v == "":
        return ""
    if ftype == "money":
        n = parse_money(v)
        return "" if n is None else f"{n:.2f}"
    if ftype == "bool":
        b = parse_bool(v)
        return v if b is None else str(b)
    if ftype == "date":
        return v[:10]
    return v


def score_table(table: str, truth: pd.DataFrame, out: pd.DataFrame | None, schema: dict,
                skip_fields: set[str]) -> dict:
    spec = schema["tables"][table]
    pk, fields = spec["primary_key"], spec["fields"]
    scored = [f for f in fields if f != pk and f not in skip_fields]

    if out is None or pk not in out.columns:
        out = pd.DataFrame(columns=list(fields))
    out = out.astype(str)
    for f in fields:
        if f not in out.columns:
            out[f] = ""

    no_id_rows = int((out[pk] == "").sum())          # rows we can't match to anything
    out = out[out[pk] != ""]
    dup_rows = int(out[pk].duplicated().sum())      # same id twice = duplicate not removed
    first = out.drop_duplicates(pk)
    unknown_rows = int((~first[pk].isin(truth[pk])).sum())
    merged = truth.merge(first, on=pk, how="left", suffixes=("_t", "_o"), indicator=True)
    found = merged["_merge"] == "both"

    per_field, totals = {}, {"cells": 0, "correct": 0, "silent": 0, "blank": 0, "matched_cells": 0}
    for f in scored:
        ftype = fields[f]["type"]
        t = merged[f + "_t"].map(lambda v: _canon(v, ftype))
        o = merged[f + "_o"].fillna("").map(lambda v: _canon(v, ftype))
        correct = (t == o) & found
        silent = found & (o != "") & (t != o)
        blank = ~correct & ~silent
        per_field[f] = round(float(correct.mean()), 4)
        totals["cells"] += len(t)
        totals["correct"] += int(correct.sum())
        totals["silent"] += int(silent.sum())
        totals["blank"] += int(blank.sum())
        totals["matched_cells"] += int(found.sum())

    return {
        "rows_truth": len(truth),
        "rows_output": len(out) + no_id_rows,
        "rows_without_id": no_id_rows,
        "rows_missing": int((~found).sum()),
        "duplicate_rows_left": dup_rows,
        "unknown_rows": unknown_rows,
        "field_accuracy": per_field,
        **totals,
    }


def mapping_accuracy(predicted: dict, key_mapping: dict) -> float:
    """Share of our fields mapped to exactly the right messy column(s)."""
    right = total = 0
    for table, fields in key_mapping.items():
        for f, cols in fields.items():
            total += 1
            right += sorted(predicted.get(table, {}).get(f, [])) == sorted(cols)
    return round(right / total, 4) if total else 0.0


def score_client(client_dir: Path, output_dir: Path, schema: dict | None = None) -> dict:
    schema = schema or load_schema()
    key = read_json(client_dir / "answer_key.json")
    result = {"client": key["client_id"], "split": key["split"], "level": key["level"]}
    cells = correct = silent = blank = matched = rows = rows_found = 0
    tables = {}
    for table in schema["tables"]:
        truth = read_csv_raw(client_dir / "truth" / f"{table}.csv")
        out_file = output_dir / f"{table}.csv"
        out = read_csv_raw(out_file) if out_file.exists() else None
        skip = {u.split(".")[1] for u in key["unrecoverable"] if u.startswith(table + ".")}
        s = score_table(table, truth, out, schema, skip)
        tables[table] = s
        cells, correct, silent, blank = cells + s["cells"], correct + s["correct"], silent + s["silent"], blank + s["blank"]
        matched += s["matched_cells"]
        rows, rows_found = rows + s["rows_truth"], rows_found + s["rows_truth"] - s["rows_missing"]

    mapping_file = output_dir / "mapping.json"
    result.update({
        "mapping_acc": mapping_accuracy(read_json(mapping_file), key["mapping"]) if mapping_file.exists() else 0.0,
        "row_match": round(rows_found / rows, 4),
        # of the rows it could identify, how many values are right
        "value_acc": round(correct / matched, 4) if matched else 0.0,
        "cell_acc": round(correct / cells, 4),
        "silent_err": round(silent / cells, 4),
        "blank": round(blank / cells, 4),
        "dup_rows_left": sum(t["duplicate_rows_left"] for t in tables.values()),
        "rows_missing": sum(t["rows_missing"] for t in tables.values()),
        "tables": tables,
    })
    return result


METRICS = ["mapping_acc", "row_match", "value_acc", "cell_acc", "silent_err", "blank", "dup_rows_left"]


def summarize(results: list[dict]) -> pd.DataFrame:
    """Average scores by split and level (plus an 'all' row per split)."""
    df = pd.DataFrame([{k: r[k] for k in ["client", "split", "level", *METRICS]} for r in results])
    rows = []
    for split, g in df.groupby("split", sort=False):
        for level, gl in g.groupby("level"):
            rows.append({"split": split, "level": f"L{level}", "clients": len(gl), **gl[METRICS].mean().to_dict()})
        rows.append({"split": split, "level": "all", "clients": len(g), **g[METRICS].mean().to_dict()})
    out = pd.DataFrame(rows)
    for m in ["mapping_acc", "row_match", "value_acc", "cell_acc", "silent_err", "blank"]:
        out[m] = (out[m] * 100).round(1)
    out["dup_rows_left"] = out["dup_rows_left"].round(1)
    return out


def score_system(system: str, client_dirs: list[Path]) -> tuple[list[dict], pd.DataFrame]:
    schema = load_schema()
    root = path("outputs_dir") / system
    results = [score_client(d, root / d.name, schema) for d in client_dirs]
    table = summarize(results)
    scores_dir = path("outputs_dir") / "scores"
    write_json(scores_dir / f"{system}.json", results)
    (scores_dir / f"{system}.md").write_text(
        f"# Scores: {system}\n\n(percentages; silent_err and blank are % of all scored cells)\n\n"
        + table.to_markdown(index=False) + "\n"
    )
    return results, table
