"""FabLens local manufacturing analysis application."""
import logging
import os
import secrets

from flask import (Flask, abort, flash, redirect, render_template,
                   request, session, url_for)
import psycopg2
from werkzeug.exceptions import SecurityError

import agent
import database
import queries
import tools

app = Flask(__name__)
app.config.update(SECRET_KEY=os.environ.get("FABLENS_SESSION_SECRET") or secrets.token_hex(32),
                  MAX_CONTENT_LENGTH=16384, SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax", TRUSTED_HOSTS=["127.0.0.1", "localhost"])


@app.before_request
def protect_forms():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    if request.method == "POST":
        supplied = request.form.get("csrf", "")
        if not secrets.compare_digest(supplied, session["csrf"]):
            abort(400, "The form expired. Reload the page and try again.")
        if request.headers.get("Origin") and request.headers["Origin"] != request.host_url.rstrip("/"):
            abort(400, "This form must be submitted from FabLens.")


@app.after_request
def response_headers(response):
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.context_processor
def shared():
    return {"analyses": queries.ANALYSES, "examples": queries.EXAMPLES,
            "csrf": session.get("csrf"), "api_pending": agent.API_MESSAGE}


@app.template_filter("number")
def number(value):
    if value is None:
        return "Missing"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    return str(value)


def page_number():
    return tools.integer(request.args.get("page", "1"), 1, 100000, "Page")


@app.route("/")
def index():
    summary = database.read("""
        SELECT (SELECT COUNT(*) FROM manufacturing_run) AS runs,
               (SELECT COUNT(*) FROM process_variable) AS variables,
               COUNT(*) AS measurement_slots,
               COUNT(*) FILTER (WHERE value IS NULL) AS missing,
               COUNT(value) AS readings
        FROM process_measurement
    """)["rows"][0]
    outcomes = tools.execute_sql(queries.OUTCOMES)
    months = database.read("""
        SELECT to_char(mr.run_timestamp, 'YYYY-MM') AS month,
               COUNT(*) FILTER (WHERE qr.is_pass) AS passed,
               COUNT(*) FILTER (WHERE NOT qr.is_pass) AS failed
        FROM manufacturing_run mr JOIN quality_result qr USING (run_id)
        GROUP BY to_char(mr.run_timestamp, 'YYYY-MM') ORDER BY month
    """)["rows"]
    recent = database.read("""SELECT query_id, LEFT(request_text,90) AS request,
                              status, created_at, provenance->>'mode' AS mode
                              FROM agent_query ORDER BY query_id DESC LIMIT 5""", section="logger")
    return render_template("index.html", active="overview", summary=summary,
                           outcomes=outcomes, months=months, recent=recent,
                           missing=tools.execute_sql(queries.MISSING, (5,)))


@app.route("/analyst", methods=["GET", "POST"])
def analyst():
    if request.method == "POST":
        try:
            agent.answer_question(request.form.get("question", ""))
        except (ValueError, RuntimeError) as error:
            flash(str(error), "warning")
        return redirect(url_for("analyst"))
    return render_template("analyst.html", active="analyst")


@app.route("/analysis/<kind>", methods=["GET", "POST"])
def analysis(kind):
    if kind not in queries.ANALYSES:
        abort(404)
    if kind == "similar":
        return render_template("analysis.html", active="analysis", kind=kind,
                               title=queries.ANALYSES[kind][0], description=queries.ANALYSES[kind][2],
                               run=None, pending=True)
    if request.method == "POST":
        run = agent.run_analysis(kind, request.form.get("variables", "40,59,103"),
                                 request.form.get("threshold", "3"), request.form.get("count", "10"))
        return redirect(url_for("analysis", kind=kind, query=run["query_id"]))
    run = None
    inputs = {"variables": "40,59,103", "threshold": "3", "count": "10"}
    if request.args.get("query"):
        query_id = tools.integer(request.args["query"], 1, 2147483647, "Query ID")
        saved = database.read("SELECT provenance FROM agent_query WHERE query_id=%s", (query_id,), section="logger")
        if not saved["rows"]:
            abort(404)
        provenance = saved["rows"][0][0] or {}
        if provenance.get("analysis") != kind or "result" not in provenance:
            abort(404)
        run = {"query_id": query_id, "result": provenance["result"],
               "verification": provenance["verification"]}
        inputs.update(provenance.get("inputs", {}))
    title, _, description = queries.ANALYSES[kind]
    return render_template("analysis.html", active="analysis", kind=kind, title=title,
                           description=description, run=run, pending=False, inputs=inputs)


@app.route("/runs")
def runs():
    page = page_number()
    outcome = request.args.get("outcome", "all")
    if outcome not in ("all", "pass", "fail"):
        raise ValueError("Choose All, Pass or Fail.")
    start = request.args.get("start", "").strip()
    end = request.args.get("end", "").strip()
    conditions, params = [], []
    if outcome != "all":
        conditions.append("qr.is_pass=%s")
        params.append(outcome == "pass")
    from datetime import date
    for value in [start, end]:
        if value:
            date.fromisoformat(value)
    if start and end and start > end:
        raise ValueError("The start date must be before the end date.")
    if start:
        conditions.append("mr.run_timestamp >= %s::date")
        params.append(start)
    if end:
        conditions.append("mr.run_timestamp < %s::date + INTERVAL '1 day'")
        params.append(end)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    base = " FROM manufacturing_run mr JOIN quality_result qr USING (run_id)"
    total = database.read("SELECT COUNT(*)" + base + where, tuple(params))["rows"][0][0]
    result = database.read("""SELECT mr.run_id, mr.run_timestamp,
        CASE WHEN qr.is_pass THEN 'Pass' ELSE 'Fail' END AS outcome"""
        + base + where + " ORDER BY mr.run_id LIMIT 25 OFFSET %s", tuple(params) + ((page - 1) * 25,))
    return render_template("runs.html", active="runs", result=result, total=total, page=page,
                           outcome=outcome, start=start, end=end)


@app.route("/runs/<int:run_id>")
def run_detail(run_id):
    page = page_number()
    run = database.read("""SELECT mr.run_id, mr.run_timestamp,
          CASE WHEN qr.is_pass THEN 'Pass' ELSE 'Fail' END AS outcome, ds.source_name
          FROM manufacturing_run mr JOIN quality_result qr USING (run_id)
          JOIN dataset_source ds USING (source_id) WHERE mr.run_id=%s""", (run_id,))
    if not run["rows"]:
        abort(404)
    summary = database.read("SELECT COUNT(*), COUNT(value), COUNT(*) FILTER (WHERE value IS NULL) FROM process_measurement WHERE run_id=%s", (run_id,))["rows"][0]
    result = database.read("""SELECT pv.variable_id, pv.variable_name, pm.value
                              FROM process_measurement pm JOIN process_variable pv USING (variable_id)
                              WHERE pm.run_id=%s ORDER BY pv.variable_id LIMIT 50 OFFSET %s""",
                           (run_id, (page - 1) * 50))
    return render_template("run_detail.html", active="runs", run=run["rows"][0],
                           result=result, summary=summary, page=page)


@app.route("/variables")
def variables():
    page = page_number()
    term = request.args.get("q", "").strip()
    if len(term) > 100:
        raise ValueError("Search must be at most 100 characters.")
    if term:
        matches = agent.search_variables(term)
        ids = [row[0] for row in matches["rows"]]
        where, params = " WHERE pv.variable_id=ANY(%s)", (ids,)
        total = len(ids)
    else:
        where, params = "", ()
        total = database.read("SELECT COUNT(*) FROM process_variable")["rows"][0][0]
    result = database.read("""SELECT pv.variable_id, pv.variable_name, COUNT(pm.value) AS readings,
            COUNT(*) FILTER (WHERE pm.value IS NULL) AS missing,
            ROUND(AVG(pm.value)::numeric,4) AS average,
            ROUND(STDDEV(pm.value)::numeric,4) AS standard_deviation
            FROM process_variable pv LEFT JOIN process_measurement pm USING (variable_id)"""
            + where + " GROUP BY pv.variable_id,pv.variable_name ORDER BY pv.variable_id LIMIT 25 OFFSET %s",
            params + ((page - 1) * 25,))
    return render_template("variables.html", active="variables", result=result, total=total, page=page, term=term)


@app.route("/variables/<int:variable_id>")
def variable_detail(variable_id):
    variable_id = tools.integer(variable_id, 0, 589, "Variable ID")
    result = tools.compare_quality_groups([variable_id])
    readings = database.read("""SELECT pm.run_id, mr.run_timestamp,
                      CASE WHEN qr.is_pass THEN 'Pass' ELSE 'Fail' END AS outcome, pm.value
                      FROM process_measurement pm JOIN manufacturing_run mr USING (run_id)
                      JOIN quality_result qr USING (run_id) WHERE variable_id=%s
                      ORDER BY pm.run_id LIMIT 25""", (variable_id,))
    return render_template("variable_detail.html", active="variables", variable_id=variable_id,
                           result=result, readings=readings)


@app.route("/history")
def history():
    page = page_number()
    total = database.read("SELECT COUNT(*) FROM agent_query", section="logger")["rows"][0][0]
    result = database.read("""SELECT aq.query_id, LEFT(aq.request_text,100) AS request,
            aq.status, aq.created_at, aq.provenance->>'mode' AS mode,
            COUNT(ti.invocation_id) AS tool_calls
            FROM agent_query aq LEFT JOIN tool_invocation ti USING (query_id)
            GROUP BY aq.query_id ORDER BY aq.query_id DESC LIMIT 20 OFFSET %s""",
            ((page - 1) * 20,), section="logger")
    return render_template("history.html", active="history", result=result, total=total, page=page)


@app.route("/history/<int:query_id>")
def history_detail(query_id):
    saved = database.read("SELECT request_text,status,created_at,generated_sql,provenance FROM agent_query WHERE query_id=%s", (query_id,), section="logger")
    if not saved["rows"]:
        abort(404)
    calls = database.read("""SELECT invocation_id,tool_name,tool_input,duration_ms,succeeded,invoked_at
                              FROM tool_invocation WHERE query_id=%s ORDER BY invoked_at,invocation_id""", (query_id,), section="logger")
    return render_template("history_detail.html", active="history", query_id=query_id,
                           saved=saved["rows"][0], calls=calls)


@app.route("/schema")
def schema():
    return render_template("schema.html", active="schema", result=tools.get_database_schema())


@app.errorhandler(ValueError)
def invalid_input(error):
    return render_template("error.html", active="", title="Check your input", message=str(error)), 400


@app.errorhandler(psycopg2.Error)
def database_error(error):
    app.logger.error("Database operation failed: %s", error.pgcode)
    return render_template("error.html", active="", title="Database request could not finish",
                           message="Check your database connection and try again. No manufacturing data was changed."), 503


@app.errorhandler(RuntimeError)
def configuration_error(error):
    return render_template("error.html", active="", title="Configuration required", message=str(error)), 503


@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", active="", title="Record not found", message="This page or record does not exist."), 404


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", active="", title="Request could not be accepted", message=error.description), 400


@app.errorhandler(SecurityError)
def untrusted_host(error):
    return "FabLens accepts requests from localhost only.", 400


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    app.run(host="127.0.0.1", port=int(os.environ.get("FABLENS_PORT", "5412")), debug=False)
