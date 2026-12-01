-- FabLens : Phase 2 : ER-to-Relational schema (PostgreSQL 14+)
DROP TABLE IF EXISTS tool_invocation, agent_query, process_measurement,
                     quality_result, manufacturing_run, process_variable,
                     dataset_source CASCADE;

-- Entity: DatasetSource
CREATE TABLE dataset_source (
    source_id    SERIAL        PRIMARY KEY,
    source_name  VARCHAR(100)  NOT NULL UNIQUE,
    source_url   TEXT,
    description  TEXT,
    loaded_at    TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Entity: ManufacturingRun   (+ PROVIDES: many runs -> one source, total participation)
CREATE TABLE manufacturing_run (
    run_id         INTEGER    PRIMARY KEY,
    source_id      INTEGER    NOT NULL
                   REFERENCES dataset_source(source_id) ON DELETE RESTRICT,
    run_timestamp  TIMESTAMP  NOT NULL
);

-- Entity: QualityResult      (+ HAS_QUALITY: 1:1, shares run_id key)
CREATE TABLE quality_result (
    run_id         INTEGER   PRIMARY KEY
                   REFERENCES manufacturing_run(run_id) ON DELETE CASCADE,
    quality_label  SMALLINT  NOT NULL CHECK (quality_label IN (-1, 1)),
    is_pass        BOOLEAN   GENERATED ALWAYS AS (quality_label = -1) STORED
);

-- Entity: ProcessVariable
CREATE TABLE process_variable (
    variable_id    SMALLINT     PRIMARY KEY CHECK (variable_id BETWEEN 0 AND 589),
    variable_name  VARCHAR(20)  NOT NULL UNIQUE
);

-- Entity: ProcessMeasurement (+ HAS_MEASUREMENT and MEASURES: both many-to-one)
CREATE TABLE process_measurement (
    run_id       INTEGER           NOT NULL
                 REFERENCES manufacturing_run(run_id) ON DELETE CASCADE,
    variable_id  SMALLINT          NOT NULL
                 REFERENCES process_variable(variable_id) ON DELETE RESTRICT,
    value        DOUBLE PRECISION,             -- NULL = missing reading (NaN in SECOM)
    PRIMARY KEY (run_id, variable_id)
);
CREATE INDEX idx_pm_variable ON process_measurement(variable_id);

-- Entity: AgentQuery
CREATE TABLE agent_query (
    query_id       SERIAL       PRIMARY KEY,
    request_text   TEXT         NOT NULL,
    generated_sql  TEXT,
    provenance     JSONB,
    status         VARCHAR(20)  NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','answered','failed')),
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Entity: ToolInvocation     (+ INVOKES: many invocations -> one query)
CREATE TABLE tool_invocation (
    invocation_id  SERIAL       PRIMARY KEY,
    query_id       INTEGER      NOT NULL
                   REFERENCES agent_query(query_id) ON DELETE CASCADE,
    tool_name      VARCHAR(50)  NOT NULL CHECK (tool_name IN (
                     'get_database_schema','search_process_variables','execute_sql',
                     'compare_quality_groups','find_abnormal_runs','verify_result')),
    tool_input     JSONB,
    duration_ms    INTEGER      CHECK (duration_ms >= 0),
    succeeded      BOOLEAN      NOT NULL DEFAULT TRUE,
    invoked_at     TIMESTAMPTZ  NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_ti_query ON tool_invocation(query_id);
