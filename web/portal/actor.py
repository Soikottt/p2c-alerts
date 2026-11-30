"""Writes the logged-in person's name into the audit trail.

The main project's audit.py asks Streamlit who is logged in. In the web app there is no Streamlit, so without this
file some entries would say "system". Nothing in the main project is edited: only the question is answered differently.
"""
import contextvars

import audit  # main project

_who = contextvars.ContextVar("p2c_actor", default=None)
_original = audit.actor


def _actor():
    return _who.get() or _original()


audit.actor = _actor


def set_actor(name):
    return _who.set(name)


def reset_actor(token):
    _who.reset(token)
