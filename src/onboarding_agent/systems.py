"""The "systems" we score. Each one turns a client's messy files into clean files.

  baseline : NO AI. Matches column names by spelling similarity, then cleans with naive settings.
  oracle   : cheats by reading the answer key. It's not a real system: it proves that every
             damage can be undone and that the scorer works (it should score ~100%).
  (Chunk 2 adds: ai_one_shot and the full agent.)

Every system writes the same thing to outputs/<system>/<client>/:
  customers.csv, orders.csv   the cleaned tables
  mapping.json                which messy column it used for each of our fields
  accounting.json             rows in / rows out / rows dropped and why
"""

from __future__ import annotations

import re
from pathlib import Path

from rapidfuzz import fuzz

from onboarding_agent.cleaning import CleanOptions, clean_all
from onboarding_agent.common import load_schema, path, read_csv_raw, read_json, write_json


def read_messy(client_dir: Path) -> dict:
    return {t: read_csv_raw(client_dir / f"{t}.csv") for t in ["customers", "orders"]}


def _norm(s: str) -> str:
    """'CUST_NM' -> 'cust nm', 'DateOfBirth' -> 'date of birth'."""
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def fuzzy_mapping(columns: list[str], fields: list[str], threshold: int = 60) -> dict[str, list[str]]:
    """Match each of our fields to the most similarly SPELLED messy column (one-to-one).

    This is what a quick script without any understanding would do. It gets 'Customer Name'
    -> full_name right, but has no chance with 'CUST_NM', 'born' or 'total_minor'.
    """
    scores = sorted(
        ((fuzz.WRatio(_norm(f), _norm(c)), f, c) for f in fields for c in columns),
        reverse=True,
    )
    mapping, used_f, used_c = {f: [] for f in fields}, set(), set()
    for score, f, c in scores:
        if score < threshold or f in used_f or c in used_c:
            continue
        mapping[f] = [c]
        used_f.add(f)
        used_c.add(c)
    return mapping


def run_baseline(client_dir: Path, out_dir: Path) -> None:
    schema = load_schema()
    messy = read_messy(client_dir)
    mapping = {t: fuzzy_mapping(list(messy[t].columns), list(schema["tables"][t]["fields"])) for t in messy}
    opts = CleanOptions(default_dayfirst=False, cents=False, decimal_comma=None, dedupe="exact")
    _save(out_dir, *clean_all(messy, mapping, schema, opts), mapping)


def run_oracle(client_dir: Path, out_dir: Path) -> None:
    schema = load_schema()
    key = read_json(client_dir / "answer_key.json")
    conv = key["conventions"]
    opts = CleanOptions(
        dayfirst={k: (v["slash_order"] == "DMY") if v["slash_order"] else None for k, v in conv["dates"].items()},
        default_dayfirst=None,
        cents=conv["amount"]["cents"],
        decimal_comma=conv["amount"]["decimal_comma"],
        dedupe="by_key",
    )
    messy = read_messy(client_dir)
    _save(out_dir, *clean_all(messy, key["mapping"], schema, opts), key["mapping"])


def _save(out_dir: Path, clean: dict, accounting: dict, mapping: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for t, df in clean.items():
        df.to_csv(out_dir / f"{t}.csv", index=False)
    write_json(out_dir / "mapping.json", mapping)
    write_json(out_dir / "accounting.json", accounting)


SYSTEMS = {"baseline": run_baseline, "oracle": run_oracle}


def run_system(name: str, client_dirs: list[Path]) -> Path:
    root = path("outputs_dir") / name
    for d in client_dirs:
        SYSTEMS[name](d, root / d.name)
    return root
