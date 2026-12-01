"""The six FabLens tools operate on real PostgreSQL data."""
import math

import database
import queries

DATA_TABLES = {"dataset_source", "manufacturing_run", "quality_result",
               "process_variable", "process_measurement"}


def integer(value, minimum, maximum, name):
    if isinstance(value, bool) or str(value).strip() != str(int(value)):
        raise ValueError(f"{name} must be a whole number.")
    value = int(value)
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return value


def variable_ids(values):
    if isinstance(values, str):
        values = values.replace(" ", "").split(",")
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= 20:
        raise ValueError("Choose between 1 and 20 variable IDs.")
    return sorted(set(integer(v, 0, 589, "Variable ID") for v in values))


def get_database_schema():
    # Catalog inspection is fixed application SQL, not generated SQL.
    result = database.read("""
        SELECT c.relname AS table_name, a.attname AS column_name,
               format_type(a.atttypid, a.atttypmod) AS data_type,
               a.attnotnull AS required,
               pg_get_expr(d.adbin, d.adrelid) AS default_or_generated
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid
        LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum
        WHERE n.nspname='public' AND c.relkind='r'
          AND c.relname=ANY(%s) AND a.attnum>0 AND NOT a.attisdropped
        ORDER BY c.relname, a.attnum
    """, (sorted(DATA_TABLES | {"agent_query", "tool_invocation"}),))
    constraints = database.read("""
        SELECT c.relname AS table_name, con.conname AS constraint_name,
               pg_get_constraintdef(con.oid) AS definition
        FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relname=ANY(%s)
        ORDER BY c.relname, con.conname
    """, (sorted(DATA_TABLES | {"agent_query", "tool_invocation"}),))
    result["constraints"] = constraints["rows"]
    return result


def search_process_variables(keywords):
    text = str(keywords).strip()
    if len(text) > 100:
        raise ValueError("Search must be at most 100 characters.")
    return database.read("""
        SELECT variable_id, variable_name FROM process_variable
        WHERE variable_name ILIKE %s OR variable_id::text=%s
        ORDER BY variable_id LIMIT 50
    """, ("%" + text + "%", text))


def execute_sql(query, parameters=()):
    """Execute only reviewed analytical templates with separately bound values.

    Free-form generated SQL stays unavailable until its integration is specified.
    Exact membership excludes modifying CTEs, extra statements and unsafe functions.
    """
    allowed = {item[1].strip(): item[1] for item in queries.ANALYSES.values() if item[1]}
    if not isinstance(query, str) or query.strip() not in allowed:
        raise ValueError("Only the reviewed FabLens analytical statements are enabled. Free-form SQL is unavailable.")
    query = allowed[query.strip()]
    if query == queries.OUTCOMES:
        if parameters:
            raise ValueError("Outcome counts do not take parameters.")
    elif query in (queries.MISSING, queries.DIFFERENCES, queries.FAILED_MEANS):
        if len(parameters) != 1:
            raise ValueError("A result count is required.")
        parameters = (integer(parameters[0], 1, 50, "Result count"),)
    elif query == queries.COMPARE:
        if len(parameters) != 1:
            raise ValueError("Variable IDs are required.")
        parameters = (variable_ids(parameters[0]),)
    elif query == queries.ABNORMAL:
        if len(parameters) != 1:
            raise ValueError("A threshold is required.")
        threshold = float(parameters[0])
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError("Threshold must be a finite positive number.")
        parameters = (threshold,)
    return database.read(query, parameters)


def compare_quality_groups(variable_ids):
    return execute_sql(queries.COMPARE, (variable_ids,))


def find_abnormal_runs(threshold):
    return execute_sql(queries.ABNORMAL, (threshold,))


def verify_result(result, context=None):
    context = context or {}
    columns = result.get("columns", [])
    rows = result.get("rows", [])
    checks = []
    checks.append(("Every row matches the result columns", all(len(row) == len(columns) for row in rows)))
    checks.append(("Displayed row count is consistent", result.get("row_count") == len(rows)))
    checks.append(("Result contains no nonfinite numeric values", all(
        not isinstance(value, float) or math.isfinite(value) for row in rows for value in row)))
    if context.get("analysis") == "outcomes" and not result.get("truncated"):
        total = database.read("SELECT COUNT(*) AS runs FROM quality_result")["rows"][0][0]
        checks.append(("Pass and fail counts match an independent database count", sum(row[1] for row in rows) == total))
    if context.get("analysis") == "compare":
        selected = set(variable_ids(context["variable_ids"]))
        checks.append(("Only requested variables are returned", all(row[0] in selected for row in rows)))
        checks.append(("Both quality groups are represented", len(rows) == 2 * len(selected)))
    if context.get("analysis") == "abnormal":
        checks.append(("Each returned run has at least three abnormal readings", all(row[2] >= 3 for row in rows)))
        ids = [row[0] for row in rows]
        failures = database.read("SELECT COUNT(*) FROM quality_result WHERE run_id=ANY(%s) AND NOT is_pass", (ids,))["rows"][0][0]
        checks.append(("Returned runs have failed quality labels", failures == len(ids)))
    return {"passed": all(passed for _, passed in checks),
            "checks": [{"label": label, "passed": passed} for label, passed in checks],
            "empty": not rows, "truncated": result.get("truncated", False),
            "note": "An empty result can be valid. These checks do not prove every interpretation correct."}
