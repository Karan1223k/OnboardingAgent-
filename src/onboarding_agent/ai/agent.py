"""The AI systems, step by step.

  ai_one_shot:  plan -> write code -> run once.            (no human, no checking, no repair)
  agent:        plan -> ask the human -> write code -> run in sandbox -> validate
                     -> if anything failed: send the exact errors back -> repair (max 3) -> ...

Both save everything to outputs/<system>/<client>/ so a person can see exactly what happened:
  plan.json        the AI's mapping, settings, questions and warnings (+ fixes we applied)
  answers.json     the human's answers
  code.py          the final cleaning code (this, plus plan + answers, is the client's "recipe")
  attempts.json    each run: did it crash? what did the validator say?
  run_log.json     status, AI calls, tokens, seconds
  customers.csv, orders.csv, mapping.json, accounting.json   (same as every other system)
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from onboarding_agent.ai.coder import repair_code, write_code
from onboarding_agent.ai.human import SimulatedHuman
from onboarding_agent.ai.llm import LLM, AIError
from onboarding_agent.ai.planner import make_plan, mapping_only
from onboarding_agent.ai.prompts import PROMPT_VERSION
from onboarding_agent.ai.sandbox import run_code
from onboarding_agent.common import load_config, load_schema, read_json, write_json
from onboarding_agent.validator import validate


def _accounting(messy: dict, tables: dict, ai_report: dict) -> dict:
    """Row counts come from the real data, not from what the AI claims; reasons come from the AI."""
    acc = {}
    for t in messy:
        r = (ai_report or {}).get(t, {}) if isinstance(ai_report, dict) else {}
        dropped = r.get("dropped", {}) if isinstance(r.get("dropped"), dict) else {}
        acc[t] = {"rows_in": len(messy[t]), "rows_out": len(tables.get(t, [])),
                  "dropped": {str(k): int(v) for k, v in dropped.items() if str(v).lstrip("-").isdigit()},
                  "unparsed": r.get("unparsed", {})}
    return acc


def run_ai(client_dir: Path, out_dir: Path, llm: LLM, mode: str, human=None) -> dict:
    """Run one client through the one-shot AI ('one_shot') or the full agent ('agent').

    `human`: anything with .answer(question) -> dict. Default: SimulatedHuman (answers from the
    answer key, for scoring). The `oa onboard` command passes a real person at the terminal."""
    from onboarding_agent.systems import read_messy, _save

    schema = load_schema()
    cfg = load_config()["agent"]
    messy = read_messy(client_dir)
    start = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    log = {"mode": mode, "prompt_version": PROMPT_VERSION, "status": "", "error": ""}

    try:
        # 1. plan
        plan, fixes = make_plan(llm, messy, schema)
        write_json(out_dir / "plan.json", {**plan, "fixes_applied": fixes})
        write_json(out_dir / "mapping.json", mapping_only(plan))

        # 2. ask the human (agent only)
        answers, waivers = [], set()
        if mode == "agent" and plan["questions"]:
            human = human or SimulatedHuman(read_json(client_dir / "answer_key.json"))
            answers = [human.answer(q) for q in plan["questions"]]
            waivers = {a["waive"] for a in answers if a["waive"]}
        write_json(out_dir / "answers.json", answers)

        # 3. write code, run it, check it, repair it
        code = write_code(llm, plan, answers, messy, schema)
        attempts, best = [], None
        max_runs = 1 + (cfg["max_repairs"] if mode == "agent" else 0)
        for n in range(max_runs):
            result = run_code(code, messy, timeout=cfg["sandbox_timeout_seconds"])
            entry = {"attempt": n + 1, "ran": result.ok, "stage": result.stage, "seconds": result.seconds}
            if result.ok:
                acc = _accounting(messy, result.tables, result.report)
                report = validate(result.tables, schema, acc, waivers)
                best = (result.tables, acc, report)
                entry.update(passed=report.passed, errors=len(report.errors), validation=report.to_text())
                problem = None if report.passed else "The code ran, but the validator found problems:\n" + report.to_text()
            else:
                entry.update(passed=False, error=result.error)
                problem = f"The code did not run ({result.stage}):\n{result.error}"
            attempts.append(entry)
            (out_dir / f"code_attempt{n + 1}.py").write_text(code)
            if problem is None or n == max_runs - 1:
                break
            code = repair_code(llm, code, problem, plan, answers, schema)
        (out_dir / "code.py").write_text(code)
        write_json(out_dir / "attempts.json", attempts)

        if best is None:
            log["status"] = "crashed"          # no attempt produced data: nothing is loaded
        else:
            tables, acc, report = best
            _save(out_dir, tables, acc, mapping_only(plan))
            write_json(out_dir / "validation.json", report.to_dict())
            log["status"] = "passed" if report.passed else "failed_validation"
        log.update(attempts=len(attempts), questions=len(plan["questions"]), waivers=sorted(waivers),
                   warnings=plan["warnings"], plan_fixes=fixes)
    except (AIError, json.JSONDecodeError) as e:
        log.update(status="ai_error", error=str(e)[:500])
    except Exception as e:  # a bug on our side must not kill the whole run silently (Kaggle run 2, client_07)
        log.update(status="crashed", error=f"internal error: {type(e).__name__}: {e}"[:500])
    log.update(usage=llm.usage(), seconds=round(time.time() - start, 1))
    write_json(out_dir / "run_log.json", log)
    return log
