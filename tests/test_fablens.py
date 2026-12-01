"""Run against the local FabLens database: python -m unittest discover -s tests -v."""
import csv
from pathlib import Path
import statistics
import unittest

import psycopg2

import agent
from app import app
import database
import queries
import tools


class FabLensTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (Path(__file__).resolve().parents[1] / "database/uci-secom.csv").open(newline="") as stream:
            cls.csv_rows = list(csv.DictReader(stream))

    def test_schema_and_real_data_counts(self):
        schema = tools.get_database_schema()
        self.assertEqual({row[0] for row in schema["rows"]}, tools.DATA_TABLES | {"agent_query", "tool_invocation"})
        foreign_keys = [row for row in schema["constraints"] if row[2].startswith("FOREIGN KEY")]
        self.assertEqual(len(foreign_keys), 5)
        counts = database.read("""SELECT (SELECT COUNT(*) FROM manufacturing_run),
            (SELECT COUNT(*) FROM quality_result),(SELECT COUNT(*) FROM process_variable),
            COUNT(*),COUNT(*) FILTER (WHERE value IS NULL) FROM process_measurement""")["rows"][0]
        raw_missing = sum(not row[str(i)].strip() for row in self.csv_rows for i in range(590))
        self.assertEqual(counts, [1567, 1567, 590, 924530, raw_missing])
        self.assertEqual(raw_missing, 41951)
        incomplete = database.read("SELECT run_id FROM process_measurement GROUP BY run_id HAVING COUNT(*)<>590")
        self.assertFalse(incomplete["rows"])
        missing_labels = database.read("SELECT run_id FROM manufacturing_run LEFT JOIN quality_result USING (run_id) WHERE quality_label IS NULL")
        self.assertFalse(missing_labels["rows"])

    def test_pass_fail_encoding(self):
        result = tools.execute_sql(queries.OUTCOMES)
        self.assertEqual(result["rows"], [["Pass", 1463, 93.36], ["Fail", 104, 6.64]])
        self.assertTrue(tools.verify_result(result, {"analysis": "outcomes"})["passed"])

    def test_group_comparison_matches_source_csv(self):
        result = tools.compare_quality_groups([40, 59, 103])
        self.assertEqual(result["row_count"], 6)
        for row in result["rows"]:
            var, outcome, readings, missing, average, sd, low, high = row
            group = [r for r in self.csv_rows if (r["Pass/Fail"] == "-1") == (outcome == "Pass")]
            values = [float(r[str(var)]) for r in group if r[str(var)].strip()]
            self.assertEqual(readings, len(values))
            self.assertEqual(missing, len(group) - len(values))
            self.assertAlmostEqual(average, statistics.mean(values), places=3)
            self.assertAlmostEqual(sd, statistics.stdev(values), places=3)

    def test_missingness_ranking_matches_source_csv(self):
        expected = sorted([(i, sum(not r[str(i)].strip() for r in self.csv_rows)) for i in range(590)],
                          key=lambda item: (-item[1], item[0]))[:10]
        result = tools.execute_sql(queries.MISSING, (10,))
        self.assertEqual([(r[0], r[2]) for r in result["rows"]], expected)

    def test_difference_ranking_excludes_undefined_groups(self):
        result = tools.execute_sql(queries.DIFFERENCES, (10,))
        expected = []
        for i in range(590):
            passed, failed = [], []
            for row in self.csv_rows:
                if row[str(i)].strip():
                    (passed if row["Pass/Fail"] == "-1" else failed).append(float(row[str(i)]))
            values = passed + failed
            if passed and failed and len(values) > 1:
                sd = statistics.stdev(values)
                if sd > 0:
                    expected.append((i, (statistics.mean(failed) - statistics.mean(passed)) / sd))
        expected.sort(key=lambda item: (-abs(item[1]), item[0]))
        self.assertEqual([r[0] for r in result["rows"]], [item[0] for item in expected[:10]])

    def test_abnormal_analysis_returns_all_matching_failed_runs(self):
        scales = {}
        for i in range(590):
            values = [float(r[str(i)]) for r in self.csv_rows if r[str(i)].strip()]
            if len(values) > 1 and statistics.stdev(values) > 0:
                scales[i] = (statistics.mean(values), statistics.stdev(values))
        expected = []
        for run_id, row in enumerate(self.csv_rows, 1):
            if row["Pass/Fail"] != "1":
                continue
            abnormal = sum(bool(row[str(i)].strip()) and abs(float(row[str(i)]) - mu) > 3 * sd
                           for i, (mu, sd) in scales.items())
            if abnormal >= 3:
                expected.append((run_id, abnormal))
        expected.sort(key=lambda item: (-item[1], item[0]))
        result = tools.find_abnormal_runs(3)
        self.assertEqual([(r[0], r[2]) for r in result["rows"]], expected)
        self.assertEqual(len(expected), 64)

    def test_failed_means_match_source_csv(self):
        expected = []
        for i in range(590):
            values = [float(r[str(i)]) for r in self.csv_rows if r["Pass/Fail"] == "1" and r[str(i)].strip()]
            if values:
                expected.append((i, statistics.mean(values)))
        expected.sort(key=lambda item: (-item[1], item[0]))
        result = tools.execute_sql(queries.FAILED_MEANS, (10,))
        self.assertEqual([r[0] for r in result["rows"]], [r[0] for r in expected[:10]])

    def test_arbitrary_sql_is_rejected(self):
        for query in ["SELECT 1", "SELECT pg_sleep(10)", "SELECT * FROM agent_query",
                      "SELECT * INTO copied FROM quality_result", "SELECT * FROM quality_result FOR UPDATE",
                      "WITH changed AS (DELETE FROM quality_result RETURNING *) SELECT * FROM changed",
                      queries.OUTCOMES + "; DELETE FROM quality_result", "/* SELECT */ DROP TABLE quality_result"]:
            with self.subTest(query=query), self.assertRaises(ValueError):
                tools.execute_sql(query)

    def test_parameter_validation_and_injection(self):
        for ids in ["-1", "590", "40); DELETE FROM process_variable; --", "", "1.5"]:
            with self.subTest(ids=ids), self.assertRaises((ValueError, TypeError)):
                tools.compare_quality_groups(ids)
        for threshold in [0, -3, "NaN", "Infinity"]:
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                tools.find_abnormal_runs(threshold)
        self.assertEqual(tools.search_process_variables("%' OR 1=1; --")["rows"], [])
        with self.assertRaises(ValueError):
            tools.execute_sql(queries.MISSING.strip(), (500000,))

    def test_database_permissions_independently_block_writes(self):
        for statement in ["UPDATE quality_result SET quality_label=quality_label WHERE FALSE",
                          "CREATE TEMP TABLE fablens_permission_probe (id int)",
                          "SELECT * FROM agent_query"]:
            conn = database.connect()
            try:
                conn.set_session(readonly=False)
                with conn.cursor() as cur:
                    with self.assertRaises(psycopg2.Error):
                        cur.execute(statement)
            finally:
                conn.rollback()
                conn.close()
        conn = database.connect("logger")
        try:
            with conn.cursor() as cur:
                with self.assertRaises(psycopg2.Error):
                    cur.execute("UPDATE process_measurement SET value=value WHERE FALSE")
        finally:
            conn.rollback()
            conn.close()

    def test_real_logging_and_failed_attempt_retention(self):
        run = agent.run_analysis("compare")
        record = database.read("SELECT status,provenance FROM agent_query WHERE query_id=%s", (run["query_id"],), section="logger")["rows"][0]
        self.assertEqual(record[0], "answered")
        self.assertFalse(record[1]["synthetic"])
        self.assertEqual(record[1]["result"]["row_count"], 6)
        with self.assertRaises(ValueError):
            agent.run_analysis("compare", "590")
        failed = database.read("SELECT status FROM agent_query ORDER BY query_id DESC LIMIT 1", section="logger")["rows"][0][0]
        self.assertEqual(failed, "failed")
        call = database.read("SELECT tool_name,succeeded FROM tool_invocation ORDER BY invocation_id DESC LIMIT 1", section="logger")["rows"][0]
        self.assertEqual(call, ["compare_quality_groups", False])

    def test_verify_result_rejects_inconsistent_rows(self):
        result = {"columns": ["a", "b"], "rows": [[1]], "row_count": 1}
        self.assertFalse(tools.verify_result(result)["passed"])

    def test_pending_features_are_explicit(self):
        with self.assertRaisesRegex(RuntimeError, "official ASU"):
            agent.answer_question("How many runs passed?")
        with self.assertRaisesRegex(ValueError, "pending"):
            agent.run_analysis("similar")

    def test_routes_forms_and_security_headers(self):
        with app.test_client() as client:
            for route in ["/", "/runs?outcome=fail", "/runs/825?page=12", "/variables?page=24",
                          "/variables?q=40", "/variables/40", "/analyst", "/history", "/schema", "/analysis/similar"]:
                with self.subTest(route=route):
                    response = client.get(route)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
            self.assertEqual(client.get("/runs/999999").status_code, 404)
            self.assertEqual(client.get("/", headers={"Host": "untrusted.example"}).status_code, 400)
            self.assertEqual(client.get("/variables/590").status_code, 400)
            self.assertEqual(client.get("/runs?start=2026-99-88").status_code, 400)
            self.assertEqual(client.post("/analysis/compare", data={"variables": "40"}).status_code, 400)
            with client.session_transaction() as saved:
                token = saved["csrf"]
            response = client.post("/analysis/compare", data={"csrf": token,"variables":"40,59,103"}, follow_redirects=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Checks passed", response.data)


if __name__ == "__main__":
    unittest.main()
