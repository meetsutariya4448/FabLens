"""Direct PostgreSQL connectivity and controlled application logging."""
from configparser import ConfigParser
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import math
import os

import psycopg2
from psycopg2.extras import Json

BASE = Path(__file__).resolve().parent
MAX_ROWS = 500


def load_config(section="reader"):
    parser = ConfigParser(interpolation=None)
    parser.read(os.environ.get("FABLENS_CONFIG", str(BASE / "database.ini")))
    if not parser.has_section(section):
        raise RuntimeError("Database configuration is missing. Run setup_database.py or configure database.ini.")
    config = dict(parser.items(section))
    # The one-command launcher runs a private PostgreSQL server whose port can change
    # between starts, so it passes the live host/port through the environment.
    for key in ("host", "port"):
        if os.environ.get("FABLENS_DB_" + key.upper()):
            config[key] = os.environ["FABLENS_DB_" + key.upper()]
    port_file = BASE / ".fablens-db.port"
    if not os.environ.get("FABLENS_DB_PORT") and port_file.exists():
        config["port"] = port_file.read_text().strip()  # live port of the start.py server
    return config


def connect(section="reader"):
    conn = psycopg2.connect(**load_config(section), connect_timeout=5,
                            application_name="FabLens")
    if section == "reader":
        conn.set_session(readonly=True)
    return conn


def clean(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, Decimal):
        return float(value) if value.is_finite() else None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value


def read(sql, params=(), section="reader", limit=MAX_ROWS):
    conn = None
    cur = None
    try:
        conn = connect(section)
        cur = conn.cursor()
        cur.execute("SET LOCAL statement_timeout = '20s'")
        cur.execute("SET LOCAL search_path = pg_catalog, public")
        cur.execute(sql, params)
        columns = [c.name for c in cur.description]
        rows = cur.fetchmany(limit + 1)
        display_sql = cur.query.decode(conn.encoding)
        return {"columns": columns, "rows": clean(rows[:limit]),
                "row_count": min(len(rows), limit), "truncated": len(rows) > limit,
                "sql": display_sql, "limit": limit}
    finally:
        if cur:
            cur.close()
        if conn:
            conn.rollback()
            conn.close()


def write(sql, params):
    conn = None
    cur = None
    try:
        conn = connect("logger")
        cur = conn.cursor()
        cur.execute(sql, params)
        row = cur.fetchone() if cur.description else None
        conn.commit()
        return row[0] if row else None
    except Exception:
        if conn:
            conn.rollback()
        raise
    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


def start_request(text, mode):
    return write("""INSERT INTO agent_query (request_text, provenance)
                    VALUES (%s, %s) RETURNING query_id""",
                 (text, Json({"application": "FabLens", "mode": mode, "synthetic": False})))


def log_tool(query_id, name, arguments, duration, succeeded):
    write("""INSERT INTO tool_invocation
             (query_id, tool_name, tool_input, duration_ms, succeeded)
             VALUES (%s, %s, %s, %s, %s)""",
          (query_id, name, Json(clean(arguments)), max(0, int(duration)), succeeded))


def finish_request(query_id, sql, status, provenance):
    write("""UPDATE agent_query SET generated_sql=%s, status=%s, provenance=%s
             WHERE query_id=%s""", (sql, status, Json(clean(provenance)), query_id))
