"""The complete simulator input: ``{"spinsys": ..., "pulseseq": ..., "settings": ...}``."""

from __future__ import annotations

import json
from os import PathLike
from typing import Any

from pydantic import model_validator

from ._base import Model, spin_kind
from .pulseseq import PulseSequence
from .settings import Scan1dSettings, Scan2dSettings, ScanType, Settings, scan_kind
from .spinsys import SpinSystem


class DnpsoupInput(Model):
    # Re-check parts passed in as objects: builders may have changed them unvalidated.
    model_config = {**Model.model_config, "revalidate_instances": "always"}

    spinsys: SpinSystem
    pulseseq: PulseSequence
    settings: Settings

    @model_validator(mode="before")
    @classmethod
    def _unwrap(cls, data: Any) -> Any:
        # Some files nest a whole spin-system file under "spinsys" (C++ accepts it).
        if isinstance(data, dict):
            data = dict(data)
            ss = data.get("spinsys")
            if isinstance(ss, dict) and "spinsys" in ss and "spins" not in ss:
                data["spinsys"] = ss["spinsys"]
            ps = data.get("pulseseq")
            if isinstance(ps, dict) and "pulse_sequence" in ps:
                data["pulseseq"] = ps["pulse_sequence"]
        return data

    @model_validator(mode="after")
    def _cross_references(self) -> DnpsoupInput:
        errors: list[str] = []
        present = self.spinsys.spin_types()
        s = self.settings
        if spin_kind(s.acq) not in present:
            errors.append(f"settings.acq {s.acq!r} is not a spin type in spinsys")
        for name, comp in self.pulseseq.components.items():
            for t in comp:
                if spin_kind(t) not in present:
                    errors.append(
                        f"pulseseq component {name!r} drives {t!r}, which is not in spinsys"
                    )
        details = getattr(s, "task_details", None)
        axes = []
        if isinstance(s, Scan1dSettings):
            axes = [(details.type, details.name, details.spin, "")]
        elif isinstance(s, Scan2dSettings):
            axes = [(details.type1, details.name1, details.spin1, "1"),
                    (details.type2, details.name2, details.spin2, "2")]
        for type_, name, spin, n in axes:
            label = f"task details.name{n}"
            if scan_kind(type_) is ScanType.EmrLength:
                if name not in self.pulseseq.sections:
                    errors.append(f"{label} {name!r} is not a pulseseq section")
            elif name not in self.pulseseq.components:
                errors.append(f"{label} {name!r} is not a pulseseq component")
            elif spin_kind(spin) not in {spin_kind(c) for c in self.pulseseq.components[name]}:
                errors.append(f"task details.spin{n} {spin!r} is not a channel of {name!r}")
        if errors:
            raise ValueError("; ".join(errors))
        return self

    def lint(self) -> list[str]:
        """Physically suspicious but legal choices. Empty list = nothing to flag."""
        notes: list[str] = []
        driven = self.pulseseq.channel_types()
        irradiated = {spin_kind(t) for t in self.spinsys.irradiation}
        for t in sorted(driven - irradiated, key=lambda t: t.value):
            notes.append(
                f"pulseseq drives {t.value!r} but spinsys.irradiation does not list it;"
                " the engine may ignore that radiation"
            )
        for sid, spin in self.spinsys.spins.items():
            t1, t2 = spin.relaxation_t1, spin.relaxation_t2
            if t1 is not None and t2 is not None and t2 > 2 * t1:
                notes.append(f"spin {sid}: T2 ({t2:g} s) > 2*T1 ({t1:g} s) is unphysical")
        if not self.spinsys.interactions:
            notes.append("spinsys has no interactions")
        return notes

    # ----------------------------------------------------------------------- I/O

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DnpsoupInput:
        return cls.model_validate(data)

    @classmethod
    def load(cls, path: str | PathLike[str]) -> DnpsoupInput:
        with open(path, encoding="utf-8") as f:
            return cls.model_validate(json.load(f))
