"""Controlled tool execution and the pending ASU LLM integration boundary."""
from time import perf_counter

import database
import queries
import tools

API_MESSAGE = ("Live LLM integration is pending the official ASU endpoint, model, "
               "authentication and request/response instructions. No alternative API is configured.")


def answer_question(question):
    if not isinstance(question, str) or not question.strip() or len(question) > 2000:
        raise ValueError("Enter a question between 1 and 2,000 characters.")
    query_id = database.start_request(question.strip(), "llm_pending")
    database.finish_request(query_id, None, "failed",
                            {"application": "FabLens", "mode": "llm_pending",
                             "synthetic": False, "error": API_MESSAGE})
    raise RuntimeError(API_MESSAGE)


def call_tool(query_id, name, arguments, function, *args):
    start = perf_counter()
    try:
        result = function(*args)
    except Exception:
        database.log_tool(query_id, name, arguments, (perf_counter() - start) * 1000, False)
        raise
    database.log_tool(query_id, name, arguments, (perf_counter() - start) * 1000, True)
    return result


def run_analysis(kind, selected="40,59,103", threshold="3", count="10"):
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
    query_id = database.start_request(request, "sql_analysis")
    result = None
    context = {"analysis": kind, "variable_ids": selected}
    try:
        call_tool(query_id, "get_database_schema", {}, tools.get_database_schema)
        if kind == "compare":
            result = call_tool(query_id, "compare_quality_groups", {"variable_ids": selected},
                               tools.compare_quality_groups, selected)
        elif kind == "abnormal":
            result = call_tool(query_id, "find_abnormal_runs", {"threshold": threshold},
                               tools.find_abnormal_runs, threshold)
        else:
            params = () if kind == "outcomes" else (count,)
            result = call_tool(query_id, "execute_sql", {"analysis": kind, "parameters": params},
                               tools.execute_sql, sql, params)
        verification = call_tool(query_id, "verify_result", {"analysis": kind, "rows": result["row_count"]},
                                 tools.verify_result, result, context)
        status = "answered" if verification["passed"] else "failed"
        provenance = {"application": "FabLens", "mode": "sql_analysis", "synthetic": False,
                      "analysis": kind, "verification": verification,
                      "inputs": {"variables": selected, "threshold": threshold, "count": count},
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
