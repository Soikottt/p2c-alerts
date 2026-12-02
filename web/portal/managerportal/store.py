"""Database access of the portal. All SQL uses named parameters; values are never put into the SQL text."""
from contextlib import contextmanager

from sqlalchemy import text

import db  # main project

TIMEOUT_MS = 30000


def q(sql, **params):
    return db.q(sql, **params)


def q1(sql, **params):
    return db.q1(sql, **params)


def x(sql, **params):
    return db.x(sql, **params)


class Tx:
    def __init__(self, connection):
        self._c = connection

    def q(self, sql, **params):
        return [dict(r) for r in self._c.execute(text(sql), params).mappings().all()]

    def q1(self, sql, **params):
        rows = self.q(sql, **params)
        return rows[0] if rows else None

    def x(self, sql, **params):
        return self._c.execute(text(sql), params).rowcount


@contextmanager
def tx():
    """Several statements that must all happen, or none of them."""
    with db.get_engine().begin() as connection:
        connection.exec_driver_sql(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
        yield Tx(connection)
