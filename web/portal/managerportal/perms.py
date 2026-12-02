"""What a manager may see and do. Nothing is allowed unless it is ticked for that login."""

GROUPS = (
    ("Pages", (
        ("dashboard", "Dashboard"),
        ("publishers", "My publishers"),
        ("calls", "Calls"),
        ("dids", "DID report"),
        ("followups", "DID follow-up alerts"),
        ("email_alerts", "E-mail alerts: publisher cap, new publisher, publisher calling again"),
        ("did_alerts", "E-mail alerts: inactive DID, new DID without calls"),
        ("analytics", "Reports and analytics (totals by day, publisher and DID)"),
    )),
    ("Money columns", (
        ("fin_revenue", "Revenue"),
        ("fin_payout", "Payout"),
        ("fin_cost", "Cost (call cost, total cost, monthly DID cost)"),
        ("fin_profit", "Profit"),
    )),
    ("Downloads", (
        ("export_csv", "Download CSV files"),
        ("export_xlsx", "Download Excel files"),
    )),
    ("Change requests", (
        ("requests_view", "See their own requests"),
        ("requests_submit", "Send new requests and answer questions"),
        ("requests_attach", "Attach files to requests"),
    )),
)

LABELS = {key: label for _, items in GROUPS for key, label in items}
KEYS = tuple(LABELS)

# the right on the left works only together with the right on the right
NEEDS = {"requests_submit": "requests_view", "requests_attach": "requests_submit"}


def effective(keys):
    """Only known rights, and only those whose needed right is there too."""
    have = {k for k in keys if k in LABELS}
    changed = True
    while changed:
        changed = False
        for key, needed in NEEDS.items():
            if key in have and needed not in have:
                have.discard(key)
                changed = True
    return frozenset(have)


def missing_requirement(keys):
    """A sentence for the admin when the ticked rights do not fit together, else ''."""
    chosen = set(keys)
    for key, needed in NEEDS.items():
        if key in chosen and needed not in chosen:
            return f"“{LABELS[key]}” also needs “{LABELS[needed]}”."
    return ""


def describe(keys):
    return ", ".join(k for k in KEYS if k in keys) or "nothing"
