"""Experiment settings. ``task`` selects the variant; each variant states what that task needs."""

from __future__ import annotations

import json
from enum import Enum
from os import PathLike
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, ConfigDict, Field, TypeAdapter, model_validator

from ._base import Euler, Model, Range, SpinTypeField, _alias_validator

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


SCAN_TYPE_ALIASES = {
    alias: canon
    for canon, aliases in {
        "GammaB1": ["GammaB1Type", "EmrGammaB1", "EmrGammaB1Type", "EMRGammaB1",
                    "EMRGammaB1Type", "gamma-b1", "gamma-b1-type", "emr-gamma-b1",
                    "emr-gamma-b1-type"],
        "EmrPhase": ["EmrPhaseType", "EMRPhase", "EMRPhaseType", "emr-phase", "emr-phase-type"],
        "EmrLength": ["EmrLengthType", "EMRLength", "EMRLengthType", "emr-length",
                      "emr-length-type"],
    }.items()
    for alias in aliases
}

ScanTypeField = Annotated[ScanType, _alias_validator(ScanType, SCAN_TYPE_ALIASES, "scan type")]


def _blank_spins_to_none(data: Any) -> Any:
    # dnpsoup_gui writes "spin": "" for scans that need no spin (EmrLength).
    if isinstance(data, dict):
        data = {k: (None if k in ("spin", "spin1", "spin2") and v == "" else v)
                for k, v in data.items()}
    return data


def _check_scan_axis(type_: ScanType, spin: Any, rng: Range, label: str) -> None:
    if type_ in (ScanType.GammaB1, ScanType.EmrPhase) and spin is None:
        raise ValueError(f"{label}: scan type {type_.value} needs a spin channel")
    if type_ is ScanType.EmrLength:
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
        return self.range.scan_values(integer=self.type == ScanType.EmrLength)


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
            self.range1.scan_values(integer=self.type1 == ScanType.EmrLength),
            self.range2.scan_values(integer=self.type2 == ScanType.EmrLength),
        )


class BuildUpDetails(Model):
    sampling_step_size: PositiveInt = Field(
        default=1, description="Record every n-th point of the build-up curve")


# --------------------------------------------------------------------------- tasks


class _SettingsBase(Model):
    acq: SpinTypeField = Field(description="Spin type whose polarization is reported")
    euler: Euler = Field(default_factory=Euler, description="Sample orientation (rad)")
    ncores: PositiveInt | None = None
    magnet: Magnet | None = Field(default=None, alias="Magnet")
    gyrotron: Gyrotron | None = Field(default=None, alias="Gyrotron")
    probe: Probe = Field(alias="Probe")
    euler_scheme: EulerScheme | None = None
    eulers: list[Euler] | None = Field(default=None, description="Explicit powder orientations")
    averaging_scheme: Literal["simple"] | None = Field(
        default=None, description="'simple': unweighted mean over orientations")

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        # The C++ also accepts top-level "b0"/"em_frequency" when the block is absent.
        if "b0" in data and "Magnet" not in data:
            data["Magnet"] = {"b0": data.pop("b0")}
        if "em_frequency" in data and "Gyrotron" not in data:
            data["Gyrotron"] = {"em_frequency": data.pop("em_frequency")}
        if isinstance(data.get("averaging_scheme"), str) and \
                data["averaging_scheme"].lower() == "simple":
            data["averaging_scheme"] = "simple"
        return data

    @model_validator(mode="after")
    def _orientation_source(self) -> _SettingsBase:
        if self.euler_scheme is not None and self.eulers is not None:
            raise ValueError("give either 'euler_scheme' or 'eulers', not both")
        return self

    def _require(self, *fields: str) -> None:
        aliases = {"magnet": "Magnet", "gyrotron": "Gyrotron"}
        missing = [aliases.get(f, f) for f in fields if getattr(self, f) is None]
        if missing:
            raise ValueError(f"task {self.task!r} needs {', '.join(missing)}")  # type: ignore[attr-defined]


class _SingleOrientation(_SettingsBase):
    magnet: Magnet = Field(alias="Magnet")
    gyrotron: Gyrotron = Field(alias="Gyrotron")


_POWDER_ORIENTATIONS = {
    "oneOf": [
        {"required": ["euler_scheme"], "not": {"required": ["eulers"]}},
        {"required": ["eulers"], "not": {"required": ["euler_scheme"]},
         "properties": {"eulers": {"minItems": 1}}},
    ]
}


class _Powder(_SettingsBase):
    model_config = ConfigDict(json_schema_extra=_POWDER_ORIENTATIONS)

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


class BuildUpSettings(_SingleOrientation):
    task: Literal["BuildUp"]
    task_details: BuildUpDetails = Field(default_factory=BuildUpDetails, alias="task details")


class PowderIntensitySettings(_Powder):
    task: Literal["PowderIntensity"]
    magnet: Magnet = Field(alias="Magnet")
    gyrotron: Gyrotron = Field(alias="Gyrotron")


class PowderBuildUpSettings(_Powder):
    task: Literal["PowderBuildUp"]
    magnet: Magnet = Field(alias="Magnet")
    gyrotron: Gyrotron = Field(alias="Gyrotron")
    task_details: BuildUpDetails = Field(default_factory=BuildUpDetails, alias="task details")


class PowderBuildUpEnhancementSettings(_Powder):
    task: Literal["PowderBuildUpEnhancement"]
    magnet: Magnet = Field(alias="Magnet")
    gyrotron: Gyrotron = Field(alias="Gyrotron")
    task_details: BuildUpDetails = Field(default_factory=BuildUpDetails, alias="task details")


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


# Keys of the sweep, as written in v1 files (top level) and as Python keyword arguments.
_SWEEP_KEYS = {"fields": "fields", "field range": "field range", "field_range": "field range",
               "emrs": "emrs", "emr range": "emr range", "emr_range": "emr range"}


class FieldProfileSettings(_Powder):
    """Field profile. The sweep is in ``task details`` (:class:`FieldProfileDetails`);
    a field sweep needs ``Gyrotron``, a frequency sweep needs ``Magnet``.

    Schema v1 put the sweep at the top level. That form, and the keyword arguments
    ``fields=``, ``field_range=``, ``emrs=``, ``emr_range=``, are moved into task details.
    """

    model_config = ConfigDict(json_schema_extra={
        **_POWDER_ORIENTATIONS,
        "if": {"properties": {"task details": {
            "anyOf": [{"required": [name]} for name in _FIELD_SWEEPS],
        }}},
        "then": {"required": ["Gyrotron"]},
        "else": {"required": ["Magnet"]},
    })

    task: Literal["FieldProfile"]
    task_details: FieldProfileDetails = Field(alias="task details")

    @model_validator(mode="before")
    @classmethod
    def _sweep_into_details(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        top = {k: v for k, v in data.items() if k in _SWEEP_KEYS}
        if not top:
            return data
        if "task details" in data or "task_details" in data:
            raise ValueError(
                f"FieldProfile sweep {sorted(top)} belongs in 'task details', not next to it")
        data = {k: v for k, v in data.items() if k not in top}
        data["task details"] = {_SWEEP_KEYS[k]: v for k, v in top.items()}
        return data

    @model_validator(mode="after")
    def _hardware_for_sweep(self) -> FieldProfileSettings:
        self._require("gyrotron" if self.task_details.sweeps_field else "magnet")
        return self

    def sweep_values(self) -> list[float]:
        return self.task_details.sweep_values()


class Scan1dSettings(_Powder):
    task: Literal["scan1d"]
    magnet: Magnet = Field(alias="Magnet")
    gyrotron: Gyrotron = Field(alias="Gyrotron")
    task_details: Scan1dDetails = Field(alias="task details")


class Scan2dSettings(_Powder):
    task: Literal["scan2d"]
    magnet: Magnet = Field(alias="Magnet")
    gyrotron: Gyrotron = Field(alias="Gyrotron")
    task_details: Scan2dDetails = Field(alias="task details")


TASKS = ("EigenValues", "Intensity", "BuildUp", "PowderIntensity", "PowderBuildUp",
         "PowderBuildUpEnhancement", "FieldProfile", "scan1d", "scan2d")
_TASK_ALIASES = {"Scan1d": "scan1d", "Scan2d": "scan2d"}


def _normalize_task(data: Any) -> Any:
    if isinstance(data, dict) and isinstance(data.get("task"), str):
        task = _TASK_ALIASES.get(data["task"], data["task"])
        if task not in TASKS:
            raise ValueError(f"unknown task {data['task']!r}; expected one of {list(TASKS)}")
        data = {**data, "task": task}
    return data


Settings = Annotated[
    EigenValuesSettings | IntensitySettings | BuildUpSettings | PowderIntensitySettings
    | PowderBuildUpSettings | PowderBuildUpEnhancementSettings | FieldProfileSettings
    | Scan1dSettings | Scan2dSettings,
    Field(discriminator="task"),
    BeforeValidator(_normalize_task),
]


SETTINGS_ADAPTER: TypeAdapter[Any] = TypeAdapter(Settings, config=ConfigDict(title="Settings"))


def load_settings(path: str | PathLike[str]) -> Settings:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if "settings" in data and "task" not in data:
        data = data["settings"]
    return SETTINGS_ADAPTER.validate_python(data)
