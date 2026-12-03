"""Build the FabLens final report and user manual (.docx, plus .pdf when Microsoft Word is available).

    pip install python-docx docx2pdf
    python docs/build_docs.py

Edit the document text below, then re-run. Screenshots come from
docs/screenshots (see capture_screenshots.py).
"""
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

DOCS = Path(__file__).resolve().parent
SHOTS = DOCS / "screenshots"
REPO_URL = "https://github.com/meetsutariya4448/FabLens"
VIDEO_URL = "https://youtu.be/qOFZ_SMA4gs"
MEMBERS = ["Meet Sanjaybhai Sutariya", "Satvik Reddy Ankireddypalle",
           "Uday Kiranbhai Patel", "Vatsal Rajeshbhai Kakadiya"]
ACCENT = RGBColor(0x16, 0x16, 0x14)


# ---------------------------------------------------------------- helpers
def base_document(title, subtitle):
    doc = Document()
    styles = doc.styles
    styles["Normal"].font.name = "Calibri"
    styles["Normal"].font.size = Pt(11)
    for level, size in ((1, 15), (2, 12.5)):
        style = styles[f"Heading {level}"]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.color.rgb = ACCENT if level == 1 else RGBColor(0x22, 0x22, 0x22)
    for section in doc.sections:
        section.left_margin = section.right_margin = Inches(0.9)
        section.top_margin = section.bottom_margin = Inches(0.8)
    heading = doc.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = heading.add_run(title)
    run.bold = True
    run.font.size = Pt(24)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.add_run(subtitle).font.size = Pt(12)
    meta = doc.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta.add_run("CSE 412 · Group 1 · Flying Chappal\n" + ", ".join(MEMBERS)).font.size = Pt(10)
    return doc


def para(doc, text, bold_prefix=None, style=None):
    p = doc.add_paragraph(style=style)
    if bold_prefix:
        p.add_run(bold_prefix).bold = True
    p.add_run(text)
    return p


def linked_url(doc, label, url):
    paragraph = doc.add_paragraph()
    paragraph.add_run(label).bold = True
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "24588C")
    props.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    props.append(underline)
    run.append(props)
    text = OxmlElement("w:t")
    text.text = url
    run.append(text)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def bullets(doc, items):
    for item in items:
        if isinstance(item, tuple):
            para(doc, item[1], bold_prefix=item[0], style="List Bullet")
        else:
            doc.add_paragraph(item, style="List Bullet")


def steps(doc, items):
    # Explicit numbers so every list restarts at 1 (Word's List Number style continues across lists).
    for number, item in enumerate(items, 1):
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(0.3)
        p.paragraph_format.first_line_indent = Inches(-0.22)
        p.add_run(f"{number}.  ").bold = True
        p.add_run(item)


def code(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.keep_together = True
    run = p.add_run(text)
    run.font.name = "Consolas"
    run.font.size = Pt(9)
    shade = OxmlElement("w:shd")
    shade.set(qn("w:val"), "clear")
    shade.set(qn("w:fill"), "F2F2F0")
    p.paragraph_format.element.get_or_add_pPr().append(shade)


def table(doc, header, rows, widths=None):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Light Grid Accent 1"
    t.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for i, h in enumerate(header):
        t.rows[0].cells[i].text = h
        t.rows[0].cells[i].paragraphs[0].runs[0].bold = True
    for row in rows:
        cells = t.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = str(value)
    for row in t.rows:
        for i, cell in enumerate(row.cells):
            for p in cell.paragraphs:
                for r in p.runs:
                    r.font.size = Pt(9.5)
            if widths:
                cell.width = Inches(widths[i])
    doc.add_paragraph()
    return t


def figure(doc, name, caption, width=6.4):
    path = SHOTS / f"{name}.png"
    if not path.exists():
        para(doc, f"[Screenshot {name}.png not captured yet]")
        return
    from docx.image.image import Image
    info = Image.from_file(str(path))
    max_height = 6.6  # inches; keeps tall screenshots from leaving half-empty pages
    if width * info.px_height / info.px_width > max_height:
        width = max_height * info.px_width / info.px_height
    doc.add_picture(str(path), width=Inches(width))
    picture = doc.paragraphs[-1]
    picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
    picture.paragraph_format.keep_with_next = True
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = cap.add_run(caption)
    r.italic = True
    r.font.size = Pt(9)


# ---------------------------------------------------------------- report
def build_report():
    doc = base_document("FabLens Final Report",
                        "LLM Agent Powered Database Application for Semiconductor Manufacturing Quality Analysis")
    linked_url(doc, "Demo video (YouTube)  ", VIDEO_URL)
    para(doc, REPO_URL, bold_prefix="Source code and database dump: ")
    para(doc, "FabLens-User-Manual.pdf (submitted with this report)", bold_prefix="User manual: ")

    doc.add_heading("1. Application overview", 1)
    para(doc, "FabLens lets manufacturing engineers, quality analysts and students explore the SECOM semiconductor "
              "manufacturing dataset by asking questions in plain English. The main screen is a chat: a Google Gemini "
              "agent turns each question into tool calls; every tool runs read-only SQL on PostgreSQL, which stays the "
              "system of record. FabLens verifies each result before Gemini explains it, and every request and tool call "
              "is written to the AgentQuery and ToolInvocation tables for provenance. Next to the chat, the Dataset, "
              "Analyses, Runs, Variables and History pages let users explore the same data directly. FabLens is a local "
              "web application (Python, Flask, psycopg2) that anyone can start with one command (python start.py), which "
              "also runs a bundled PostgreSQL 16 server.")
    figure(doc, "chat-verified", "Figure 1. FabLens ranks variables by the difference between passed and failed runs.", width=5.65)

    doc.add_heading("2. Progress since Phase 2", 1)
    table(doc, ["Item", "Phase 2 status", "Final status"], [
        ["Relational schema, data load, SQL", "Complete", "Unchanged and reused (01_schema.sql, 02_load_data.sql)"],
        ["Python backend and six agent tools", "Planned", "Complete (tools.py, agent.py)"],
        ["LLM integration", "Planned (ASU API)", "Complete with Google Gemini (Section 5)"],
        ["Request 5: run similarity", "Planned as agent tool", "Complete (z-score RMS distance)"],
        ["Provenance logging", "Schema and seed rows", "Live INSERT/UPDATE for every request and tool call"],
        ["User interface", "-", "Chat, Dataset, Analyses, Runs, Variables, History"],
        ["Easy setup", "-", "One command with bundled PostgreSQL; no install or password needed"],
    ], widths=[2.1, 1.5, 3.0])

    doc.add_heading("3. Mapping to the Phase 1 requirements", 1)
    table(doc, ["Proposal requirement", "FabLens feature"], [
        ["Ask natural-language questions", "Chat (home page): Gemini agent with tool trace, results, SQL and verification"],
        ["Search and analyze manufacturing runs", "Runs page (outcome/date filters), run detail with 590 measurements"],
        ["Compare passed and failed runs", "Compare variables, Group differences, per-variable pass/fail histogram"],
        ["Examine process variable measurements", "Variables page and variable detail"],
        ["Identify abnormal measurements", "Abnormal runs analysis / find_abnormal_runs tool"],
        ["Analyze missing values", "Missing values analysis, Dataset page"],
        ["Variables that differ between pass and fail", "Group differences (standardized mean difference)"],
        ["Representative requests 1–7", "Chat suggestions and Analyses tabs; all seven answered"],
        ["Query provenance", "History page, agent_query / tool_invocation rows"],
    ], widths=[2.6, 4.0])

    doc.add_heading("4. Database design (from Phases 1 and 2)", 1)
    para(doc, "The seven ER entities map to seven tables with five foreign keys: dataset_source, manufacturing_run, "
              "quality_result (1:1 with run, shared key), process_variable, process_measurement (associative entity with "
              "composite key run_id, variable_id), agent_query and tool_invocation. CHECK constraints restrict the quality "
              "label to −1/1, variable IDs to 0–589, tool names to the six Phase 1 tools and status to pending/answered/"
              "failed. is_pass is a generated column. The schema file is unchanged from Phase 2.")
    table(doc, ["Table", "Rows", "Notes"], [
        ["dataset_source", "2", "UCI original and Kaggle copy"],
        ["manufacturing_run / quality_result", "1,567", "1,463 pass, 104 fail"],
        ["process_variable", "590", "feature_0 … feature_589"],
        ["process_measurement", "924,530", "41,951 NULL readings (4.54%)"],
        ["agent_query / tool_invocation", "3 / 6 seeds", "plus every live request and tool call"],
    ], widths=[2.4, 1.1, 3.1])
    para(doc, "The Kaggle CSV writes dates whose day is 12 or lower with day and month swapped (August 1 appears as "
              "2008-01-08). Swapping them back puts all runs in time order, July 19 – October 17, 2008. The stored values "
              "are kept exactly as loaded in Phase 2; FabLens corrects them when grouping by date, and the agent is told "
              "how to do the same.", bold_prefix="Data note. ")
    figure(doc, "dataset", "Figure 2. Dataset page: totals, outcomes, runs per week, row counts and the live schema")

    doc.add_heading("5. LLM agent and tools", 1)
    para(doc, "Architecture (Phase 1): user request → LLM agent → tool selection → tool execution → PostgreSQL → result → "
              "verification → LLM agent → user. agent.py implements this loop with the google-genai SDK and manual function "
              "calling (up to eight steps), so each call can be timed and logged. The last four exchanges of a chat are "
              "sent along, so follow-up questions work.")
    table(doc, ["Tool", "Role in FabLens"], [
        ["get_database_schema()", "Catalog query; compact schema summary is given to Gemini at the start of every request"],
        ["search_process_variables(keywords)", "Variable lookup by ID or name"],
        ["execute_sql(query)", "One agent-written SELECT, or a reviewed template (outcomes, differences, missing, failed_means, similar_runs)"],
        ["compare_quality_groups(ids)", "Pass/fail counts, missing values, mean, σ, min and max"],
        ["find_abnormal_runs(threshold)", "Failed runs with three or more readings beyond threshold σ"],
        ["verify_result(result)", "Runs after every data tool: shape, finite values, row counts, analysis-specific checks"],
    ], widths=[2.2, 4.4])
    para(doc, "The proposal named the ASU-provided LLM API. No endpoint or credentials for it were available to the group, "
              "so FabLens uses Google Gemini, the provider used in the course's Lecture 4 agent example. When no key is "
              "configured, the chat shows a Connect Gemini dialog; the user signs in to Google AI Studio, creates a free "
              "key and pastes it. The key is checked with Google and stored only in a local, git-ignored .env file.",
         bold_prefix="Provider and key. ")
    para(doc, "Agent SQL runs as fablens_reader, which can only SELECT the five SECOM tables, inside READ ONLY "
              "transactions with a 20-second statement timeout and a 500-row cap. A pre-check rejects multiple statements, "
              "comments and write or DDL keywords. Logging uses fablens_logger, which can only insert into and update the "
              "two log tables. Gemini receives the question, the schema summary and at most 40 rows per tool result. "
              "The agent refuses requests to delete data.", bold_prefix="Safety. ")
    figure(doc, "chat-data", "Figure 3. An answer with its tool trace, result table, SQL and verification checks")

    doc.add_heading("6. Important SQL", 1)
    para(doc, "Request 5, run similarity. Readings are standardized per variable (z-scores clipped to ±5); the distance is "
              "the root-mean-square z difference over shared variables, and candidates must share at least half of the "
              "target's measured variables:")
    code(doc, "WITH stats AS (SELECT variable_id, AVG(value) mu, STDDEV(value) sigma FROM process_measurement\n"
              "               GROUP BY variable_id HAVING STDDEV(value) > 0),\n"
              "z AS (SELECT run_id, variable_id, GREATEST(-5, LEAST(5, (value - mu) / sigma)) z\n"
              "      FROM process_measurement JOIN stats USING (variable_id) WHERE value IS NOT NULL),\n"
              "target AS (SELECT variable_id, z FROM z WHERE run_id = 825),\n"
              "distances AS (SELECT z.run_id, COUNT(*) shared, SQRT(AVG((z.z - t.z) ^ 2)) distance\n"
              "      FROM z JOIN target t USING (variable_id) WHERE z.run_id <> 825 GROUP BY z.run_id\n"
              "      HAVING COUNT(*) >= 0.5 * (SELECT COUNT(*) FROM target))\n"
              "SELECT ... FROM distances JOIN manufacturing_run ... JOIN quality_result ... ORDER BY distance LIMIT 10;")
    figure(doc, "analysis-similar", "Figure 4. Runs most similar to run 825 (Analyses → Similar runs)")
    para(doc, "Provenance logging (the Phase 2 INSERT/UPDATE pattern) runs for every request: INSERT INTO agent_query … "
              "RETURNING query_id; one INSERT INTO tool_invocation per call with the measured duration_ms and succeeded "
              "flag; then UPDATE agent_query SET generated_sql, status, provenance (JSONB with model, tables, steps, answer "
              "and verification). Failed requests and failed tool calls are kept.")
    figure(doc, "history-detail", "Figure 5. Provenance of one chat request")

    doc.add_heading("7. Testing and validation", 1)
    bullets(doc, [
        "18 automated tests (python -m unittest discover -s tests) run against the real database.",
        "All analyses, including the similarity ranking and distances, match independent Python statistics computed "
        "from the original CSV. Charts (histogram shares, runs per week) and page statistics were checked the same way.",
        "SQL guard and database permissions: writes, DDL, multiple statements, SELECT INTO, FOR UPDATE, pg_sleep and "
        "access to log tables are all rejected.",
        "The full agent loop is tested with a simulated Gemini client (tool calls, logging order, verification, "
        "rendering); API errors are reported and logged as failed requests; the chat API requires a CSRF token.",
        "Live Gemini (gemini-2.5-flash) answered the proposal requests with verified results; for example, "
        "“How many failed runs were there in August 2008?” returns 51, which matches the CSV after the date correction.",
        "The database dump (PostgreSQL 16.2) was restored and compared with the earlier dump: all five data tables have "
        "identical row counts and MD5 checksums.",
        "The launcher was tested from a clean copy, after a normal stop, and after a simulated crash.",
    ])

    doc.add_heading("8. Individual contributions", 1)
    para(doc, "All four members contributed equally to the project.")
    bullets(doc, MEMBERS)

    doc.add_heading("9. How to run", 1)
    code(doc, "git clone " + REPO_URL + "\ncd FabLens\npython start.py   # Python 3.11 or 3.12")
    para(doc, "The browser opens the chat. In the Connect Gemini dialog, click Get a key (Google AI Studio), paste the key "
              "and press Connect. Full instructions with screenshots are in the user manual.")

    doc.add_heading("References", 1)
    for ref in [
        "McCann, M., & Johnston, A. (2008). SECOM [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C54305",
        "paresh2047. (n.d.). UCI SECOM [Dataset]. Kaggle. https://www.kaggle.com/datasets/paresh2047/uci-semcom",
        "Google. (2026). Gemini API: Function calling. https://ai.google.dev/gemini-api/docs/function-calling",
        "PostgreSQL Global Development Group. PostgreSQL 16 documentation. https://www.postgresql.org/docs/16/",
        "orm011. pgserver: self-contained PostgreSQL server for Python. https://pypi.org/project/pgserver/",
        "Flying Chappal (Group 1). (2026). FabLens Phase 1 proposal and Phase 2 report.",
    ]:
        doc.add_paragraph(ref, style="List Bullet")
    return doc


# ---------------------------------------------------------------- manual
def build_manual():
    doc = base_document("FabLens User Manual", "Ask questions about semiconductor manufacturing quality in plain English")

    doc.add_heading("1. Install and start (about 2 minutes)", 1)
    para(doc, "You need Python 3.11 or 3.12 (python.org/downloads). PostgreSQL, Docker and admin passwords are not needed: "
              "FabLens runs its own private PostgreSQL 16 server from a bundled package.")
    steps(doc, [
        "Download the project: git clone " + REPO_URL + " (or Code → Download ZIP on GitHub and unzip it).",
        "Start it: double-click start.bat (Windows), run ./start.sh (macOS/Linux), or run python start.py in the "
        "project folder.",
        "The first run installs dependencies and builds the database from the SECOM CSV (1–2 minutes). Your browser "
        "then opens http://127.0.0.1:5412.",
        "To stop, press Ctrl+C in the terminal window. Later starts take a few seconds.",
    ])
    code(doc, "[FabLens] Starting the bundled PostgreSQL 16 server...\n"
              "[FabLens] Building the fablens database from database/uci-secom.csv (about 30 seconds, first run only)...\n"
              "[FabLens] FabLens is running at http://127.0.0.1:5412/  (press Ctrl+C to stop)")

    doc.add_heading("2. Find your way around", 1)
    table(doc, ["Tab", "What it is for"], [
        ["00 Chat", "Home page. Ask questions in plain English; the Gemini agent answers from the database."],
        ["01 Dataset", "Dataset totals, pass/fail split, runs per week, most-missing variables, table row counts and the schema."],
        ["02 Analyses", "The proposal's seven requests as ready-made SQL analyses, without the LLM."],
        ["03 Runs", "All 1,567 manufacturing runs with filters; open one to see its 590 measurements."],
        ["04 Variables", "All 590 sensor variables with statistics and a pass/fail histogram for each."],
        ["05 History", "Every request and tool call logged in agent_query and tool_invocation."],
    ], widths=[1.3, 5.3])
    para(doc, "Gemini API settings is linked in the footer of every page (except the chat, where the link sits under "
              "the question bar).")

    doc.add_heading("3. Connect Gemini (free, about 30 seconds)", 1)
    para(doc, "The first time you open the chat, a Connect Gemini dialog appears and the question bar is locked.")
    steps(doc, [
        "Click Get a key (or the Open Google AI Studio link). Google AI Studio opens; sign in with your Google account.",
        "Click Create API key and copy the key.",
        "Paste it into the Gemini API key box and press Connect. FabLens checks the key with Google, picks a fast model "
        "and unlocks the chat. The key is saved only on your computer (in the .env file).",
    ])
    para(doc, "Cancel closes the dialog: every other tab still works, but the chat stays locked and the dialog returns "
              "until a key is connected. To change the model or remove the key, open Gemini API settings.")
    figure(doc, "chat-connect", "The Connect Gemini dialog on the chat page")

    doc.add_heading("4. Chat with FabLens", 1)
    steps(doc, [
        "Type a question in the bar at the bottom, or click one of the suggestions (R1, R2 … are the proposal's requests).",
        "Press Enter (Shift+Enter adds a new line). Gemini decides which tools to call; this usually takes 3–15 seconds.",
        "Ask follow-up questions in the same chat, for example “which of those looks most related to failures?”.",
        "New chat (under the question bar) starts a fresh conversation.",
    ])
    figure(doc, "chat-verified", "A verified chat answer shows the question, explanation, tool trace and ranked results.")
    doc.add_heading("Reading an answer", 2)
    table(doc, ["Block", "What it shows"], [
        ["Answer text", "Gemini's plain-English explanation, using only numbers returned by the database."],
        ["✓ VERIFIED", "Every result the agent used passed FabLens's automatic checks (verify_result)."],
        ["Table names", "The database tables the SQL read, e.g. PROCESS_MEASUREMENT, QUALITY_RESULT."],
        ["Request #N →", "Opens the full provenance record of this question on the History page."],
        ["Agent trace", "Each tool call in order with its run time in ms, e.g. get_database_schema → execute_sql → verify_result. A red step failed."],
        ["Data & SQL", "Click to expand: each tool's result table (first 12 rows), the exact SQL PostgreSQL ran, and the list of checks."],
    ], widths=[1.6, 5.0])
    figure(doc, "chat-data", "An answer with Data & SQL expanded")
    para(doc, "The agent can only read data. Requests to change or delete data are refused, and the database role "
              "would block them anyway.")
    para(doc, "Questions to try: “How many failed runs were there in August 2008?”, “Compare variables 21 and 59 between "
              "passed and failed runs”, “Find runs similar to run 100”, “How many readings are missing for variable 85?”.")

    doc.add_heading("5. Dataset", 1)
    para(doc, "An overview of the data and the database: totals, the pass/fail split, runs per week, the variables with "
              "the most missing readings, table row counts and the schema with its relationships. Columns and constraints "
              "expand at the bottom.")
    figure(doc, "dataset", "Dataset page")

    doc.add_heading("6. Analyses", 1)
    para(doc, "Choose a tab, adjust the inputs and press Run analysis. Each result shows a chart where useful, the table, "
              "the SQL and the verification checks. Each run is logged on the History page.")
    table(doc, ["Tab", "What it answers", "Input"], [
        ["Outcomes", "How many runs passed and failed (request 6)", "None"],
        ["Group differences", "Variables that differ most between pass and fail (request 1)", "Number of variables"],
        ["Abnormal runs", "Failed runs with ≥3 unusual readings (request 2)", "σ threshold (default 3)"],
        ["Missing values", "Variables with the most missing readings (request 3)", "Number of variables"],
        ["Compare variables", "Pass vs fail statistics for chosen variables (request 4)", "Variable IDs, e.g. 40,59,103"],
        ["Similar runs", "Runs with similar measurement patterns (request 5)", "Target run, number of matches"],
        ["Failed-run averages", "Highest averages among failed runs (request 7)", "Number of variables"],
    ], widths=[1.4, 3.4, 1.8])
    figure(doc, "analysis-differences", "Group differences: standardized mean difference (fail − pass) / σ")
    figure(doc, "analysis-similar", "Similar runs: distance to run 825 (lower is more similar)")
    para(doc, "Interpreting results: SECOM variables are anonymous and have different scales. A large difference shows "
              "association, not cause. Missing readings are stored as NULL and never counted as zero.")

    doc.add_heading("7. Runs and variables", 1)
    para(doc, "Runs lists all 1,567 runs. Filter by outcome or date and open any run to see its 590 measurements; "
              "Find similar runs runs request 5 for that run.")
    figure(doc, "run-detail", "Run 825 with the Find similar runs button")
    para(doc, "Variables lists every sensor with readings, missing count, mean and σ. Search by number or name. A variable's "
              "page shows a pass-vs-fail histogram (each group adds up to 100%), group statistics and the first readings. "
              "Ask about this variable sends a ready-made question to the chat.")
    figure(doc, "variable-detail", "Variable 59: distribution by outcome")

    doc.add_heading("8. History", 1)
    para(doc, "History lists every request (chat questions, analyses and searches). Open one to see its tool calls with "
              "timings, SQL, answer, checks and raw JSONB provenance; Open in chat reloads a chat question. Rows marked "
              "phase2_seed are the synthetic examples from the Phase 2 load script.")
    figure(doc, "history", "History of requests")

    doc.add_heading("9. Troubleshooting", 1)
    table(doc, ["Problem", "What to do"], [
        ["“Python 3.x is not supported”", "Install Python 3.12, then run py -3.12 start.py (Windows) or python3.12 start.py"],
        ["“Gemini rejected the API key”", "Create a new key in Google AI Studio and connect it again"],
        ["“rate limit or free quota”", "Wait a minute (free keys have per-minute limits) or choose another model in settings"],
        ["Chat bar is dashed and locked", "Gemini is not connected yet; see Section 3"],
        ["Want to rebuild the database", "Stop FabLens, delete the .fablens-db folder and database.ini, start again"],
        ["Port 5412 is busy", "FabLens picks the next free port and prints the URL in the terminal"],
    ], widths=[2.2, 4.4])
    return doc


def main():
    outputs = []
    for name, builder in (("FabLens-Final-Report", build_report), ("FabLens-User-Manual", build_manual)):
        path = DOCS / f"{name}.docx"
        builder().save(path)
        outputs.append(path)
        print("wrote", path.name)
    try:
        from docx2pdf import convert
        for path in outputs:
            convert(str(path), str(path.with_suffix(".pdf")))
            print("wrote", path.with_suffix(".pdf").name)
    except Exception as error:  # Word not installed, etc.
        print("PDF export skipped:", error)


if __name__ == "__main__":
    main()
