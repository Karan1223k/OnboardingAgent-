"""The product: what a person runs for a real client.

  oa onboard <folder> --client acme    first file from a client: AI agent + your answers + approval -> load
  oa monthly <folder> --client acme    next file: saved recipe (no AI); drift -> stop and tell you

<folder> holds the client's customers.csv and orders.csv. Everything is written to
outputs/onboard/<client>/<run>/ (report.html, code, plan...) and recipes/<client>/.
"""

from __future__ import annotations

import time
from pathlib import Path

from onboarding_agent.common import ROOT, load_schema, read_csv_raw, read_json
from onboarding_agent.loader import load
from onboarding_agent.report import build_report
from onboarding_agent.systems import read_messy

DB = ROOT / "outputs" / "warehouse.db"
RECIPES = ROOT / "recipes"


def _approve_and_load(client: str, run_dir: Path, ask, say, auto_approve: bool) -> bool:
    report = build_report(run_dir, client)
    say(f"\n📄 Report: {report}")
    val = read_json(run_dir / "validation.json") if (run_dir / "validation.json").exists() else {"passed": False}
    if not val["passed"]:
        say("❌ The data did NOT pass the checks, so it can't be loaded. See the report.")
        return False
    if not auto_approve and ask("✅ Checks passed. Approve and load into the database? [y/N] ").strip().lower() != "y":
        say("Not loaded.")
        return False
    tables = {t: read_csv_raw(run_dir / f"{t}.csv") for t in load_schema()["tables"]}
    counts = load(client, tables, DB, validation_passed=True)
    say(f"📦 Loaded into {DB.name}: " + ", ".join(f"{n} {t}" for t, n in counts.items()))
    return True


def onboard(folder: Path, client: str, backend: str | None = None, ask=input, say=print,
            auto_approve: bool = False) -> dict:
    from onboarding_agent.ai.agent import run_ai
    from onboarding_agent.ai.human import TerminalHuman
    from onboarding_agent.ai.llm import make_llm
    from onboarding_agent.recipes import save_recipe

    run_dir = ROOT / "outputs" / "onboard" / client / time.strftime("%Y%m%d-%H%M%S")
    say(f"🔎 Profiling and planning {client} ... (the AI only sees a summary of the data)")
    log = run_ai(folder, run_dir, make_llm(backend), "agent", human=TerminalHuman(ask, say))
    say(f"Agent finished: {log['status']} after {log.get('attempts', 0)} attempt(s), "
        f"{log['usage']['api_calls']} AI calls, {log['seconds']} s")
    if log.get("warnings"):
        say("⚠️  " + "\n⚠️  ".join(log["warnings"]))
    loaded = _approve_and_load(client, run_dir, ask, say, auto_approve)
    if loaded:
        save_recipe(run_dir, read_messy(folder), RECIPES / client, client)
        say(f"💾 Recipe saved: next month run `oa monthly <folder> --client {client}` (no AI needed)")
    return {"status": log["status"], "loaded": loaded, "run_dir": str(run_dir)}


def monthly(folder: Path, client: str, ask=input, say=print, auto_approve: bool = False) -> dict:
    from onboarding_agent.recipes import apply_recipe

    if not (RECIPES / client / "recipe.json").exists():
        say(f"No recipe for {client} yet: run `oa onboard` first.")
        return {"status": "no_recipe"}
    run_dir = ROOT / "outputs" / "onboard" / client / ("monthly-" + time.strftime("%Y%m%d-%H%M%S"))
    st = apply_recipe(RECIPES / client, read_messy(folder), run_dir)
    if st["status"] == "drift_detected":
        say("🛑 The client's file changed shape since the recipe was made. Not loading anything:")
        for d in st["drift"]:
            say(f"   - {d}")
        say(f"   Run `oa onboard {folder} --client {client}` to update the recipe (you'll review it again).")
        return {"status": "drift_detected", "loaded": False}
    say(f"Recipe applied: {st['status']} (0 AI calls)")
    return {"status": st["status"], "loaded": _approve_and_load(client, run_dir, ask, say, auto_approve)}
