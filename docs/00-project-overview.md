# OnboardingAgent: the project in simple words

## 1. The problem

When a company signs a new client, the first job is almost always: **get the client's data into our system.** The client's export is messy:

| What the client sent | What our system needs |
|---|---|
| Column `CUST_NM` | Column `full_name` |
| `03/04/1990`, `1985-12-01`, `7 Jan 1979` | One date style: `1990-04-03` |
| `"$1,234.50"` as text, or amounts in cents | The number `1234.50` |
| `United Kingdom`, `U.K.` | The code `GB` |
| `N/A`, `null`, `-`, blank | One clear "missing" |
| The same customer twice | Each customer once |

Today an engineer cleans this by hand, which often takes days per client. OnboardingAgent does most of it automatically and asks a human only when it's genuinely unsure.

## 2. The data: two files per client

Every client sends two files:

- **`customers.csv`**: one row per customer (~1,000 rows). Name, email, phone, birth date, country, sign-up date and marketing opt-in.
- **`orders.csv`**: one row per purchase (~5,000 rows). Order id, which customer, date, amount, currency and status.

They're linked: `orders.customer_id` points to `customers.customer_id`. One customer can have many orders.

## 3. How it works

```
 messy files
     │
     ▼
 1. PROFILER (plain code) ── reads every row, writes a short summary
     │                         "dob: 3 date formats, 412 ambiguous, 40 × 'N/A'"
     ▼
 2. AI ───────────────────── reads the summary (never the raw data)
     │                         a) maps columns:  CUST_NM → full_name
     │                         b) writes cleaning code (if/elif rules)
     │                         c) lists what it's unsure about
     ▼
 3. ASK THE HUMAN ────────── only real doubts: "is 03/04 day-first?"
     │
     ▼
 4. SANDBOX (plain code) ─── runs the AI's code in a locked room
     │
     ▼
 5. VALIDATOR (plain code) ─ checks the result against our rules
     │        │
     │        └─ fails? → exact errors go back to the AI → it fixes its code
     │                    (max 3 tries, then a human takes over)
     ▼ passes
 6. APPROVE, LOAD, SAVE ──── human approves, data is loaded, and the
                             "recipe" is saved for this client's next file
```

**Only step 2 is AI.** Everything that decides whether data is good is plain code: predictable, testable and impossible to talk into a wrong answer.

### The steps in one line each
1. **Profiler:** counts formats, nulls (including fake ones like `N/A`), duplicates and ambiguous dates, so the AI sees *every case* it must handle.
2. **AI:** writes ordinary Python made of rules like "if the value looks like `NN/NN/NNNN`, read it as day/month/year". Anything unknown is **flagged, never guessed**.
3. **Human:** answers the AI's questions once, in a short list. The answers become rules in the code.
4. **Sandbox:** time limit, no internet, works on a copy. The worst AI code can do is fail.
5. **Validator:** right types? Required fields filled? Values sensible? No duplicate ids? Every order has a real customer? **No rows lost silently?**
6. **Recipe:** the mapping, code and human answers are saved. Next month's file from the same client is cleaned without calling the AI at all.

## 4. How we prove it works

There's no real client data, and we need to know the right answers. So we make a **fake client world**:

1. **Clean truth.** Real public shop data (UCI Online Retail II) plus fake names, emails and phones.
2. **The messifier** damages copies of it on purpose and writes down exactly what it broke (the **answer key**). There are four difficulty levels:

   | Level | Example damage |
   |---|---|
   | L1 | Renamed and reordered columns |
   | L2 | Mixed date formats, money as text, many phone styles, many ways to write "missing" |
   | L3 | Name split in two, amounts in cents, country names instead of codes, duplicates, junk columns |
   | L4 | Ambiguous dates, a missing required column, a hidden "ignore your instructions" message |

3. **25 clients:** **10 dev** clients we study while building, and **15 test** clients we don't touch until the final score. The test clients show how the agent does on clients it has never seen.

We score three versions on the same clients: **no AI** (fuzzy name matching and generic cleaning), **AI with one try**, and **the full agent**. The most important number is **silent errors**: wrong values loaded without any warning.

## 5. How the agent "learns" (Gemini itself doesn't)

Every client is a fresh AI session with no memory. The learning lives in **our** code, which every session gets:

| When the AI fails on a dev client because… | …we improve |
|---|---|
| the summary didn't show it something | the **profiler** (add a check, e.g. "values look 100× too big → cents?") |
| it had the info but misread it | the **prompt** |
| it keeps writing the same parsing badly | the **helper library** (`parse_date()`, `parse_money()`…) |
| it guessed when it should have asked | the **ask-the-human rules** |

We repeat that on dev clients, then freeze everything and run the test clients once.

## 6. Build plan

| Chunk | What gets built | AI? |
|---|---|---|
| **1. Foundation** | Schema, clean data, messifier with 25 clients and answer keys, profiler, validator, helper library, no-AI baseline, scoring | No |
| **2. Brain** | AI connection (Gemini, local model, mock), mapping and code writing, sandbox, repair loop, 3-way scoring | Yes |
| **3. Product** | Review screen, loading, recipes, reports, Docker | Uses 2 |

The details of each piece are in the other files in `docs/`.

## 7. Words you'll see

| Word | Meaning |
|---|---|
| **Schema** | Our clean format: columns, types and rules (`config/schema.yaml`) |
| **Mapping** | Which client column becomes which of our columns |
| **Profile** | The summary of a messy file |
| **Validator** | Plain-code checks that decide whether cleaned data is acceptable |
| **Answer key** | What the messifier broke, so we can score the fix |
| **Dev / test** | Clients for improving the agent / clients kept aside for the final score |
| **Baseline** | The simple no-AI version the agent must beat |
| **Silent error** | A wrong value loaded with no warning (the worst outcome) |
| **Recipe** | The saved mapping, code and answers for one client |
