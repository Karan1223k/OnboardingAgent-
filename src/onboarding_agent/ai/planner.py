"""Step 2a: the AI reads the profile + schema and returns a PLAN.

The plan is the AI's understanding of the client's files: which column is which field (with
confidence and a reason), how to read dates and amounts, what to ignore, and what to ask a human.

The AI's answer is never trusted blindly: `parse_plan` checks it and repairs what it safely can
(unknown columns removed, a column used twice kept only for its most confident field, missing
fields added as "not found").
"""

from __future__ import annotations

import json
import re

import yaml

from onboarding_agent.ai import prompts
from onboarding_agent.ai.llm import LLM, AIError
from onboarding_agent.profiler import profile_table, render


def schema_text(schema: dict) -> str:
    return yaml.safe_dump(schema, sort_keys=False)


def profile_text(messy: dict) -> str:
    return "\n\n".join(render(profile_table(df, name)) for name, df in messy.items())


def plan_prompt(messy: dict, schema: dict) -> str:
    return prompts.PLAN.format(schema=schema_text(schema), security=prompts.SECURITY, profile=profile_text(messy))


def extract_json(text: str) -> dict:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise AIError("AI answer contained no JSON object")
    return json.loads(text[start:end + 1])


def _d(x) -> dict:
    """The AI's JSON may have the wrong shape anywhere: treat anything that isn't a dict as empty."""
    return x if isinstance(x, dict) else {}


def parse_plan(raw: dict, schema: dict, messy: dict) -> tuple[dict, list[str]]:
    """Check the AI's plan against reality. Returns (clean plan, list of fixes we had to make)."""
    fixes: list[str] = []
    plan = {"mapping": {}, "ignored_columns": {}, "settings": {}, "questions": [], "warnings": []}
    for table, tspec in schema["tables"].items():
        real_cols = list(messy[table].columns)
        given = _d(_d(raw.get("mapping")).get(table))
        entries = {}
        for f in tspec["fields"]:
            e = given.get(f) or {}
            if isinstance(e, list):
                e = {"columns": e}
            e = _d(e)
            cols = [c for c in (e.get("columns") or []) if isinstance(c, str)]
            unknown = [c for c in cols if c not in real_cols]
            if unknown:
                fixes.append(f"{table}.{f}: column(s) {unknown} don't exist; removed")
            cols = [c for c in cols if c in real_cols]
            try:
                conf = float(e.get("confidence", 0.5))
            except (TypeError, ValueError):
                conf = 0.5
            entries[f] = {"columns": cols, "confidence": conf, "reason": str(e.get("reason", ""))}
        # a column may be used for only one field: keep it where the AI was most confident
        owner: dict[str, str] = {}
        for f, e in sorted(entries.items(), key=lambda kv: -kv[1]["confidence"]):
            for c in list(e["columns"]):
                if c in owner:
                    e["columns"].remove(c)
                    fixes.append(f"{table}: column {c!r} was mapped to both {owner[c]} and {f}; kept {owner[c]}")
                else:
                    owner[c] = f
        plan["mapping"][table] = entries
        ignored = _d(raw.get("ignored_columns")).get(table) or []
        ignored = ignored if isinstance(ignored, list) else []
        plan["ignored_columns"][table] = [c for c in ignored if c in real_cols and c not in owner]

    s = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
    order = s.get("date_order")
    if isinstance(order, str):              # Gemma sometimes writes one value for all dates ("DMY")
        fixes.append(f"date_order was one value ({order!r}); applied it to every date field")
    dates = {}
    for table, tspec in schema["tables"].items():
        for f, spec in tspec["fields"].items():
            if spec["type"] == "date":
                v = str(order if isinstance(order, str) else
                        (order if isinstance(order, dict) else {}).get(f"{table}.{f}", "UNSURE")).upper()
                dates[f"{table}.{f}"] = v if v in ("DMY", "MDY", "NONE", "UNSURE") else "UNSURE"
    plan["settings"] = {
        "date_order": dates,
        "amount_in_cents": s.get("amount_in_cents", "UNSURE"),
        "decimal_comma": s.get("decimal_comma", "UNSURE"),
    }
    qs = raw.get("questions") if isinstance(raw.get("questions"), list) else []
    for i, q in enumerate(qs, start=1):
        if isinstance(q, dict) and q.get("question"):
            plan["questions"].append({
                "id": str(q.get("id") or f"q{i}"), "type": str(q.get("type", "other")),
                "target": str(q.get("target", "")), "question": str(q["question"]), "why": str(q.get("why", "")),
            })
    ws = raw.get("warnings") or []
    plan["warnings"] = [str(w) for w in (ws if isinstance(ws, list) else [ws])]
    return plan, fixes


def mapping_only(plan: dict) -> dict:
    """The plan's mapping in the scorer's format: {table: {field: [columns]}}."""
    return {t: {f: e["columns"] for f, e in fields.items()} for t, fields in plan["mapping"].items()}


def make_plan(llm: LLM, messy: dict, schema: dict) -> tuple[dict, list[str]]:
    prompt = plan_prompt(messy, schema)
    context = {"messy": messy, "schema": schema}
    text = llm.complete(prompt, task="plan", json_mode=True, context=context)
    try:
        raw = extract_json(text)
    except (json.JSONDecodeError, AIError):
        llm.forget(prompt, json_mode=True)     # never keep an unusable answer in the cache
        # one retry, telling the model what went wrong
        text = llm.complete(prompt + "\n\nYour previous answer was not valid JSON. Return ONLY the JSON object.",
                            task="plan", json_mode=True, context=context)
        try:
            raw = extract_json(text)
        except (json.JSONDecodeError, AIError):
            llm.forget(prompt + "\n\nYour previous answer was not valid JSON. Return ONLY the JSON object.", json_mode=True)
            raise AIError(f"AI answer contained no valid JSON object; starts: {text[:200]!r}")
    return parse_plan(raw, schema, messy)
