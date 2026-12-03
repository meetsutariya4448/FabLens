"""FabLens analytical SQL, extending the preserved Phase 2 queries."""

# The Kaggle CSV writes dates whose day is <= 12 as YYYY-DD-MM (2008-08-01 appears as
# 2008-01-08). Stored values are kept exactly as loaded in Phase 2; this expression gives
# the actual production time (July 19 - October 17, 2008) for display and date grouping.
ACTUAL_TIME = """CASE WHEN EXTRACT(DAY FROM mr.run_timestamp) <= 12
    THEN make_timestamp(EXTRACT(YEAR FROM mr.run_timestamp)::int, EXTRACT(DAY FROM mr.run_timestamp)::int,
                        EXTRACT(MONTH FROM mr.run_timestamp)::int, EXTRACT(HOUR FROM mr.run_timestamp)::int,
                        EXTRACT(MINUTE FROM mr.run_timestamp)::int, EXTRACT(SECOND FROM mr.run_timestamp))
    ELSE mr.run_timestamp END"""

# The seven representative natural-language requests from the Phase 1 proposal.
EXAMPLES = [
    ("differences", "Which process variables show the largest differences between successful and failed manufacturing runs?"),
    ("abnormal", "Show me all failed manufacturing runs where at least three process measurements were unusually high or low."),
    ("missing", "Which ten process variables have the highest percentage of missing values?"),
    ("compare", "Compare the average values of process variables 40, 59, and 103 between passed and failed manufacturing runs."),
    ("similar", "Find manufacturing runs that have measurement patterns similar to manufacturing run 825."),
    ("outcomes", "How many manufacturing runs passed and how many failed?"),
    ("failed_means", "Show the process variables with the highest average values among failed manufacturing runs."),
]

OUTCOMES = """
    SELECT CASE WHEN is_pass THEN 'Pass' ELSE 'Fail' END AS outcome,
           COUNT(*) AS runs,
           ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS percentage
    FROM quality_result GROUP BY is_pass ORDER BY runs DESC
"""

MISSING = """
    SELECT pv.variable_id, pv.variable_name,
           COUNT(*) FILTER (WHERE pm.value IS NULL) AS missing,
           COUNT(*) AS measurement_slots,
           ROUND(100.0 * COUNT(*) FILTER (WHERE pm.value IS NULL)
                 / COUNT(*), 2) AS missing_percentage
    FROM process_variable pv
    JOIN process_measurement pm ON pv.variable_id = pm.variable_id
    GROUP BY pv.variable_id, pv.variable_name
    ORDER BY missing_percentage DESC, pv.variable_id LIMIT %s
"""

COMPARE = """
    SELECT pm.variable_id,
           CASE WHEN qr.is_pass THEN 'Pass' ELSE 'Fail' END AS outcome,
           COUNT(pm.value) AS readings,
           COUNT(*) FILTER (WHERE pm.value IS NULL) AS missing,
           ROUND(AVG(pm.value)::numeric, 4) AS average,
           ROUND(STDDEV(pm.value)::numeric, 4) AS standard_deviation,
           ROUND(MIN(pm.value)::numeric, 4) AS minimum,
           ROUND(MAX(pm.value)::numeric, 4) AS maximum
    FROM process_measurement pm
    JOIN quality_result qr ON qr.run_id = pm.run_id
    WHERE pm.variable_id = ANY(%s)
    GROUP BY pm.variable_id, qr.is_pass
    ORDER BY pm.variable_id, outcome
"""

DIFFERENCES = """
    WITH stats AS (
        SELECT pm.variable_id,
               AVG(pm.value) FILTER (WHERE qr.is_pass) AS avg_pass,
               AVG(pm.value) FILTER (WHERE NOT qr.is_pass) AS avg_fail,
               STDDEV(pm.value) AS sd_all,
               COUNT(pm.value) FILTER (WHERE qr.is_pass) AS pass_readings,
               COUNT(pm.value) FILTER (WHERE NOT qr.is_pass) AS fail_readings
        FROM process_measurement pm
        JOIN quality_result qr ON qr.run_id = pm.run_id
        GROUP BY pm.variable_id
    )
    SELECT variable_id, ROUND(avg_pass::numeric, 4) AS avg_pass,
           ROUND(avg_fail::numeric, 4) AS avg_fail,
           ROUND(((avg_fail - avg_pass) / sd_all)::numeric, 4) AS standardized_difference,
           pass_readings, fail_readings
    FROM stats
    WHERE sd_all > 0 AND avg_pass IS NOT NULL AND avg_fail IS NOT NULL
    ORDER BY ABS((avg_fail - avg_pass) / sd_all) DESC NULLS LAST, variable_id
    LIMIT %s
"""

ABNORMAL = """
    WITH var_stats AS (
        SELECT variable_id, AVG(value) AS mu, STDDEV(value) AS sigma
        FROM process_measurement GROUP BY variable_id HAVING STDDEV(value) > 0
    )
    SELECT mr.run_id, mr.run_timestamp, COUNT(*) AS abnormal_readings
    FROM process_measurement pm
    JOIN var_stats vs ON vs.variable_id = pm.variable_id
    JOIN manufacturing_run mr ON mr.run_id = pm.run_id
    JOIN quality_result qr ON qr.run_id = pm.run_id
    WHERE NOT qr.is_pass AND ABS(pm.value - vs.mu) > %s * vs.sigma
    GROUP BY mr.run_id, mr.run_timestamp HAVING COUNT(*) >= 3
    ORDER BY abnormal_readings DESC, mr.run_id
"""

FAILED_MEANS = """
    SELECT pm.variable_id, pv.variable_name, COUNT(pm.value) AS readings,
           ROUND(AVG(pm.value)::numeric, 4) AS average,
           ROUND(STDDEV(pm.value)::numeric, 4) AS standard_deviation
    FROM process_measurement pm
    JOIN quality_result qr ON qr.run_id = pm.run_id
    JOIN process_variable pv ON pv.variable_id = pm.variable_id
    WHERE NOT qr.is_pass
    GROUP BY pm.variable_id, pv.variable_name HAVING COUNT(pm.value) > 0
    ORDER BY AVG(pm.value) DESC NULLS LAST, pm.variable_id LIMIT %s
"""

# Request 5: run similarity. Each reading becomes a z-score against its variable's
# global mean and sample standard deviation (clipped to +/-5 so a single extreme
# sensor cannot dominate). The distance between two runs is the root-mean-square
# z-score difference over the variables BOTH runs measured. Candidate runs must
# share at least half of the target run's measured variables.
SIMILAR = """
    WITH stats AS (
        SELECT variable_id, AVG(value) AS mu, STDDEV(value) AS sigma
        FROM process_measurement GROUP BY variable_id HAVING STDDEV(value) > 0
    ), z AS (
        SELECT pm.run_id, pm.variable_id,
               GREATEST(-5, LEAST(5, (pm.value - s.mu) / s.sigma)) AS z
        FROM process_measurement pm JOIN stats s ON s.variable_id = pm.variable_id
        WHERE pm.value IS NOT NULL
    ), target AS (
        SELECT variable_id, z FROM z WHERE run_id = %s
    ), distances AS (
        SELECT z.run_id, COUNT(*) AS shared_variables,
               SQRT(AVG((z.z - t.z) ^ 2)) AS distance
        FROM z JOIN target t ON t.variable_id = z.variable_id
        WHERE z.run_id <> %s
        GROUP BY z.run_id
        HAVING COUNT(*) >= 0.5 * (SELECT COUNT(*) FROM target)
    )
    SELECT d.run_id, mr.run_timestamp,
           CASE WHEN qr.is_pass THEN 'Pass' ELSE 'Fail' END AS outcome,
           d.shared_variables, ROUND(d.distance::numeric, 4) AS distance
    FROM distances d
    JOIN manufacturing_run mr ON mr.run_id = d.run_id
    JOIN quality_result qr ON qr.run_id = d.run_id
    ORDER BY d.distance, d.run_id
    LIMIT %s
"""

ANALYSES = {
    "outcomes": ("Manufacturing outcomes", OUTCOMES, "Counts and percentages of all labeled manufacturing runs."),
    "differences": ("Variables that separate outcomes", DIFFERENCES, "Signed mean difference divided by the overall sample standard deviation. Ranked by absolute difference; association does not establish causation."),
    "abnormal": ("Abnormal failed runs", ABNORMAL, "All failed runs with at least three readings more than the selected number of standard deviations from their variable’s global mean."),
    "missing": ("Missing measurement analysis", MISSING, "NULL readings as a percentage of all measurement slots for each variable. Missing values are not zero."),
    "compare": ("Compare quality groups", COMPARE, "Counts, missing readings, averages and sample standard deviations for the selected anonymous process variables."),
    "similar": ("Similar manufacturing runs", SIMILAR, "Readings are standardized per variable (z-scores, clipped at ±5). Distance is the root-mean-square z difference over variables both runs measured; lower means more similar. Runs must share at least half of the target's measured variables."),
    "failed_means": ("Highest averages among failed runs", FAILED_MEANS, "Raw averages among failed runs. Anonymous variables may use different scales; this ranking does not establish physical importance."),
}
