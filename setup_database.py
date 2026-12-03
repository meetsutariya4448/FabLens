"""Create a new FabLens database; never initialize an existing database."""
import argparse
from configparser import ConfigParser
import csv
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import psycopg2
from psycopg2 import sql

BASE = Path(__file__).resolve().parent


def setup(name, csv_path, admin_uri=None, psql="psql", host=None):
    """Create database `name`, load SECOM with the original Phase 2 scripts, add roles.

    admin_uri/psql/host let the one-command launcher (start.py) point this at its
    private PostgreSQL server. Without them the standard PG* environment variables apply.
    """
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name):
        raise ValueError("Choose a lowercase database name of at most 32 letters, digits or underscores.")
    if (BASE / "database.ini").exists():
        raise ValueError("database.ini already exists; preserve it and use the configured database.")
    with csv_path.open(newline="") as stream:
        rows = list(csv.reader(stream))
    expected = ["Time"] + [str(i) for i in range(590)] + ["Pass/Fail"]
    if rows[0] != expected or len(rows) != 1568 or any(len(r) != 592 for r in rows):
        raise ValueError("Expected the original 1,567-row, 592-column Kaggle SECOM CSV.")
    if sorted(int(r[-1]) for r in rows[1:]).count(-1) != 1463:
        raise ValueError("Unexpected quality-label distribution.")
    admin = psycopg2.connect(admin_uri) if admin_uri else psycopg2.connect(dbname="postgres")
    admin.autocommit = True
    try:
        with admin.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,))
            if cur.fetchone():
                raise ValueError("Database already exists. Setup refuses to modify it.")
            role_names = [name + "_reader", name + "_logger"]
            cur.execute("SELECT rolname FROM pg_roles WHERE rolname=ANY(%s)", (role_names,))
            if cur.fetchone():
                raise ValueError("A requested role already exists. Use a different new database name.")
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    finally:
        admin.close()

    # These originals are executed only after the new-database existence check.
    destination = BASE / "database" / "uci-secom.csv"
    if csv_path.resolve() != destination.resolve():
        shutil.copy2(csv_path, destination)
    for script in ["01_schema.sql", "02_load_data.sql"]:
        target = admin_uri.rsplit("/", 1)[0] + "/" + name if admin_uri else name
        subprocess.run([psql, "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", target,
                        "-f", str(BASE / "database" / script)],
                       cwd=BASE / "database", check=True, stdout=subprocess.DEVNULL,
                       env={**os.environ, "PGOPTIONS": "-c client_min_messages=warning"})
    conn = psycopg2.connect(admin_uri.rsplit("/", 1)[0] + "/" + name) if admin_uri else psycopg2.connect(dbname=name)
    config = ConfigParser(interpolation=None)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_setting('port')")
            port = cur.fetchone()[0]
            cur.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
            cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            for kind in ["reader", "logger"]:
                role = name + "_" + kind
                password = secrets.token_urlsafe(32)
                cur.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT").format(sql.Identifier(role)), (password,))
                cur.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(name), sql.Identifier(role)))
                cur.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(role)))
                cur.execute(sql.SQL("ALTER ROLE {} SET statement_timeout='20s'").format(sql.Identifier(role)))
                cur.execute(sql.SQL("ALTER ROLE {} SET idle_in_transaction_session_timeout='30s'").format(sql.Identifier(role)))
                config[kind] = {"host": host or os.environ.get("PGHOST", "localhost"), "port": port,
                                "database": name, "user": role, "password": password}
            reader = sql.Identifier(name + "_reader")
            logger = sql.Identifier(name + "_logger")
            cur.execute(sql.SQL("GRANT SELECT ON dataset_source, manufacturing_run, quality_result, process_variable, process_measurement TO {}").format(reader))
            cur.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only=on").format(reader))
            cur.execute(sql.SQL("GRANT SELECT, INSERT ON agent_query, tool_invocation TO {}").format(logger))
            cur.execute(sql.SQL("GRANT UPDATE (generated_sql, provenance, status) ON agent_query TO {}").format(logger))
            cur.execute(sql.SQL("GRANT USAGE, SELECT ON SEQUENCE agent_query_query_id_seq, tool_invocation_invocation_id_seq TO {}").format(logger))
        conn.commit()
    finally:
        conn.close()
    write_config(config)
    print(f"Created {name}, imported real SECOM data, and configured separate restricted roles.")
    print("Local credentials saved to ignored database.ini with owner-only permissions.")


def write_config(config):
    path = BASE / "database.ini"
    with path.open("w") as stream:
        config.write(stream)
    path.chmod(0o600)


def reset_role_passwords(name, admin_uri, host):
    """Recreate a lost database.ini for an existing database by issuing new role passwords."""
    conn = psycopg2.connect(admin_uri)
    conn.autocommit = True
    config = ConfigParser(interpolation=None)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT current_setting('port')")
            port = cur.fetchone()[0]
            for kind in ["reader", "logger"]:
                role = name + "_" + kind
                password = secrets.token_urlsafe(32)
                cur.execute(sql.SQL("ALTER ROLE {} PASSWORD %s").format(sql.Identifier(role)), (password,))
                config[kind] = {"host": host, "port": port, "database": name, "user": role, "password": password}
    finally:
        conn.close()
    write_config(config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="fablens")
    parser.add_argument("--csv", type=Path, default=BASE / "database" / "uci-secom.csv")
    args = parser.parse_args()
    setup(args.database, args.csv)
