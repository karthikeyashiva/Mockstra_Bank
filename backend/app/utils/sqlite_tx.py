"""SQLite concurrency-safe BEGIN IMMEDIATE transaction helper with busy retry."""

from __future__ import annotations

import random
import time
from typing import Callable, TypeVar

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

T = TypeVar("T")


def execute_immediate_tx(
    session: Session,
    fn: Callable[[Session], T],
    *,
    max_retries: int = 5,
    base_delay_sec: float = 0.03,
) -> T:
    """Run ``fn(session)`` inside an exclusive SQLite IMMEDIATE write transaction.

    Commits on clean exit, rolls back on exception, and retries boundedly on transient
    SQLite lock contention.
    """
    for attempt in range(max_retries):
        try:
            if session.in_transaction():
                session.rollback()
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            result = fn(session)
            session.commit()
            return result
        except OperationalError as exc:
            session.rollback()
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt < max_retries - 1:
                time.sleep(base_delay_sec * (2**attempt) + random.uniform(0, 0.02))
                continue
            raise
        except Exception:
            session.rollback()
            raise
    raise RuntimeError("Exceeded SQLite write transaction retries.")
