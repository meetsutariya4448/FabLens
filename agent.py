"""FabLens LLM agent: Gemini chooses tools, PostgreSQL answers, every step is logged.

Flow (Phase 1 architecture): user request -> get_database_schema -> Gemini selects a
tool -> tool runs read-only SQL on PostgreSQL -> verify_result -> Gemini explains.
Each request is stored in agent_query and each tool call in tool_invocation.
"""
import re
from time import perf_counter

import database
import queries
import settings
import tools

MAX_STEPS = 8
ROWS_TO_MODEL = 40
ROWS_TO_STORE = 200
TABLES = sorted(tools.DATA_TABLES)

SYSTEM_PROMPT = """You are FabLens, a careful data analyst for semiconductor manufacturing quality.
You answer questions about the SECOM dataset stored in PostgreSQL by calling tools.

DATABASE SCHEMA
{schema}

DATA FACTS
- 1,567 manufacturing runs (run_id 1..1567), each with exactly one quality_result. Production ran July 19 - October 17, 2008.
  Data quirk: run_timestamp is stored as written in the Kaggle CSV, where dates with day <= 12 have day and month
  swapped (2008-01-08 really means 2008-08-01). For date questions, use the actual time:
  CASE WHEN EXTRACT(DAY FROM run_timestamp) <= 12 THEN make_timestamp(EXTRACT(YEAR FROM run_timestamp)::int,
  EXTRACT(DAY FROM run_timestamp)::int, EXTRACT(MONTH FROM run_timestamp)::int, EXTRACT(HOUR FROM run_timestamp)::int,
  EXTRACT(MINUTE FROM run_timestamp)::int, EXTRACT(SECOND FROM run_timestamp)) ELSE run_timestamp END
  Mention this correction (one short clause) only when your answer depends on dates.
- quality_result.quality_label: -1 = pass, 1 = fail. Prefer the boolean quality_result.is_pass (TRUE = pass).
- 590 anonymous process variables (variable_id 0..589, variable_name 'feature_<id>'). No units or physical meaning are known.
- process_measurement has one row per (run_id, variable_id); value IS NULL means the reading is missing (never treat NULL as 0).

TOOLS
- compare_quality_groups: compare specific variables between passed and failed runs.
- find_abnormal_runs: failed runs with at least three readings beyond N standard deviations (default 3).
- execute_sql with analysis="similar_runs" and run_id: runs with measurement patterns similar to a run. Its distance is the
  root-mean-square difference of per-variable z-scores (clipped at +/-5) over variables both runs measured; lower = more similar.
- execute_sql with analysis="differences" | "missing" | "failed_means" | "outcomes": reviewed ranking queries.
- execute_sql with query: any other question. Write ONE PostgreSQL SELECT (or WITH ... SELECT) statement.
  No semicolons, no comments, no data modification. Inline literal values. Use explicit JOINs.
  Cast to numeric before ROUND, e.g. ROUND(AVG(value)::numeric, 4). Add LIMIT 50 or less unless you aggregate.
- search_process_variables: look up variables by number or name.
Every result is verified automatically; the verification comes back with the rows.

ANSWERING
- Use only numbers that appear in tool results. Never invent data. If a tool fails, fix the call and retry once.
- Then answer in plain English: 2-6 short sentences or bullet points, leading with the direct answer.
- The app already shows the full result table and SQL, so summarize the key rows instead of reprinting the table.
- Mention relevant caveats briefly (missing values, anonymous variables, association is not causation).
- Plain text and simple Markdown only (bold, bullets, `code`). Never use LaTeX; write symbols like <= or ±.
- If the question is unrelated to this manufacturing database, say so politely without calling tools."""

FUNCTIONS = [
    {"name": "execute_sql",
     "description": "Run read-only SQL on the FabLens PostgreSQL database. Provide EITHER `query` "
                    "(one SELECT statement you write) OR `analysis` (a reviewed analysis) with its inputs.",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string", "description": "A single read-only PostgreSQL SELECT statement."},
         "analysis": {"type": "string",
                      "enum": ["outcomes", "differences", "missing", "failed_means", "similar_runs"],
                      "description": "Name of a reviewed analysis to run instead of writing SQL."},
         "run_id": {"type": "integer", "description": "Target run for analysis='similar_runs'."},
         "count": {"type": "integer", "description": "How many rows to return for ranking analyses (1-50, default 10)."}}}},
    {"name": "compare_quality_groups",
     "description": "Compare process variables between passed and failed runs: readings, missing values, "
                    "average, standard deviation, minimum and maximum for each group.",
     "parameters": {"type": "object", "properties": {
         "variable_ids": {"type": "array", "items": {"type": "integer"},
                          "description": "Between 1 and 20 variable IDs from 0 to 589."}},
         "required": ["variable_ids"]}},
    {"name": "find_abnormal_runs",
     "description": "Find failed runs with at least three readings more than `threshold` standard "
                    "deviations from their variable's mean, most abnormal first.",
     "parameters": {"type": "object", "properties": {
         "threshold": {"type": "number", "description": "Standard deviation threshold, default 3."}}}},
    {"name": "search_process_variables",
     "description": "Search process variables by ID or name fragment (e.g. '59' or 'feature_10').",
     "parameters": {"type": "object", "properties": {
         "keywords": {"type": "string"}}, "required": ["keywords"]}},
]

ANALYSIS_KINDS = {"outcomes": "outcomes", "differences": "differences", "missing": "missing",
                  "failed_means": "failed_means", "similar_runs": "similar"}


class AgentError(RuntimeError):
    """A problem the user can act on (missing key, quota, invalid model...)."""


def make_client(key):
    # Imported lazily so the rest of FabLens works even before Gemini is set up.
    from google import genai
    return genai.Client(api_key=key)


def schema_summary(schema):
    columns = {}
    for table, column, data_type, required, default in schema["rows"]:
        if table in tools.DATA_TABLES:
            columns.setdefault(table, []).append(f"{column} {data_type}" + (" NOT NULL" if required else ""))
    keys = [f"{t}: {d}" for t, _, d in schema["constraints"]
            if t in tools.DATA_TABLES and d.startswith(("PRIMARY KEY", "FOREIGN KEY"))]
    return "\n".join([f"{t}({', '.join(c)})" for t, c in sorted(columns.items())] + ["Keys:"] + keys)


def tables_used(sql):
    return [t for t in TABLES if re.search(r"\b" + t + r"\b", sql or "")]


def friendly_error(error):
    text = str(error)
    code = getattr(error, "code", None)
    if code in (400, 401, 403) and re.search(r"API.?key|PERMISSION|UNAUTHENTICATED|invalid", text, re.I):
        return "Gemini rejected the API key. Open Settings and connect a valid key."
    if code == 429:
        return "Gemini's rate limit or free quota was reached. Wait a minute and try again."
    if code == 404:
        return "The selected Gemini model is not available for this key. Pick another model in Settings."
    if code and code >= 500:
        return "Gemini is temporarily unavailable. Please try again shortly."
    return "Gemini request failed: " + text[:300]


def call_tool(query_id, name, arguments, function, *args):
    start = perf_counter()
    try:
        result = function(*args)
    except Exception:
        database.log_tool(query_id, name, arguments, (perf_counter() - start) * 1000, False)
        raise
    database.log_tool(query_id, name, arguments, (perf_counter() - start) * 1000, True)
    return result


def run_tool(query_id, name, args):
    """Execute one tool call requested by Gemini and verify its result."""
    context = {}
    if name == "execute_sql":
        analysis = args.get("analysis")
        if analysis:
            if analysis not in ANALYSIS_KINDS:
                raise ValueError("Unknown analysis " + str(analysis))
            kind = ANALYSIS_KINDS[analysis]
            count = args.get("count") or 10
            context = {"analysis": kind}
            if kind == "similar":
                if args.get("run_id") is None:
                    raise ValueError("run_id is required for similar_runs.")
                context["run_id"] = args["run_id"]
                result = call_tool(query_id, name, args, tools.find_similar_runs, args["run_id"], count)
            else:
                params = () if kind == "outcomes" else (count,)
                result = call_tool(query_id, name, args, tools.execute_sql, queries.ANALYSES[kind][1], params)
        else:
            if not args.get("query"):
                raise ValueError("Provide either `query` or `analysis`.")
            result = call_tool(query_id, name, {"query": args["query"]}, tools.execute_sql, args["query"])
    elif name == "compare_quality_groups":
        ids = args.get("variable_ids") or []
        context = {"analysis": "compare", "variable_ids": ids}
        result = call_tool(query_id, name, args, tools.compare_quality_groups, ids)
    elif name == "find_abnormal_runs":
        threshold = args.get("threshold") or 3
        context = {"analysis": "abnormal"}
        result = call_tool(query_id, name, {"threshold": threshold}, tools.find_abnormal_runs, threshold)
    elif name == "search_process_variables":
        result = call_tool(query_id, name, args, tools.search_process_variables, args.get("keywords", ""))
    else:
        raise ValueError("Unknown tool " + str(name))
    verification = call_tool(query_id, "verify_result", {"tool": name, "rows": result["row_count"]},
                             tools.verify_result, result, context)
    return result, verification


def answer_question(question, client=None, history=None):
    """Answer a natural-language question with Gemini + FabLens tools. Returns the query_id."""
    if not isinstance(question, str) or not question.strip() or len(question) > 2000:
        raise ValueError("Enter a question between 1 and 2,000 characters.")
    key = settings.api_key()
    if client is None and not key:
        raise AgentError("Connect Gemini first: open Settings and paste your free API key.")
    from google.genai import types

    question = question.strip()
    model = settings.model()
    query_id = database.start_request(question, "llm_agent")
    steps, sqls = [], []
    provenance = {"application": "FabLens", "mode": "llm_agent", "synthetic": False,
                  "model": model, "steps": steps, "follow_up_of": len(history or [])}
    try:
        schema = call_tool(query_id, "get_database_schema", {}, tools.get_database_schema)
        client = client or make_client(key)
        declarations = [types.FunctionDeclaration(name=f["name"], description=f["description"],
                                                  parameters_json_schema=f["parameters"]) for f in FUNCTIONS]
        base = dict(system_instruction=SYSTEM_PROMPT.format(schema=schema_summary(schema)), temperature=0.1,
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        with_tools = types.GenerateContentConfig(tools=[types.Tool(function_declarations=declarations)], **base)
        final_turn = types.GenerateContentConfig(**base)
        # Earlier turns of this chat (question, answer) so follow-up questions have context.
        contents = []
        for previous_question, previous_answer in (history or [])[-4:]:
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=previous_question)]))
            contents.append(types.Content(role="model", parts=[types.Part.from_text(text=previous_answer)]))
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=question)]))
        answer = None
        for step in range(MAX_STEPS):
            config = with_tools if step < MAX_STEPS - 1 else final_turn
            try:
                response = client.models.generate_content(model=model, contents=contents, config=config)
            except Exception as error:
                raise AgentError(friendly_error(error)) from error
            calls = response.function_calls or []
            if not calls:
                answer = (response.text or "").strip()
                break
            contents.append(response.candidates[0].content)
            parts = []
            for call in calls:
                args = dict(call.args or {})
                record = {"tool": call.name, "arguments": args}
                try:
                    result, verification = run_tool(query_id, call.name, args)
                    if call.name != "search_process_variables" and result.get("sql"):
                        sqls.append(result["sql"].strip())
                    record.update({"sql": result.get("sql"), "verification": verification,
                                   "result": {**result, "rows": result["rows"][:ROWS_TO_STORE]}})
                    reply = {"ok": True, "columns": result["columns"], "rows": result["rows"][:ROWS_TO_MODEL],
                             "row_count": result["row_count"], "truncated": result["truncated"],
                             "rows_shown_to_you": min(ROWS_TO_MODEL, result["row_count"]),
                             "verification_passed": verification["passed"],
                             "failed_checks": [c["label"] for c in verification["checks"] if not c["passed"]]}
                except Exception as error:
                    record["error"] = str(error)[:500]
                    reply = {"ok": False, "error": str(error)[:500]}
                steps.append(record)
                parts.append(types.Part.from_function_response(
                    name=call.name, response=database.clean(reply), id=getattr(call, "id", None)))
            contents.append(types.Content(role="user", parts=parts))
        if not answer:
            raise AgentError("Gemini did not produce an answer. Try rephrasing the question.")
        data_steps = [s for s in steps if "result" in s]
        provenance.update({"answer": answer, "turns": step + 1,
                           "tables": sorted({t for sql in sqls for t in tables_used(sql)}),
                           "verified": bool(data_steps) and all(s["verification"]["passed"] for s in data_steps)})
        database.finish_request(query_id, "\n\n".join(sqls) or None, "answered", provenance)
        return query_id
    except Exception as error:
        provenance["error"] = str(error)[:500]
        database.finish_request(query_id, "\n\n".join(sqls) or None, "failed", provenance)
        if not isinstance(error, (AgentError, ValueError)):
            wrapped = AgentError("The agent stopped unexpectedly: " + str(error)[:300])
            wrapped.query_id = query_id
            raise wrapped from error
        error.query_id = query_id
        raise


def run_analysis(kind, selected="40,59,103", threshold="3", count="10", run_id="825"):
    if kind not in queries.ANALYSES:
        raise ValueError("Choose one of the listed FabLens analyses.")
    title, sql, description = queries.ANALYSES[kind]
    if sql is None:
        raise ValueError(description)
    request = title
    if kind == "compare":
        request += ": " + str(selected)
    if kind == "abnormal":
        request += "; standard deviation threshold " + str(threshold)
    if kind == "similar":
        request += ": run " + str(run_id)
    query_id = database.start_request(request, "sql_analysis")
    result = None
    context = {"analysis": kind, "variable_ids": selected, "run_id": run_id}
    try:
        call_tool(query_id, "get_database_schema", {}, tools.get_database_schema)
        if kind == "compare":
            result = call_tool(query_id, "compare_quality_groups", {"variable_ids": selected},
                               tools.compare_quality_groups, selected)
        elif kind == "abnormal":
            result = call_tool(query_id, "find_abnormal_runs", {"threshold": threshold},
                               tools.find_abnormal_runs, threshold)
        elif kind == "similar":
            result = call_tool(query_id, "execute_sql", {"analysis": kind, "run_id": run_id, "count": count},
                               tools.find_similar_runs, run_id, count)
        else:
            params = () if kind == "outcomes" else (count,)
            result = call_tool(query_id, "execute_sql", {"analysis": kind, "parameters": params},
                               tools.execute_sql, sql, params)
        verification = call_tool(query_id, "verify_result", {"analysis": kind, "rows": result["row_count"]},
                                 tools.verify_result, result, context)
        status = "answered" if verification["passed"] else "failed"
        provenance = {"application": "FabLens", "mode": "sql_analysis", "synthetic": False,
                      "analysis": kind, "verification": verification,
                      "inputs": {"variables": selected, "threshold": threshold, "count": count, "run_id": run_id},
                      "result": result, "explanation": description}
        database.finish_request(query_id, result["sql"], status, provenance)
        return {"query_id": query_id, "title": title, "description": description,
                "result": result, "verification": verification}
    except Exception as error:
        database.finish_request(query_id, result.get("sql") if result else None, "failed",
                                {"application": "FabLens", "mode": "sql_analysis", "synthetic": False,
                                 "error": str(error), "analysis": kind})
        raise


def search_variables(text):
    query_id = database.start_request("Search process variables: " + str(text), "variable_search")
    try:
        result = call_tool(query_id, "search_process_variables", {"keywords": text},
                           tools.search_process_variables, text)
        database.finish_request(query_id, result["sql"], "answered",
                                {"application": "FabLens", "mode": "variable_search", "synthetic": False})
        return result
    except Exception as error:
        database.finish_request(query_id, None, "failed", {"application": "FabLens", "mode": "variable_search",
                                "synthetic": False, "error": str(error)})
        raise
