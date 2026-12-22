CREATE TABLE IF NOT EXISTS cs_runs (
    id uuid PRIMARY KEY,
    request_key text NOT NULL UNIQUE,
    definition jsonb NOT NULL,
    state text NOT NULL DEFAULT 'running',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS cs_tasks (
    run_id uuid NOT NULL REFERENCES cs_runs,
    id text NOT NULL,
    activity text NOT NULL,
    needs text[] NOT NULL,
    state text NOT NULL,
    attempt integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL,
    retry_seconds integer NOT NULL,
    available_at timestamptz NOT NULL,
    token uuid,
    deadline timestamptz,
    output jsonb,
    PRIMARY KEY(run_id,id)
);
CREATE TABLE IF NOT EXISTS cs_events (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES cs_runs,
    task text,
    kind text NOT NULL,
    detail text,
    at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS cs_schedules (
    id uuid PRIMARY KEY,
    schedule_key text NOT NULL UNIQUE,
    workflow jsonb NOT NULL,
    every_seconds integer NOT NULL CHECK(every_seconds BETWEEN 1 AND 2592000),
    next_due timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    paused boolean NOT NULL DEFAULT false
);

-- CREATE INDEX IF NOT EXISTS takes a SHARE lock even when the index exists.
-- Under the startup advisory lock, build only missing indexes in tick order.
DO $$
BEGIN
    IF to_regclass(format('%I.cs_schedule_due', current_schema())) IS NULL THEN
        CREATE INDEX cs_schedule_due ON cs_schedules(next_due) WHERE NOT paused;
    END IF;
    IF to_regclass(format('%I.cs_recent', current_schema())) IS NULL THEN
        CREATE INDEX cs_recent ON cs_runs(created_at DESC, id);
    END IF;
    IF to_regclass(format('%I.cs_ready', current_schema())) IS NULL THEN
        CREATE INDEX cs_ready ON cs_tasks(activity, available_at, run_id) WHERE state='ready';
    END IF;
    IF to_regclass(format('%I.cs_expiry', current_schema())) IS NULL THEN
        CREATE INDEX cs_expiry ON cs_tasks(deadline, run_id) WHERE state='leased';
    END IF;
    IF to_regclass(format('%I.cs_history', current_schema())) IS NULL THEN
        CREATE INDEX cs_history ON cs_events(run_id,seq);
    END IF;
END
$$;
