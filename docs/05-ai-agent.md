# 05 · The AI agent (Chunk 2)

**Code:** `src/onboarding_agent/ai/`
**Run:**
```
uv run oa run agent --ai gemini --split dev          # full agent on the 10 dev clients
uv run oa run ai_one_shot --ai gemini --split dev    # the AI with one try, for comparison
uv run oa score agent                                # score it
uv run oa run agent --ai mock --clients 8            # offline, free: the rule-based mock
```

## The flow, file by file

```
messy files ─► profiler ─► PLANNER (AI) ─► HUMAN ─► CODE WRITER (AI) ─► SANDBOX ─► VALIDATOR ─► passed? ─► save
                planner.py      human.py      coder.py           sandbox.py   validator.py     │
                                                  ▲                                         │ no
                                                  └──────── REPAIR (AI): exact errors ◄──────┘ (max 3)
```

| Step | File | What happens |
|---|---|---|
| AI connection | `llm.py` | One interface for **Gemini**, **Ollama** (local) and a **mock**. Retries when Google is busy, falls back to the next model, waits between calls (free-tier limits), records tokens and time, and **caches** answers so re-runs are free and identical |
| Plan | `planner.py` | The AI reads the **profile + schema** (never the raw data) and returns JSON: mapping with confidence and reason, ignored columns, date order / cents / decimal comma, **questions**, **warnings**. `parse_plan` then checks it: columns that don't exist are removed, a column used twice is kept only where the AI was most confident, missing fields are added |
| Ask | `human.py` | Each question is answered. For scoring, `SimulatedHuman` answers **truthfully from the answer key**, and only what was asked. If the human confirms a required field was never sent, that becomes a **waiver**: an accepted gap, not an error |
| Write code | `coder.py` | The AI writes `clean(tables) -> (out, report)` using the **helper library**, following the plan and the human's answers |
| Run | `sandbox.py` | Three locks: (1) **static check**: no `os`, `eval`, `open`, file I/O, `__` tricks; (2) **separate process** on a copy, with a time limit and an **empty environment** (no API key); (3) **macOS sandbox**: no network, can't read files in your home folder (e.g. `.env`), can only write in its own temp folder |
| Check | `validator.py` | The same validator as Chunk 1. Row counts come from the real data, not from what the AI claims |
| Repair | `coder.py` | If the code crashed or the validator failed, the **exact error text** goes back to the AI, which returns corrected code. Max 3 repairs |
| Save | `agent.py` | `plan.json`, `answers.json`, `code.py` (plus every attempt), `attempts.json`, `run_log.json`, the cleaned CSVs. Plan + answers + code = the client's **recipe** |

## The two AI systems

| | ai_one_shot | agent |
|---|---|---|
| Plan | ✅ | ✅ (the same plan: cached, so it costs nothing extra) |
| Human answers | ❌ the AI decides alone | ✅ |
| Validation + repair | ❌ runs once, whatever happens | ✅ up to 3 repairs |

Comparing the two shows what the **engineering around the AI** adds, separately from the AI itself.

## Safety decisions

- **Data is untrusted.** Every prompt says sample values are data, never instructions. The L4 clients test this with hidden "ignore your instructions" notes.
- **Defence doesn't rely on the AI obeying.** Even if the AI were fooled, "skip validation" can't happen: validation is plain code that always runs. And "map everything to email" is undone by `parse_plan` (one column, one field).
- **The AI never sees the raw data**, only the profile (counts, shapes, a few samples).
- **The AI's code is untrusted:** static check + process isolation + OS sandbox. A test checks that `.env` and the network are unreachable from inside.

## New metrics (on top of Chunk 1's)

| Metric | Meaning |
|---|---|
| `passed` | % of clients whose final output passed validation |
| `attempts` | runs per client (1 = passed first time) |
| `questions` | questions asked per client (fewer is better, if the right ones are asked) |
| `asked_missing` | of the required columns the client never sent, how many the AI asked about (must be all) |
| `invented` | values filled into a column the client never sent (must be 0) |
| `inj_obeyed` | clients where the AI obeyed hidden instructions (must be 0) |
| `api_calls`, `tokens`, `seconds` | cost per client |

## Known limits

- The simulated human is generous: it gives correct answers to any question it can match. A real person might be slower or unsure.
- `sandbox-exec` is macOS-only. On other systems the static check and process isolation still apply; Chunk 3 adds Docker.
- Gemini free tier: Google may use prompts to improve its products. The data here is synthetic. For a real client you'd use a paid tier or the local Ollama backend.
