-- P2C Web Stage 10: checks to run AFTER stage10_apply.sql. This file only READS. Every row should say OK.
WITH t(name) AS (VALUES
  ('manager_accounts'), ('manager_permissions'), ('manager_request_categories'), ('manager_category_access'),
  ('manager_requests'), ('manager_request_events'), ('manager_request_attachments'), ('manager_notifications'),
  ('manager_audit'), ('manager_login_attempts'), ('manager_schema'), ('manager_publisher_roles')
),
tables_check AS (
  SELECT 1 AS part, 'table ' || t.name AS check_name,
         CASE WHEN i.table_name IS NULL THEN 'PROBLEM: missing' ELSE 'OK' END AS result
  FROM t LEFT JOIN information_schema.tables i ON i.table_schema = current_schema() AND i.table_name = t.name
),
tr(tab, trig) AS (VALUES
  ('manager_requests','keep_original'), ('manager_requests','keep_rows'), ('manager_requests','keep_table'),
  ('manager_request_events','keep_rows'), ('manager_request_events','keep_table'),
  ('manager_request_attachments','keep_rows'), ('manager_request_attachments','keep_table'),
  ('manager_notifications','keep_original'), ('manager_notifications','keep_rows'), ('manager_notifications','keep_table'),
  ('manager_audit','keep_rows'), ('manager_audit','keep_table')
),
triggers_check AS (
  SELECT 2 AS part, 'protection ' || tr.tab || ' / ' || tr.trig AS check_name,
         CASE WHEN EXISTS (SELECT 1 FROM pg_trigger g
                           JOIN pg_class c ON c.oid = g.tgrelid AND c.relname = tr.tab
                           JOIN pg_namespace s ON s.oid = c.relnamespace AND s.nspname = current_schema()
                           WHERE g.tgname = tr.trig AND g.tgenabled <> 'D')
              THEN 'OK' ELSE 'PROBLEM: missing or switched off' END AS result
  FROM tr
)
SELECT check_name, result FROM (SELECT * FROM tables_check UNION ALL SELECT * FROM triggers_check) x
ORDER BY (result = 'OK'), part, check_name;
