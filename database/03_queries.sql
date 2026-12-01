-- FabLens : Phase 2 : application queries

-- ===== INSERT: agent logs a new user request and the tools it called =====
WITH q AS (
  INSERT INTO agent_query (request_text, generated_sql, provenance, status)
  VALUES ('Show the process variables with the highest average values among failed runs.',
          'SELECT pm.variable_id, AVG(pm.value) FROM process_measurement pm JOIN quality_result qr USING (run_id) WHERE NOT qr.is_pass GROUP BY pm.variable_id ORDER BY 2 DESC LIMIT 10;',
          '{"tables":["process_measurement","quality_result"],"model":"asu-codex"}',
          'answered')
  RETURNING query_id
)
INSERT INTO tool_invocation (query_id, tool_name, tool_input, duration_ms)
SELECT query_id, t.tool, t.inp::jsonb, t.ms
FROM q, (VALUES ('get_database_schema', NULL, 10),
                ('execute_sql', '{"limit":10}', 120),
                ('verify_result', '{"rows":10}', 7)) AS t(tool, inp, ms)
RETURNING invocation_id, query_id, tool_name;

-- ===== UPDATE: the pending request gets answered; SQL and status recorded =====
UPDATE agent_query
SET    generated_sql = 'SELECT pm.variable_id, qr.is_pass, AVG(pm.value), STDDEV(pm.value) FROM process_measurement pm JOIN quality_result qr USING (run_id) WHERE pm.variable_id IN (40,59,103) GROUP BY 1,2;',
       status        = 'answered'
WHERE  status = 'pending'
  AND  request_text ILIKE 'Compare variables 40, 59 and 103%'
RETURNING query_id, status;

-- ===== DELETE: drop failed tool calls (keeps the agent log clean) =====
DELETE FROM tool_invocation
WHERE  succeeded = FALSE
RETURNING invocation_id, query_id, tool_name;

-- ===== SELECT 1 (request 6): how many runs passed and failed =====
SELECT CASE WHEN qr.is_pass THEN 'Pass' ELSE 'Fail' END AS outcome,
       COUNT(*) AS runs,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct
FROM   quality_result qr
GROUP  BY qr.is_pass
ORDER  BY runs DESC;

-- ===== SELECT 2 (request 3): ten variables with the most missing values =====
SELECT pv.variable_id, pv.variable_name,
       COUNT(*) FILTER (WHERE pm.value IS NULL)                    AS missing,
       ROUND(100.0 * COUNT(*) FILTER (WHERE pm.value IS NULL) / COUNT(*), 2) AS missing_pct
FROM   process_variable pv
JOIN   process_measurement pm ON pm.variable_id = pv.variable_id
GROUP  BY pv.variable_id, pv.variable_name
ORDER  BY missing_pct DESC, pv.variable_id
LIMIT  10;

-- ===== SELECT 3 (request 4): compare variables 40, 59, 103 by outcome =====
SELECT pm.variable_id,
       CASE WHEN qr.is_pass THEN 'Pass' ELSE 'Fail' END AS outcome,
       COUNT(pm.value)                    AS readings,
       ROUND(AVG(pm.value)::numeric, 4)    AS avg_value,
       ROUND(STDDEV(pm.value)::numeric, 4) AS std_value
FROM   process_measurement pm
JOIN   quality_result qr ON qr.run_id = pm.run_id
WHERE  pm.variable_id IN (40, 59, 103)
GROUP  BY pm.variable_id, qr.is_pass
ORDER  BY pm.variable_id, outcome;

-- ===== SELECT 4 (request 1): variables that differ most between pass and fail =====
WITH stats AS (
  SELECT pm.variable_id,
         AVG(pm.value) FILTER (WHERE qr.is_pass)     AS avg_pass,
         AVG(pm.value) FILTER (WHERE NOT qr.is_pass) AS avg_fail,
         STDDEV(pm.value)                            AS sd_all
  FROM   process_measurement pm
  JOIN   quality_result qr ON qr.run_id = pm.run_id
  GROUP  BY pm.variable_id
)
SELECT variable_id,
       ROUND(avg_pass::numeric, 4) AS avg_pass,
       ROUND(avg_fail::numeric, 4) AS avg_fail,
       ROUND(((avg_fail - avg_pass) / NULLIF(sd_all, 0))::numeric, 4) AS std_mean_diff
FROM   stats
WHERE  sd_all > 0
ORDER  BY ABS((avg_fail - avg_pass) / sd_all) DESC
LIMIT  10;

-- ===== SELECT 5 (request 2): failed runs with >= 3 readings beyond 3 standard deviations =====
WITH var_stats AS (
  SELECT variable_id, AVG(value) AS mu, STDDEV(value) AS sigma
  FROM   process_measurement
  GROUP  BY variable_id
  HAVING STDDEV(value) > 0
)
SELECT mr.run_id, mr.run_timestamp,
       COUNT(*) AS abnormal_readings
FROM   process_measurement pm
JOIN   var_stats vs        ON vs.variable_id = pm.variable_id
JOIN   manufacturing_run mr ON mr.run_id = pm.run_id
JOIN   quality_result qr    ON qr.run_id = pm.run_id
WHERE  NOT qr.is_pass
  AND  ABS(pm.value - vs.mu) > 3 * vs.sigma
GROUP  BY mr.run_id, mr.run_timestamp
HAVING COUNT(*) >= 3
ORDER  BY abnormal_readings DESC
LIMIT  20;

-- ===== SELECT 6 (provenance): tools the agent used per request =====
SELECT aq.query_id, LEFT(aq.request_text, 60) AS request, aq.status,
       COUNT(ti.invocation_id) AS tool_calls,
       STRING_AGG(ti.tool_name, ' -> ' ORDER BY ti.invoked_at, ti.invocation_id) AS tool_chain
FROM   agent_query aq
LEFT   JOIN tool_invocation ti ON ti.query_id = aq.query_id
GROUP  BY aq.query_id
ORDER  BY aq.query_id;
