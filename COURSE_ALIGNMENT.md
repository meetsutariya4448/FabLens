# FabLens course alignment

All course filenames below are relative to the extracted `course_files_export.zip`. Fall 2026 versions were preferred. No claim is made that Flask or an unspecified API client is professor-mandated.

| Course source | Documented concept | Implementation |
| --- | --- | --- |
| `1-Introduction/lecture1-2026-fall.pdf`, pages 13, 16, 23–24 | LLM interface, PostgreSQL, frontend choice, final rubric, source/dump/manual/video | Seven original entities preserved; local interface and submission documents; LLM remains pending |
| `Lecture 2-Relational Model Review and Assignment 0/lecture2_2026-Relational.pdf` | Keys, foreign keys, types, PostgreSQL setup | Unchanged `database/01_schema.sql`; safe new-database setup in `setup_database.py` |
| Lectures 3–6, preferred 2026 files | ER cardinality, participation, ER-to-relational mapping | Seven tables, five FKs, composite measurement PK; schema screen reads actual catalog metadata |
| Lectures 7–9, Fall 2026 PDFs | Selection, projection, joins, aggregation, HAVING, CTEs, NULLs, ordering | `queries.py`, filters in `app.py`, statistical result tables |
| `Lecture 10-SQL3/lecture10-fall-2026.pdf` | INSERT, UPDATE, DELETE, COPY, access control | Preserved original scripts; real INSERT/UPDATE logging in `database.py`; original DELETE demonstration is not automatically executed |
| `Lecture 11-Advanced-SQL/tpch_report.py` and `database.ini` | `psycopg2`, ConfigParser, multiline SQL, parameter tuples, cursor fetch, cleanup | `database.py`, `tools.py`, plain function-based routes |
| `Lecture 11-Advanced-SQL/lecture11-fall-2026.pdf`, pages 2–11, 13–34 | Privileges, Python application development, injection prevention | Restricted reader/logger roles, value parameters, exact template allowlist |
| `Lecture 12-Schema-Normalization/lecture12-2026.pdf` | Functional dependencies and decomposition | Separate run, variable, measurement, quality, source and logging relations; no unsupported universal BCNF claim |
| `lecture 14-indexing/lecture14-index.pdf` | Indexes and EXPLAIN | Existing measurement-variable and invocation-query indexes preserved; no speculative index additions |
| Lectures 15–18, Fall 2026 | Operators, joins and query optimization | PostgreSQL performs operations; application implements no custom optimizer or buffer pool |
| Lectures 19, 20 and 22 | Transactions, concurrency and recovery | Commit/rollback and cleanup; retained failures; actual dump and separate-database restore test |
| `Lecture 4-Entity-Relational-Model/lecture4-fall-2026.pdf`, pages 34–47 | Agent, planning, tools and memory | Six Python tool functions with genuine tool logs; no autonomous orchestration framework |
| `lecture 23-Database-with-Big-Data-and-AI/lecture_23-2026-fall.pdf` | Text2SQL as a database interface | Project direction retained; no external LLM provider, vector database, learned index or Spark system introduced |

## Documented requirements and implementation mechanisms

The Phase 1 proposal, pages 1–5, defines the users, seven questions, seven entities, six tools and read-only agent. The Phase 2 report, pages 2–12, defines the schema, loading and SQL patterns. Their original PDFs and SQL scripts are included unchanged.

The user-provided implementation override specifies Flask/Jinja as the fallback when no app exists. The professor leaves application technology to the group. CSS layout, ordinary route functions, form-token checking and local configuration are implementation mechanisms for that requested application, not extra course requirements.

Only exact reviewed analytical SQL statements execute through `execute_sql`; arbitrary generated SQL is unavailable. Existing CTEs, FILTER, window aggregates, JSONB and RETURNING come from Phase 2. Additional corrections are documented in `docs/sql-changes.txt`.

No similarity method has been selected. The proposed RMS distance, overlap cutoff and parser dependency were not approved and are not part of this implementation. No endpoint, model, provider, authentication scheme or API request format has been assumed. See `docs/asu-api-status.txt` for exact evidence and the remaining integration inputs.

The introduction's honor-code slide and LLM-interface requirement have different scopes that require the applicable course interpretation. Preserve all required academic disclosures. This file does not assert a policy exception merely from the application's required LLM interface.
