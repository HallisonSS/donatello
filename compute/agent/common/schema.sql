CREATE TABLE IF NOT EXISTS alerts (
  id bigserial PRIMARY KEY,
  stream_id text UNIQUE,
  key text NOT NULL,
  kind text NOT NULL,
  severity text NOT NULL DEFAULT 'warning',
  source text,
  detail jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'open',
  created_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz
);
CREATE INDEX IF NOT EXISTS alerts_created_idx ON alerts (created_at DESC);
CREATE INDEX IF NOT EXISTS alerts_open_key_idx ON alerts (key) WHERE status = 'open';

CREATE TABLE IF NOT EXISTS decisions (
  id bigserial PRIMARY KEY,
  alert_id bigint REFERENCES alerts(id) ON DELETE CASCADE,
  source text NOT NULL,
  summary text,
  plan jsonb NOT NULL DEFAULT '[]',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS decisions_alert_idx ON decisions (alert_id);

CREATE TABLE IF NOT EXISTS approvals (
  id bigserial PRIMARY KEY,
  action text NOT NULL,
  params jsonb NOT NULL DEFAULT '{}',
  risk text NOT NULL,
  reason text,
  alert_id bigint,
  status text NOT NULL DEFAULT 'pending',
  requested_by text,
  decided_by text,
  decided_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS approvals_status_idx ON approvals (status, created_at DESC);

CREATE TABLE IF NOT EXISTS actions (
  id bigserial PRIMARY KEY,
  stream_id text UNIQUE,
  action text NOT NULL,
  params jsonb NOT NULL DEFAULT '{}',
  risk text,
  status text NOT NULL,
  output text,
  approval_id bigint,
  alert_id bigint,
  requested_by text,
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz,
  duration_ms integer
);
CREATE INDEX IF NOT EXISTS actions_created_idx ON actions (created_at DESC);

CREATE TABLE IF NOT EXISTS events (
  id bigserial PRIMARY KEY,
  ts timestamptz NOT NULL DEFAULT now(),
  kind text NOT NULL,
  actor text,
  data jsonb NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS chat_log (
  id bigserial PRIMARY KEY,
  session text NOT NULL,
  role text NOT NULL,
  content text NOT NULL,
  provider text,
  ts timestamptz NOT NULL DEFAULT now()
);
