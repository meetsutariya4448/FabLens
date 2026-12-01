# FabLens

FabLens is a local PostgreSQL application for exploring semiconductor manufacturing quality using the SECOM dataset. It preserves the seven-table Phase 2 design and the original project reports and SQL scripts.

The working application includes the manufacturing overview, run and variable exploration, six representative SQL analyses, all six database tool functions, executed SQL display, result checks, and live request/tool history.

**Current scope:** the official ASU LLM API configuration is unavailable. No provider, endpoint, model, authentication scheme, or response has been substituted. Natural-language interpretation remains pending. Request 5, run similarity, also remains pending because a statistical distance method was not specified or approved. This package is not yet a complete final LLM-agent submission.

## Run locally

Use Python 3.11 or later and PostgreSQL 14 or later. This package was tested with Python 3.14 and PostgreSQL 15.19. The original Phase 2 report identifies PostgreSQL 16; the unchanged DDL supports PostgreSQL 14+.

```bash
cd /path/to/FabLens
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On the development Mac, a private `database.ini` already connects to the populated `fablens` database. That local file is intentionally excluded from Git and the submission ZIP. To use an existing database elsewhere, copy `database.ini.example` to `database.ini` and enter the restricted reader and logger configuration. Never commit this file. A different location can be selected with `FABLENS_CONFIG`.

To create a **new** local database with the included original CSV:

```bash
python setup_database.py --database fablens
```

Setup uses standard PostgreSQL `PGHOST`, `PGPORT`, and `PGUSER` variables for the administrative connection. It refuses to initialize an existing database or reuse existing role names. It runs the preserved schema/load scripts only in the newly created database, creates restricted roles, and writes private owner-only configuration. A failed setup leaves its new database for inspection rather than deleting it automatically.

```bash
python app.py
```

Open [FabLens](http://127.0.0.1:5412/). The server binds to the local machine with debugging disabled. `FABLENS_PORT` can change the local port. `FABLENS_SESSION_SECRET` can set a persistent local session secret; otherwise a new secret is generated each start. Existing forms expire after a restart.

## Available analyses

| Proposal request | Current behavior |
| --- | --- |
| Largest pass/fail variable differences | Standardized mean differences, with undefined means and zero deviations excluded |
| Failed runs with at least three abnormal readings | All matching failed runs using the Phase 2 rule; threshold defaults to 3 sample standard deviations |
| Ten variables with most missing values | Missing count and percentage of measurement slots |
| Compare variables 40, 59 and 103 | Group counts, missingness, means, standard deviations and ranges |
| Similar runs to run 825 | Pending an approved method; no matches are fabricated |
| Pass/fail counts | Actual counts and percentages |
| Highest averages among failed runs | Executed analysis, excluding undefined averages |

The AI Analyst shows all seven examples. Available examples open parameterized SQL analysis screens. They are not presented as generated LLM answers. Submitting the LLM form records the unavailable integration honestly as a failed request without making a network call.

## Data and schema

The original `uci-secom.csv` was found in the user's older course-project `archive.zip`. Its header and 1,567 data rows were checked before importing. The Phase 2 loader produced:

- 1,567 manufacturing runs and quality results: 1,463 pass and 104 fail.
- 590 variables and 924,530 measurement slots.
- 882,579 numeric readings and 41,951 NULL readings, or 4.54% missing.
- Two source records and the original synthetic activity records.

`-1` means pass and `+1` means fail. Run IDs are the CSV data-row numbers starting at 1. Feature IDs start at 0. Features have no supplied physical meanings or units. CSV timestamps are imported exactly as written by the Phase 2 script; they range from January 8 to December 10, 2008. No date reinterpretation or data cleaning was silently introduced.

The seven original entities, five foreign keys, measurement composite key, generated pass flag, checks, and indexes remain intact. A shared quality-result primary/foreign key enforces at most one result per run, not mandatory existence; completeness checks verify the imported data.

## Security and SQL execution

Python uses the professor's `psycopg2` and `ConfigParser` style, simple functions, parameter tuples, cursor fetch methods, explicit cleanup and short transactions. User values never become SQL syntax.

The reader role has SELECT on only the five manufacturing-data tables, no log access, no database ownership, no object creation, and no temporary-table privilege. Read operations also use read-only transactions and a statement timeout. The logger has narrowly scoped INSERT/UPDATE/SELECT and sequence access to the existing logging tables, not sensor-data write access.

`execute_sql()` accepts only exact reviewed analytical templates, with separately validated and bound values. It does not accept arbitrary SQL, modifying CTEs, multiple statements, SELECT INTO, locking queries, or function calls supplied by a visitor. No SQL parser library is required in this scope. General generated-SQL support is not claimed. The application also checks form tokens, escapes template output, and sends restrictive response headers.

Failed requests and calls are retained. Original synthetic seeds are labeled as such. Live records use actual timing, actual SQL and actual results in existing JSONB provenance. The original Phase 2 DELETE example is preserved but is not run automatically.

## Tests

```bash
python -m unittest discover -s tests -v
```

Tests query the actual local database and compare analyses against the included CSV using independent Python statistics. They add genuine test activity to the log tables. They do not delete manufacturing data or run the original initialization scripts. See `docs/testing.txt` for observed results, browser checks and restoration evidence.

## Database dump and restoration

`database/fablens_dump.sql` is an actual plain PostgreSQL dump of this database, including data, schema and recorded activity. It uses no owner or ACL statements, so passwords and local roles are not distributed. It was generated with PostgreSQL 15.19 and restored successfully into a separate database with that server version.

```bash
createdb fablens_restored
psql -X -v ON_ERROR_STOP=1 -d fablens_restored -f database/fablens_dump.sql
```

Restore only into a new database. Configure suitable local reader/logger roles before using the application against a restored database; the original seed loader must not be rerun on restored data. Use a `pg_dump` version at least as new as the source server. PostgreSQL 16 restoration was not tested here.

## Project files and submission

- `app.py`: local web routes, forms and templates.
- `database.py`: configuration, connections, retrieval and controlled log transactions.
- `queries.py`: reviewed and corrected analytical queries.
- `tools.py`: the six original tool functions.
- `agent.py`: tool-call logging and the explicit pending ASU integration boundary.
- `setup_database.py`: safe setup for a new database only.
- `database/`: unchanged Phase 2 SQL, original CSV and actual dump.
- `originals/`: unchanged Phase 1 and Phase 2 PDF reports.
- `templates/`, `static/`: FabLens interface with local assets and no external frontend service.
- `tests/`: database and route checks.
- `docs/`: illustrated manual, implementation report, screenshots, test evidence, SQL changes, and demonstration script.
- `COURSE_ALIGNMENT.md`: course sources, corresponding files, and documented versus unspecified details.

GitHub repository: [meetsutariya4448/FabLens](https://github.com/meetsutariya4448/FabLens).

Final YouTube demonstration link: **pending recording and upload**. The proposal video is not the final demonstration. The five-minute script describes current working features and explicitly identifies pending items.

## Completion requirements

The six SQL analyses and exploration screens work against PostgreSQL. Before a complete final submission, provide official ASU API instructions and approve a similarity method, then implement and test those two remaining parts. Record the actual demonstration and add its YouTube link. The source is published in the GitHub repository linked above. Academic acknowledgments and disclosures must follow the applicable course policy; the original reports have not been altered.
