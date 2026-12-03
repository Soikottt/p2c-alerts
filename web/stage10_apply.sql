-- P2C Web Stage 10: Affiliate Manager Portal.
--
-- WHAT THIS DOES: adds NEW tables whose names start with "manager_", with their indexes and protections,
-- and eight starter request categories. It does not change or delete any existing table, column or row.
-- It is wrapped in one transaction (BEGIN ... COMMIT) and every step is safe to run again, so if you see an error
-- you can fix the cause and run the whole file again.
--
-- BEFORE YOU RUN IT: read STAGE10_MIGRATION.md, make a backup (or a Neon branch) and run stage10_preflight.sql.

BEGIN;

-- Waiting for a lock must never hang the live database.
SET LOCAL lock_timeout = '10s';

-- 1. Portal logins. One login per existing affiliate manager.
--    No foreign key to affiliate_managers on purpose: Streamlit and the web app delete managers, and that must keep working.
CREATE TABLE IF NOT EXISTS manager_accounts (
  id SERIAL PRIMARY KEY,
  manager_id INTEGER NOT NULL UNIQUE,
  manager_name TEXT NOT NULL,
  email TEXT NOT NULL,
  password_hash TEXT,
  active BOOLEAN NOT NULL DEFAULT TRUE,
  session_version INTEGER NOT NULL DEFAULT 1,
  perm_version INTEGER NOT NULL DEFAULT 1,
  setup_token_hash TEXT,
  setup_expires_at TIMESTAMPTZ,
  last_login_at TIMESTAMPTZ,
  password_changed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  created_by TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_manager_accounts_email ON manager_accounts (LOWER(email));
CREATE UNIQUE INDEX IF NOT EXISTS ux_manager_accounts_token ON manager_accounts (setup_token_hash) WHERE setup_token_hash IS NOT NULL;

-- 2. Feature permissions. No row = not allowed.
CREATE TABLE IF NOT EXISTS manager_permissions (
  account_id INTEGER NOT NULL REFERENCES manager_accounts(id) ON DELETE CASCADE,
  permission TEXT NOT NULL,
  granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  granted_by TEXT NOT NULL,
  PRIMARY KEY (account_id, permission)
);

-- 3. Request categories and their form fields (a checked list, stored as JSON).
CREATE TABLE IF NOT EXISTS manager_request_categories (
  id SERIAL PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  publisher_required BOOLEAN NOT NULL DEFAULT TRUE,
  did_required BOOLEAN NOT NULL DEFAULT FALSE,
  attachment TEXT NOT NULL DEFAULT 'optional' CHECK (attachment IN ('none','optional','required')),
  audience TEXT NOT NULL DEFAULT 'all' CHECK (audience IN ('all','selected')),
  fields JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(fields) = 'array'),
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  sort_order INTEGER NOT NULL DEFAULT 100,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  created_by TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_by TEXT NOT NULL,
  CHECK (publisher_required OR NOT did_required)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_manager_request_categories_name ON manager_request_categories (LOWER(name));

CREATE TABLE IF NOT EXISTS manager_category_access (
  category_id INTEGER NOT NULL REFERENCES manager_request_categories(id) ON DELETE CASCADE,
  account_id INTEGER NOT NULL REFERENCES manager_accounts(id) ON DELETE CASCADE,
  PRIMARY KEY (category_id, account_id)
);

-- 4. Change requests. The original submission can never be changed or deleted (see the triggers below).
--    "status", "current_values", "current_action", "completed_at", "updated_at" and "version" show how things stand now.
CREATE SEQUENCE IF NOT EXISTS manager_request_number;
CREATE TABLE IF NOT EXISTS manager_requests (
  id BIGINT PRIMARY KEY,
  reference TEXT NOT NULL UNIQUE,
  submit_token TEXT NOT NULL UNIQUE,
  account_id INTEGER NOT NULL REFERENCES manager_accounts(id),
  manager_id INTEGER NOT NULL,
  manager_name TEXT NOT NULL,
  manager_email TEXT NOT NULL,
  publisher_id INTEGER,
  publisher_name TEXT,
  did_id INTEGER,
  did_number TEXT,
  category_id INTEGER NOT NULL,
  category_name TEXT NOT NULL,
  category_snapshot JSONB NOT NULL,
  original_values JSONB NOT NULL,
  original_note TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('submitted','needs_info','approved','completed','declined','cancelled')),
  current_values JSONB NOT NULL,
  current_action TEXT,
  created_at TIMESTAMPTZ NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL,
  completed_at TIMESTAMPTZ,
  version INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS ix_manager_requests_account ON manager_requests (account_id, id DESC);
CREATE INDEX IF NOT EXISTS ix_manager_requests_status ON manager_requests (status, id DESC);
CREATE INDEX IF NOT EXISTS ix_manager_requests_publisher ON manager_requests (publisher_id);

-- 5. The timeline of every request. Rows are only added.
CREATE TABLE IF NOT EXISTS manager_request_events (
  id BIGSERIAL PRIMARY KEY,
  request_id BIGINT NOT NULL REFERENCES manager_requests(id),
  event_type TEXT NOT NULL,
  from_status TEXT,
  to_status TEXT,
  actor_type TEXT NOT NULL CHECK (actor_type IN ('manager','admin','system')),
  actor_name TEXT NOT NULL,
  actor_account_id INTEGER,
  visibility TEXT NOT NULL CHECK (visibility IN ('manager','internal')),
  message TEXT,
  data JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_manager_request_events_request ON manager_request_events (request_id, id);

-- 6. Attachments are kept in the database (a free web host has no permanent disk). At most 2 MB each.
CREATE TABLE IF NOT EXISTS manager_request_attachments (
  id BIGSERIAL PRIMARY KEY,
  request_id BIGINT NOT NULL REFERENCES manager_requests(id),
  event_id BIGINT NOT NULL REFERENCES manager_request_events(id),
  file_name TEXT NOT NULL,
  content_type TEXT NOT NULL,
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 2097152),
  sha256 TEXT NOT NULL,
  data BYTEA NOT NULL CHECK (octet_length(data) = size_bytes),
  uploaded_by_account_id INTEGER NOT NULL,
  created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_manager_request_attachments_request ON manager_request_attachments (request_id, id);

-- 7. In-app notifications, with what happened to the matching e-mail.
--    The e-mail itself goes through the existing "alerts" queue; email_alert_id points to that row.
CREATE TABLE IF NOT EXISTS manager_notifications (
  id BIGSERIAL PRIMARY KEY,
  audience TEXT NOT NULL CHECK (audience IN ('admin','manager')),
  account_id INTEGER REFERENCES manager_accounts(id),
  request_id BIGINT NOT NULL REFERENCES manager_requests(id),
  event_id BIGINT NOT NULL REFERENCES manager_request_events(id),
  title TEXT NOT NULL,
  message TEXT NOT NULL,
  dedupe_key TEXT NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL,
  read_at TIMESTAMPTZ,
  read_by TEXT,
  email_state TEXT NOT NULL DEFAULT 'waiting' CHECK (email_state IN ('waiting','queued','not_queued','none')),
  email_alert_id INTEGER,
  email_queued_at TIMESTAMPTZ,
  email_error TEXT,
  delivery_status TEXT,
  delivery_attempts INTEGER,
  delivery_sent_at TIMESTAMPTZ,
  delivery_error TEXT,
  delivery_checked_at TIMESTAMPTZ,
  CHECK ((audience = 'manager') = (account_id IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS ix_manager_notifications_unread ON manager_notifications (audience, account_id, read_at);
CREATE INDEX IF NOT EXISTS ix_manager_notifications_request ON manager_notifications (request_id, id);

-- 8. Audit trail of the portal: logins, account / permission / assignment changes, report views, exports, requests.
CREATE TABLE IF NOT EXISTS manager_audit (
  id BIGSERIAL PRIMARY KEY,
  at TIMESTAMPTZ NOT NULL,
  actor_type TEXT NOT NULL CHECK (actor_type IN ('manager','admin','system','visitor')),
  actor_name TEXT NOT NULL,
  account_id INTEGER,
  action TEXT NOT NULL,
  target TEXT,
  old_value TEXT,
  new_value TEXT,
  detail TEXT,
  address TEXT
);
CREATE INDEX IF NOT EXISTS ix_manager_audit_at ON manager_audit (at);
CREATE INDEX IF NOT EXISTS ix_manager_audit_account ON manager_audit (account_id, id DESC);

-- 9. Wrong-password protection (survives restarts). Old rows are removed by the app.
CREATE TABLE IF NOT EXISTS manager_login_attempts (
  id BIGSERIAL PRIMARY KEY,
  at TIMESTAMPTZ NOT NULL,
  email_key TEXT NOT NULL,
  address TEXT NOT NULL,
  ok BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS ix_manager_login_attempts_email ON manager_login_attempts (email_key, at);
CREATE INDEX IF NOT EXISTS ix_manager_login_attempts_address ON manager_login_attempts (address, at);

-- 10. Which version of these tables is installed.
CREATE TABLE IF NOT EXISTS manager_schema (
  version INTEGER PRIMARY KEY,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ------------------------------------------------------------------ protections: history cannot be rewritten
CREATE OR REPLACE FUNCTION manager_keep_row() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  RAISE EXCEPTION 'Rows of % are permanent: % is not allowed', TG_TABLE_NAME, TG_OP USING ERRCODE = 'restrict_violation';
END
$fn$;

CREATE OR REPLACE FUNCTION manager_keep_original_request() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF ROW(NEW.id, NEW.reference, NEW.submit_token, NEW.account_id, NEW.manager_id, NEW.manager_name, NEW.manager_email,
         NEW.publisher_id, NEW.publisher_name, NEW.did_id, NEW.did_number, NEW.category_id, NEW.category_name,
         NEW.category_snapshot, NEW.original_values, NEW.original_note, NEW.created_at)
     IS DISTINCT FROM
     ROW(OLD.id, OLD.reference, OLD.submit_token, OLD.account_id, OLD.manager_id, OLD.manager_name, OLD.manager_email,
         OLD.publisher_id, OLD.publisher_name, OLD.did_id, OLD.did_number, OLD.category_id, OLD.category_name,
         OLD.category_snapshot, OLD.original_values, OLD.original_note, OLD.created_at) THEN
    RAISE EXCEPTION 'The original submission of a request cannot be changed' USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END
$fn$;

CREATE OR REPLACE FUNCTION manager_keep_notification() RETURNS trigger LANGUAGE plpgsql AS $fn$
BEGIN
  IF ROW(NEW.id, NEW.audience, NEW.account_id, NEW.request_id, NEW.event_id, NEW.title, NEW.message, NEW.dedupe_key, NEW.created_at)
     IS DISTINCT FROM
     ROW(OLD.id, OLD.audience, OLD.account_id, OLD.request_id, OLD.event_id, OLD.title, OLD.message, OLD.dedupe_key, OLD.created_at) THEN
    RAISE EXCEPTION 'The text of a notification cannot be changed' USING ERRCODE = 'restrict_violation';
  END IF;
  RETURN NEW;
END
$fn$;

DROP TRIGGER IF EXISTS keep_original ON manager_requests;
CREATE TRIGGER keep_original BEFORE UPDATE ON manager_requests FOR EACH ROW EXECUTE FUNCTION manager_keep_original_request();
DROP TRIGGER IF EXISTS keep_rows ON manager_requests;
CREATE TRIGGER keep_rows BEFORE DELETE ON manager_requests FOR EACH ROW EXECUTE FUNCTION manager_keep_row();
DROP TRIGGER IF EXISTS keep_table ON manager_requests;
CREATE TRIGGER keep_table BEFORE TRUNCATE ON manager_requests FOR EACH STATEMENT EXECUTE FUNCTION manager_keep_row();

DROP TRIGGER IF EXISTS keep_rows ON manager_request_events;
CREATE TRIGGER keep_rows BEFORE UPDATE OR DELETE ON manager_request_events FOR EACH ROW EXECUTE FUNCTION manager_keep_row();
DROP TRIGGER IF EXISTS keep_table ON manager_request_events;
CREATE TRIGGER keep_table BEFORE TRUNCATE ON manager_request_events FOR EACH STATEMENT EXECUTE FUNCTION manager_keep_row();

DROP TRIGGER IF EXISTS keep_rows ON manager_request_attachments;
CREATE TRIGGER keep_rows BEFORE UPDATE OR DELETE ON manager_request_attachments FOR EACH ROW EXECUTE FUNCTION manager_keep_row();
DROP TRIGGER IF EXISTS keep_table ON manager_request_attachments;
CREATE TRIGGER keep_table BEFORE TRUNCATE ON manager_request_attachments FOR EACH STATEMENT EXECUTE FUNCTION manager_keep_row();

DROP TRIGGER IF EXISTS keep_original ON manager_notifications;
CREATE TRIGGER keep_original BEFORE UPDATE ON manager_notifications FOR EACH ROW EXECUTE FUNCTION manager_keep_notification();
DROP TRIGGER IF EXISTS keep_rows ON manager_notifications;
CREATE TRIGGER keep_rows BEFORE DELETE ON manager_notifications FOR EACH ROW EXECUTE FUNCTION manager_keep_row();
DROP TRIGGER IF EXISTS keep_table ON manager_notifications;
CREATE TRIGGER keep_table BEFORE TRUNCATE ON manager_notifications FOR EACH STATEMENT EXECUTE FUNCTION manager_keep_row();

DROP TRIGGER IF EXISTS keep_rows ON manager_audit;
CREATE TRIGGER keep_rows BEFORE UPDATE OR DELETE ON manager_audit FOR EACH ROW EXECUTE FUNCTION manager_keep_row();
DROP TRIGGER IF EXISTS keep_table ON manager_audit;
CREATE TRIGGER keep_table BEFORE TRUNCATE ON manager_audit FOR EACH STATEMENT EXECUTE FUNCTION manager_keep_row();

-- ------------------------------------------------------------------ starter categories (you can edit or switch off each one)
-- Added only the first time (when the category table is still empty).
INSERT INTO manager_request_categories (name, description, publisher_required, did_required, attachment, audience, fields,
                                        sort_order, created_by, updated_by)
SELECT v.name, v.description, v.publisher_required, v.did_required, 'optional', 'all', v.fields::jsonb, v.sort_order,
       'stage10 setup', 'stage10 setup'
FROM (VALUES
  ('Pause DID', 'Ask for a number to be paused.', TRUE, TRUE,
   '[{"key":"pause_from","label":"Pause from","type":"date","required":false,"help":"Empty means as soon as possible."},
     {"key":"reason","label":"Reason","type":"textarea","required":true,"help":""}]', 10),
  ('Reactivate DID', 'Ask for a paused number to be used again.', TRUE, TRUE,
   '[{"key":"start_from","label":"Start again from","type":"date","required":false,"help":""}]', 20),
  ('Remove DID', 'Ask for a number to be released.', TRUE, TRUE,
   '[{"key":"reason","label":"Reason","type":"textarea","required":true,"help":""},
     {"key":"confirm","label":"I understand a released number may not come back","type":"checkbox","required":true,"help":""}]', 30),
  ('Add DID', 'Ask for a new number for one of your publishers.', TRUE, FALSE,
   '[{"key":"how_many","label":"How many numbers","type":"integer","required":true,"help":"","min":1,"max":100},
     {"key":"area","label":"Preferred area code or state","type":"text","required":false,"help":""}]', 40),
  ('Change DID details', 'Ask for a change to a number you already have.', TRUE, TRUE,
   '[{"key":"change","label":"What should change","type":"textarea","required":true,"help":""}]', 50),
  ('Publisher information change', 'Ask for a change to publisher information.', TRUE, FALSE,
   '[{"key":"change","label":"What should change","type":"textarea","required":true,"help":""}]', 60),
  ('Payout / financial change request', 'Ask for a payout or other money change.', TRUE, FALSE,
   '[{"key":"change","label":"Requested change","type":"textarea","required":true,"help":""},
     {"key":"amount","label":"Amount in US dollars (for example the new payout per call)","type":"decimal","required":false,"help":"Write only a number, for example 12.50. Leave it empty if your request is not about an amount.","min":0},
     {"key":"effective","label":"Effective date","type":"date","required":false,"help":""}]', 70),
  ('Other request', 'Anything else.', FALSE, FALSE, '[]', 80)
) AS v(name, description, publisher_required, did_required, fields, sort_order)
WHERE NOT EXISTS (SELECT 1 FROM manager_request_categories);

INSERT INTO manager_schema (version) VALUES (1) ON CONFLICT (version) DO NOTHING;

-- Update 1 (safe to run again): older installs get the clearer wording for the amount field. Only when it still has the first wording.
UPDATE manager_request_categories
   SET fields = (SELECT jsonb_agg(CASE WHEN f->>'key' = 'amount' AND f->>'label' = 'Requested amount'
                                       THEN f || jsonb_build_object('label', 'Amount in US dollars (for example the new payout per call)',
                                                                    'help', 'Write only a number, for example 12.50. Leave it empty if your request is not about an amount.')
                                       ELSE f END ORDER BY ord)
                   FROM jsonb_array_elements(fields) WITH ORDINALITY AS t(f, ord))
 WHERE name = 'Payout / financial change request' AND fields::text LIKE '%"Requested amount"%';

-- Update 1: is a publisher this manager's OWN publisher, or one the boss owns and this manager only looks after?
-- publisher_managers (old table) is not changed; a missing line here means "own".
CREATE TABLE IF NOT EXISTS manager_publisher_roles (
  publisher_id INTEGER NOT NULL,
  manager_id INTEGER NOT NULL,
  relation TEXT NOT NULL DEFAULT 'own' CHECK (relation IN ('own', 'managed')),
  changed_by TEXT,
  changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  PRIMARY KEY (publisher_id, manager_id)
);

INSERT INTO manager_schema (version) VALUES (2) ON CONFLICT (version) DO NOTHING;

COMMIT;
