"""Manager logins: create, change, switch off, rights, publishers, password links. Used by the admin pages."""
import hashlib
import secrets
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from sqlalchemy.exc import IntegrityError

import audit  # main project
import db  # main project

from .. import bossowner
from . import passwords, paudit, perms, schema, store

LINK_HOURS = 72


class Problem(ValueError):
    """Something the person can fix; the text is shown to them."""


def clean_email(value):
    email = (value or "").strip().lower()
    if not email:
        raise Problem("Write the e-mail address.")
    if len(email) > 254 or any(c in email for c in ",;\x00 "):
        raise Problem("This is not one valid e-mail address.")
    try:
        validate_email(email)
    except ValidationError:
        raise Problem("This is not one valid e-mail address.") from None
    return email


def accounts():
    return store.q(
        "SELECT a.id, a.manager_id, a.email, a.active, a.last_login_at, a.password_hash IS NOT NULL AS has_password, "
        "a.setup_expires_at, COALESCE(m.name, a.manager_name) AS name, m.id IS NOT NULL AS linked, m.active AS manager_active, "
        "(SELECT COUNT(*) FROM publisher_managers pm WHERE pm.manager_id = a.manager_id) AS publishers, "
        "(SELECT COUNT(*) FROM manager_requests r WHERE r.account_id = a.id) AS requests "
        "FROM manager_accounts a LEFT JOIN affiliate_managers m ON m.id = a.manager_id ORDER BY LOWER(COALESCE(m.name, a.manager_name)), a.id")


def without_login():
    return store.q("SELECT m.id, m.name, m.email, m.active, "
                   "(SELECT COUNT(*) FROM publisher_managers pm WHERE pm.manager_id = m.id) AS publishers "
                   "FROM affiliate_managers m WHERE NOT EXISTS (SELECT 1 FROM manager_accounts a WHERE a.manager_id = m.id) "
                   "ORDER BY LOWER(m.name), m.id")


def manager(manager_id):
    return store.q1("SELECT id, name, email, active, all_alerts FROM affiliate_managers WHERE id=:i", i=manager_id)


def publisher_choices(manager_id):
    roles = schema.has_roles()
    boss = bossowner.flagged()
    rows = store.q("SELECT p.id, p.name, p.status, "
                   "EXISTS (SELECT 1 FROM publisher_managers pm WHERE pm.publisher_id = p.id AND pm.manager_id = :m) AS assigned, "
                   + ("COALESCE((SELECT r.relation FROM manager_publisher_roles r WHERE r.publisher_id = p.id AND r.manager_id = :m), 'own') = 'managed'"
                      if roles else "FALSE") + " AS boss_owns "
                   "FROM publishers p ORDER BY LOWER(p.name), p.id", m=manager_id)
    return [{**r, "boss_owns": bool(r["boss_owns"]) or r["id"] in boss} for r in rows]


def _set_owners(t, manager_id, boss_ids, shown, admin, account_id):
    """boss_ids = publishers the boss owns (this manager only looks after them). Only publishers of this manager that the form listed change."""
    if not schema.has_roles():
        return
    mine = {r["publisher_id"] for r in t.q("SELECT publisher_id FROM publisher_managers WHERE manager_id=:m", m=manager_id)}
    old = {r["publisher_id"] for r in t.q("SELECT publisher_id FROM manager_publisher_roles WHERE manager_id=:m AND relation='managed'", m=manager_id)}
    old |= bossowner.flagged() & mine                 # marked on the Publishers pages counts as "the boss owns it" here too
    in_form = set(shown) if shown is not None else mine
    new = ((set(boss_ids) & mine & in_form) | (old - in_form)) & mine
    for p in sorted(new - old):
        t.x("INSERT INTO manager_publisher_roles (publisher_id, manager_id, relation, changed_by, changed_at) VALUES (:p,:m,'managed',:by,:at) "
            "ON CONFLICT (publisher_id, manager_id) DO UPDATE SET relation='managed', changed_by=:by, changed_at=:at",
            p=p, m=manager_id, by=admin, at=db.now_utc())
    for p in sorted(old - new):
        t.x("DELETE FROM manager_publisher_roles WHERE publisher_id=:p AND manager_id=:m", p=p, m=manager_id)
        t.x("DELETE FROM publisher_boss_owned WHERE publisher_id=:p", p=p)     # the admin ticked "not boss-owned" here
    if old != new:
        names = {r["id"]: r["name"] for r in t.q("SELECT id, name FROM publishers")}
        label = lambda ids: ", ".join(f"{names.get(i, '?')} (#{i})" for i in sorted(ids)) or "none"
        paudit.write(t, "publisher_owner_changed", "admin", admin, account_id=account_id, target=f"manager #{manager_id}",
                     old=f"boss owns: {label(old)}", new=f"boss owns: {label(new)}")


def _locked(t, account_id):
    row = t.q1("SELECT * FROM manager_accounts WHERE id=:i FOR UPDATE", i=account_id)
    if not row:
        raise Problem("This login does not exist.")
    return row


def _mirror(action, account_id, old=None, new=None, detail=None):
    audit.log(action, "manager_account", account_id, old=old, new=new, detail=detail or "affiliate portal")


def _assign(t, manager_id, wanted, admin, account_id):
    """Changes only THIS manager's lines in publisher_managers. Other managers of the publishers stay."""
    names = {r["id"]: r["name"] for r in t.q("SELECT id, name FROM publishers")}
    old = {r["publisher_id"] for r in t.q("SELECT publisher_id FROM publisher_managers WHERE manager_id=:m", m=manager_id)}
    new = {i for i in wanted if i in names}
    for p in sorted(old - new):
        t.x("DELETE FROM publisher_managers WHERE publisher_id=:p AND manager_id=:m", p=p, m=manager_id)
    for p in sorted(new - old):
        t.x("INSERT INTO publisher_managers (publisher_id, manager_id) VALUES (:p,:m) ON CONFLICT DO NOTHING",
            p=p, m=manager_id)
    if old == new:
        return False
    label = lambda ids: ", ".join(f"{names.get(i, '?')} (#{i})" for i in sorted(ids)) or "none"
    paudit.write(t, "publishers_assigned", "admin", admin, account_id=account_id, target=f"manager #{manager_id}",
                 old=label(old), new=label(new))
    return True


def create(manager_id, email, rights, publisher_ids, admin, boss_ids=()):
    email = clean_email(email)
    problem = perms.missing_requirement(rights)
    if problem:
        raise Problem(problem)
    rights = perms.effective(rights)
    try:
        with store.tx() as t:
            person = t.q1("SELECT id, name FROM affiliate_managers WHERE id=:i FOR UPDATE", i=manager_id)
            if not person:
                raise Problem("This affiliate manager does not exist any more.")
            if t.q1("SELECT 1 AS x FROM manager_accounts WHERE manager_id=:i", i=manager_id):
                raise Problem("This affiliate manager already has a login.")
            if t.q1("SELECT 1 AS x FROM manager_accounts WHERE LOWER(email)=:e", e=email):
                raise Problem("Another login already uses this e-mail address.")
            now = db.now_utc()
            account_id = t.q1(
                "INSERT INTO manager_accounts (manager_id, manager_name, email, active, created_at, created_by, updated_at) "
                "VALUES (:m,:n,:e,TRUE,:at,:by,:at) RETURNING id", m=manager_id, n=person["name"], e=email, at=now, by=admin)["id"]
            for key in sorted(rights):
                t.x("INSERT INTO manager_permissions (account_id, permission, granted_at, granted_by) VALUES (:a,:p,:at,:by)",
                    a=account_id, p=key, at=now, by=admin)
            paudit.write(t, "account_created", "admin", admin, account_id=account_id, target=f"manager #{manager_id}", new=email)
            paudit.write(t, "permissions_changed", "admin", admin, account_id=account_id, old="nothing",
                         new=perms.describe(rights))
            _assign(t, manager_id, publisher_ids, admin, account_id)
            _set_owners(t, manager_id, boss_ids, None, admin, account_id)
    except IntegrityError:
        raise Problem("This manager or e-mail address was just given a login by somebody else.") from None
    _mirror("manager_account_created", account_id, new=email)
    return account_id


def set_email(account_id, email, admin):
    email = clean_email(email)
    try:
        with store.tx() as t:
            row = _locked(t, account_id)
            if row["email"].lower() == email:
                return False
            if t.q1("SELECT 1 AS x FROM manager_accounts WHERE LOWER(email)=:e AND id<>:i", e=email, i=account_id):
                raise Problem("Another login already uses this e-mail address.")
            # a changed sign-in address ends open sessions and unused password links
            t.x("UPDATE manager_accounts SET email=:e, session_version=session_version+1, setup_token_hash=NULL, "
                "setup_expires_at=NULL, updated_at=:at WHERE id=:i", e=email, i=account_id, at=db.now_utc())
            paudit.write(t, "email_changed", "admin", admin, account_id=account_id, old=row["email"], new=email)
    except IntegrityError:
        raise Problem("Another login already uses this e-mail address.") from None
    _mirror("manager_account_email", account_id, old=row["email"], new=email)
    return True


def set_active(account_id, active, admin):
    with store.tx() as t:
        row = _locked(t, account_id)
        if bool(row["active"]) == bool(active):
            return False
        t.x("UPDATE manager_accounts SET active=:v, session_version=session_version+1, setup_token_hash=NULL, "
            "setup_expires_at=NULL, updated_at=:at WHERE id=:i", v=bool(active), i=account_id, at=db.now_utc())
        paudit.write(t, "account_enabled" if active else "account_disabled", "admin", admin, account_id=account_id,
                     old="on" if row["active"] else "off", new="on" if active else "off")
    _mirror("manager_account_active", account_id, old=str(bool(row["active"])), new=str(bool(active)))
    return True


def set_permissions(account_id, rights, admin):
    problem = perms.missing_requirement(rights)
    if problem:
        raise Problem(problem)
    new = perms.effective(rights)
    with store.tx() as t:
        _locked(t, account_id)
        old = {r["permission"] for r in t.q("SELECT permission FROM manager_permissions WHERE account_id=:i", i=account_id)}
        if old == set(new):
            return False
        for key in sorted(old - new):
            t.x("DELETE FROM manager_permissions WHERE account_id=:a AND permission=:p", a=account_id, p=key)
        for key in sorted(new - old):
            t.x("INSERT INTO manager_permissions (account_id, permission, granted_at, granted_by) VALUES (:a,:p,:at,:by)",
                a=account_id, p=key, at=db.now_utc(), by=admin)
        t.x("UPDATE manager_accounts SET perm_version=perm_version+1, updated_at=:at WHERE id=:i", i=account_id, at=db.now_utc())
        paudit.write(t, "permissions_changed", "admin", admin, account_id=account_id, old=perms.describe(old),
                     new=perms.describe(new))
    _mirror("manager_permissions", account_id, old=perms.describe(old), new=perms.describe(new))
    return True


def set_publishers(account_id, publisher_ids, admin, shown=None, boss_ids=()):
    """`shown` = the publishers the form listed: a publisher added after the page was opened is left alone."""
    with store.tx() as t:
        row = _locked(t, account_id)
        if not t.q1("SELECT 1 AS x FROM affiliate_managers WHERE id=:i FOR UPDATE", i=row["manager_id"]):
            raise Problem("The affiliate manager of this login was deleted, so publishers cannot be assigned.")
        wanted = set(publisher_ids)
        if shown is not None:
            current = {r["publisher_id"] for r in t.q("SELECT publisher_id FROM publisher_managers WHERE manager_id=:m",
                                                      m=row["manager_id"])}
            wanted = (wanted & set(shown)) | (current - set(shown))
        before = {r["publisher_id"] for r in t.q("SELECT publisher_id FROM publisher_managers WHERE manager_id=:m",
                                                 m=row["manager_id"])}
        changed = _assign(t, row["manager_id"], wanted, admin, account_id)
        _set_owners(t, row["manager_id"], boss_ids, shown, admin, account_id)
        after = {r["publisher_id"] for r in t.q("SELECT publisher_id FROM publisher_managers WHERE manager_id=:m",
                                                m=row["manager_id"])}
    if changed:
        for p in sorted(before ^ after):
            audit.log("changed", "publishers", p, detail=f"affiliate manager #{row['manager_id']} "
                      f"{'added' if p in after else 'removed'} (affiliate portal)")
    return changed


# ------------------------------------------------------------------ password link (shown to the admin once, never e-mailed)
def token_hash(token):
    return hashlib.sha256((token or "").encode("utf-8", "replace")).hexdigest()


def new_link(account_id, admin):
    token = secrets.token_urlsafe(32)
    with store.tx() as t:
        row = _locked(t, account_id)
        if not row["active"]:
            raise Problem("Switch the login on first.")
        now = db.now_utc()
        t.x("UPDATE manager_accounts SET setup_token_hash=:h, setup_expires_at=:x, updated_at=:at WHERE id=:i",
            h=token_hash(token), x=now + timedelta(hours=LINK_HOURS), at=now, i=account_id)
        paudit.write(t, "password_link_made", "admin", admin, account_id=account_id,
                     detail=f"valid for {LINK_HOURS} hours, one use")
    _mirror("manager_password_link", account_id)
    return token


def remove_password(account_id, admin):
    """For a lost or leaked password: the old one stops working at once and every session ends."""
    with store.tx() as t:
        _locked(t, account_id)
        t.x("UPDATE manager_accounts SET password_hash=NULL, setup_token_hash=NULL, setup_expires_at=NULL, "
            "session_version=session_version+1, updated_at=:at WHERE id=:i", i=account_id, at=db.now_utc())
        paudit.write(t, "password_removed", "admin", admin, account_id=account_id)
    _mirror("manager_password_removed", account_id)


def account_for_link(hashed):
    """The account a password link belongs to, if the link still works."""
    if not hashed:
        return None
    return store.q1("SELECT a.id, a.email, a.setup_expires_at, COALESCE(m.name, a.manager_name) AS name FROM manager_accounts a "
                    "JOIN affiliate_managers m ON m.id = a.manager_id AND m.active = TRUE "
                    "WHERE a.setup_token_hash=:h AND a.setup_expires_at > :now AND a.active = TRUE", h=hashed, now=db.now_utc())


def use_link(hashed, password, address):
    """Saves the new password and spends the link. False if the link stopped working meanwhile."""
    stored = passwords.hash_new(password)
    now = db.now_utc()
    with store.tx() as t:
        row = t.q1("UPDATE manager_accounts SET password_hash=:p, password_changed_at=:at, setup_token_hash=NULL, "
                   "setup_expires_at=NULL, session_version=session_version+1, updated_at=:at "
                   "WHERE setup_token_hash=:h AND setup_expires_at > :at AND active = TRUE RETURNING id, email",
                   p=stored, at=now, h=hashed)
        if not row:
            return False
        paudit.write(t, "password_set", "manager", row["email"], account_id=row["id"], detail="with a password link",
                     address=address)
    return True


def change_password(account_id, password, actor, address):
    """The manager changes their own password. Returns the fresh account row (for the new session)."""
    stored = passwords.hash_new(password)
    now = db.now_utc()
    with store.tx() as t:
        row = t.q1("UPDATE manager_accounts SET password_hash=:p, password_changed_at=:at, setup_token_hash=NULL, "
                   "setup_expires_at=NULL, session_version=session_version+1, updated_at=:at WHERE id=:i RETURNING *",
                   p=stored, at=now, i=account_id)
        paudit.write(t, "password_changed", "manager", actor, account_id=account_id, address=address)
    return row


def upgrade_hash(account_id, password):
    store.x("UPDATE manager_accounts SET password_hash=:p WHERE id=:i", p=passwords.hash_new(password), i=account_id)


def by_email(email):
    return store.q1("SELECT a.*, m.active AS manager_active, m.name AS current_name FROM manager_accounts a "
                    "LEFT JOIN affiliate_managers m ON m.id = a.manager_id WHERE LOWER(a.email)=:e",
                    e=(email or "").strip().lower())


def signed_in(account_id, address, email):
    now = db.now_utc()
    with store.tx() as t:
        t.x("UPDATE manager_accounts SET last_login_at=:at WHERE id=:i", at=now, i=account_id)
        paudit.write(t, "login", "manager", email, account_id=account_id, address=address)


def signed_out(account_id, address, email):
    """Signing out ends every session of this login (also a copied cookie stops working)."""
    with store.tx() as t:
        t.x("UPDATE manager_accounts SET session_version=session_version+1 WHERE id=:i", i=account_id)
        paudit.write(t, "logout", "manager", email, account_id=account_id, address=address)
