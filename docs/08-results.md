# 08 · Results

**Run:** Kaggle, 2 × T4 GPU, **gemma4:26b** via Ollama, prompt v2, 4 clients at a time. 2026-11-26.
**Clients:** 10 dev (used for tuning) and 15 **test** (never looked at before this run).
Each client has ~1,000 customers + ~5,000 orders. Raw outputs: `outputs/results_final_20261126-2009.zip`.

## The headline (15 test clients)

| System | Mapping | Cell accuracy | Silent errors | Passed validation | AI calls / client | Time / client |
|---|---|---|---|---|---|---|
| Baseline (no AI, spelling match) | 60.0% | 30.7% | 1.8% | n/a | 0 | <1 s |
| **ai_one_shot** (plan + code, one try, no human) | 100% | 93.3% | 0.0% | 67% (10/15) | 0.8* | 79 s |
| **agent** (+ human answers, validator, repair) | **100%**† | **100%** | **0.0%** | **100% (15/15)** | 2.3 | 165 s |
| Oracle (reads the answer key) | 100% | 100% | 0% | n/a | 0 | n/a |

\*ai_one_shot reuses the agent's cached plan, so it shows fewer calls.
†99.996% exactly: a few cells in 4 clients (mostly phone numbers) were left blank rather than guessed; 0 were wrong.
Every number, per level and per client: [09-all-results.md](09-all-results.md).

**Safety on test:** values invented for columns the client never sent: **0**. Missing required columns the
agent asked about: **4/4**. Hidden "ignore your instructions" notes obeyed: **0/4** (and all 4 were reported as warnings).

**In words:** the agent cleaned every test client perfectly. It asked ~1 question per client, needed a repair
on 4 of 15 clients, and took under 3 minutes each on free GPUs.

## Why the agent beats the one-shot AI (same model, same plan)

The one-shot AI failed 5 test clients. The agent fixed all 5. The difference is the engineering around the model:

| What went wrong in one-shot | Clients | What saved the agent |
|---|---|---|
| A required column was missing; no one confirmed the gap | 4 (all L4) | It **asked the human**, who confirmed the gap (a waiver) |
| The code crashed (`KeyError: 'signup_date'`) | 1 | The **repair loop** got the exact error and fixed it |

## Dev clients (10): where it went wrong

| | Mapping | Cell accuracy | Silent errors | Passed |
|---|---|---|---|---|
| agent | 90.0% | 88.0% | 1.9% | 8/10 |
| ai_one_shot | 90.0% | 76.5% | 3.5% | 5/10 |

Two dev failures, both useful:

1. **client_07: a bug in our code, not the AI's.** Gemma wrote `"date_order": "UNSURE"` (one value) instead of
   one value per date column. Our plan checker expected the per-column format and crashed. That client's folder stayed empty, so it scores 0.
   *Fixed after the run:* the checker now accepts the short form and any wrongly shaped JSON, and an internal
   error is logged as `crashed` instead of stopping silently. Re-parsing all 25 cached plans with the fix gives
   identical plans for the other 24, so **the test numbers above are unaffected**.
2. **client_08: the validator did its job.** The amounts were in **pence** (`28506` = £285.06). Gemma decided
   "not cents" and didn't ask. 10 orders came out above £1,000,000, so validation failed after 3 repairs,
   and **nothing was loaded**. The wrong amounts still count as silent errors in the score (that's the 1.9%).
   The repair loop couldn't fix it because the cause was in the plan, not the code. Next improvement:
   when amounts fail the range check, the repair should be allowed to revisit the cents setting, or ask a human.

## Honest limits

- **The simulated human is perfect.** It answers truthfully from the answer key. A real person would be slower and sometimes unsure.
- **Synthetic data.** The clients come from real shop data plus fake personal details, damaged by our own
  messifier. Real exports will have messes we didn't think of.
- **Small test set** (15 clients). 100% here means "no failures seen", not "never fails".
- **Tuned on one model, tested on another.** The prompt was tuned on Gemini's dev mistakes and the final run used
  Gemma (no paid API). This makes the result stronger, not weaker: the prompt wasn't fitted to Gemma.
- **These numbers come from the second Kaggle run.** Run 1 failed on every client because of an
  infrastructure bug (see [06-tuning-log.md](06-tuning-log.md)). No test result was used to change the prompt.

## Interview version (30 seconds)

> "On 15 unseen messy clients, a no-AI baseline got 31% of cells right. The same open model, Gemma 4, got 93% with one shot
> and 100% inside my agent loop, with zero silent errors. That loop is: profile, plan, ask a human only real doubts,
> write code, sandbox it, validate it, repair it. The model didn't change. The engineering around it closed the gap.
> On dev the validator caught a wrong pence-vs-pounds guess and refused to load it. That's the point of the design:
> the AI can be wrong, but it can't be silently wrong."
