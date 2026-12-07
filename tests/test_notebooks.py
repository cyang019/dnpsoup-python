"""The notebooks in notebooks/ run from top to bottom against the engine.

Skipped without the notebook extras (nbclient, ipykernel, matplotlib) or an engine.
"""

from pathlib import Path

import pytest

import dnpsoup

from .conftest import REPO

nbformat = pytest.importorskip("nbformat")
nbclient = pytest.importorskip("nbclient")
pytest.importorskip("matplotlib")

NOTEBOOKS = sorted((REPO / "notebooks").glob("*.ipynb"))


def _engine_available() -> bool:
    try:
        dnpsoup.find_executable()
    except dnpsoup.DnpsoupNotFound:
        return False
    return True


@pytest.mark.skipif(not _engine_available(), reason="no dnpsoup_exec")
@pytest.mark.parametrize("path", NOTEBOOKS, ids=[p.stem for p in NOTEBOOKS])
def test_notebook_runs(path: Path):
    notebook = nbformat.read(path, as_version=4)
    client = nbclient.NotebookClient(notebook, timeout=900, kernel_name="python3",
                                     resources={"metadata": {"path": str(path.parent)}})
    client.execute()  # raises CellExecutionError, with the failing cell, on any error


def test_there_are_notebooks():
    assert {p.name for p in NOTEBOOKS} >= {"01_quick_start.ipynb",
                                          "02_reproduce_bdpa_overhauser.ipynb"}
