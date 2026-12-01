-- FabLens : Phase 2 : load SECOM (Kaggle uci-secom.csv) with COPY + INSERT
-- Run from psql in the folder holding uci-secom.csv:  \i 02_load_data.sql
BEGIN;

-- 1. Dataset source
INSERT INTO dataset_source (source_name, source_url, description) VALUES
 ('UCI SECOM', 'https://archive.ics.uci.edu/dataset/179/secom',
  'SECOM semiconductor manufacturing data: 1567 runs, 590 sensor features, pass/fail label'),
 ('Kaggle uci-secom.csv', 'https://www.kaggle.com/datasets/paresh2047/uci-semcom',
  'Single-CSV copy of UCI SECOM used for loading');

-- 2. Stage the raw CSV, one line per row (line_no keeps file order)
CREATE TEMP TABLE secom_raw (line_no SERIAL, line TEXT);
\copy secom_raw(line) FROM 'uci-secom.csv' WITH (FORMAT text)

CREATE TEMP TABLE secom_rows AS
SELECT line_no - 1 AS run_id,                     -- header is line 1
       string_to_array(line, ',') AS f
FROM   secom_raw
WHERE  line_no > 1 AND line <> '';

-- 3. Process variables 0..589
INSERT INTO process_variable (variable_id, variable_name)
SELECT g, 'feature_' || g FROM generate_series(0, 589) AS g;

-- 4. Manufacturing runs (column 1 = Time)
INSERT INTO manufacturing_run (run_id, source_id, run_timestamp)
SELECT r.run_id,
       (SELECT source_id FROM dataset_source WHERE source_name = 'Kaggle uci-secom.csv'),
       to_timestamp(trim(both '"' from r.f[1]), 'YYYY-MM-DD HH24:MI:SS')::timestamp
FROM   secom_rows r;

-- 5. Quality results (column 592 = Pass/Fail : -1 pass, 1 fail)
INSERT INTO quality_result (run_id, quality_label)
SELECT r.run_id, r.f[592]::smallint FROM secom_rows r;

-- 6. Measurements (columns 2..591 = features 0..589; blank/NaN -> NULL)
INSERT INTO process_measurement (run_id, variable_id, value)
SELECT r.run_id, (x.ord - 2)::smallint,
       NULLIF(NULLIF(trim(x.val), ''), 'NaN')::double precision
FROM   secom_rows r
CROSS  JOIN LATERAL unnest(r.f) WITH ORDINALITY AS x(val, ord)
WHERE  x.ord BETWEEN 2 AND 591;

-- 7. Seed application tables (synthetic agent activity)
INSERT INTO agent_query (request_text, generated_sql, provenance, status) VALUES
 ('How many manufacturing runs passed and how many failed?',
  'SELECT is_pass, COUNT(*) FROM quality_result GROUP BY is_pass;',
  '{"tables":["quality_result"],"model":"asu-codex"}', 'answered'),
 ('Which ten process variables have the highest percentage of missing values?',
  'SELECT variable_id, AVG((value IS NULL)::int) ... LIMIT 10;',
  '{"tables":["process_measurement"],"model":"asu-codex"}', 'answered'),
 ('Compare variables 40, 59 and 103 between passed and failed runs.',
  NULL, '{"tables":["process_measurement","quality_result"]}', 'pending');

INSERT INTO tool_invocation (query_id, tool_name, tool_input, duration_ms, succeeded) VALUES
 (1, 'get_database_schema', NULL, 12, TRUE),
 (1, 'execute_sql', '{"sql":"SELECT is_pass, COUNT(*) FROM quality_result GROUP BY is_pass"}', 35, TRUE),
 (1, 'verify_result', '{"rows":2}', 8, TRUE),
 (2, 'execute_sql', '{"sql":"missing-value ranking"}', 410, TRUE),
 (2, 'verify_result', '{"rows":10}', 9, TRUE),
 (3, 'compare_quality_groups', '{"variable_ids":[40,59,103]}', 0, FALSE);

COMMIT;

-- 8. Demo: show every table
SELECT * FROM dataset_source;
SELECT * FROM manufacturing_run   ORDER BY run_id LIMIT 10;
SELECT * FROM quality_result      ORDER BY run_id LIMIT 10;
SELECT * FROM process_variable    ORDER BY variable_id LIMIT 10;
SELECT * FROM process_measurement ORDER BY run_id, variable_id LIMIT 10;
SELECT * FROM agent_query;
SELECT * FROM tool_invocation;

SELECT 'manufacturing_run' AS tbl, COUNT(*) FROM manufacturing_run
UNION ALL SELECT 'quality_result', COUNT(*) FROM quality_result
UNION ALL SELECT 'process_variable', COUNT(*) FROM process_variable
UNION ALL SELECT 'process_measurement', COUNT(*) FROM process_measurement;
