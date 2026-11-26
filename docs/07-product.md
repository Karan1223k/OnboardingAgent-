# 07 · The product (Chunk 3): onboard, approve, load, reuse

**Code:** `product.py`, `report.py`, `loader.py`, `recipes.py`, `ai/human.py` (TerminalHuman), `Dockerfile`

## The two commands a person uses

```
uv run oa onboard <folder> --client acme --ai gemini     # a new client's first file
uv run oa monthly <folder> --client acme                 # the same client's next file (no AI)
```
`<folder>` contains the client's `customers.csv` and `orders.csv`.

### `oa onboard`: first file
1. The agent profiles the files, plans, and **asks you its questions in the terminal**
   (e.g. "Is 03/04/1990 day-first?"). For a missing required column it also asks whether you accept the gap.
2. It writes and runs the cleaning code in the sandbox, validates it, and repairs it (max 3).
3. It writes **`report.html`**: rows in/loaded/dropped (with reasons), values it couldn't convert, your Q&A,
   warnings (e.g. hidden instructions found), every check, the column mapping with confidence, every attempt.
4. **If the checks passed**, it asks you to approve, then **loads** into `outputs/warehouse.db` (SQLite).
   Failed checks are never loaded, whatever you answer.
5. It saves a **recipe** in `recipes/acme/`.

### `oa monthly`: every file after that
1. **Drift check** against the recipe's fingerprint: a column gone or renamed, a new column, or >1% of
   values in a shape never seen before (e.g. a new date style) → **stop**, load nothing, and tell you to
   re-onboard. A recipe is never applied blindly to a file it wasn't made for.
2. Otherwise: run the saved code in the sandbox → validate → report → approve → load. **0 AI calls.**

## Pieces

| Piece | What it does | Why |
|---|---|---|
| **Report** (`report.py`) | One self-contained HTML page per run | What a person reads before approving, and what you'd send the client |
| **Loader** (`loader.py`) | SQLite, one transaction per load; replaces the client's previous rows | **All or nothing**: a failure halfway leaves the database untouched (tested) |
| **Recipe** (`recipes.py`) | mapping + answers + accepted gaps + code + fingerprint | AI cost paid once per client, not per file; same result every month |
| **Drift check** | compares the new file with the fingerprint | The classic silent failure: a client renames a column and the old script quietly loads blanks |
| **Next-month generator** (`oa make-next-month 8,12 [--drift]`) | Same client, new rows, same mess; `--drift` also renames a column | To test recipes honestly: style stays the same, rows change |
| **Docker** | `Dockerfile` (python:3.12-slim, uv, non-root user) | Same environment on any machine. *Not tested here: Docker isn't installed on the dev laptop.* |

## Tested results

- A recipe on next month's file: **no drift flagged** for an unchanged client (4/4 clients tried), and the
  same accuracy as the month it was made for, with 0 AI calls.
- A renamed column (`--drift`): **caught 4/4**, nothing loaded.
- Loader: a load that fails halfway is rolled back (test).

## Limits

- The messifier had to be changed so a client's *style* (column names, date styles, yes/no style) stays fixed
  across months while the *rows* change. Before that change, every "next month" looked like drift.
- Docker: inside a container, Linux's `unshare -n` network block usually isn't permitted, so the sandbox falls
  back to the static check plus an isolated process with no secrets. Run the container with `--network none`
  when using a local model on the same machine.
