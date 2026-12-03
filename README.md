# FabLens

- [YouTube demo](https://youtu.be/qOFZ_SMA4gs)
- [FabLens User Manual (PDF)](docs/FabLens-User-Manual.pdf)
- [FabLens Final Report (PDF)](docs/FabLens-Final-Report.pdf)

**An LLM-agent database application for semiconductor manufacturing quality analysis.**
Ask questions about the SECOM manufacturing dataset in plain English. A Google Gemini agent picks a tool, PostgreSQL runs read-only SQL, FabLens checks the result, and Gemini explains it. Every request and tool call is logged for provenance.

CSE 412, Group 1 (Flying Chappal): Meet Sanjaybhai Sutariya, Satvik Reddy Ankireddypalle, Uday Kiranbhai Patel, Vatsal Rajeshbhai Kakadiya.

- Repository: https://github.com/meetsutariya4448/FabLens

---

## Quick start (about 2 minutes)

You need **Python 3.11 or 3.12** ([download](https://www.python.org/downloads/)). Nothing else: no PostgreSQL install, no admin password, no Docker.

```bash
git clone https://github.com/meetsutariya4448/FabLens.git
cd FabLens
python start.py          # Windows: double-click start.bat  ·  macOS/Linux: ./start.sh
```

On the first run, `start.py`:

1. creates a virtual environment in `.venv` and installs the dependencies;
2. starts a private **PostgreSQL 16** server from the bundled binaries in the [`pgserver`](https://pypi.org/project/pgserver/) package, storing its data in `.fablens-db/`;
3. builds the `fablens` database from `database/uci-secom.csv` with the original Phase 2 scripts (`01_schema.sql`, `02_load_data.sql`), which takes about 30 seconds;
4. creates the restricted `fablens_reader` / `fablens_logger` roles and opens the chat at http://127.0.0.1:5412.

Later runs start in a few seconds. Press **Ctrl+C** to stop FabLens and PostgreSQL together.

### Connect Gemini (free, about 30 seconds)

1. The chat opens with a **Connect Gemini** dialog. Click **Get a key**: [Google AI Studio](https://aistudio.google.com/apikey) opens; sign in with your Google account.
2. Click **Create API key** and copy it.
3. Paste it into FabLens and press **Connect**. FabLens checks the key with Google, picks a fast "flash" model automatically and saves the key only in the local, git-ignored `.env` file. You can change or remove it later under **Gemini API settings** (page footer).

Alternatively, create `.env` yourself:

```
GEMINI_API_KEY=your-key
# GEMINI_MODEL=gemini-2.5-flash   (optional; Settings lists the models your key can use)
```

If you cancel the dialog, every page except the chat still works; the chat unlocks once a key is connected.

## Features

| Proposal requirement | Where in FabLens |
| --- | --- |
| Ask natural-language questions about the database | **Chat** (home page): Gemini agent with tool calling and follow-up questions; each answer shows a verified stamp, the tool trace, result tables and the SQL it ran |
| Search and analyze manufacturing runs | **Runs**: filter by outcome and date, view all 590 measurements of a run, find similar runs |
| Compare passed and failed runs | **Analyses → Compare variables / Group differences**, **Variables → detail** (pass-vs-fail histogram) |
| Examine process variable measurements | **Variables**: summary statistics, search, per-variable distribution |
| Identify abnormal measurements | **Analyses → Abnormal runs**: failed runs with three or more readings beyond N σ |
| Analyze missing values | **Analyses → Missing values**, **Dataset** page |
| Find variables that differ between pass and fail | **Analyses → Group differences**: standardized mean difference |
| Request 5: runs similar to run 825 | **Analyses → Similar runs**, the **Find similar runs** button on any run, or ask in the chat |
| Query provenance (AgentQuery, ToolInvocation) | **History**: every request with its SQL, tool calls, timings and checks |
| Schema awareness (`get_database_schema`) | **Dataset**: totals, charts, row counts, live catalog view, ER diagram and constraints |

The proposal's representative questions appear as one-click suggestions in the chat and as tabs under **Analyses**.

## How the agent works

```
question → get_database_schema → Gemini chooses a tool → tool runs read-only SQL on PostgreSQL
         → verify_result → result goes back to Gemini → (more tool calls…) → plain-English answer
```

| Tool (Phase 1 design) | Implementation |
| --- | --- |
| `get_database_schema()` | Reads the PostgreSQL catalog; a compact summary goes into Gemini's instructions |
| `search_process_variables(keywords)` | ILIKE / ID search over `process_variable` |
| `execute_sql(query)` | Either one agent-written `SELECT`, or a reviewed analysis template (`outcomes`, `differences`, `missing`, `failed_means`, `similar_runs`) |
| `compare_quality_groups(variable_ids)` | Pass/fail counts, missing values, mean, σ, min and max |
| `find_abnormal_runs(threshold)` | Failed runs with three or more readings beyond `threshold` σ |
| `verify_result(result)` | Runs automatically after every data tool: shape, finiteness and analysis-specific checks |

Code: `agent.py` (Gemini loop, at most 8 steps), `tools.py` (the six tools), `queries.py` (reviewed SQL), `database.py` (connections and logging), `app.py` (Flask routes), `settings.py` (Gemini key and model).

**Safety.** The agent's SQL runs as `fablens_reader`. That role can only `SELECT` the five SECOM tables, every transaction is `READ ONLY`, statements time out after 20 seconds, and results are capped at 500 rows. A pre-check also rejects multiple statements, comments and write or DDL keywords. Logging uses a separate `fablens_logger` role that can only insert into and update the two log tables.

**Similarity method (request 5).** Each reading becomes a z-score against its variable's mean and sample σ, clipped to ±5 so a single extreme sensor cannot dominate. The distance between two runs is the root-mean-square z difference over the variables both runs measured. A candidate must share at least half of the target's measured variables.

## Database

The schema is unchanged from Phase 2 (`database/01_schema.sql`): 7 tables, 5 foreign keys, a composite measurement key, CHECK constraints, a generated `is_pass` column and indexes.

**Dates.** The Kaggle CSV writes dates whose day is 12 or lower with day and month swapped (2008-08-01 appears as 2008-01-08). Stored values are kept exactly as loaded in Phase 2; FabLens corrects them when grouping by date (production ran July 19 – October 17, 2008), and the agent is told to do the same.

| Table | Rows |
| --- | --- |
| dataset_source | 2 |
| manufacturing_run / quality_result | 1,567 (1,463 pass, 104 fail) |
| process_variable | 590 |
| process_measurement | 924,530 (41,951 NULL = missing) |
| agent_query / tool_invocation | Phase 2 seeds plus live activity |

**Database dump:** `database/fablens_dump.sql` is a plain `pg_dump` from PostgreSQL 16.2 of a freshly built database: all SECOM data plus the 3 Phase 2 seed requests and their 6 tool calls. Its five data tables are identical to the earlier dump (row counts and MD5 checksums match). To restore it into any PostgreSQL 14+ server:

```bash
createdb fablens_restored
psql -d fablens_restored -f database/fablens_dump.sql
```

### Using your own PostgreSQL instead

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # macOS/Linux: .venv/bin/pip
PGHOST=localhost PGPORT=5432 PGUSER=postgres python setup_database.py --database fablens
python app.py
```

`setup_database.py` creates a new database (it refuses to touch an existing one), runs the Phase 2 scripts and writes `database.ini` (git-ignored) with the restricted role credentials.

## Tests

```bash
python start.py                                   # keep it running in one terminal
.venv/Scripts/python -m unittest discover -s tests -v   # in another (macOS/Linux: .venv/bin/python)
```

There are 18 tests. They check every analysis against independent Python statistics computed from the original CSV, including the similarity ranking. They also cover the SQL guard and role permissions, the full agent loop with a simulated Gemini client, error handling, Markdown escaping, routes and security headers.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "Python 3.x is not supported" | Install Python 3.12 and run `py -3.12 start.py` (Windows) or `python3.12 start.py` |
| Want a fresh database | Stop FabLens, delete `.fablens-db/` and `database.ini`, then run `python start.py` |
| "Gemini rejected the API key" | Create a new key in AI Studio and connect it again (chat dialog or **Gemini API settings**) |
| "rate limit or free quota" | Free-tier keys have per-minute limits. Wait a minute or choose another model in **Gemini API settings** |
| Port 5412 busy | FabLens picks the next free port automatically; the console shows the URL |

## Repository layout

```
start.py / start.bat / start.sh   one-command launcher (bundled PostgreSQL + app)
app.py                            Flask routes and templates
agent.py                          Gemini agent loop and tool dispatch
tools.py  queries.py              the six tools and reviewed analytical SQL
database.py  settings.py          DB access and logging; Gemini settings (.env)
setup_database.py                 creates the database from the CSV with the Phase 2 scripts
database/                         01_schema.sql, 02_load_data.sql, 03_queries.sql, uci-secom.csv, fablens_dump.sql
templates/  static/               paper-style interface, logo and bundled OFL fonts (no CDNs)
tests/                            automated tests
```
