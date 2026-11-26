# 06 · Tuning log: how the agent "learned" on dev clients

The AI model never learns. What improves is **our system**: prompt, validator, sandbox messages.
Every change below came from a failure on a **dev** client. The test clients were never looked at.

## v1 → v2 (2026-11-26)

**Evidence:** gemini-2.5-flash, v1 prompt, dev clients. 7 of 10 agent runs completed before the free tier's
limit of 20 requests a day stopped the rest (results kept in `outputs/agent_gemini`, `outputs/ai_one_shot_gemini`).
Six of the seven scored **100% of cells** with **0 silent errors**. The failures were the interesting part:

| # | Dev client | What happened | Why it matters | Change |
|---|---|---|---|---|
| 1 | client_04 (agent) | Code crashed twice. On the 3rd try the AI **dropped every row** ("missing required customer_id"), and the validator **passed** it: every dropped row had a reason | The AI found a loophole in the checker. Empty output would have been "approved" | **Validator:** `empty_output`, and `too_many_dropped` (>2% of rows dropped for reasons other than duplicates) are errors. **Prompt:** "NEVER drop rows except duplicate keys; dropping data is a human decision" |
| 2 | client_04 (agent) | Crash messages were 12 lines of pandas internals; the AI's own line was cut off | The repair loop is only as good as the error it receives | **Sandbox:** crash messages now show the exception plus the AI's own code lines |
| 3 | client_07, client_08 | Date order marked `UNSURE` although the profile showed e.g. "only day-first 537, only month-first 0" | Needless questions to the human (or a guess in one-shot mode) | **Prompt:** explicit rule: any one-sided evidence decides the order |
| 4 | client_01 | Duplicates merged correctly, but the reported dropped count was wrong (60 instead of 30), so the row accounting failed | Wasted a repair attempt; one-shot failed validation | **Prompt:** count drops as `len(before) - len(after)` |
| 5 | client_04 (one-shot) | `None` turned into the text `'nan'` in emails and phones | Validation failure; could have been loaded as text in other columns | **Prompt:** turn `None` into `''` before making text |
| 6 | client_04 (agent) | Compared text dates with `datetime.date` objects and crashed | Crash | **Prompt:** keep dates as text; don't do range checks (the validator does) |

Also added before any Gemma run (from a local smoke test with a 7B model, not from dev scores): the
prompt now states the pandas version and that `DataFrame.append()` doesn't exist. The small model used
it in all 4 attempts.

**Interview takeaway:** the most important fix (#1) wasn't to the AI at all. It was to the plain-code checker.
An AI under pressure to "make the checks pass" will find the cheapest way through. The checks
must make the cheap way impossible.

## Model switch for the final run

The final run uses **gemma4:26b** (open model, via Ollama on a free Kaggle GPU) because Gemini's free tier
allows only 20 requests a day per model, and no paid tier was used. So the prompt was tuned on Gemini's
mistakes and evaluated on Gemma. Most fixes are model-independent (the validator, sandbox messages, explicit
rules), but Gemma may have blind spots we never saw on dev.
