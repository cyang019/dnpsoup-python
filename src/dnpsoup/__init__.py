"""Typed models, JSON Schema and runner for DNPSOUP simulation inputs."""

from ._base import Euler, Range, SpinType
from .examples import Example, examples, get_example, load_example
from .input import DnpsoupInput
from .pulseseq import (
    Channel,
    ChirpSection,
    DelaySection,
    Phase0,
    PulseSection,
    PulseSequence,
    SectionGroup,
)
from .results import Result, load_result, parse_result
from .runner import DnpsoupNotFound, DnpsoupRunError, Run, find_executable, run, run_many
from .schema import SCHEMA_VERSION, json_schema, write_schemas
from .settings import (
    BuildUpDetails,
    BuildUpSettings,
    EigenValuesSettings,
    EulerScheme,
    FieldProfileDetails,
    FieldProfileSettings,
    Gyrotron,
    IntensitySettings,
    Magnet,
    PowderBuildUpEnhancementSettings,
    PowderBuildUpSettings,
    PowderIntensitySettings,
    Probe,
    Scan1dDetails,
    Scan1dSettings,
    Scan2dDetails,
    Scan2dSettings,
    ScanType,
    Settings,
    load_settings,
)
from .spinsys import Spin, SpinSystem

__version__ = "0.4.1"

load = DnpsoupInput.load

__all__ = [name for name in dir() if not name.startswith("_")]
