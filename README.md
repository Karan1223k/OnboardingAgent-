# OnboardingAgent

An agent that turns a client's **messy data export** into **clean data** for our platform. It
profiles the data, has an AI write the cleaning code, runs that code safely, checks the result,
fixes its own mistakes, and asks a human only about real doubts.

**Start here:** [docs/00-project-overview.md](docs/00-project-overview.md), the whole project in simple words.

## Status

| Chunk | What | Status |
|---|---|---|
| 1. Foundation | schema, fake clients + answer keys, profiler, validator, helper library, no-AI baseline, scoring | ✅ done |
| 2. Brain | AI planning + code writing, sandbox, repair loop, 3-way scoring | ✅ built · final run on Kaggle (Gemma 4) pending |
| 3. Product | `oa onboard` / `oa monthly`, HTML report, SQLite loading, recipes + drift check, Docker | ✅ built |

Details and decisions are in [docs/PROGRESS.md](docs/PROGRESS.md).

## Quick start

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                                   # install
uv run oa build-truth                     # download real shop data, build the clean pool (~30 s first time)
uv run oa make-clients                    # make 25 messy clients + answer keys
uv run oa profile data/clients/client_08/customers.csv   # see what the AI will see
uv run oa run baseline --split all        # clean every client with the no-AI baseline
uv run oa score baseline --split all      # score it against the answer keys
uv run oa validate outputs/baseline/client_08            # what's wrong with one output
uv run pytest                             # 79 tests, ~10 s

# the AI agent (Chunk 2) and the product (Chunk 3)
uv run oa run agent --ai mock --split dev # whole pipeline offline with the mock AI (free)
uv run oa onboard data/clients/client_08 --client acme --ai gemini   # answer its questions, approve, load
uv run oa make-next-month 8 && uv run oa monthly data/next_month/client_08 --client acme   # recipe, 0 AI calls
```
Running the full experiment on a free GPU: [kaggle/README.md](kaggle/README.md).

## Results so far (no AI yet)

| System | Mapping | Cell accuracy | Silent errors |
|---|---|---|---|
| Oracle (reads the answer key; proves everything is fixable) | 100% | 100% | 0% |
| Baseline, no AI (test clients) | 65.7% | 34.1% | 4.4% |

What the baseline gets wrong, and why: [docs/04-baseline-oracle-scoring.md](docs/04-baseline-oracle-scoring.md).

## Layout

```
config.yaml                 settings (paths, seed, client counts)
config/schema.yaml          the target format: what clean data must look like
src/onboarding_agent/
  cleaners.py               helper library: one messy value -> one clean value
  profiler.py               messy file -> short summary per column
  validator.py              cleaned tables -> pass/fail with exact problems
  cleaning.py               cleaning engine (mapping + settings -> clean tables)
  systems.py                baseline (no AI) and oracle (answer key)
  scoring.py                compare output with the truth, cell by cell
  cli.py                    the `oa` command
  datagen/truth.py          real UCI data + fake personal details -> clean pool
  datagen/messifier.py      damage the data on purpose + write answer keys
  ai/                       llm (Gemini/Ollama/mock), planner, coder, sandbox, human, agent, prompts
  product.py report.py loader.py recipes.py    onboard / monthly, HTML report, SQLite, recipes
kaggle/                     notebook + bundle script for the free-GPU run
tests/                      79 tests
docs/                       00 overview · 01 data · 02 helpers+profiler · 03 validator · 04 scoring
                            05 AI agent · 06 tuning log · 07 product
data/, outputs/             generated (not in git); rebuild with the commands above
```

## Data credit

UCI Online Retail II (Chen, 2012), CC BY 4.0: https://archive.ics.uci.edu/dataset/502/online+retail+ii.
Personal details are fake (Faker).
