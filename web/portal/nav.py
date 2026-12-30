"""The sidebar and the list of pages. One entry = one page with its own web address."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Page:
    key: str
    group: str
    title: str


PAGES = (
    Page("dashboard", "Monitor", "Dashboard"),
    Page("needs_attention", "Monitor", "Needs attention"),
    Page("alerts", "Monitor", "Alerts"),
    Page("work_queue", "Monitor", "Work queue"),
    Page("follow_ups", "Act", "Follow-ups"),
    Page("followup_schedule", "Act", "Follow-up schedule"),
    Page("schedule", "Act", "Schedule"),
    Page("tasks", "Act", "My Tasks"),
    Page("email_center", "Email", "Email center"),
    Page("emails", "Email", "Emails"),
    Page("email_templates", "Email", "Email templates"),
    Page("alert_log", "Email", "Alert Log"),
    Page("custom_alerts", "Email", "Custom alerts"),
    Page("numbers", "Data", "DIDs"),
    Page("dids", "Data", "DID lifecycle"),
    Page("publishers", "Data", "Publishers"),
    Page("blacklist", "Data", "Blacklist"),
    Page("buyers", "Data", "Buyers"),
    Page("caps", "Data", "Caps"),
    Page("cap_overview", "Data", "Cap overview"),
    Page("reports", "Data", "Reports"),
    Page("analytics", "Data", "Analytics"),
    Page("sync", "Admin", "Sync & Import"),
    Page("audit_log", "Admin", "Audit log"),
    Page("users", "Admin", "Users"),
    Page("settings", "Admin", "Settings"),
)

ADMIN_ONLY = {"settings", "users", "custom_alerts"}

# Admin only (same two roles as before: admin and user)
STATUS_PAGE = ("status", "Admin", "System check", "status/")


# The admin's pages of the affiliate manager portal (admin role only)
PORTAL_GROUP = "Affiliate portal"
PORTAL_PAGES = (("pa_pending", "Pending answers"), ("pa_managers", "Manager logins"), ("pa_requests", "Manager requests"),
                ("pa_categories", "Request categories"), ("pa_settings", "Portal settings"))


def groups(is_admin):
    out = []
    items = [(p.key, p.group, p.title) for p in PAGES if is_admin or p.key not in ADMIN_ONLY]
    if is_admin:
        items.append(STATUS_PAGE[:3])
        items += [(key, PORTAL_GROUP, title) for key, title in PORTAL_PAGES]
    for key, group, title in items:
        if not out or out[-1]["name"] != group:
            out.append({"name": group, "items": []})
        out[-1]["items"].append({"key": key, "title": title})
    return out
