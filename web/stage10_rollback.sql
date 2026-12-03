-- P2C Web Stage 10: REMOVE the manager portal tables.
--
-- !!! THIS DELETES every manager login, permission, change request, timeline, attachment, notification and portal audit row.
-- !!! You normally DO NOT need this: to go back to Stage 9, only put the old web code back. The extra tables do no harm.
--
-- To confirm, type DELETE MANAGER PORTAL DATA between the two quotes on the "confirmation" line below,
-- then run the whole file. Without it nothing is removed.
-- Everything is one single statement: it removes all the portal tables or none of them.
-- Existing tables (publishers, dids, calls, alerts, settings, publisher_managers ...) are not touched.

DO $do$
DECLARE
  confirmation TEXT := '';
BEGIN
  IF confirmation <> 'DELETE MANAGER PORTAL DATA' THEN
    RAISE EXCEPTION 'Not confirmed: nothing was removed. Read the top of this file.';
  END IF;
  PERFORM set_config('lock_timeout', '10s', TRUE);
  DROP TABLE IF EXISTS manager_notifications;
  DROP TABLE IF EXISTS manager_request_attachments;
  DROP TABLE IF EXISTS manager_request_events;
  DROP TABLE IF EXISTS manager_requests;
  DROP TABLE IF EXISTS manager_category_access;
  DROP TABLE IF EXISTS manager_request_categories;
  DROP TABLE IF EXISTS manager_permissions;
  DROP TABLE IF EXISTS manager_accounts;
  DROP TABLE IF EXISTS manager_audit;
  DROP TABLE IF EXISTS manager_login_attempts;
  DROP TABLE IF EXISTS manager_publisher_roles;
  DROP TABLE IF EXISTS manager_schema;
  DROP SEQUENCE IF EXISTS manager_request_number;
  DROP FUNCTION IF EXISTS manager_keep_row();
  DROP FUNCTION IF EXISTS manager_keep_original_request();
  DROP FUNCTION IF EXISTS manager_keep_notification();
END
$do$;
