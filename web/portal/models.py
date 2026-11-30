"""Django's view of the EXISTING database tables.

Every model has managed = False: Django only reads and writes rows. It never creates, changes or deletes a table.
The tables are still owned by schema.sql / setup_db.py of the main project.
"""
from django.db import models
from django.db.models.functions import Now


class Existing(models.Model):
    class Meta:
        abstract = True
        managed = False


def _fk(to, column, **kw):
    return models.ForeignKey(to, models.DO_NOTHING, db_column=column, db_constraint=False, null=True, blank=True,
                             related_name="+", **kw)


class Setting(Existing):
    key = models.TextField(primary_key=True)
    value = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "settings"


class AffiliateManager(Existing):
    name = models.TextField()
    email = models.TextField()
    active = models.BooleanField(db_default=True)
    all_alerts = models.BooleanField(db_default=False)

    class Meta(Existing.Meta):
        db_table = "affiliate_managers"


class Publisher(Existing):
    ringba_publisher_id = models.TextField(null=True, unique=True)
    name = models.TextField()
    status = models.TextField(db_default="active")
    manager = _fk(AffiliateManager, "manager_id")
    publisher_email = models.TextField(null=True)
    cc_publisher = models.BooleanField(db_default=False)
    extra_cc = models.TextField(null=True)
    notes = models.TextField(null=True)
    first_seen_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "publishers"


class PublisherManager(Existing):
    pk = models.CompositePrimaryKey("publisher_id", "manager_id")
    publisher_id = models.IntegerField()
    manager_id = models.IntegerField()

    class Meta(Existing.Meta):
        db_table = "publisher_managers"


class Buyer(Existing):
    ringba_buyer_id = models.TextField(null=True, unique=True)
    name = models.TextField()
    status = models.TextField(db_default="active")
    watchlist = models.BooleanField(db_default=False)
    buyer_email = models.TextField(null=True)
    cc_buyer = models.BooleanField(db_default=False)
    extra_cc = models.TextField(null=True)
    notes = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "buyers"


class Did(Existing):
    number = models.TextField(unique=True)
    ringba_number_id = models.TextField(null=True)
    label = models.TextField(null=True)
    status = models.TextField(db_default="active")
    monthly_cost = models.DecimalField(max_digits=10, decimal_places=2, null=True)
    notes = models.TextField(null=True)
    added_at = models.DateTimeField(db_default=Now())
    last_call_at = models.DateTimeField(null=True)
    publisher = _fk(Publisher, "publisher_id")
    affiliate_name = models.TextField(null=True)
    next_charge_at = models.DateTimeField(null=True)
    campaign_id = models.TextField(null=True)
    never_alert = models.BooleanField(db_default=False)

    class Meta(Existing.Meta):
        db_table = "dids"


class Call(Existing):
    call_id = models.TextField(primary_key=True)
    call_at = models.DateTimeField()
    publisher = _fk(Publisher, "publisher_id")
    buyer = _fk(Buyer, "buyer_id")
    did = _fk(Did, "did_id")
    campaign_name = models.TextField(null=True)
    campaign_rid = models.TextField(null=True)
    target_name = models.TextField(null=True)
    caller_number = models.TextField(null=True)
    connected = models.BooleanField(db_default=False)
    converted = models.BooleanField(db_default=False)
    paid = models.BooleanField(db_default=False)
    is_live = models.BooleanField(db_default=False)
    is_duplicate = models.BooleanField(db_default=False)
    blocked = models.BooleanField(db_default=False)
    incomplete = models.BooleanField(db_default=False)
    duration_sec = models.IntegerField(db_default=0)
    connected_sec = models.IntegerField(db_default=0)
    revenue = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    payout = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    profit = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    telco_cost = models.DecimalField(max_digits=12, decimal_places=4, null=True)
    source = models.TextField(db_default="live")
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "calls"


class Cap(Existing):
    entity_type = models.TextField()
    entity_id = models.IntegerField()
    period = models.TextField()
    metric = models.TextField(db_default="paid")
    cap_value = models.IntegerField()
    thresholds = models.TextField(db_default="80,100")
    active = models.BooleanField(db_default=True)
    notes = models.TextField(null=True)
    source = models.TextField(null=True)
    ringba_key = models.TextField(null=True)
    campaign_name = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "caps"


class AlertRule(Existing):
    alert_type = models.TextField(primary_key=True)
    label = models.TextField()
    enabled = models.BooleanField(db_default=True)
    param_days = models.IntegerField(null=True)
    param_count = models.IntegerField(null=True)
    cc_manager = models.BooleanField(db_default=False)
    cc_entity_email = models.BooleanField(db_default=False)
    cc_entity_extra = models.BooleanField(db_default=True)
    extra_cc = models.TextField(null=True)
    description = models.TextField(null=True)
    template_id = models.IntegerField(null=True)

    class Meta(Existing.Meta):
        db_table = "alert_rules"


class Alert(Existing):
    alert_type = models.TextField()
    dedupe_key = models.TextField(unique=True)
    subject = models.TextField()
    body = models.TextField()
    to_emails = models.TextField(null=True)
    cc_emails = models.TextField(null=True)
    status = models.TextField(db_default="pending")
    attempts = models.IntegerField(db_default=0)
    last_error = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=Now())
    sent_at = models.DateTimeField(null=True)
    body_html = models.TextField(null=True)
    snooze_key = models.TextField(null=True)
    response_label = models.TextField(null=True)
    responded_at = models.DateTimeField(null=True)
    responded_by = models.TextField(null=True)
    response_note = models.TextField(null=True)
    case_status = models.TextField(null=True, db_default="open")
    case_updated_at = models.DateTimeField(null=True)
    thread_id = models.IntegerField(null=True)
    claimed_at = models.DateTimeField(null=True)
    sent_to = models.TextField(null=True)
    assigned_to = models.TextField(null=True)
    due_at = models.DateTimeField(null=True)
    due_notified_at = models.DateTimeField(null=True)

    class Meta(Existing.Meta):
        db_table = "alerts"


class SyncRun(Existing):
    kind = models.TextField()
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)
    window_start = models.DateTimeField(null=True)
    window_end = models.DateTimeField(null=True)
    rows_fetched = models.IntegerField(null=True, db_default=0)
    rows_inserted = models.IntegerField(null=True, db_default=0)
    rows_updated = models.IntegerField(null=True, db_default=0)
    status = models.TextField(db_default="running")
    error = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "sync_runs"


class EmailTemplate(Existing):
    alert_type = models.TextField()
    name = models.TextField()
    subject = models.TextField()
    body = models.TextField()
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "email_templates"


class AlertActionDef(Existing):
    alert_type = models.TextField()
    label = models.TextField()
    effect = models.TextField(db_default="record")
    effect_days = models.IntegerField(null=True)
    active = models.BooleanField(db_default=True)
    sort_order = models.IntegerField(db_default=0)

    class Meta(Existing.Meta):
        db_table = "alert_action_defs"


class AlertAction(Existing):
    token = models.TextField(primary_key=True)
    alert_id = models.IntegerField()
    label = models.TextField()
    effect = models.TextField(db_default="record")
    effect_days = models.IntegerField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "alert_actions"


class Snooze(Existing):
    entity_key = models.TextField(primary_key=True)
    snooze_until = models.DateTimeField()
    reason = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "snoozes"


class AlertNote(Existing):
    alert_id = models.IntegerField()
    source = models.TextField()
    author = models.TextField(null=True)
    text = models.TextField()
    status_after = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "alert_notes"


class InboundEmail(Existing):
    message_id = models.TextField(primary_key=True)
    alert_id = models.IntegerField(null=True)
    from_email = models.TextField(null=True)
    outcome = models.TextField(null=True)
    received_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "inbound_emails"


class EmailArchive(Existing):
    """Every incoming reply and outgoing alert e-mail (see archive.py).
    direction is 'inbound' / 'outbound'; rows from an older version may say 'in' / 'out'."""
    message_id = models.TextField(unique=True)
    direction = models.TextField()
    alert_id = models.IntegerField(null=True)
    subject = models.TextField(null=True)
    from_email = models.TextField(null=True)
    to_emails = models.TextField(null=True)
    cc_emails = models.TextField(null=True)
    body_text = models.TextField(null=True)
    body_html = models.TextField(null=True)
    in_reply_to = models.TextField(null=True)
    references_header = models.TextField(null=True)
    outcome = models.TextField(null=True)
    received_at = models.DateTimeField(db_default=Now())
    mail_date = models.DateTimeField(null=True)
    delivery_status = models.TextField(null=True)
    error = models.TextField(null=True)
    attachments = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "email_archive"


class AuditEvent(Existing):
    id = models.BigAutoField(primary_key=True)
    alert_id = models.IntegerField(null=True)
    entity_type = models.TextField(db_default="alert")
    entity_id = models.TextField(null=True)
    event_type = models.TextField()
    actor = models.TextField(null=True)
    summary = models.TextField()
    details = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "audit_events"


class AuditLog(Existing):
    at = models.DateTimeField(db_default=Now())
    actor = models.TextField(null=True)
    action = models.TextField()
    entity_type = models.TextField(null=True)
    entity_id = models.TextField(null=True)
    alert_id = models.IntegerField(null=True)
    did_id = models.IntegerField(null=True)
    old_value = models.TextField(null=True)
    new_value = models.TextField(null=True)
    detail = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "audit_log"


class Target(Existing):
    ringba_target_id = models.TextField(unique=True)
    name = models.TextField(null=True)
    buyer = _fk(Buyer, "buyer_id")
    buyer_name = models.TextField(null=True)
    active = models.BooleanField(db_default=True)
    daily_cap = models.IntegerField(null=True)
    monthly_cap = models.IntegerField(null=True)
    all_time_cap = models.IntegerField(null=True)
    alerts_on = models.BooleanField(db_default=True)
    thresholds = models.TextField(db_default="80,100")
    count_day = models.IntegerField(null=True)
    count_month = models.IntegerField(null=True)
    count_total = models.IntegerField(null=True)
    watchlist = models.BooleanField(db_default=False)
    counts_at = models.DateTimeField(null=True)
    synced_at = models.DateTimeField(null=True)

    class Meta(Existing.Meta):
        db_table = "targets"


class Task(Existing):
    title = models.TextField()
    notes = models.TextField(null=True)
    work_date = models.TextField(null=True)
    alert_date = models.TextField(null=True)
    repeat = models.TextField(db_default="none")
    status = models.TextField(db_default="open")
    done_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(null=True)
    alert_time = models.TextField(null=True)
    repeat_days = models.IntegerField(null=True)
    repeat_rule = models.TextField(null=True)
    last_alert_at = models.DateTimeField(null=True)
    alert_count = models.IntegerField(db_default=0)
    cc_emails = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "tasks"


class TaskLog(Existing):
    task_id = models.IntegerField(null=True)
    task_title = models.TextField(null=True)
    at = models.DateTimeField(db_default=Now())
    event = models.TextField()
    detail = models.TextField(null=True)

    class Meta(Existing.Meta):
        db_table = "task_log"


class DailyStat(Existing):
    pk = models.CompositePrimaryKey("day", "publisher", "campaign", "buyer")
    day = models.DateField()
    publisher = models.TextField()
    campaign = models.TextField()
    buyer = models.TextField()
    calls = models.IntegerField(db_default=0)
    completed = models.IntegerField(db_default=0)
    connected = models.IntegerField(db_default=0)
    paid = models.IntegerField(db_default=0)
    converted = models.IntegerField(db_default=0)
    not_connected = models.IntegerField(db_default=0)
    duplicates = models.IntegerField(db_default=0)
    blocked = models.IntegerField(db_default=0)
    incomplete = models.IntegerField(db_default=0)
    revenue = models.DecimalField(max_digits=14, decimal_places=2, db_default=0)
    payout = models.DecimalField(max_digits=14, decimal_places=2, db_default=0)
    profit = models.DecimalField(max_digits=14, decimal_places=2, db_default=0)
    cost = models.DecimalField(max_digits=14, decimal_places=2, db_default=0)
    seconds = models.IntegerField(db_default=0)

    class Meta(Existing.Meta):
        db_table = "daily_stats"


class InsightDay(Existing):
    day = models.DateField(primary_key=True)
    synced_at = models.DateTimeField()
    row_count = models.IntegerField(db_default=0)

    class Meta(Existing.Meta):
        db_table = "insight_days"


class AppUser(Existing):
    name = models.TextField(unique=True)
    pin_hash = models.TextField()
    salt = models.TextField()
    role = models.TextField(db_default="user")
    active = models.BooleanField(db_default=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "app_users"


class SavedView(Existing):
    owner = models.TextField(db_default="")          # empty = shared with everyone
    name = models.TextField()
    filters = models.TextField(db_default="{}")      # JSON text (see workq.py)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "saved_views"


class ReplyTemplate(Existing):
    name = models.TextField()
    body = models.TextField()
    set_status = models.TextField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta(Existing.Meta):
        db_table = "reply_templates"
