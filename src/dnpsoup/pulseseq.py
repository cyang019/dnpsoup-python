"""Pulse sequence: EM radiation components, sections built from them, and the top-level order."""

from __future__ import annotations

import json
from os import PathLike
from typing import Annotated, Any, Literal

from pydantic import (
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    model_serializer,
    model_validator,
)

from ._base import Model, SpinType, SpinTypeField, spin_kind

Size = Annotated[int, Field(ge=0)]
Params = dict[str, float]


class Channel(Model):
    """Radiation on one spin channel: nutation ``frequency`` (Hz, i.e. gamma*B1),
    ``phase`` (degrees) and carrier ``offset`` (Hz)."""

    frequency: float
    phase: float
    offset: float | None = Field(
        default=0.0, description="Hz; null is read as 0",
        json_schema_extra={"type": ["number", "null"]},  # the one field written as null
    )

    @model_serializer(mode="wrap")
    def _keep_null_offset(self, handler: SerializerFunctionWrapHandler) -> Any:
        out = handler(self)
        if self.offset is None and isinstance(out, dict):
            out["offset"] = None  # written as given, even when dumping with exclude_none
        return out


def _normalize_channel_keys(data: Any) -> Any:
    if not isinstance(data, dict):
        return data
    normalized = {}
    kinds: dict[SpinType, str] = {}
    for key, value in data.items():
        name = key.value if isinstance(key, SpinType) else key
        kind = spin_kind(name) if isinstance(name, str) else None
        if kind is not None and kind in kinds:
            raise ValueError(
                f"duplicate pulse channel: {kinds[kind]!r} and {name!r} are the same spin type")
        if kind is not None:
            kinds[kind] = name
        normalized[name] = value
    return normalized


Component = Annotated[
    dict[SpinTypeField, Channel],
    BeforeValidator(_normalize_channel_keys),
    Field(min_length=1),
]
_COMPONENT_ADAPTER = TypeAdapter(Component)


class _SectionBase(Model):
    size: Size = Field(
        description="Number of increments (Pulse/Chirp/Delay) or repetitions (Section)")
    params: Params = Field(default_factory=dict)


class PulseSection(_SectionBase):
    """Apply one component for ``size`` increments."""

    type: Literal["Pulse", "pulse"]
    names: Annotated[list[str], Field(min_length=1, max_length=1)] = Field(
        description="Exactly one component name"
    )


class ChirpSection(_SectionBase):
    """Linear frequency sweep of ``span`` Hz on one component."""

    type: Literal["Chirp", "chirp", "ChirpPulse", "chirp-pulse"]
    names: Annotated[list[str], Field(min_length=1, max_length=1)]
    span: float
    spin_type: SpinTypeField = Field(alias="spin type")


class DelaySection(_SectionBase):
    type: Literal["Delay", "delay"]
    names: Annotated[list[str], Field(max_length=0)] = Field(default_factory=list)


class Phase0(Model):
    reset: bool = False
    seed: Annotated[int, Field(ge=0)] = 0


class SectionGroup(_SectionBase):
    """Repeat the named child sections ``size`` times, in order."""

    type: Literal["Section", "section"]
    names: Annotated[list[str], Field(min_length=1)] = Field(description="Child section names")
    phase0: Phase0 | None = None


Section = Annotated[
    PulseSection | ChirpSection | DelaySection | SectionGroup,
    Field(discriminator="type"),
]


class PulseSequence(Model):
    model_config = ConfigDict(json_schema_extra={
        "anyOf": [{"required": ["sequence"]}, {"maxProperties": 0}],
    })

    name: str | None = Field(default=None, description="Display name; ignored by the engine")
    increment: Annotated[float, Field(gt=0)] = Field(
        default=1e-9, description="Time step of one size unit, in seconds"
    )
    components: dict[str, Component] = Field(default_factory=dict)
    sections: dict[str, Section] = Field(default_factory=dict)
    sequence: list[str] = Field(
        default_factory=list, description="Top-level section names, run in order"
    )

    @model_validator(mode="before")
    @classmethod
    def _sequence_for_nonempty_input(cls, data: Any) -> Any:
        if isinstance(data, dict) and data and "sequence" not in data:
            raise ValueError("sequence is required when defining pulse sequence fields")
        return data

    @model_validator(mode="after")
    def _references(self) -> PulseSequence:
        errors: list[str] = []
        for name in self.sequence:
            if name not in self.sections:
                errors.append(f"sequence references unknown section {name!r}")
        for sname, sec in self.sections.items():
            if isinstance(sec, (PulseSection, ChirpSection)):
                comp = sec.names[0]
                if comp not in self.components:
                    errors.append(f"section {sname!r} references unknown component {comp!r}")
                elif isinstance(sec, ChirpSection) and spin_kind(sec.spin_type) not in {
                        spin_kind(t) for t in self.components[comp]}:
                    errors.append(
                        f"chirp section {sname!r} sweeps {sec.spin_type!r} but component"
                        f" {comp!r} has no such channel"
                    )
            elif isinstance(sec, SectionGroup):
                for child in sec.names:
                    if child not in self.sections:
                        errors.append(f"section {sname!r} references unknown section {child!r}")
        if not errors:
            cycle = self._find_cycle()
            if cycle:
                errors.append("sections form a cycle: " + " -> ".join(cycle))
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def _find_cycle(self) -> list[str] | None:
        state: dict[str, int] = {}
        stack: list[str] = []

        def visit(n: str) -> list[str] | None:
            state[n] = 1
            stack.append(n)
            sec = self.sections[n]
            for child in sec.names if isinstance(sec, SectionGroup) else []:
                if state.get(child) == 1:
                    return stack[stack.index(child):] + [child]
                if child not in state and (c := visit(child)):
                    return c
            stack.pop()
            state[n] = 2
            return None

        for n in self.sections:
            if n not in state and (c := visit(n)):
                return c
        return None

    def channel_types(self) -> set[SpinType]:
        """The kinds of spin the components drive."""
        return {spin_kind(t) for comp in self.components.values() for t in comp}

    def duration(self) -> float:
        """Total length of one pass through ``sequence``, in seconds."""

        def length(n: str) -> int:
            sec = self.sections[n]
            if isinstance(sec, SectionGroup):
                return sec.size * sum(length(c) for c in sec.names)
            return sec.size

        return self.increment * sum(length(n) for n in self.sequence)

    # ------------------------------------------------------------------ builders

    @classmethod
    def new(cls, increment: float = 1e-9, name: str | None = None) -> PulseSequence:
        """Empty sequence to fill with ``add_component``/``add_section``/``set_sequence``.

        Not validated until ``validated()``, ``save()`` or use inside ``DnpsoupInput``.
        """
        return cls.model_construct(
            name=name, increment=increment, components={}, sections={}, sequence=[]
        )

    def set_sequence(self, *names: str) -> PulseSequence:
        self.sequence = list(names)
        return self

    def add_component(self, name: str, **channels: Channel | dict[str, float]) -> PulseSequence:
        """``seq.add_component("mw", e=Channel(frequency=1e6, phase=0))``"""
        comp = _COMPONENT_ADAPTER.validate_python(channels)
        self.components = {**self.components, name: comp}
        return self

    def add_section(self, name: str, section: Any) -> PulseSequence:
        self.sections = {**self.sections, name: section}
        return self

    # ----------------------------------------------------------------------- I/O

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PulseSequence:
        if "pulse_sequence" in data:
            data = data["pulse_sequence"]
        elif "pulseseq" in data and "sequence" not in data:
            data = data["pulseseq"]
        return cls.model_validate(data)

    @classmethod
    def load(cls, path: str | PathLike[str]) -> PulseSequence:
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
