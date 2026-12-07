"""Shared building blocks: base model, enums with legacy aliases, Euler angles, ranges.

Every enum has one canonical spelling, which is what the JSON Schema allows and what
the SDK writes. The C++ parser accepts many more spellings; ``*_ALIASES`` map those
onto the canonical value so that every file the C++ reads today still loads here.
"""

from __future__ import annotations

import json
import math
import sys
from enum import Enum
from os import PathLike
from typing import Annotated, Any, TypeVar

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

_M = TypeVar("_M", bound="Model")
_LEADING_KEYS = ("task", "type", "name")


class Model(BaseModel):
    """Base for every schema object: unknown keys are errors, not silently ignored.

    Validation runs when a model is built from data (``model_validate``/``load``) and
    again in ``validated()``/``to_json()``/``save()``; plain attribute assignment and the
    builder methods do not validate, so a model can be assembled step by step.
    """

    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
    )

    @model_serializer(mode="wrap")
    def _discriminator_first(self, handler: SerializerFunctionWrapHandler) -> Any:
        out = handler(self)
        if isinstance(out, dict):
            first = {k: out[k] for k in _LEADING_KEYS if k in out}
            if first:
                out = {**first, **{k: v for k, v in out.items() if k not in first}}
        return out

    def to_dict(self) -> dict[str, Any]:
        """Canonical JSON-compatible dict, using the on-disk key names."""
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)

    def validated(self: _M) -> _M:
        """Re-run every check (builders mutate freely; this is the gate before writing)."""
        return type(self).model_validate(self.to_dict())

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.validated().to_dict(), indent=indent)

    def save(self, path: str | PathLike[str]) -> None:
        text = self.to_json()  # validate before touching the file
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")


def _alias_validator(enum_cls: type[Enum], aliases: dict[str, str], what: str):
    canonical = {e.value for e in enum_cls}

    def normalize(value: Any) -> Any:
        if isinstance(value, enum_cls):
            return value
        if isinstance(value, str):
            if value in canonical:
                return value
            if value in aliases:
                return aliases[value]
            raise ValueError(
                f"unknown {what} {value!r}; expected one of {sorted(canonical)}"
            )
        return value

    return BeforeValidator(normalize)


class SpinType(str, Enum):
    """Spin species. ``BulkH`` is DNPSOUP's lumped bulk-proton pseudo-spin."""

    e = "e"
    H = "H"
    D = "D"
    C13 = "C13"
    N14 = "N14"
    N15 = "N15"
    O17 = "O17"
    BulkH = "BulkH"


SPIN_TYPE_ALIASES = {
    "E": "e",
    "H1": "H", "h": "H", "h1": "H",
    "D1": "D", "d": "D", "d1": "D",
    "c13": "C13", "n14": "N14", "n15": "N15", "o17": "O17",
    "HBulk": "BulkH",
}

SpinTypeField = Annotated[SpinType, _alias_validator(SpinType, SPIN_TYPE_ALIASES, "spin type")]


def normalize_spin_type(value: str | SpinType) -> SpinType:
    if isinstance(value, SpinType):
        return value
    return SpinType(SPIN_TYPE_ALIASES.get(value, value))


class Euler(Model):
    """ZYZ Euler angles in **radians**."""

    alpha: float = 0.0
    beta: float = 0.0
    gamma: float = 0.0

    @classmethod
    def from_degrees(cls, alpha: float = 0.0, beta: float = 0.0, gamma: float = 0.0) -> Euler:
        return cls(alpha=math.radians(alpha), beta=math.radians(beta), gamma=math.radians(gamma))


class Range(Model):
    """Inclusive ``begin..end`` sweep. In C++ a ``step`` of 0 means 100 evenly spaced points."""

    begin: float
    end: float
    step: Annotated[float, Field(ge=0)]

    @model_validator(mode="after")
    def _ordered(self) -> Range:
        if self.end < self.begin:
            raise ValueError(f"range end ({self.end}) is before begin ({self.begin})")
        return self

    def values(self) -> list[float]:
        """The points the C++ engine will visit, mirroring its accumulate-and-compare loop
        with machine epsilon. Rounding can drop ``end``: 9.385..9.395 step 0.005 gives
        two points, not three."""
        eps = sys.float_info.epsilon
        step = self.step if abs(self.step) >= eps else (self.end - self.begin) / 99
        if step == 0:
            return [self.begin]
        out, v = [], self.begin
        while v < self.end + eps:
            out.append(v)
            v += step
        return out
