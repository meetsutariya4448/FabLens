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

    def test_agent_sql_guard_blocks_unsafe_statements(self):
        for query in ["SELECT pg_sleep(10)", "SELECT * INTO copied FROM quality_result",
                      "SELECT * FROM quality_result FOR UPDATE",
                      "WITH changed AS (DELETE FROM quality_result RETURNING *) SELECT * FROM changed",
                      queries.OUTCOMES + "; DELETE FROM quality_result", "/* SELECT */ DROP TABLE quality_result",
                      "DELETE FROM quality_result", "SELECT set_config('x', 'y', false)", ""]:
            with self.subTest(query=query), self.assertRaises(ValueError):
                tools.execute_sql(query)
        # The database role is the real boundary: log tables are invisible to agent SQL.
        with self.assertRaises(psycopg2.Error):
            tools.execute_sql("SELECT * FROM agent_query")
        self.assertEqual(tools.execute_sql("SELECT COUNT(*) FROM quality_result WHERE NOT is_pass")["rows"], [[104]])

    def test_similar_runs_match_source_csv(self):
        stats = {}
        for i in range(590):
            values = [float(r[str(i)]) for r in self.csv_rows if r[str(i)].strip()]
            if len(values) > 1 and statistics.stdev(values) > 0:
                stats[i] = (statistics.mean(values), statistics.stdev(values))

        def z(row):
            return {i: max(-5, min(5, (float(row[str(i)]) - mu) / sd))
                    for i, (mu, sd) in stats.items() if row[str(i)].strip()}
        target = z(self.csv_rows[824])
        expected = []
        for run_id, row in enumerate(self.csv_rows, 1):
            if run_id == 825:
                continue
            other = z(row)
            shared = [i for i in target if i in other]
            if len(shared) >= 0.5 * len(target):
                expected.append((sum((other[i] - target[i]) ** 2 for i in shared) / len(shared)) ** 0.5)
                expected[-1] = (expected[-1], run_id)
        expected.sort()
        result = tools.find_similar_runs(825, 10)
        self.assertEqual([r[0] for r in result["rows"]], [run for _, run in expected[:10]])
        for row, (distance, _) in zip(result["rows"], expected):
            self.assertAlmostEqual(row[4], distance, places=3)
        self.assertTrue(tools.verify_result(result, {"analysis": "similar", "run_id": 825})["passed"])
        with self.assertRaises(ValueError):
            tools.find_similar_runs(999999)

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

    def test_agent_loop_with_simulated_gemini(self):
        from google.genai import types

        class Models:
            def __init__(self):
                self.turn = 0
                self.seen = []

            def generate_content(self, model, contents, config):
                self.turn += 1
                self.seen.append(contents[-1])
                if self.turn == 1:
                    call = types.FunctionCall(name="execute_sql", args={
                        "query": "SELECT CASE WHEN is_pass THEN 'Pass' ELSE 'Fail' END AS outcome, "
                                 "COUNT(*) AS runs FROM quality_result GROUP BY is_pass ORDER BY runs DESC"})
                elif self.turn == 2:
                    call = types.FunctionCall(name="compare_quality_groups", args={"variable_ids": [40, 59]})
                else:
                    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(
                        role="model", parts=[types.Part.from_text(text="**1,463** runs passed and 104 failed.")]))])
                return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(
                    role="model", parts=[types.Part(function_call=call)]))])

        class Client:
            models = Models()

        client = Client()
        query_id = agent.answer_question("How many runs passed and failed?", client=client)
        saved = database.read("SELECT status, generated_sql, provenance FROM agent_query WHERE query_id=%s",
                              (query_id,), section="logger")["rows"][0]
        self.assertEqual(saved[0], "answered")
        self.assertIn("quality_result", saved[1])
        self.assertEqual(saved[2]["mode"], "llm_agent")
        self.assertTrue(saved[2]["verified"])
        self.assertEqual(saved[2]["steps"][0]["result"]["rows"], [["Pass", 1463], ["Fail", 104]])
        reply = client.models.seen[1].parts[0].function_response.response
        self.assertEqual(reply["rows"], [["Pass", 1463], ["Fail", 104]])
        tools_used = [r[0] for r in database.read(
            "SELECT tool_name FROM tool_invocation WHERE query_id=%s ORDER BY invocation_id",
            (query_id,), section="logger")["rows"]]
        self.assertEqual(tools_used, ["get_database_schema", "execute_sql", "verify_result",
                                      "compare_quality_groups", "verify_result"])
        with app.test_client() as web:
            page = web.get(f"/?open={query_id}", follow_redirects=True)
            self.assertIn(b"<strong>1,463</strong> runs passed", page.data)

    def test_agent_errors_are_reported_and_logged(self):
        class Broken:
            class models:
                @staticmethod
                def generate_content(**kwargs):
                    error = RuntimeError("API key not valid")
                    error.code = 400
                    raise error
        with self.assertRaisesRegex(agent.AgentError, "API key"):
            agent.answer_question("How many runs passed?", client=Broken())
        last = database.read("SELECT status FROM agent_query ORDER BY query_id DESC LIMIT 1", section="logger")
        self.assertEqual(last["rows"][0][0], "failed")
        with self.assertRaises(ValueError):
            agent.answer_question("   ")

    def test_chat_api_requires_csrf_and_reports_bad_keys(self):
        with app.test_client() as web:
            web.get("/")
            self.assertEqual(web.post("/api/ask", json={"question": "x"}).status_code, 400)
            with web.session_transaction() as saved:
                token = saved["csrf"]
            reply = web.post("/api/connect", json={"api_key": "short"}, headers={"X-CSRF-Token": token}).get_json()
            self.assertFalse(reply["ok"])
            reply = web.post("/api/ask", json={"question": "   "}, headers={"X-CSRF-Token": token}).get_json()
            self.assertIn("error", reply)

    def test_markdown_rendering_escapes_html(self):
        from app import markdown_lite
        html = str(markdown_lite("**Bold** <script>x</script>\n\n- one\n- `two`"))
        self.assertIn("<strong>Bold</strong> &lt;script&gt;", html)
        self.assertIn("<ul><li>one</li><li><code>two</code></li></ul>", html)

    def test_routes_forms_and_security_headers(self):
        with app.test_client() as client:
            for route in ["/", "/runs?outcome=fail", "/runs/825?page=12", "/variables?page=24",
                          "/variables?q=40", "/variables/40", "/", "/dataset", "/settings", "/history", "/analysis/similar"]:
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
            self.assertIn(b"All checks passed", response.data)


if __name__ == "__main__":
    unittest.main()
