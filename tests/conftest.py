import json
import os
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).parent.parent
# A checkout of github.com/cyang019/dnpsoup next to this repo, or set DNPSOUP_SRC.
DNPSOUP_SRC = Path(os.environ.get("DNPSOUP_SRC", REPO.parent / "dnpsoup"))


@pytest.fixture
def fixture_json():
    def read(name: str) -> dict:
        return json.loads((FIXTURES / name).read_text())

    return read


@pytest.fixture
def scan1d_input(fixture_json) -> dict:
    return fixture_json("input_scan1d.json")
