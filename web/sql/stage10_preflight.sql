-- P2C Web Stage 10: checks to run BEFORE stage10_apply.sql. This file only READS. It changes nothing.
-- Every row of the result should say OK. If a row says PROBLEM, stop and send me a screenshot of the result.

WITH needed(t, c, kind) AS (VALUES
  ('affiliate_managers','id','integer'), ('affiliate_managers','name','text'), ('affiliate_managers','email','text'),
  ('affiliate_managers','active','boolean'), ('affiliate_managers','all_alerts','boolean'),
  ('publisher_managers','publisher_id','integer'), ('publisher_managers','manager_id','integer'),
  ('publishers','id','integer'), ('publishers','name','text'), ('publishers','status','text'),
  ('dids','id','integer'), ('dids','number','text'), ('dids','status','text'), ('dids','publisher_id','integer'),
  ('dids','last_call_at','timestamp with time zone'), ('dids','added_at','timestamp with time zone'),
  ('dids','monthly_cost','numeric'), ('dids','never_alert','boolean'),
  ('calls','call_id','text'), ('calls','call_at','timestamp with time zone'), ('calls','publisher_id','integer'),
  ('calls','did_id','integer'), ('calls','buyer_id','integer'), ('calls','caller_number','text'),
  ('calls','connected','boolean'), ('calls','converted','boolean'), ('calls','paid','boolean'),
  ('calls','is_duplicate','boolean'), ('calls','blocked','boolean'), ('calls','duration_sec','integer'),
  ('calls','connected_sec','integer'), ('calls','revenue','numeric'), ('calls','payout','numeric'),
  ('calls','profit','numeric'), ('calls','telco_cost','numeric'),
  ('buyers','name','text'), ('buyers','ringba_buyer_id','text'), ('buyers','buyer_email','text'), ('buyers','extra_cc','text'),
  ('targets','name','text'), ('targets','ringba_target_id','text'), ('targets','buyer_name','text'),
  ('daily_stats','day','date'), ('daily_stats','publisher','text'), ('daily_stats','buyer','text'),
  ('daily_stats','calls','integer'), ('daily_stats','cost','numeric'),
  ('insight_days','day','date'), ('insight_days','synced_at','timestamp with time zone'),
  ('caps','id','integer'), ('caps','entity_type','text'), ('caps','entity_id','integer'),
  ('alerts','id','integer'), ('alerts','alert_type','text'), ('alerts','dedupe_key','text'), ('alerts','subject','text'),
  ('alerts','body','text'), ('alerts','body_html','text'), ('alerts','to_emails','text'), ('alerts','cc_emails','text'),
  ('alerts','status','text'), ('alerts','attempts','integer'), ('alerts','last_error','text'),
  ('alerts','created_at','timestamp with time zone'), ('alerts','sent_at','timestamp with time zone'),
  ('alerts','snooze_key','text'), ('alerts','response_label','text'), ('alerts','responded_at','timestamp with time zone'),
  ('alerts','case_status','text'), ('alerts','case_updated_at','timestamp with time zone'), ('alerts','thread_id','integer'),
  ('alert_rules','alert_type','text'), ('alert_rules','param_days','integer'), ('alert_rules','param_count','integer'),
  ('snoozes','entity_key','text'), ('snoozes','snooze_until','timestamp with time zone'),
  ('settings','key','text'), ('settings','value','text'),
  ('sync_runs','kind','text'), ('sync_runs','status','text'), ('sync_runs','finished_at','timestamp with time zone')
),
columns_check AS (
  SELECT 1 AS part, n.t || '.' || n.c AS check_name,
         CASE WHEN i.data_type = n.kind THEN 'OK'
              WHEN i.data_type IS NULL THEN 'PROBLEM: column is missing'
              ELSE 'PROBLEM: type is ' || i.data_type || ', expected ' || n.kind END AS result
  FROM needed n LEFT JOIN information_schema.columns i
       ON i.table_schema = current_schema() AND i.table_name = n.t AND i.column_name = n.c
),
unique_check AS (
  -- The e-mail queue relies on a unique dedupe_key (it stops the same e-mail from being queued twice).
  SELECT 2 AS part, 'alerts.dedupe_key is unique' AS check_name,
         CASE WHEN EXISTS (
                SELECT 1 FROM pg_index x
                JOIN pg_class t ON t.oid = x.indrelid AND t.relname = 'alerts'
                JOIN pg_namespace s ON s.oid = t.relnamespace AND s.nspname = current_schema()
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attname = 'dedupe_key'
                WHERE x.indisunique AND x.indnkeyatts = 1 AND x.indkey[0] = a.attnum AND x.indpred IS NULL)
              THEN 'OK' ELSE 'PROBLEM: no unique index' END AS result
),
pair_check AS (
  SELECT 3 AS part, 'publisher_managers has one row per publisher + manager' AS check_name,
         CASE WHEN EXISTS (
                SELECT 1 FROM pg_index x
                JOIN pg_class t ON t.oid = x.indrelid AND t.relname = 'publisher_managers'
                JOIN pg_namespace s ON s.oid = t.relnamespace AND s.nspname = current_schema()
                WHERE x.indisunique AND x.indnkeyatts = 2)
              THEN 'OK' ELSE 'PROBLEM: no primary key on both columns' END AS result
),
version_check AS (
  SELECT 4 AS part, 'PostgreSQL version 12 or newer' AS check_name,
         CASE WHEN current_setting('server_version_num')::int >= 120000 THEN 'OK'
              ELSE 'PROBLEM: ' || current_setting('server_version') END AS result
),
clash_check AS (
  SELECT 5 AS part, 'Tables starting with manager_ that already exist' AS check_name,
         COALESCE((SELECT 'NOTE: ' || string_agg(table_name, ', ' ORDER BY table_name) ||
                          ' (normal only if you ran stage10_apply.sql before)'
                   FROM information_schema.tables
                   WHERE table_schema = current_schema() AND table_name LIKE 'manager\_%'), 'OK') AS result
)
SELECT check_name, result FROM (
  SELECT * FROM columns_check UNION ALL SELECT * FROM unique_check UNION ALL SELECT * FROM pair_check
  UNION ALL SELECT * FROM version_check UNION ALL SELECT * FROM clash_check
) AS all_checks
ORDER BY (result = 'OK'), part, check_name;
