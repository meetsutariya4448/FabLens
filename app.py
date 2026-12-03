"""FabLens local manufacturing analysis application."""
import logging
import os
import re
import secrets

from flask import (Flask, abort, flash, redirect, render_template,
                   request, session, url_for)
import psycopg2
from werkzeug.exceptions import SecurityError

from markupsafe import Markup, escape

import agent
import database
import queries
import settings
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
        supplied = request.form.get("csrf") or request.headers.get("X-CSRF-Token", "")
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
            "csrf": session.get("csrf"), "gemini_connected": bool(settings.api_key()),
            "gemini_model": settings.model(), "key_url": settings.KEY_URL,
            "tab_labels": TAB_LABELS}


TAB_LABELS = {"outcomes": "Outcomes", "differences": "Group differences", "abnormal": "Abnormal runs",
              "missing": "Missing values", "compare": "Compare variables", "similar": "Similar runs",
              "failed_means": "Failed-run averages"}


def _inline(text):
    text = str(escape(text))
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?!\w)", r"<em>\1</em>", text)
    return text


@app.template_filter("markdown")
def markdown_lite(text):
    """Render the small Markdown subset Gemini uses (escaped first, so it is XSS-safe)."""
    html, items, paragraph = [], [], []

    def flush():
        if paragraph:
            html.append("<p>" + " ".join(paragraph) + "</p>")
            paragraph.clear()
        if items:
            html.append("<ul>" + "".join("<li>" + i + "</li>" for i in items) + "</ul>")
            items.clear()
    for line in str(text or "").splitlines():
        stripped = line.strip()
        bullet = re.match(r"^([-*•]|\d+[.)])\s+(.*)", stripped)
        heading = re.match(r"^#{1,6}\s+(.*)", stripped)
        if not stripped:
            flush()
        elif heading:
            flush()
            html.append("<h3>" + _inline(heading.group(1)) + "</h3>")
        elif bullet:
            if paragraph:
                html.append("<p>" + " ".join(paragraph) + "</p>")
                paragraph.clear()
            items.append(_inline(bullet.group(2)))
        else:
            if items:
                flush()
            paragraph.append(_inline(stripped))
    flush()
    return Markup("".join(html))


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


@app.route("/dataset")
def dataset():
    summary = database.read("""
        SELECT (SELECT COUNT(*) FROM manufacturing_run) AS runs,
               (SELECT COUNT(*) FROM process_variable) AS variables,
               COUNT(*) AS measurement_slots,
               COUNT(*) FILTER (WHERE value IS NULL) AS missing,
               COUNT(value) AS readings
        FROM process_measurement
    """)["rows"][0]
    outcomes = tools.execute_sql(queries.OUTCOMES)
    weeks = database.read(f"""
        SELECT to_char(date_trunc('week', {queries.ACTUAL_TIME}), 'MM/DD') AS week,
               COUNT(*) FILTER (WHERE qr.is_pass) AS passed,
               COUNT(*) FILTER (WHERE NOT qr.is_pass) AS failed
        FROM manufacturing_run mr JOIN quality_result qr USING (run_id)
        GROUP BY date_trunc('week', {queries.ACTUAL_TIME}) ORDER BY date_trunc('week', {queries.ACTUAL_TIME})
    """)["rows"]
    period = database.read(f"""SELECT to_char(MIN({queries.ACTUAL_TIME}), 'Mon DD'), to_char(MAX({queries.ACTUAL_TIME}), 'Mon DD YYYY')
                               FROM manufacturing_run mr""")["rows"][0]
    counts = database.read("""SELECT 'dataset_source', COUNT(*) FROM dataset_source
        UNION ALL SELECT 'manufacturing_run', COUNT(*) FROM manufacturing_run
        UNION ALL SELECT 'quality_result', COUNT(*) FROM quality_result
        UNION ALL SELECT 'process_variable', COUNT(*) FROM process_variable
        UNION ALL SELECT 'process_measurement', COUNT(*) FROM process_measurement""")["rows"]
    logs = database.read("""SELECT (SELECT COUNT(*) FROM agent_query), (SELECT COUNT(*) FROM tool_invocation)""",
                         section="logger")["rows"][0]
    return render_template("dataset.html", active="dataset", summary=summary, outcomes=outcomes,
                           weeks=weeks, period=period, missing=tools.execute_sql(queries.MISSING, (5,)),
                           schema=tools.get_database_schema(),
                           counts=dict(counts) | {"agent_query": logs[0], "tool_invocation": logs[1]})


@app.route("/schema")
def schema():
    return redirect(url_for("dataset") + "#schema")


def load_session(query_id):
    saved = database.read("""SELECT query_id, request_text, status, created_at, generated_sql, provenance
                             FROM agent_query WHERE query_id=%s""", (query_id,), section="logger")
    if not saved["rows"]:
        return None
    query_id, question, status, created, sql, provenance = saved["rows"][0]
    provenance = provenance or {}
    if provenance.get("mode") != "llm_agent":
        return None
    calls = database.read("""SELECT tool_name, duration_ms, succeeded FROM tool_invocation
                             WHERE query_id=%s ORDER BY invoked_at, invocation_id""", (query_id,), section="logger")
    return {"query_id": query_id, "question": question, "status": status, "created": created,
            "sql": sql, "provenance": provenance, "calls": calls["rows"],
            "steps": provenance.get("steps", [])}


def chat_messages():
    """The current browser's conversation: query IDs kept in the signed session cookie."""
    return [m for m in (load_session(i) for i in session.get("chat", [])) if m]


@app.route("/")
def chat():
    if request.args.get("open"):
        ids = request.args["open"].split(",")[:30]
        session["chat"] = [tools.integer(i, 1, 2147483647, "Query ID") for i in ids]
        return redirect(url_for("chat"))
    return render_template("chat.html", active="chat", messages=chat_messages(), draft=request.args.get("q", ""))


@app.route("/chat/new", methods=["POST"])
def chat_new():
    session["chat"] = []
    return redirect(url_for("chat"))


@app.route("/ask")
@app.route("/analyst")
def analyst():
    if request.args.get("query"):
        return redirect(url_for("chat", open=request.args["query"]))
    return redirect(url_for("chat", q=request.args.get("q", "")) if request.args.get("q") else url_for("chat"))


@app.route("/api/ask", methods=["POST"])
def api_ask():
    data = request.get_json(silent=True) or {}
    question = data.get("question", "")
    history = [(m["question"], m["provenance"].get("answer")) for m in chat_messages()
               if m["status"] == "answered" and m["provenance"].get("answer")][-4:]
    try:
        query_id = agent.answer_question(question, history=history)
    except (ValueError, agent.AgentError) as error:
        query_id = getattr(error, "query_id", None)
        if not query_id:
            return {"error": str(error), "needs_key": not settings.api_key()}
    session["chat"] = (session.get("chat", []) + [query_id])[-30:]
    return {"query_id": query_id, "html": render_template("_message.html", m=load_session(query_id))}


def connect_key(key):
    """Validate a Gemini key with Google and save it. Returns the chosen model."""
    if not re.fullmatch(r"[A-Za-z0-9_\-.]{20,200}", key or ""):
        raise ValueError("That doesn't look like a Gemini API key. Copy the whole key from Google AI Studio.")
    try:
        models = settings.available_models(key)
    except Exception as error:
        raise ValueError(agent.friendly_error(error)) from error
    current = settings.model()
    settings.save(key, current if current in models else settings.recommended_model(models))
    return settings.model()


@app.route("/api/connect", methods=["POST"])
def api_connect():
    data = request.get_json(silent=True) or {}
    try:
        return {"ok": True, "model": connect_key(str(data.get("api_key", "")).strip())}
    except ValueError as error:
        return {"ok": False, "error": str(error)}


@app.route("/settings", methods=["GET", "POST"])
def settings_page():
    models = []
    if request.method == "POST":
        action = request.form.get("action")
        back = "settings_page"
        if action == "connect":
            try:
                flash(f"Gemini connected. Using {connect_key(request.form.get('api_key', '').strip())}.", "success")
            except ValueError as error:
                flash(str(error), "warning")
        elif action == "model":
            name = request.form.get("model", "").strip()
            if not re.fullmatch(r"[a-z0-9.\-]{3,80}", name):
                flash("Choose a model from the list.", "warning")
            else:
                settings.save(model_name=name)
                flash(f"Now using {name}.", "success")
        elif action == "disconnect":
            settings.disconnect()
            flash("Gemini key removed from this computer.", "success")
        return redirect(url_for(back))
    if settings.api_key():
        try:
            models = settings.available_models(settings.api_key())
        except Exception as error:
            flash(agent.friendly_error(error), "warning")
    return render_template("settings.html", active="settings", models=models,
                           masked=settings.masked_key(), env_path=settings.ENV_PATH.name)


@app.route("/analysis/<kind>", methods=["GET", "POST"])
def analysis(kind):
    if kind not in queries.ANALYSES:
        abort(404)
    if request.method == "POST":
        run = agent.run_analysis(kind, request.form.get("variables", "40,59,103"),
                                 request.form.get("threshold", "3"), request.form.get("count", "10"),
                                 request.form.get("run_id", "825"))
        return redirect(url_for("analysis", kind=kind, query=run["query_id"]))
    run = None
    inputs = {"variables": "40,59,103", "threshold": "3", "count": "10",
              "run_id": request.args.get("run_id", "825")}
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
                           description=description, run=run, inputs=inputs)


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
                           result=result, readings=readings, histogram=histogram(variable_id))


def histogram(variable_id, bins=20):
    """Share of pass and fail readings per value bin (each group sums to 100%)."""
    data = database.read("""
        WITH v AS (SELECT pm.value, qr.is_pass FROM process_measurement pm
                   JOIN quality_result qr ON qr.run_id = pm.run_id
                   WHERE pm.variable_id = %s AND pm.value IS NOT NULL),
             b AS (SELECT MIN(value) AS lo, MAX(value) AS hi FROM v)
        SELECT CASE WHEN b.hi = b.lo THEN 1 ELSE LEAST(width_bucket(v.value, b.lo, b.hi, %s), %s) END,
               v.is_pass, COUNT(*), MIN(b.lo), MIN(b.hi)
        FROM v CROSS JOIN b GROUP BY 1, 2 ORDER BY 1""", (variable_id, bins, bins))["rows"]
    if not data:
        return None
    totals = {True: 0, False: 0}
    for _, passed, count, _, _ in data:
        totals[passed] += count
    shares = {(b, p): 100.0 * c / totals[p] for b, p, c, _, _ in data if totals[p]}
    rows = [(b, shares.get((b, True), 0.0), shares.get((b, False), 0.0)) for b in range(1, bins + 1)]
    return {"bins": rows, "low": data[0][3], "high": data[0][4], "peak": max(max(r[1], r[2]) for r in rows) or 1,
            "passed": totals[True], "failed": totals[False]}


@app.route("/history")
def history():
    page = page_number()
    total = database.read("SELECT COUNT(*) FROM agent_query", section="logger")["rows"][0][0]
    result = database.read("""SELECT aq.query_id, LEFT(aq.request_text,100) AS request,
            aq.status, to_char(aq.created_at, 'YYYY-MM-DD HH24:MI') AS created,
            COALESCE(aq.provenance->>'mode', 'phase2_seed') AS mode,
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


@app.errorhandler(ValueError)
def invalid_input(error):
    return render_template("error.html", active="", title="Check your input", message=str(error)), 400


@app.errorhandler(psycopg2.Error)
def database_error(error):
    app.logger.error("Database operation failed: %s", error.pgcode)
    return render_template("error.html", active="", title="Database request could not finish",
                           message="Check your database connection and try again. No manufacturing data was changed."), 503


@app.errorhandler(agent.AgentError)
def agent_error(error):
    return render_template("error.html", active="", title="Gemini request failed", message=str(error)), 503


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
    print("Tip: `python start.py` starts the database and FabLens together.")
    app.run(host="127.0.0.1", port=int(os.environ.get("FABLENS_PORT", "5412")), debug=False)
