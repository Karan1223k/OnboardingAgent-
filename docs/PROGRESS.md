# Progress

Any new session should read this file first.

## Chunk 1: Foundation ✅ (2026-11-25)

Built:
- [x] Project setup: Python 3.12, uv, git, `config.yaml`, `oa` command
- [x] Target schema: `config/schema.yaml` (customers 8 fields, orders 6 fields)
- [x] Clean truth pool from UCI Online Retail II + Faker: 5,916 customers, 44,766 orders
- [x] Messifier: 20 damages over 4 levels; 25 clients (10 dev, 15 test), ~1,000 customers + ~5,000 orders each, with answer keys
- [x] Helper library (`cleaners.py`)
- [x] Profiler
- [x] Validator (9 kinds of checks)
- [x] Cleaning engine + baseline (no AI) + oracle (answer key)
- [x] Scoring: mapping, row match, value accuracy, cell accuracy, silent errors, blanks, duplicates
- [x] 62 tests passing
- [x] Docs 00–04

Results: the oracle scores 100% everywhere. The baseline on test clients: mapping 65.7%, cell accuracy 34.1%, silent errors 4.4%.

Decisions made along the way:
- Order amounts are stored as `amount` + `currency` (GBP/EUR/USD), not "amount_usd".
- Names are stored in Title Case, so case damage can always be undone.
- 2-digit years: 00–30 → 2000s, 31–99 → 1900s (birth years 1940–2006 in the truth).
- Every L4 client gets all four traps. "Decimal comma" appears only in test clients (dev L4 clients use cents, which can't be combined with it). This is kept on purpose as one unseen-style check.
- Added `row_match` and `value_acc` metrics: the baseline often can't find the id column, which zeroes a whole table and hid every other result.
- The baseline matches column names by spelling only (no synonym list), so that it's a true "no understanding" bar.

## Chunk 2: Brain ✅ done (2026-11-27)

- [x] AI wrapper: Gemini, Ollama, mock; retries, model fallback, cache, usage tracking
- [x] Planner (+ `parse_plan` checks), simulated human, code writer, repair loop (max 3)
- [x] Sandbox: static check, isolated process with no secrets, macOS sandbox-exec / Linux unshare
- [x] Metrics: passed, attempts, questions, asked_missing, invented, inj_obeyed, cost
- [x] Prompt v2 from dev failures (docs/06-tuning-log.md); validator now fails empty output / mass drops
- [x] Final run: Kaggle, gemma4:26b, dev + test, both AI systems → docs/08-results.md
  Test: agent 100% cells, 0% silent errors, 15/15 passed; one-shot 93.3%; baseline 30.7%.
  Kaggle run 1 failed (Gemma wrote until the context was full); fixed and re-run. After run 2: plan parser hardened (dev client_07).

Decisions: no paid API (the user's choice). Gemini free tier = 20 requests/day/model, so the final run uses Gemma 4 on Kaggle.
The client files were regenerated once (style vs row randomness split, for recipes); the old partial Gemini runs
are archived in outputs/archive (on the earlier files).

## Chunk 3: Product ✅ built (2026-11-26)

- [x] `oa onboard` (terminal Q&A, report, approve, load, recipe), `oa monthly` (recipe + drift check, 0 AI calls)
- [x] HTML report, SQLite loader (all or nothing), next-month generator (`--drift`)
- [x] Dockerfile (not tested: Docker isn't installed)
- [ ] A real `oa onboard` demo with an AI (needs Gemini quota or the Kaggle model)

82 tests passing.
