"""SQLAlchemy 2.x declarative base, Python 3.14 Nullable alias, and UTC timestamp helper."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import DeclarativeBase

if TYPE_CHECKING:
    from typing import Optional as Nullable
else:
    class _NullableMeta(type):
        def __getitem__(cls, item: Any) -> Any:
            return item

    class Nullable(metaclass=_NullableMeta):
        """Runtime alias avoiding Python 3.14 Union.__getitem__ error in SQLAlchemy 2.0.36."""


def utc_now_iso() -> str:
    """Return ISO-8601 UTC timestamp with millisecond precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Base(DeclarativeBase):
    """Shared declarative base for all Mockstra Bank ORM models."""
