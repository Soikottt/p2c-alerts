"""The portal's own audit trail (table manager_audit; rows can never be changed or removed)."""
import logging

import db  # main project

from . import store

log = logging.getLogger("portal")


def _cut(value, limit):
    return None if value is None else str(value).replace("\x00", "")[:limit]


def write(tx, action, actor_type, actor_name, account_id=None, target=None, old=None, new=None, detail=None, address=None):
    """Inside a transaction: if the audit row cannot be written, the change itself is not saved either."""
    (tx.x if tx else store.x)(
        "INSERT INTO manager_audit (at, actor_type, actor_name, account_id, action, target, old_value, new_value, detail, address) "
        "VALUES (:at,:t,:n,:a,:ac,:tg,:o,:nw,:d,:ad)",
        at=db.now_utc(), t=actor_type, n=_cut(actor_name, 120) or "-", a=account_id, ac=_cut(action, 80),
        tg=_cut(target, 200), o=_cut(old, 2000), nw=_cut(new, 2000), d=_cut(detail, 1000), ad=_cut(address, 64))


def note(action, actor_type, actor_name, **more):
    """Like write(), for things that already happened (a page was viewed): a problem here never breaks the page."""
    try:
        write(None, action, actor_type, actor_name, **more)
    except Exception as e:
        log.error("Portal audit row could not be written: %s", type(e).__name__)


def recent(account_id, limit=100):
    return store.q("SELECT at, actor_type, actor_name, action, target, old_value, new_value, detail, address FROM manager_audit "
                   "WHERE account_id=:a ORDER BY id DESC LIMIT :n", a=account_id, n=limit)
