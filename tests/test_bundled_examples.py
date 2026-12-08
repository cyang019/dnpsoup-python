"""The examples bundled in the package load, list, and match their dnpsoup sources."""

import json

import jsonschema
import pytest

import dnpsoup as ds
from dnpsoup.cli import main
from dnpsoup.examples import EXAMPLES

from .conftest import DNPSOUP_SRC

TASKS = {
    "solid_effect": "FieldProfile",
    "overhauser_effect": "FieldProfile",
    "cross_effect": "FieldProfile",
    "novel": "scan1d",
    "off_resonance_novel": "PowderIntensity",
    "integrated_solid_effect": "FieldProfile",
    "top_dnp": "FieldProfile",
}


def test_one_example_per_mechanism():
    assert ds.examples() == list(TASKS)


@pytest.mark.parametrize("name", list(TASKS))
def test_example_loads_and_validates(name):
    sim = ds.load_example(name)
    assert sim.settings.task == TASKS[name]
    assert sim.lint() == []
    jsonschema.validate(json.loads(sim.to_json()), ds.json_schema())


def test_unknown_example_names_the_choices():
    with pytest.raises(KeyError, match="choose from: solid_effect"):
        ds.load_example("nope")


_SWEEPS = ("fields", "field range", "emrs", "emr range")


@pytest.mark.parametrize("name", list(TASKS))
def test_example_uses_the_current_layout(name):
    """A FieldProfile's sweep is in ``task details`` (schema v2), not at the top level."""
    settings = json.loads(EXAMPLES[name].text())["settings"]
    assert not [k for k in _SWEEPS if k in settings]
    if settings["task"] == "FieldProfile":
        assert len([k for k in _SWEEPS if k in settings["task details"]]) == 1


@pytest.mark.parametrize("name", list(TASKS))
def test_example_matches_its_source(name):
    """Each copy is its dnpsoup source, with only a FieldProfile sweep moved into
    ``task details``."""
    source = DNPSOUP_SRC / "examples" / EXAMPLES[name].source
    if not source.is_file():
        pytest.skip(f"no dnpsoup checkout at {DNPSOUP_SRC}")
    expected = json.loads(source.read_text(encoding="utf-8"))
    settings = expected["settings"]
    moved = {k: settings.pop(k) for k in _SWEEPS if k in settings}
    if moved:
        settings["task details"] = moved
    assert json.loads(EXAMPLES[name].text()) == expected


def test_cli_lists_and_writes_examples(tmp_path, capsys):
    assert main(["examples"]) == 0
    listing = capsys.readouterr().out
    assert listing.count("\n") == len(TASKS)
    assert "cross_effect" in listing and "TOP-DNP" in listing

    out = tmp_path / "ce.json"
    assert main(["examples", "cross_effect", "-o", str(out)]) == 0
    assert ds.load(out) == ds.load_example("cross_effect")

    assert main(["examples", "nope"]) == 1
    assert "choose from" in capsys.readouterr().err

