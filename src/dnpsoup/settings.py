"""Experiment settings. ``task`` selects the variant; each variant states what that task needs."""

from __future__ import annotations

import json
from enum import Enum
from os import PathLike
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BeforeValidator, ConfigDict, Field, TypeAdapter, model_validator

from ._base import Euler, Model, Range, SpinTypeField, spelling_field

PositiveInt = Annotated[int, Field(ge=1)]


class Magnet(Model):
    b0: Annotated[float, Field(gt=0, description="Static field in tesla")]


class Gyrotron(Model):
    em_frequency: Annotated[float, Field(gt=0, description="Microwave frequency in Hz")]


class Probe(Model):
    mas_frequency: Annotated[float, Field(ge=0)] = Field(
        default=0.0, description="Magic-angle spinning rate in Hz (0 = static)")
    temperature: Annotated[float, Field(gt=0)] = Field(default=100.0, description="Kelvin")
    mas_increment: float | None = Field(
        default=None, description="Probe time step in seconds; engine picks one if unset")
    magic_angle: float | None = Field(
        default=None, description="Rotor angle beta in radians (default: the magic angle)")


class EulerScheme(Model):
    """ZCW powder averaging."""

    model_config = ConfigDict(json_schema_extra={"dependentRequired": {"gamma_cnt": ["sphere"]}})

    zcw: Annotated[int, Field(ge=0, description="ZCW set index (larger = more orientations)")]
    sphere: Literal[0, 1, 2] | None = Field(
        default=None, description="0 full sphere, 1 hemisphere, 2 octant")
    gamma_cnt: PositiveInt | None = Field(
        default=None, description="Gamma angles per (alpha, beta); needs `sphere`")

    @model_validator(mode="after")
    def _gamma_needs_sphere(self) -> EulerScheme:
        if self.gamma_cnt is not None and self.sphere is None:
            raise ValueError("euler_scheme.gamma_cnt requires sphere")
        return self


class ScanType(str, Enum):
    GammaB1 = "GammaB1"      # component channel nutation frequency (Hz)
    EmrPhase = "EmrPhase"    # component channel phase (degrees)
    EmrLength = "EmrLength"  # section size (integer)


# Every scan type name the engine reads (dnpsoup getScanType), and what it means.
SCAN_TYPE_NAMES: dict[str, ScanType] = {
    name: kind
    for kind, names in {
        ScanType.GammaB1: ["GammaB1", "GammaB1Type", "EmrGammaB1", "EmrGammaB1Type",
                           "EMRGammaB1", "EMRGammaB1Type", "gamma-b1", "gamma-b1-type",
                           "emr-gamma-b1", "emr-gamma-b1-type"],
        ScanType.EmrPhase: ["EmrPhase", "EmrPhaseType", "EMRPhase", "EMRPhaseType",
                            "emr-phase", "emr-phase-type"],
        ScanType.EmrLength: ["EmrLength", "EmrLengthType", "EMRLength", "EMRLengthType",
                             "emr-length", "emr-length-type"],
    }.items()
    for name in names
}

ScanTypeField = spelling_field(SCAN_TYPE_NAMES, "scan type")


def scan_kind(name: str | ScanType) -> ScanType:
    """What a scan type name means: ``scan_kind("emr-length") is ScanType.EmrLength``."""
    return name if isinstance(name, ScanType) else SCAN_TYPE_NAMES[name]


def _blank_spins_to_none(data: Any) -> Any:
    # dnpsoup-gui before 2026-12 wrote "spin": "" for scans that need no spin (EmrLength).
    if isinstance(data, dict):
        data = {k: (None if k in ("spin", "spin1", "spin2") and v == "" else v)
                for k, v in data.items()}
    return data


def _check_scan_axis(type_: str, spin: Any, rng: Range, label: str) -> None:
    kind = scan_kind(type_)
    if kind in (ScanType.GammaB1, ScanType.EmrPhase) and spin is None:
        raise ValueError(f"{label}: scan type {type_} needs a spin channel")
    if kind is ScanType.EmrLength:
        for k in ("begin", "end", "step"):
            v = getattr(rng, k)
            if v < 0 or v >= 2**64 or v != int(v):
                raise ValueError(f"{label}: EmrLength range {k} must be a non-negative integer "
                                 "within uint64 limits")
    else:
        rng.validate_scan_step()


class Scan1dDetails(Model):
    """``name`` is a component (GammaB1, EmrPhase) or a section (EmrLength)."""

    @model_validator(mode="before")
    @classmethod
    def _blank_spins(cls, data: Any) -> Any:
        return _blank_spins_to_none(data)

    type: ScanTypeField
    name: str
    spin: SpinTypeField | None = None
    range: Range

    @model_validator(mode="after")
    def _axis(self) -> Scan1dDetails:
        _check_scan_axis(self.type, self.spin, self.range, "task details")
        return self

    def sweep_values(self) -> list[float] | list[int]:
        return self.range.scan_values(integer=scan_kind(self.type) is ScanType.EmrLength)


class Scan2dDetails(Model):
    @model_validator(mode="before")
    @classmethod
    def _blank_spins(cls, data: Any) -> Any:
        return _blank_spins_to_none(data)

    type1: ScanTypeField
    name1: str
    spin1: SpinTypeField | None = None
    range1: Range
    type2: ScanTypeField
    name2: str
    spin2: SpinTypeField | None = None
    range2: Range

    @model_validator(mode="after")
    def _axes(self) -> Scan2dDetails:
        _check_scan_axis(self.type1, self.spin1, self.range1, "task details axis 1")
        _check_scan_axis(self.type2, self.spin2, self.range2, "task details axis 2")
        return self

    def sweep_values(self) -> tuple[list[float] | list[int], list[float] | list[int]]:
        return (
            self.range1.scan_values(integer=scan_kind(self.type1) is ScanType.EmrLength),
            self.range2.scan_values(integer=scan_kind(self.type2) is ScanType.EmrLength),
        )


class BuildUpDetails(Model):
    sampling_step_size: PositiveInt = Field(
        default=1, description="Record every n-th point of the build-up curve")


class _BuildUpTask:
    task_details: BuildUpDetails | None

    @property
    def sampling_step_size(self) -> int:
        """From ``task details``; 1 when it is omitted."""
        return self.task_details.sampling_step_size if self.task_details else 1


# --------------------------------------------------------------------------- tasks


def _required(*keys: str) -> dict[str, Any]:
    return {"required": list(keys)}


def _any_of(*keys: str) -> dict[str, Any]:
    return {"anyOf": [_required(k) for k in keys]}


# The engine reads the hardware from a block or from a top-level key, not both.
_MAGNET = _any_of("Magnet", "b0")
_GYROTRON = _any_of("Gyrotron", "em_frequency")
_HARDWARE_FORMS = [{"not": _required("Magnet", "b0")},
                   {"not": _required("Gyrotron", "em_frequency")}]
_POWDER_ORIENTATIONS = {
    "oneOf": [
        {"required": ["euler_scheme"], "not": {"required": ["eulers"]}},
        {"required": ["eulers"], "not": {"required": ["euler_scheme"]},
         "properties": {"eulers": {"minItems": 1}}},
    ]
}


def _schema(*parts: dict[str, Any]) -> ConfigDict:
    return ConfigDict(json_schema_extra={"allOf": [*_HARDWARE_FORMS, *parts]})


class _SettingsBase(Model):
    # Hardware a task needs, checked after validation: "magnet" and/or "gyrotron".
    _needs: ClassVar[tuple[str, ...]] = ("magnet", "gyrotron")

    acq: SpinTypeField = Field(description="Spin type whose polarization is reported")
    euler: Euler = Field(default_factory=Euler, description="Sample orientation (rad)")
    ncores: PositiveInt | None = None
    magnet: Magnet | None = Field(default=None, alias="Magnet")
    b0: Annotated[float, Field(gt=0)] | None = Field(
        default=None, description="Static field in tesla; same as Magnet.b0")
    gyrotron: Gyrotron | None = Field(default=None, alias="Gyrotron")
    em_frequency: Annotated[float, Field(gt=0)] | None = Field(
        default=None, description="Microwave frequency in Hz; same as Gyrotron.em_frequency")
    probe: Probe = Field(alias="Probe")
    euler_scheme: EulerScheme | None = None
    eulers: list[Euler] | None = Field(default=None, description="Explicit powder orientations")
    averaging_scheme: Literal["simple", "Simple", "SIMPLE"] | None = Field(
        default=None, description="'simple': unweighted mean over orientations")

    @model_validator(mode="after")
    def _forms(self) -> _SettingsBase:
        if self.euler_scheme is not None and self.eulers is not None:
            raise ValueError("give either 'euler_scheme' or 'eulers', not both")
        if self.magnet is not None and self.b0 is not None:
            raise ValueError("give either 'Magnet' or 'b0', not both")
        if self.gyrotron is not None and self.em_frequency is not None:
            raise ValueError("give either 'Gyrotron' or 'em_frequency', not both")
        self._require(*self._needs)
        return self

    @property
    def b0_value(self) -> float | None:
        """The static field in tesla, from ``Magnet`` or ``b0``."""
        return self.magnet.b0 if self.magnet is not None else self.b0

    @property
    def em_frequency_value(self) -> float | None:
        """The microwave frequency in Hz, from ``Gyrotron`` or ``em_frequency``."""
        return self.gyrotron.em_frequency if self.gyrotron is not None else self.em_frequency

    def _require(self, *fields: str) -> None:
        missing = []
        if "magnet" in fields and self.b0_value is None:
            missing.append("Magnet (or b0)")
        if "gyrotron" in fields and self.em_frequency_value is None:
            missing.append("Gyrotron (or em_frequency)")
        if missing:
            raise ValueError(f"task {self.task!r} needs {', '.join(missing)}")  # type: ignore[attr-defined]


class _SingleOrientation(_SettingsBase):
    model_config = _schema(_MAGNET, _GYROTRON)


class _Powder(_SettingsBase):
    model_config = _schema(_MAGNET, _GYROTRON, _POWDER_ORIENTATIONS)

    @model_validator(mode="after")
    def _needs_orientations(self) -> _Powder:
        if self.euler_scheme is None and not self.eulers:
            raise ValueError(
                f"task {self.task!r} averages over a powder and needs 'euler_scheme'"  # type: ignore[attr-defined]
                " or a non-empty 'eulers'"
            )
        return self


class EigenValuesSettings(_SingleOrientation):
    task: Literal["EigenValues"]


class IntensitySettings(_SingleOrientation):
    task: Literal["Intensity"]


class BuildUpSettings(_BuildUpTask, _SingleOrientation):
    task: Literal["BuildUp"]
    task_details: BuildUpDetails | None = Field(default=None, alias="task details")


class PowderIntensitySettings(_Powder):
    task: Literal["PowderIntensity"]


class PowderBuildUpSettings(_BuildUpTask, _Powder):
    task: Literal["PowderBuildUp"]
    task_details: BuildUpDetails | None = Field(default=None, alias="task details")


class PowderBuildUpEnhancementSettings(_BuildUpTask, _Powder):
    task: Literal["PowderBuildUpEnhancement"]
    task_details: BuildUpDetails | None = Field(default=None, alias="task details")


_FIELD_SWEEPS = ("fields", "field range")
_EMR_SWEEPS = ("emrs", "emr range")


class FieldProfileDetails(Model):
    """The sweep of a field profile: the field (``fields``/``field range``) or the
    microwave frequency (``emrs``/``emr range``). Exactly one is allowed."""

    model_config = ConfigDict(json_schema_extra={
        "oneOf": [{"required": [name]} for name in (*_FIELD_SWEEPS, *_EMR_SWEEPS)]
    })

    fields: Annotated[list[float], Field(min_length=1, description="Fields in T")] | None = None
    field_range: Range | None = Field(default=None, alias="field range")
    emrs: Annotated[list[float], Field(min_length=1, description="Frequencies in Hz")] | None = None
    emr_range: Range | None = Field(default=None, alias="emr range")

    @model_validator(mode="after")
    def _one_sweep(self) -> FieldProfileDetails:
        if len(self.sweep_kinds()) != 1:
            raise ValueError(
                "FieldProfile task details need exactly one of 'fields', 'field range',"
                f" 'emrs', 'emr range' (got {self.sweep_kinds() or 'none'})"
            )
        rng = self.field_range or self.emr_range
        if rng is not None:
            rng.validate_field_step()
        return self

    def sweep_kinds(self) -> list[str]:
        return [n for n, v in (("fields", self.fields), ("field range", self.field_range),
                               ("emrs", self.emrs), ("emr range", self.emr_range))
                if v is not None]

    @property
    def sweeps_field(self) -> bool:
        return self.fields is not None or self.field_range is not None

    def sweep_values(self) -> list[float]:
        if self.fields is not None:
            return list(self.fields)
        if self.emrs is not None:
            return list(self.emrs)
        rng = self.field_range or self.emr_range
        assert rng is not None
        return rng.values()


_SWEEP_KEYS = (*_FIELD_SWEEPS, *_EMR_SWEEPS)


class FieldProfileSettings(_Powder):
    """Field profile. The sweep goes in ``task details`` (:class:`FieldProfileDetails`)
    or, as in files written before schema v2, at the top level; not in both.
    A field sweep needs ``Gyrotron``, a frequency sweep needs ``Magnet``.
    """

    _needs: ClassVar[tuple[str, ...]] = ()
    model_config = _schema(
        _POWDER_ORIENTATIONS,
        {"oneOf": [
            {"required": ["task details"], "not": _any_of(*_SWEEP_KEYS)},
            {"not": _required("task details"), "oneOf": [_required(k) for k in _SWEEP_KEYS]},
        ]},
        {"if": {"anyOf": [
            *(_required(k) for k in _FIELD_SWEEPS),
            {"required": ["task details"],
             "properties": {"task details": _any_of(*_FIELD_SWEEPS)}},
        ]}, "then": _GYROTRON, "else": _MAGNET},
    )

    task: Literal["FieldProfile"]
    task_details: FieldProfileDetails | None = Field(default=None, alias="task details")
    fields: Annotated[list[float], Field(min_length=1, description="Fields in T")] | None = None
    field_range: Range | None = Field(default=None, alias="field range")
    emrs: Annotated[list[float], Field(min_length=1, description="Frequencies in Hz")] | None = None
    emr_range: Range | None = Field(default=None, alias="emr range")

    @model_validator(mode="after")
    def _one_sweep(self) -> FieldProfileSettings:
        top = [k for k, v in (("fields", self.fields), ("field range", self.field_range),
                              ("emrs", self.emrs), ("emr range", self.emr_range))
               if v is not None]
        if self.task_details is not None and top:
            raise ValueError(
                f"FieldProfile sweep {top} is at the top level and 'task details' is also"
                " given; put the sweep in one place")
        self._require("gyrotron" if self.sweep.sweeps_field else "magnet")
        return self

    @property
    def sweep(self) -> FieldProfileDetails:
        """The sweep, wherever it is written."""
        if self.task_details is not None:
            return self.task_details
        return FieldProfileDetails(fields=self.fields, field_range=self.field_range,
                                   emrs=self.emrs, emr_range=self.emr_range)

    def sweep_values(self) -> list[float]:
        return self.sweep.sweep_values()


class Scan1dSettings(_Powder):
    task: Literal["scan1d", "Scan1d"]
    task_details: Scan1dDetails = Field(alias="task details")


class Scan2dSettings(_Powder):
    task: Literal["scan2d", "Scan2d"]
    task_details: Scan2dDetails = Field(alias="task details")


TASKS = ("EigenValues", "Intensity", "BuildUp", "PowderIntensity", "PowderBuildUp",
         "PowderBuildUpEnhancement", "FieldProfile", "scan1d", "Scan1d", "scan2d", "Scan2d")


def _check_task(data: Any) -> Any:
    if isinstance(data, dict) and isinstance(data.get("task"), str) and data["task"] not in TASKS:
        raise ValueError(f"unknown task {data['task']!r}; expected one of {list(TASKS)}")
    return data


Settings = Annotated[
    EigenValuesSettings | IntensitySettings | BuildUpSettings | PowderIntensitySettings
    | PowderBuildUpSettings | PowderBuildUpEnhancementSettings | FieldProfileSettings
    | Scan1dSettings | Scan2dSettings,
    Field(discriminator="task"),
    BeforeValidator(_check_task),
]


SETTINGS_ADAPTER: TypeAdapter[Any] = TypeAdapter(Settings, config=ConfigDict(title="Settings"))


def load_settings(path: str | PathLike[str]) -> Settings:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if "settings" in data and "task" not in data:
        data = data["settings"]
    return SETTINGS_ADAPTER.validate_python(data)
