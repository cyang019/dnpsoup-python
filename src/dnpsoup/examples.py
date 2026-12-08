"""Example inputs that ship with the package: one per DNP mechanism.

Each file is a copy of an input in DNPSOUP's published examples
(https://github.com/cyang019/dnpsoup/tree/main/examples), where ``source`` is its path,
with a FieldProfile's sweep moved into ``task details`` (the schema v2 layout).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from importlib.resources import files
from typing import TYPE_CHECKING

from .input import DnpsoupInput

if TYPE_CHECKING:
    if sys.version_info >= (3, 11):
        from importlib.resources.abc import Traversable
    else:
        from importlib.abc import Traversable


@dataclass(frozen=True)
class Example:
    name: str
    title: str
    description: str
    source: str

    @property
    def file(self) -> Traversable:
        """The bundled JSON file."""
        return files(__package__).joinpath("example_inputs", self.source.rsplit("/", 1)[-1])

    def text(self) -> str:
        return self.file.read_text(encoding="utf-8")

    def load(self) -> DnpsoupInput:
        return DnpsoupInput.model_validate_json(self.text())


EXAMPLES: dict[str, Example] = {e.name: e for e in [
    Example(
        "solid_effect", "Solid effect",
        "BDPA and one 1H, 263 GHz / 9.4 T, static: field profile",
        "01_solid_effect_and_overhauser_effect/inputs/BDPA_400MHz_263GHz_fp.json",
    ),
    Example(
        "overhauser_effect", "Overhauser effect",
        "BDPA and one 1H with zero- and double-quantum cross-relaxation, 263 GHz, static:"
        " field profile",
        "01_solid_effect_and_overhauser_effect/inputs/BDPA_Overhauser_400MHz_263GHz_fp.json",
    ),
    Example(
        "cross_effect", "Cross effect",
        "TEKPol electron pair and one 1H, 263 GHz, 8 kHz MAS: field profile",
        "02_cross_effect/inputs/TEKPol_eeH_xn2p6y0z0_0p35MHz_3s_inc40ns_ZCW34_g12_fp.json",
    ),
    Example(
        "novel", "NOVEL",
        "Electron, two 1H and bulk 1H, X-band (9.8 GHz): scan of the microwave field gamma-B1",
        "03_novel/inputs/xband_param83_flip16_mix500_d100k_loop200_scan_gB1_inc1.json",
    ),
    Example(
        "off_resonance_novel", "Off-resonance NOVEL",
        "Electron and one 1H, X-band (9.785 GHz): powder intensity at one field",
        "04_off_resonance_novel/inputs/fp_files/eH_offresNOVEL_fp_000.json",
    ),
    Example(
        "integrated_solid_effect", "Integrated solid effect",
        "Electron and one 1H, chirped 94 GHz pulses at 3.35 T: microwave frequency profile",
        "05_ise_sse/inputs/t1e6ms_t2e5us_t2n500us_loop1k_chirp_300MHz_zcw144_em_fp_step0p01.json",
    ),
    Example(
        "top_dnp", "TOP-DNP",
        "Electron and two 1H, X-band pulse train: microwave frequency profile",
        "06_top_dnp/inputs/top_dnp_p41_zcw55_g10.json",
    ),
]}


def examples() -> list[str]:
    """Names of the bundled examples, for :func:`load_example`."""
    return list(EXAMPLES)


def get_example(name: str) -> Example:
    try:
        return EXAMPLES[name]
    except KeyError:
        raise KeyError(f"no example {name!r}; choose from: {', '.join(EXAMPLES)}") from None


def load_example(name: str) -> DnpsoupInput:
    """Load a bundled example, e.g. ``load_example("cross_effect")``."""
    return get_example(name).load()
