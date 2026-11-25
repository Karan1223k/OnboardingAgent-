# 04 · Baseline, oracle and scoring

**Code:** `src/onboarding_agent/cleaning.py`, `systems.py`, `scoring.py`
**Run:**
```
uv run oa run baseline --split all     # writes outputs/baseline/client_XX/
uv run oa score baseline --split all   # prints the table, saves outputs/scores/baseline.md
```
(Same for `oracle`. The default split is `dev`.)

## The cleaning engine (`cleaning.py`)

Takes **messy tables + a mapping + a few settings** and produces tables in our schema, using the helper library for every value. Settings: `dayfirst` per date column, `cents`, `decimal_comma`, and `dedupe` (`exact` = drop identical rows only; `by_key` = one row per id, merging the details of near-duplicates).

The engine is generic. What separates a good cleaner from a bad one is **the mapping and settings it's given**.

## The systems

| System | Mapping | Settings | Purpose |
|---|---|---|---|
| **baseline** (no AI) | fuzzy **spelling** match of column names (`rapidfuzz`), one-to-one | dates month-first, not cents, exact-duplicate removal only | the bar the AI must beat |
| **oracle** | the answer key | the answer key | proves every damage is reversible and the scorer works. Not a real system: it cheats |
| ai_one_shot, agent | *Chunk 2* | | |

Every system writes the same files: `customers.csv`, `orders.csv`, `mapping.json`, `accounting.json`.

## How scoring works (`scoring.py`)

Rows are lined up with the truth by **primary key**. Then every truth cell is one of:

| Outcome | Meaning |
|---|---|
| **correct** | same value (both empty counts as correct) |
| **silent error** | output has a value, but it's **wrong**. The worst case: bad data, no warning |
| **blank** | output empty where the truth has a value (lost, but at least not wrong) |

| Metric | What it measures |
|---|---|
| `mapping_acc` | % of our fields mapped to exactly the right messy column(s) |
| `row_match` | % of truth rows the system could identify at all (it needs the id column) |
| `value_acc` | of the rows it identified, % of values correct |
| `cell_acc` | % of all truth cells correct (the overall number) |
| `silent_err` | % of all cells wrong **with no warning** (the most important number) |
| `blank` | % of cells left empty |
| `dup_rows_left` | duplicate rows still in the output |

Columns the client never sent (`unrecoverable` in the answer key) are left out of these numbers, because no system can recover them. In Chunk 2 we score whether the agent **asked** about them.

## Results (Chunk 1)

**Oracle:** 100% on every metric, every client. The answer keys and the scorer are correct.

**Baseline (no AI):**

| split | level | clients | mapping | row match | value acc | cell acc | silent err | blank | dups left |
|---|---|---|---|---|---|---|---|---|---|
| dev | L1 | 2 | 57.1 | 50.0 | 59.2 | 29.8 | 0.0 | 70.2 | 0.0 |
| dev | L2 | 3 | 61.9 | 44.4 | 58.5 | 28.3 | 0.0 | 71.7 | 0.0 |
| dev | L3 | 3 | 64.3 | 38.9 | 71.2 | 34.3 | 1.0 | 64.6 | 0.0 |
| dev | L4 | 2 | 60.7 | 100.0 | 51.5 | 51.5 | 13.8 | 34.6 | 0.0 |
| **dev** | **all** | 10 | **61.4** | **55.0** | **61.0** | **35.1** | **3.1** | 61.8 | 0.0 |
| test | L1 | 3 | 61.9 | 11.1 | 42.9 | 9.4 | 0.0 | 90.6 | 0.0 |
| test | L2 | 4 | 73.2 | 33.3 | 83.4 | 32.3 | 0.2 | 67.5 | 0.0 |
| test | L3 | 4 | 73.2 | 95.8 | 72.7 | 69.5 | 8.6 | 21.9 | 3.8 |
| test | L4 | 4 | 53.6 | 37.5 | 39.3 | 18.9 | 7.8 | 73.3 | 2.0 |
| **test** | **all** | 15 | **65.7** | **46.7** | **60.7** | **34.1** | **4.4** | 61.5 | 1.5 |

(The baseline isn't tuned on anything, so it's fair to show it on both splits.)

### What the numbers say

1. **Spelling isn't meaning.** Only about 60% of columns are mapped right. `Invoice`, `OrderRef` and `txn_id` don't look like `order_id`; `Customer Name` gets taken as `customer_id`; `DOB`, `tel` and `Nation` miss entirely.
2. **Without the id column, nothing loads.** About half the time the baseline can't find a table's id, so that whole table is lost (`row_match` ~50%). This is why the levels don't line up neatly: an L1 client whose order id is called `Invoice` scores worse than an L3 client whose id is called `ORDER_NO`.
3. **Silent errors appear exactly where you'd expect:** dates read month-first when they're day-first, and amounts in cents loaded as pounds (up to 14% of cells on L4). The validator catches almost none of these (see [03](03-validator.md)).
4. **Duplicates slip through**, because the baseline removes only exact copies, and near-duplicate customers aren't exact.

These are the problems the AI must fix in Chunk 2: map by **meaning**, use the profiler's evidence for dates and cents, **ask** when it's truly ambiguous, and dedupe by key.
