"""Foundational value types with strict validation.

Bounds (documented contract):
  KernelId      canonical lowercase hyphenated RFC 4122/9562 UUID text (36 chars), variant 10xx,
                version 1..8; the nil and max UUIDs are rejected.
  UtcTimestamp  timezone-aware datetime whose UTC offset is exactly zero; years 2000..2999; naive
                datetimes and non-zero offsets are rejected (no implicit conversion).
  CostUnits     a plain ``int`` (never ``bool``/``float``/``str``/``Decimal``) in 0..10**12; sums are
                checked against the same bound.
No value here reads the wall clock; callers supply every timestamp.
"""
from __future__ import annotations

import datetime as _dt
import re
import uuid
from dataclasses import dataclass

from orchestra.kernel.errors import InvalidValue

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
COST_UNITS_MAX = 10 ** 12
UTC_YEAR_MIN, UTC_YEAR_MAX = 2000, 2999


@dataclass(frozen=True)
class KernelId:
    value: uuid.UUID

    @classmethod
    def parse(cls, text) -> "KernelId":
        if type(text) is not str or not _UUID_RE.fullmatch(text):
            raise InvalidValue("identifier must be a canonical lowercase UUID string")
        return cls(uuid.UUID(text))

    def __post_init__(self):
        if type(self.value) is not uuid.UUID:
            raise InvalidValue("identifier must be a uuid.UUID")
        if not _UUID_RE.fullmatch(str(self.value)):
            raise InvalidValue("identifier is not an RFC 4122/9562 UUID of version 1..8")

    def __str__(self) -> str:
        return str(self.value)


@dataclass(frozen=True)
class UtcTimestamp:
    value: _dt.datetime

    def __post_init__(self):
        v = self.value
        if type(v) is not _dt.datetime:
            raise InvalidValue("timestamp must be a datetime.datetime")
        if v.tzinfo is None or v.utcoffset() is None:
            raise InvalidValue("timestamp must be timezone-aware")
        if v.utcoffset() != _dt.timedelta(0):
            raise InvalidValue("timestamp must be expressed in UTC (offset zero)")
        if not UTC_YEAR_MIN <= v.year <= UTC_YEAR_MAX:
            raise InvalidValue(f"timestamp year outside {UTC_YEAR_MIN}..{UTC_YEAR_MAX}")

    @classmethod
    def parse(cls, text) -> "UtcTimestamp":
        if type(text) is not str or not text.endswith("Z") or len(text) > 32:
            raise InvalidValue("timestamp text must be ISO 8601 ending in 'Z'")
        try:
            v = _dt.datetime.fromisoformat(text[:-1] + "+00:00")
        except ValueError:
            raise InvalidValue("timestamp text is not ISO 8601") from None
        return cls(v)

    def isoformat(self) -> str:
        return self.value.astimezone(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class CostUnits:
    value: int

    def __post_init__(self):
        if type(self.value) is not int:
            raise InvalidValue("cost units must be an int (not bool, float or str)")
        if not 0 <= self.value <= COST_UNITS_MAX:
            raise InvalidValue(f"cost units outside 0..{COST_UNITS_MAX}")

    def __add__(self, other: "CostUnits") -> "CostUnits":
        if type(other) is not CostUnits:
            raise InvalidValue("only CostUnits can be added to CostUnits")
        return CostUnits(self.value + other.value)
