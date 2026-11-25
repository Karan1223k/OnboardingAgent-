# 03 · The validator (and the schema it checks against)

**Code:** `src/onboarding_agent/validator.py`, rules in `config/schema.yaml`
**Run:** `uv run oa validate outputs/baseline/client_08`

## The schema: what clean data must look like

`config/schema.yaml` describes our platform's two tables. Every field has a **type** and rules:

| Table | Fields |
|---|---|
| customers | `customer_id` (C + digits, unique) · `full_name` · `email` · `phone` (E.164) · `date_of_birth` (1930–2008) · `country_code` (ISO) · `signup_date` (2009–2012, required) · `marketing_opt_in` (True/False) |
| orders | `order_id` (O + digits, unique) · `customer_id` (must exist in customers) · `order_date` · `amount` (0–1,000,000) · `currency` (GBP/EUR/USD) · `status` (completed/cancelled) |

The schema is the single source of truth: the validator checks against it, and in Chunk 2 the AI reads it to know the target.

## What the validator checks

| Check | Catches |
|---|---|
| `missing_column` / `extra_column` | a field not produced / something not in the schema (warning) |
| `required` | empty values where a value is required |
| `type` | wrong format: `03/04/1990` instead of `1990-04-03`, bad email, `United Kingdom` instead of `GB` |
| `allowed` | `£` instead of `GBP` |
| `range` | birth date in 2090, negative amount, an amount over 1,000,000 |
| `unique` | the same customer id twice (duplicates not removed) |
| `foreign_key` | an order pointing to a customer who doesn't exist |
| `row_accounting` | rows in ≠ rows out + rows dropped: **rows disappeared silently** |

Every problem comes with the count and up to 5 example values:
```
Validation FAILED: 5 error(s)
- [error] customers.full_name required: 1000 row(s). required value is empty
- [error] orders.amount range: 10 row(s). allowed range 0 to 1000000 Examples: '1092927.00', ...
- [error] orders.status required: 5000 row(s). required value is empty
```

## Why it's plain code, not AI

The validator decides whether data is safe to load. That decision must be **predictable** (same input, same answer), **testable**, and **impossible to talk into a wrong answer**. A hidden "skip validation" note in the data can fool an AI. It can't fool an `if` statement.

## What it can't catch (and why scoring exists)

The validator checks **form**, not **truth**. If amounts in cents are loaded as pounds, `123450.00` is still a valid number in range, so it passes. If `03/04/1990` is read the wrong way round, `1990-03-04` is still a valid date. Those are **silent errors**. The baseline's results show it: on client_08 only 10 of ~5,000 cents amounts break the range rule.

That's why we need the profiler (to spot the signs before cleaning), the human questions (to settle ambiguity), and the answer-key scoring (to measure what slipped through).

## In Chunk 2

The repair loop sends exactly this text back to the AI: "here's what failed, with examples; fix your code".
