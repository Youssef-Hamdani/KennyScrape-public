"""Database access helpers for the operator web app."""

from __future__ import annotations

from contextlib import contextmanager

from flask import Flask, abort

from db.connection import get_connection, initialize_database
from db.repositories import get_operator_opportunity_by_id
from operator_web.presenters import _present_opportunity_detail


@contextmanager
def _open_database(app: Flask, write: bool = False):
    conn = get_connection(app.config["DB_PATH"])
    try:
        initialize_database(conn, app.config["SCHEMA_PATH"])
        yield conn
        if write:
            conn.commit()
    except Exception:
        if write:
            conn.rollback()
        raise
    finally:
        conn.close()


def _load_opportunity_or_404(app: Flask, opportunity_id: int, include_test_data: bool = True) -> dict:
    with _open_database(app) as conn:
        row = get_operator_opportunity_by_id(
            conn,
            opportunity_id,
            include_test_data=include_test_data,
        )
    if row is None:
        abort(404)
    return _present_opportunity_detail(row)


__all__ = [name for name in globals() if not name.startswith("__")]
