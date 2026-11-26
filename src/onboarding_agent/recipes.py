"""Recipes: clean next month's file from the same client WITHOUT calling the AI.

A recipe is what the agent produced for a client once a human approved it:
  the mapping, the human's answers, the cleaning code, and a FINGERPRINT of the file it was made for
  (column names, and the value shapes seen in each mapped column).

Next month:
  1. DRIFT CHECK: compare the new file with the fingerprint. A missing column, or values in shapes never
     seen before (e.g. a new date style), means the client changed its export: the recipe is NOT applied
     blindly. The agent should run again (with the old recipe as a starting point) and a human re-approves.
  2. Otherwise: run the saved code in the sandbox and validate. No AI call: instant, free, and the same
     result every time.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from onboarding_agent.ai.sandbox import run_code
from onboarding_agent.common import load_schema, read_json, write_json
from onboarding_agent.profiler import shape
from onboarding_agent.validator import validate

NEW_SHAPE_SHARE = 0.01   # >1% of a column's values in a never-seen shape = drift


def fingerprint(messy: dict, mapping: dict) -> dict:
    fp = {}
    for table, df in messy.items():
        cols = {c for cs in mapping.get(table, {}).values() for c in cs}
        fp[table] = {"columns": list(df.columns),
                     "shapes": {c: sorted(Counter(df[c].map(shape)).keys())[:200] for c in cols if c in df.columns}}
    return fp


def save_recipe(run_dir: Path, messy: dict, recipe_dir: Path, client_id: str) -> Path:
    """Turn an approved agent run (outputs/<system>/<client>) into a recipe."""
    mapping = read_json(run_dir / "mapping.json")
    recipe = {
        "client_id": client_id,
        "mapping": mapping,
        "answers": read_json(run_dir / "answers.json") if (run_dir / "answers.json").exists() else [],
        "waivers": read_json(run_dir / "run_log.json").get("waivers", []) if (run_dir / "run_log.json").exists() else [],
        "fingerprint": fingerprint(messy, mapping),
    }
    recipe_dir.mkdir(parents=True, exist_ok=True)
    write_json(recipe_dir / "recipe.json", recipe)
    (recipe_dir / "code.py").write_text((run_dir / "code.py").read_text())
    return recipe_dir


def check_drift(recipe: dict, messy: dict) -> list[str]:
    problems = []
    for table, fp in recipe["fingerprint"].items():
        df = messy[table]
        for col in {c for cs in recipe["mapping"].get(table, {}).values() for c in cs}:
            if col not in df.columns:
                problems.append(f"{table}: column {col!r} is gone (columns now: {list(df.columns)})")
                continue
            seen = set(fp["shapes"].get(col, []))
            shapes = df[col].map(shape)
            new = shapes[~shapes.isin(seen)]
            if len(df) and len(new) / len(df) > NEW_SHAPE_SHARE:
                problems.append(f"{table}.{col}: {len(new)} values in new shapes, e.g. "
                                f"{df.loc[new.index[:3], col].tolist()}")
        added = [c for c in df.columns if c not in fp["columns"]]
        if added:
            problems.append(f"{table}: new columns {added}")
    return problems


def apply_recipe(recipe_dir: Path, messy: dict, out_dir: Path) -> dict:
    """Clean a new file with a saved recipe. Returns a small status dict and writes outputs like any system."""
    from onboarding_agent.ai.agent import _accounting
    from onboarding_agent.systems import _save

    recipe = read_json(recipe_dir / "recipe.json")
    out_dir.mkdir(parents=True, exist_ok=True)
    drift = check_drift(recipe, messy)
    status = {"client": recipe["client_id"], "ai_calls": 0, "drift": drift}
    if drift:
        status["status"] = "drift_detected"
        write_json(out_dir / "recipe_run.json", status)
        return status
    result = run_code((recipe_dir / "code.py").read_text(), messy)
    if not result.ok:
        status.update(status="crashed", error=result.error)
    else:
        acc = _accounting(messy, result.tables, result.report)
        report = validate(result.tables, load_schema(), acc, set(recipe["waivers"]))
        _save(out_dir, result.tables, acc, recipe["mapping"])
        write_json(out_dir / "validation.json", report.to_dict())
        status.update(status="passed" if report.passed else "failed_validation", seconds=result.seconds)
    write_json(out_dir / "recipe_run.json", status)
    return status


if __name__ == "__main__":  # pragma: no cover
    print(json.dumps(read_json(Path("recipes/client_08/recipe.json"))["fingerprint"], indent=1)[:500])
