"""Spin system: spins, their interactions, and optional relaxation extras."""

from __future__ import annotations

import json
from collections.abc import Iterable
from os import PathLike
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, ConfigDict, Field, field_validator, model_validator

from ._base import Euler, Model, SpinType, SpinTypeField, spin_kind

_MAX_SPIN_ID = 2**31 - 1
SpinIdKey = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)$")]
SpinId = Annotated[int, Field(ge=0, le=_MAX_SPIN_ID)]
Vec3 = tuple[float, float, float]


Seconds = Annotated[float, Field(gt=0)]


class Spin(Model):
    """One spin. Coordinates are in Å. Relaxation times are in seconds, written
    ``t1``/``t2`` or ``T1``/``T2`` (one spelling of each)."""

    model_config = ConfigDict(json_schema_extra={"allOf": [
        {"not": {"required": ["t1", "T1"]}},
        {"not": {"required": ["t2", "T2"]}},
    ]})

    type: SpinTypeField
    x: float
    y: float
    z: float
    t1: Seconds | None = None
    T1: Seconds | None = None
    t2: Seconds | None = None
    T2: Seconds | None = None

    @model_validator(mode="after")
    def _one_spelling(self) -> Spin:
        for lower, upper in (("t1", "T1"), ("t2", "T2")):
            if getattr(self, lower) is not None and getattr(self, upper) is not None:
                raise ValueError(f"give {lower!r} or {upper!r}, not both")
        return self

    @property
    def kind(self) -> SpinType:
        return spin_kind(self.type)

    @property
    def relaxation_t1(self) -> float | None:
        return self.T1 if self.T1 is not None else self.t1

    @property
    def relaxation_t2(self) -> float | None:
        return self.T2 if self.T2 is not None else self.t2


class TensorEntries(Model):
    """Principal values (``x``, ``y``, ``z``) and orientation of a one-spin tensor."""

    id: SpinId
    x: float
    y: float
    z: float
    euler: Euler = Field(default_factory=Euler)


class TwoSpinEntries(Model):
    id1: SpinId
    id2: SpinId

    @model_validator(mode="after")
    def _distinct(self) -> TwoSpinEntries:
        if self.id1 == self.id2:
            raise ValueError(f"an interaction cannot couple spin {self.id1} to itself")
        return self


class ScalarEntries(TwoSpinEntries):
    value: float = Field(description="J coupling in Hz")


class _InteractionBase(Model):
    id: int | None = Field(
        default=None,
        description="Label for referring to this interaction; the engine does not read it",
    )

    def spin_ids(self) -> tuple[int, ...]:
        e = self.entries  # type: ignore[attr-defined]
        return (e.id,) if isinstance(e, TensorEntries) else (e.id1, e.id2)


class ShieldingInteraction(_InteractionBase):
    """Electron g-tensor (principal values are g values)."""

    name: Literal["shielding"]
    entries: TensorEntries


class CsaInteraction(_InteractionBase):
    """Nuclear chemical-shift anisotropy (principal values in ppm)."""

    name: Literal["csa"]
    entries: TensorEntries


class DipolarInteraction(_InteractionBase):
    """Through-space dipolar coupling computed from spin coordinates.

    ``hyperfine`` (electron-nucleus), ``dipole`` and ``throughspace`` are all
    computed the same way by the engine; the name documents intent.
    """

    name: Literal["dipole", "hyperfine", "throughspace"]
    entries: TwoSpinEntries


class ScalarInteraction(_InteractionBase):
    name: Literal["scalar"]
    entries: ScalarEntries


_INTERACTION_NAMES = {"shielding", "csa", "dipole", "hyperfine", "throughspace", "scalar"}


def _check_interaction_name(data: Any) -> Any:
    if isinstance(data, dict) and isinstance(data.get("name"), str):
        name = data["name"]
        if name not in _INTERACTION_NAMES:
            hint = ""
            if name.lower() in _INTERACTION_NAMES:
                hint = (
                    f"; did you mean {name.lower()!r}? Names are case-sensitive and the"
                    " C++ engine silently skips interactions it does not recognize"
                )
            raise ValueError(f"unknown interaction name {name!r}{hint}")
    return data


Interaction = Annotated[
    ShieldingInteraction | CsaInteraction | DipolarInteraction | ScalarInteraction,
    Field(discriminator="name"),
    BeforeValidator(_check_interaction_name),
]


class RelaxationTerm(Model):
    id: SpinId
    type: Literal["+", "-", "x", "y", "z", "i"]

    @model_validator(mode="before")
    @classmethod
    def _case(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("type"), str):
            data = {**data, "type": data["type"].lower()}
        return data


class RelaxationOperator(Model):
    """Product operator ``scale * term1 * term2 * ...``."""

    scale: float
    terms: Annotated[list[RelaxationTerm], Field(min_length=1)]


class CustomRelaxation(Model):
    """Extra relaxation channel: sum of ``operator`` terms with time constant ``t`` (s)."""

    operator: Annotated[list[RelaxationOperator], Field(min_length=1)]
    t: Annotated[float, Field(gt=0)]
    scale: float | None = None


class SpinSystem(Model):
    euler: Euler = Field(default_factory=Euler, description="Molecule frame orientation (rad)")
    spins: dict[SpinIdKey, Spin] = Field(default_factory=dict)
    interactions: list[Interaction] = Field(default_factory=list)
    irradiation: list[SpinTypeField] = Field(
        default_factory=list,
        description="Spin types that microwave/RF components act on",
    )
    spin_groups: list[list[SpinId]] | None = Field(default=None, alias="spin-groups")
    custom_relaxation: list[CustomRelaxation] | None = Field(
        default=None, alias="custom-relaxation"
    )

    # ---------------------------------------------------------------- validation

    @field_validator("spins", mode="before")
    @classmethod
    def _canonical_spin_ids(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        spins = {}
        for key, spin in data.items():
            if isinstance(key, str) and key.isascii() and key.isdecimal():
                key = key.lstrip("0") or "0"
                if len(key) > 10 or int(key) > _MAX_SPIN_ID:
                    raise ValueError(f"spin ID {key} exceeds the engine maximum {_MAX_SPIN_ID}")
            if key in spins:
                raise ValueError(f"duplicate numeric spin ID {key}")
            spins[key] = spin
        return spins

    @model_validator(mode="after")
    def _references(self) -> SpinSystem:
        ids = {int(k) for k in self.spins}
        errors = []
        for i, inter in enumerate(self.interactions):
            for sid in inter.spin_ids():
                if sid not in ids:
                    errors.append(
                        f"interactions[{i}] ({inter.name}) references unknown spin {sid}")
        for g, group in enumerate(self.spin_groups or []):
            for sid in group:
                if sid not in ids:
                    errors.append(f"spin-groups[{g}] references unknown spin {sid}")
        for r, relax in enumerate(self.custom_relaxation or []):
            for o, op in enumerate(relax.operator):
                for term in op.terms:
                    if term.id not in ids:
                        errors.append(
                            f"custom-relaxation[{r}].operator[{o}]"
                            f" references unknown spin {term.id}"
                        )
        kinds = [spin_kind(t) for t in self.irradiation]
        if len(set(kinds)) != len(kinds):
            errors.append("irradiation lists a spin type more than once")
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def spin_types(self) -> set[SpinType]:
        """The kinds of spin present (``H1`` and ``H`` are both ``SpinType.H``)."""
        return {s.kind for s in self.spins.values()}

    # ------------------------------------------------------------------ builders

    def add_spin(
        self,
        type: SpinType | str,
        xyz: Vec3 = (0.0, 0.0, 0.0),
        *,
        t1: float | None = None,
        t2: float | None = None,
        id: int | None = None,
    ) -> int:
        """Add a spin and return its id (next free integer unless given)."""
        if id is None:
            id = max((int(k) for k in self.spins), default=-1) + 1
        if str(id) in self.spins:
            raise ValueError(f"spin {id} already exists")
        spin = Spin(type=type, x=xyz[0], y=xyz[1], z=xyz[2], t1=t1, t2=t2)
        self.spins = {**self.spins, str(id): spin}
        return id

    def _add(self, interaction: Any) -> SpinSystem:
        self.interactions = [*self.interactions, interaction]
        return self

    def add_shielding(self, spin: int, g: Vec3, euler: Euler | None = None) -> SpinSystem:
        return self._add(ShieldingInteraction(name="shielding", entries=TensorEntries(
            id=spin, x=g[0], y=g[1], z=g[2], euler=euler or Euler())))

    def add_csa(self, spin: int, ppm: Vec3, euler: Euler | None = None) -> SpinSystem:
        return self._add(CsaInteraction(name="csa", entries=TensorEntries(
            id=spin, x=ppm[0], y=ppm[1], z=ppm[2], euler=euler or Euler())))

    def add_hyperfine(self, electron: int, nucleus: int) -> SpinSystem:
        return self._add(DipolarInteraction(
            name="hyperfine", entries=TwoSpinEntries(id1=electron, id2=nucleus)))

    def add_dipole(self, spin1: int, spin2: int) -> SpinSystem:
        return self._add(DipolarInteraction(
            name="dipole", entries=TwoSpinEntries(id1=spin1, id2=spin2)))

    def add_scalar(self, spin1: int, spin2: int, hz: float) -> SpinSystem:
        entries = ScalarEntries(id1=spin1, id2=spin2, value=hz)
        return self._add(ScalarInteraction(name="scalar", entries=entries))

    def irradiate(self, *types: SpinType | str) -> SpinSystem:
        current = list(self.irradiation)
        for t in types:
            name = t.value if isinstance(t, SpinType) else t
            if spin_kind(name) not in {spin_kind(c) for c in current}:
                current.append(name)
        self.irradiation = current
        return self

    def add_spin_group(self, ids: Iterable[int]) -> SpinSystem:
        self.spin_groups = [*(self.spin_groups or []), list(ids)]
        return self

    # ----------------------------------------------------------------------- I/O

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SpinSystem:
        if "spinsys" in data and "spins" not in data:
            data = data["spinsys"]
        return cls.model_validate(data)

    @classmethod
    def load(cls, path: str | PathLike[str]) -> SpinSystem:
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
