"""Compares the web app's models with the real database. Read-only: it only looks at table and column names."""
from django.apps import apps
from django.db import connection

# Tables that older installations may not have. The app still starts without them.
OPTIONAL = {"app_users", "audit_log", "audit_events", "email_archive", "saved_views", "reply_templates"}

FAMILY = {
    "AutoField": {"integer", "bigint"}, "BigAutoField": {"bigint", "integer"},
    "TextField": {"text", "character varying"}, "BooleanField": {"boolean"},
    "IntegerField": {"integer", "bigint", "smallint"}, "DecimalField": {"numeric"},
    "DateTimeField": {"timestamp with time zone"}, "DateField": {"date"},
}


def _database_columns():
    with connection.cursor() as c:
        c.execute("SELECT table_name, column_name, data_type FROM information_schema.columns "
                  "WHERE table_schema = current_schema()")
        out = {}
        for table, column, data_type in c.fetchall():
            out.setdefault(table, {})[column] = data_type
        return out


def check():
    """Returns one dict per table: name, state ('ok' | 'missing' | 'problem'), optional, problems, extra."""
    real = _database_columns()
    results = []
    for model in sorted(apps.get_app_config("portal").get_models(), key=lambda m: m._meta.db_table):
        table = model._meta.db_table
        row = {"table": table, "optional": table in OPTIONAL, "problems": [], "extra": [], "state": "ok"}
        if table not in real:
            row["state"] = "missing"
            results.append(row)
            continue
        columns = real[table]
        used = set()
        for f in model._meta.local_concrete_fields:
            if not f.column:                       # the composite primary key is not a column of its own
                continue
            used.add(f.column)
            kind = (f.target_field if f.is_relation else f).get_internal_type()
            if f.column not in columns:
                row["problems"].append(f"column '{f.column}' is missing")
                continue
            allowed = FAMILY.get(kind)
            if f.is_relation:
                allowed = {"integer", "bigint"}
            if allowed and columns[f.column] not in allowed:
                row["problems"].append(f"column '{f.column}' has type '{columns[f.column]}'")
        row["extra"] = sorted(set(columns) - used)
        if row["problems"]:
            row["state"] = "problem"
        results.append(row)
    known = {r["table"] for r in results}
    # the affiliate portal's tables (sql/stage10_apply.sql) are not Django models; they are listed on their own pages
    return results, sorted(t for t in set(real) - known if not t.startswith("manager_") and t != "did_retire_notes")


def is_healthy(results):
    return all(r["state"] == "ok" or (r["state"] == "missing" and r["optional"]) for r in results)
