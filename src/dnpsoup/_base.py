"""Shared building blocks: base model, spin names, Euler angles, ranges.

Names that have several spellings (spin types such as ``H``/``H1``, scan types, ...)
are accepted in every spelling the engine reads, and kept as written. Helpers such as
:func:`spin_kind` map a spelling to its meaning for comparisons.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Iterable
from enum import Enum
from os import PathLike
from typing import Annotated, Any, Literal, TypeVar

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
        allow_inf_nan=False,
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
        return self.validated().model_dump(mode="json", by_alias=True, exclude_none=True)

    def validated(self: _M) -> _M:
        """Re-run every check (builders mutate freely; this is the gate before writing)."""
        data = self.model_dump(mode="python", by_alias=True, exclude_none=True)
        return type(self).model_validate(data)

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, allow_nan=False)

    def save(self, path: str | PathLike[str]) -> None:
        text = self.to_json()  # validate before touching the file
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")


def spelling_field(names: Iterable[str], what: str) -> Any:
    """A string field that accepts exactly ``names`` and keeps the spelling given."""
    allowed = tuple(names)

    def check(value: Any) -> Any:
        if isinstance(value, Enum):
            value = value.value
        if isinstance(value, str) and value not in allowed:
            raise ValueError(f"unknown {what} {value!r}; expected one of {list(allowed)}")
        return value

    return Annotated[Literal[allowed], BeforeValidator(check)]  # type: ignore[misc]


class SpinType(str, Enum):
    """What a spin name means. ``BulkH`` is DNPSOUP's lumped bulk-proton pseudo-spin."""

    e = "e"
    H = "H"
    D = "D"
    C13 = "C13"
    N14 = "N14"
    N15 = "N15"
    O17 = "O17"
    BulkH = "BulkH"


# Every spin name the engine reads (dnpsoup toSpinType), and what it means.
SPIN_NAMES: dict[str, SpinType] = {
    "e": SpinType.e, "E": SpinType.e,
    "H": SpinType.H, "H1": SpinType.H, "h": SpinType.H, "h1": SpinType.H,
    "D": SpinType.D, "D1": SpinType.D, "d": SpinType.D, "d1": SpinType.D,
    "C13": SpinType.C13, "c13": SpinType.C13,
    "N14": SpinType.N14, "n14": SpinType.N14,
    "N15": SpinType.N15, "n15": SpinType.N15,
    "O17": SpinType.O17, "o17": SpinType.O17,
    "BulkH": SpinType.BulkH, "HBulk": SpinType.BulkH,
}

SpinTypeField = spelling_field(SPIN_NAMES, "spin type")


def spin_kind(name: str | SpinType) -> SpinType:
    """The spin a name refers to: ``spin_kind("H1") is spin_kind("H") is SpinType.H``."""
    if isinstance(name, SpinType):
        return name
    try:
        return SPIN_NAMES[name]
    except KeyError:
        raise ValueError(f"unknown spin type {name!r}; expected one of {list(SPIN_NAMES)}") \
            from None


normalize_spin_type = spin_kind  # older name


class Euler(Model):
    """ZYZ Euler angles in **radians**."""

    alpha: float = 0.0
    beta: float = 0.0
    gamma: float = 0.0

    @classmethod
    def from_degrees(cls, alpha: float = 0.0, beta: float = 0.0, gamma: float = 0.0) -> Euler:
        return cls(alpha=math.radians(alpha), beta=math.radians(beta), gamma=math.radians(gamma))


class Range(Model):
    """Field-profile or scan range. The task determines how it is sampled."""

    begin: int | float
    end: int | float
    step: Annotated[int, Field(ge=0)] | Annotated[float, Field(ge=0)]

    @model_validator(mode="after")
    def _ordered(self) -> Range:
        if any(abs(value) > sys.float_info.max for value in (self.begin, self.end, self.step)):
            raise ValueError("range values must fit in a finite double")
        if self.end < self.begin:
            raise ValueError(f"range end ({self.end}) is before begin ({self.begin})")
        return self

    def _field_step(self) -> float:
        if self.step < sys.float_info.epsilon:
            return (float(self.end) - float(self.begin)) / 99
        return float(self.step)

    def _scan_step(self) -> float:
        if self.step < sys.float_info.epsilon:
            return self.step + 1.0
        return float(self.step)

    def _check_progress(self, step: float) -> None:
        begin, end = float(self.begin), float(self.end)
        if begin < end:
            last = math.nextafter(end, begin)
            if not math.isfinite(step) or begin + step <= begin or last + step <= last:
                raise ValueError(
                    "range step is too small to advance or exceeds floating-point limits"
                )

    def validate_field_step(self) -> None:
        self._check_progress(self._field_step())

    def validate_scan_step(self) -> None:
        self._check_progress(self._scan_step())

    def _values(self, step: float, stop: float) -> list[float]:
        self._check_progress(step)
        points, value = [], float(self.begin)
        end = float(self.end)
        while value < stop:
            points.append(value)
            if value >= end:
                break
            next_value = value + step
            if next_value <= value:
                raise ValueError("range step is too small to advance")
            value = next_value
        return points

    def values(self) -> list[float]:
        """Field-profile points, as the engine samples them: ``begin + i * step``
        up to and including an ``end`` on the step grid. A zero step gives 100
        points."""
        begin, end = float(self.begin), float(self.end)
        if begin == end:
            return [begin]
        step = self._field_step()
        self._check_progress(step)
        tolerance = 1.0e-9  # of a step
        last = math.floor((end - begin) / step + tolerance)
        points = []
        for i in range(last + 1):
            value = begin + i * step
            if value > end or (i == last and abs(end - value) <= tolerance * step):
                value = end
            points.append(value)
        return points

    def scan_values(self, *, integer: bool = False) -> list[float] | list[int]:
        """Scan points with an exclusive end and a default step of one."""
        if integer:
            return list(range(int(self.begin), int(self.end), int(self.step) or 1))
        return self._values(self._scan_step(), float(self.end))
