"""Step 2b: the AI writes the cleaning code, and rewrites it when something goes wrong."""

from __future__ import annotations

import json
import re

from onboarding_agent.ai import prompts
from onboarding_agent.ai.llm import LLM, AIError
from onboarding_agent.ai.planner import profile_text, schema_text


def extract_code(text: str) -> str:
    blocks = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len).strip() + "\n"
    if "def clean" in text:
        return text.strip() + "\n"
    raise AIError("AI answer contained no Python code")


def _answers_text(answers: list[dict]) -> str:
    if not answers:
        return "(none)"
    return "\n".join(f"- {a['question']}\n  ANSWER: {a['answer']}" for a in answers)


def _plan_text(plan: dict) -> str:
    return json.dumps({k: plan[k] for k in ("mapping", "ignored_columns", "settings")}, indent=1)


def write_code(llm: LLM, plan: dict, answers: list[dict], messy: dict, schema: dict) -> str:
    prompt = prompts.CODE.format(
        schema=schema_text(schema), helpers=prompts.HELPERS, contract=prompts.CONTRACT,
        security=prompts.SECURITY, plan=_plan_text(plan), answers=_answers_text(answers),
        profile=profile_text(messy),
    )
    text = llm.complete(prompt, task="code", context={"plan": plan, "answers": answers, "schema": schema})
    return extract_code(text)


def repair_code(llm: LLM, code: str, problem: str, plan: dict, answers: list[dict], schema: dict) -> str:
    prompt = prompts.REPAIR.format(
        schema=schema_text(schema), helpers=prompts.HELPERS, contract=prompts.CONTRACT,
        plan=_plan_text(plan), answers=_answers_text(answers), code=code, problem=problem,
    )
    text = llm.complete(prompt, task="repair",
                        context={"plan": plan, "answers": answers, "schema": schema, "code": code, "problem": problem})
    return extract_code(text)
