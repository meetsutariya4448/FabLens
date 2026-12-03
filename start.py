"""FabLens one-command launcher.

    python start.py

First run: creates a virtual environment, installs dependencies (including a bundled
PostgreSQL 16 server via `pgserver`), creates the `fablens` database from the original
SECOM CSV with the Phase 2 SQL scripts, then opens FabLens in your browser.
Later runs: just start the database and the app. Press Ctrl+C to stop both.

No PostgreSQL installation, admin password or Docker is needed. Database files live in
the local `.fablens-db/` folder (delete it to rebuild the database from scratch).
"""
import hashlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import venv
import webbrowser

BASE = Path(__file__).resolve().parent
VENV = BASE / ".venv"
DATA = BASE / ".fablens-db"
SUPPORTED = ((3, 11), (3, 12))  # google-genai needs 3.11+; pgserver wheels stop at 3.12


def say(message):
    print(f"[FabLens] {message}", flush=True)


def venv_python():
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def supported(version):
    return SUPPORTED[0] <= tuple(version[:2]) <= SUPPORTED[1]


def find_supported_python():
    """Return a command for a CPython 3.11-3.12 interpreter, or None."""
    if supported(sys.version_info):
        return [sys.executable]
    candidates = []
    if os.name == "nt":
        candidates += [["py", f"-3.{minor}"] for minor in (12, 11)]
    candidates += [[f"python3.{minor}"] for minor in (12, 11)]
    for command in candidates:
        try:
            out = subprocess.run(command + ["-c", "import sys; print(sys.version_info[:2])"],
                                 capture_output=True, text=True, timeout=20)
            if out.returncode == 0:
                return command
        except (OSError, subprocess.TimeoutExpired):
            continue
    return None


def bootstrap():
    """Outer stage: make sure .venv exists with requirements, then re-run inside it."""
    if not venv_python().exists():
        python = find_supported_python()
        if python is None:
            say(f"Python {sys.version_info.major}.{sys.version_info.minor} is not supported by the bundled "
                "PostgreSQL. Please install Python 3.12 from https://www.python.org/downloads/ and run "
                "`python start.py` again (on Windows, `py -3.12 start.py`).")
            sys.exit(1)
        say("Creating a virtual environment in .venv (first run only)...")
        if python == [sys.executable]:
            venv.EnvBuilder(with_pip=True).create(VENV)
        else:
            subprocess.run(python + ["-m", "venv", str(VENV)], check=True)
    requirements = (BASE / "requirements.txt").read_bytes()
    stamp = VENV / ".fablens-requirements"
    digest = hashlib.sha256(requirements).hexdigest()
    if not stamp.exists() or stamp.read_text() != digest:
        say("Installing dependencies (first run takes a minute)...")
        subprocess.run([str(venv_python()), "-m", "pip", "install", "--disable-pip-version-check", "-q",
                        "-r", str(BASE / "requirements.txt")], check=True)
        stamp.write_text(digest)
    child = subprocess.Popen([str(venv_python()), str(BASE / "start.py"), "--inside", *sys.argv[1:]])
    while True:
        try:
            sys.exit(child.wait())
        except KeyboardInterrupt:
            continue  # Ctrl+C also reaches the child, which shuts PostgreSQL down cleanly


def free_port(preferred):
    for port in [preferred] + list(range(preferred + 1, preferred + 50)):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free local port found for FabLens.")


class Database:
    """A private PostgreSQL 16 server using the binaries bundled in the `pgserver` wheel.

    We manage it ourselves (instead of pgserver's own start/stop) so the server log lives
    OUTSIDE the data folder; on Windows a log inside it blocks crash recovery after an
    unclean exit (for example closing the terminal window).
    """

    def __init__(self):
        from pgserver._commands import POSTGRES_BIN_PATH
        self.bin = Path(POSTGRES_BIN_PATH)
        self.log = BASE / ".fablens-db.log"
        self.port_file = BASE / ".fablens-db.port"
        self.port = None

    def exe(self, name):
        return str(self.bin / (name + (".exe" if os.name == "nt" else "")))

    def run(self, *args, timeout=120):
        # Output goes to a temporary file, never a pipe: the server process started by
        # pg_ctl inherits these handles and would keep a pipe open forever.
        import tempfile
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        with tempfile.TemporaryFile(mode="w+") as output:
            result = subprocess.run(list(args), stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                    text=True, timeout=timeout, creationflags=flags)
            output.seek(0)
            result.stderr = output.read()
        return result

    def ready(self, port):
        return self.run(self.exe("pg_isready"), "-q", "-h", "127.0.0.1", "-p", str(port), timeout=15).returncode == 0

    def start(self):
        if not (DATA / "PG_VERSION").exists():
            say("Initializing the bundled PostgreSQL 16 data folder (first run only)...")
            result = self.run(self.exe("initdb"), "-D", str(DATA), "-U", "postgres", "-A", "trust",
                              "-E", "UTF8", "--locale=C")
            if result.returncode:
                raise RuntimeError("initdb failed: " + result.stderr[-800:])
        if self.port_file.exists():
            saved = int(self.port_file.read_text().strip() or 0)
            if saved and self.ready(saved):
                self.port = saved  # already running (e.g. left over from an earlier session)
                return self
        say("Starting the bundled PostgreSQL 16 server...")
        self.port = free_port(54329)
        result = self.run(self.exe("pg_ctl"), "-D", str(DATA), "-l", str(self.log), "-w", "-t", "120",
                          "-o", f"-p {self.port} -h 127.0.0.1", "start", timeout=150)
        if result.returncode or not self.ready(self.port):
            tail = self.log.read_text(errors="replace")[-1500:] if self.log.exists() else ""
            raise RuntimeError("PostgreSQL did not start. Log:\n" + result.stderr[-800:] + "\n" + tail)
        self.port_file.write_text(str(self.port))
        return self

    def stop(self):
        self.run(self.exe("pg_ctl"), "-D", str(DATA), "stop", "-m", "fast", "-w", timeout=60)
        self.port_file.unlink(missing_ok=True)

    def uri(self, database="postgres"):
        return f"postgresql://postgres@127.0.0.1:{self.port}/{database}"


def start_database():
    import psycopg2

    db = Database().start()
    admin_uri = db.uri()
    conn = psycopg2.connect(admin_uri)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname='fablens'")
        exists = bool(cur.fetchone())
    conn.close()

    import setup_database
    if not exists:
        if (BASE / "database.ini").exists():
            (BASE / "database.ini").replace(BASE / "database.ini.old")
        say("Building the fablens database from database/uci-secom.csv (about 30 seconds, first run only)...")
        setup_database.setup("fablens", BASE / "database" / "uci-secom.csv",
                             admin_uri=admin_uri, psql=db.exe("psql"), host="127.0.0.1")
    elif not (BASE / "database.ini").exists():
        say("Recreating database.ini for the existing database...")
        setup_database.reset_role_passwords("fablens", admin_uri, "127.0.0.1")
    os.environ["FABLENS_DB_HOST"] = "127.0.0.1"
    os.environ["FABLENS_DB_PORT"] = str(db.port)
    return db


def main():
    server = start_database()
    try:
        import settings
        from app import app
        port = free_port(int(os.environ.get("FABLENS_PORT", "5412")))
        url = f"http://127.0.0.1:{port}/"
        if not settings.api_key():
            say("Gemini is not connected yet. Open Settings in FabLens and paste a free key "
                f"from {settings.KEY_URL}")
        say(f"FabLens is running at {url}  (press Ctrl+C to stop)")
        if "--no-browser" not in sys.argv:
            threading.Timer(1.2, lambda: webbrowser.open(url)).start()
        app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
    finally:
        say("Stopping PostgreSQL...")
        server.stop()


if __name__ == "__main__":
    os.chdir(BASE)
    sys.path.insert(0, str(BASE))
    if "--inside" in sys.argv:
        main()
    else:
        bootstrap()
