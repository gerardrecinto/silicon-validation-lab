CREATE TABLE IF NOT EXISTS builds (
  id serial PRIMARY KEY,
  version text NOT NULL UNIQUE,
  git_sha text NOT NULL,
  slowdown real NOT NULL DEFAULT 0,      -- injected regression for the synthetic model
  known_good boolean NOT NULL DEFAULT false,
  created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS devices (
  id text PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('sim','qemu')),
  corner text NOT NULL CHECK (corner IN ('TT','FF','SS')),
  state text NOT NULL DEFAULT 'available' CHECK (state IN ('available','busy','quarantined')),
  fail_streak int NOT NULL DEFAULT 0,
  note text NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS runs (
  id serial PRIMARY KEY,
  build_id int NOT NULL REFERENCES builds,
  kind text NOT NULL CHECK (kind IN ('sim','qemu')),
  corner text NOT NULL CHECK (corner IN ('TT','FF','SS')),
  voltage real NOT NULL,
  temp_c real NOT NULL,
  priority int NOT NULL DEFAULT 0,
  state text NOT NULL DEFAULT 'queued'
    CHECK (state IN ('queued','running','passed','failed','error','cancelled')),
  attempts int NOT NULL DEFAULT 0,
  max_attempts int NOT NULL DEFAULT 3,
  device_id text REFERENCES devices,
  lease_token text,
  lease_expires timestamptz,
  result jsonb,
  digest text,
  diagnosis jsonb,
  batch text NOT NULL,
  created timestamptz NOT NULL DEFAULT now(),
  started timestamptz,
  finished timestamptz,
  UNIQUE (batch, build_id, kind, corner, voltage, temp_c)
);
CREATE INDEX IF NOT EXISTS runs_queue ON runs (priority DESC, id) WHERE state = 'queued';
CREATE TABLE IF NOT EXISTS gates (
  batch text PRIMARY KEY, report jsonb NOT NULL, created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS inventory (
  part text PRIMARY KEY, qty int NOT NULL CHECK (qty >= 0), min_qty int NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS service_requests (
  id serial PRIMARY KEY, device_id text, summary text NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','done')),
  created timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS audit (
  id serial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(),
  actor text NOT NULL, action text NOT NULL, detail text NOT NULL DEFAULT ''
);
