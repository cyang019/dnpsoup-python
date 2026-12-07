"""Every input shipped with the C++ repo must load, round-trip, and match the schema.

Skipped when the dnpsoup checkout is not available (see DNPSOUP_SRC in conftest).
"""

import json

import jsonschema
import pytest

from dnpsoup import DnpsoupInput, PulseSequence, SpinSystem, json_schema, load_settings
from dnpsoup.settings import _SettingsBase

from .conftest import DNPSOUP_SRC

EXAMPLES = DNPSOUP_SRC / "examples"
pytestmark = pytest.mark.skipif(not EXAMPLES.is_dir(), reason=f"no examples at {EXAMPLES}")

def _full_inputs():
    if not EXAMPLES.is_dir():
        return []
    out = []
    for p in sorted(EXAMPLES.rglob("*.json")):
        data = json.loads(p.read_text())
        if {"spinsys", "pulseseq", "settings"} <= data.keys():
            out.append(p)
    return out


FULL = _full_inputs()


def _name(p):
    return p.name


def test_corpus_is_large():
    assert len(FULL) > 1000


def test_all_full_inputs():
    """Each example passes the schema as written and round-trips unchanged."""
    validator = jsonschema.Draft202012Validator(json_schema())
    failures = []
    for p in FULL:
        raw = json.loads(p.read_text())
        try:
            out = DnpsoupInput.load(p).to_dict()
        except ValueError as err:
            failures.append(f"{p.relative_to(EXAMPLES)}: {err}")
            continue
        if out != raw:
            failures.append(f"{p.relative_to(EXAMPLES)}: does not round-trip unchanged")
        errors = [e.message for e in validator.iter_errors(raw)]
        if errors:
            failures.append(f"{p.relative_to(EXAMPLES)}: schema: {errors[:2]}")
    assert not failures, "\n".join(failures[:20])


@pytest.mark.parametrize("path", sorted((EXAMPLES / "spinsys").glob("*.json")), ids=_name)
def test_spinsys_files(path):
    SpinSystem.load(path)


@pytest.mark.parametrize("path", sorted((EXAMPLES / "pulseseq").glob("*.json")), ids=_name)
def test_pulseseq_files(path):
    PulseSequence.load(path)


# Drafts from when the task -> "task details" hierarchy was half built. They are kept as
# they are; the SDK does not accept them until that design is finished.
DRAFT_SETTINGS = {"143MHz94GHz3p35T.json", "14pt7MHz9pt7GHz0p35T.json", "hardware.json"}


@pytest.mark.parametrize("path", sorted((EXAMPLES / "hardware").glob("*.json")), ids=_name)
def test_settings_files(path):
    if path.name in DRAFT_SETTINGS:
        pytest.skip("draft settings file (task details design unfinished)")
    assert isinstance(load_settings(path), _SettingsBase)
