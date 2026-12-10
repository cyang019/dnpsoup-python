import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import jsonschema
import numpy as np
import pytest

import dnpsoup
from dnpsoup import (
    BuildUpSettings,
    Channel,
    DelaySection,
    DnpsoupInput,
    Euler,
    EulerScheme,
    FieldProfileSettings,
    Gyrotron,
    IntensitySettings,
    Magnet,
    Probe,
    PulseSection,
    PulseSequence,
    Range,
    SectionGroup,
    SpinSystem,
)
from dnpsoup.cli import main as cli_main
from dnpsoup.units import GHz, MHz, deg, ns

from .conftest import DNPSOUP_SRC, FIXTURES, REPO


def build_solid_effect() -> DnpsoupInput:
    ss = SpinSystem(euler=Euler.from_degrees(beta=30))
    e = ss.add_spin("e", (0, 0, 0), t1=1e-3, t2=1e-6)
    h = ss.add_spin("H1", (0, 0, 4.0), t1=1.0, t2=1e-3)
    ss.add_shielding(e, g=(2.0023, 2.0023, 2.0023)).add_csa(h, ppm=(0, 0, 0))
    ss.add_hyperfine(e, h).irradiate("e")

    seq = PulseSequence.new(increment=1 * ns)
    seq.add_component("mw", e=Channel(frequency=0.85 * MHz, phase=0))
    seq.add_section("cw", PulseSection(type="Pulse", size=1000, names=["mw"]))
    seq.set_sequence("cw")

    settings = FieldProfileSettings(
        task="FieldProfile", acq="H",
        gyrotron=Gyrotron(em_frequency=263 * GHz), probe=Probe(temperature=100),
        euler_scheme=EulerScheme(zcw=2), field_range=Range(begin=9.38, end=9.40, step=0.005),
    )
    return DnpsoupInput(spinsys=ss, pulseseq=seq, settings=settings)


def test_builders_produce_valid_canonical_input(tmp_path):
    sim = build_solid_effect()
    path = tmp_path / "se.json"
    sim.save(path)
    raw = json.loads(path.read_text())
    assert raw["spinsys"]["spins"]["1"]["type"] == "H1"  # kept as written
    assert raw["settings"]["field range"] == {"begin": 9.38, "end": 9.40, "step": 0.005}
    assert raw["spinsys"]["euler"]["beta"] == pytest.approx(30 * deg)
    jsonschema.validate(raw, dnpsoup.json_schema())
    assert DnpsoupInput.load(path).to_dict() == raw


def test_incomplete_sequence_rejected_when_used():
    seq = PulseSequence.new().set_sequence("ghost")
    with pytest.raises(ValueError, match="ghost"):
        seq.validated()


def test_save_refuses_invalid_build(tmp_path):
    sim = build_solid_effect()
    sim.pulseseq.sequence = ["cw", "missing"]
    with pytest.raises(ValueError, match="missing"):
        sim.save(tmp_path / "bad.json")
    assert not (tmp_path / "bad.json").exists()


def test_pulse_sequence_duration_and_nesting():
    seq = PulseSequence.new(increment=1 * ns).set_sequence("loop")
    seq.add_component("x", e={"frequency": 1e6, "phase": 0})
    seq.add_section("p", PulseSection(type="Pulse", size=16, names=["x"]))
    seq.add_section("d", DelaySection(type="Delay", size=84))
    seq.add_section("loop", SectionGroup(type="Section", size=10, names=["p", "d"]))
    assert seq.validated().duration() == pytest.approx(1000 * ns)


def test_range_values_match_engine_loop():
    assert len(Range(begin=0, end=1, step=0.25).values()) == 5
    # An end on the step grid is kept, however the steps round.
    assert Range(begin=9.385, end=9.395, step=0.005).values() == [9.385, 9.39, 9.395]
    assert len(Range(begin=9.74e9, end=9.8e9, step=5e5).values()) == 121
    assert Range(begin=9.74e9, end=9.8e9, step=5e5).values()[-1] == 9.8e9
    assert Range(begin=9.37, end=9.421, step=0.00125).values()[-1] == pytest.approx(9.42)
    assert len(Range(begin=0, end=1, step=0).values()) == 100
    assert Range(begin=263e9, end=263e9, step=0).values() == [263e9]
    assert Range(begin=0, end=3, step=0).scan_values() == [0, 1, 2]
    assert Range(begin=2**64 - 2, end=2**64 - 1, step=0).scan_values(integer=True) == [
        2**64 - 2
    ]
    with pytest.raises(ValueError, match="too small to advance"):
        Range(begin=263e9, end=263e9 + 1, step=1e-6).values()


def test_partial_files_load():
    assert len(SpinSystem.load(FIXTURES / "spinsys_totapol.json").spins) == 3
    seq = PulseSequence.load(FIXTURES / "pulseseq_chirp.json")
    assert any(s.type == "Chirp" for s in seq.sections.values())


# ------------------------------------------------------------------------ schema


def test_committed_schema_is_current(tmp_path):
    for path in dnpsoup.write_schemas(tmp_path):
        committed = REPO / "schema" / path.name
        assert committed.exists(), f"missing {committed}; run `dnpsoup schema`"
        assert json.loads(committed.read_text()) == json.loads(path.read_text()), (
            f"{committed.name} is out of date; run `dnpsoup schema`"
        )


@pytest.mark.parametrize("part", ["dnpsoup-input", "spinsys", "pulseseq", "settings"])
def test_schema_is_valid_2020_12(part):
    jsonschema.Draft202012Validator.check_schema(dnpsoup.json_schema(part))


def test_schema_allows_null_only_for_channel_offset():
    text = json.dumps(dnpsoup.json_schema()["$defs"])
    assert text.count('"null"') == 1
    assert '"null"' in json.dumps(dnpsoup.json_schema()["$defs"]["Channel"])


# ----------------------------------------------------------------------- results


def test_parse_field_profile():
    r = dnpsoup.load_result(FIXTURES / "field_profile.result")
    assert r.task == "FieldProfile"
    assert r.data.shape[1] == 2 and r["x"][0] == pytest.approx(9.39)


@pytest.mark.parametrize("text", ["# PowderIntensity:\n0.5", "# Intensity:\n0.5\n"])
def test_parse_scalar(text):
    assert dnpsoup.parse_result(text).value == 0.5


def test_parse_buildup_uses_header_columns():
    r = dnpsoup.parse_result("# PowderBuildUp:\n# time,intensity\n0,1\n1,2\n")
    assert r.columns == ("time", "intensity")
    np.testing.assert_allclose(r["intensity"], [1, 2])


def test_empty_scan_has_columns():
    result = dnpsoup.parse_result("# scan1d:\n")
    assert result.data.shape == (0, 2)
    assert result["value"].size == 0


# ------------------------------------------------------------------------ runner


def _fake_exec(tmp_path: Path, body: str) -> Path:
    script = f"import sys, json\n{body}\n"
    if os.name == "nt":
        # Windows runs no #! scripts: a .cmd launcher hands the arguments to Python
        (tmp_path / "fake_dnpsoup_exec.py").write_text(script)
        exe = tmp_path / "fake_dnpsoup_exec.cmd"
        exe.write_text(f'@"{sys.executable}" "%~dp0fake_dnpsoup_exec.py" %*\n'
                       "@exit /b %errorlevel%\n")
        return exe
    exe = tmp_path / "fake_dnpsoup_exec"
    exe.write_text(f"#!{sys.executable}\n{script}")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


def test_run_with_fake_engine(tmp_path):
    exe = _fake_exec(tmp_path, (
        "inp = json.load(open(sys.argv[1]))\n"
        "assert inp['settings']['task'] == 'FieldProfile'\n"
        "open(sys.argv[2], 'w').write('# Field Profile:\\n9.38,0.1\\n9.39,0.2\\n')\n"
        "print('done')"
    ))
    run = dnpsoup.run(build_solid_effect(), executable=exe, workdir=tmp_path / "w")
    assert run.result.task == "FieldProfile" and run.result.data.shape == (2, 2)
    assert (tmp_path / "w" / "input.json").exists() and "done" in run.log


def test_run_prints_engine_output_live(tmp_path, capsys):
    exe = _fake_exec(tmp_path, (
        "print('[FieldProfile] 2 crystallite calculation(s)', flush=True)\n"
        "print('50.0% | elapsed 0:00:01', flush=True)\n"
        "open(sys.argv[2], 'w').write('# Field Profile:\\n9.38,0.1\\n')"
    ))
    run = dnpsoup.run(build_solid_effect(), executable=exe)
    out = capsys.readouterr().out
    assert "[FieldProfile] 2 crystallite calculation(s)\n50.0% | elapsed 0:00:01\n" in out
    assert "50.0%" in run.log and "50.0%" in (run.workdir / "dnpsoup.log").read_text()

    run = dnpsoup.run(build_solid_effect(), executable=exe, quiet=True)
    assert capsys.readouterr().out == ""
    assert "50.0%" in run.log


def test_run_many_tags_each_line_with_its_run(tmp_path, capsys):
    exe = _fake_exec(tmp_path, (
        "print('status', flush=True)\n"
        "open(sys.argv[2], 'w').write('# Field Profile:\\n9.38,0.1\\n')"
    ))
    runs = dnpsoup.run_many([build_solid_effect()] * 3, executable=exe, max_workers=3)
    assert len(runs) == 3
    lines = capsys.readouterr().out.splitlines()
    assert sorted(lines) == ["[run 0] status", "[run 1] status", "[run 2] status"]

    dnpsoup.run_many([build_solid_effect()] * 2, executable=exe, quiet=True)
    assert capsys.readouterr().out == ""


def test_run_timeout_stops_the_engine_and_keeps_its_output(tmp_path):
    exe = _fake_exec(tmp_path, "import time\nprint('started', flush=True)\ntime.sleep(20)")
    with pytest.raises(subprocess.TimeoutExpired) as err:
        dnpsoup.run(build_solid_effect(), executable=exe, workdir=tmp_path / "w",
                    timeout=2, quiet=True)
    assert "started" in err.value.output
    assert "started" in (tmp_path / "w" / "dnpsoup.log").read_text()


def test_run_failure_reports_log(tmp_path):
    exe = _fake_exec(tmp_path, "print('boom: bad input'); sys.exit(3)")
    with pytest.raises(dnpsoup.DnpsoupRunError, match="boom"):
        dnpsoup.run(build_solid_effect(), executable=exe)


def test_run_relative_paths_and_stale_result(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    exe = _fake_exec(tmp_path, (
        "assert json.load(open(sys.argv[1]))['settings']['task'] == 'FieldProfile'\n"
        "open(sys.argv[2], 'w').write('# Field Profile:\\n9.38,0.1\\n')"
    ))
    sim = build_solid_effect()
    result = dnpsoup.run(sim, executable=exe.name, workdir="runs/first")
    assert result.workdir == tmp_path / "runs/first"
    result_file = result.workdir / "simulation.result"
    previous = result_file.read_text()
    _fake_exec(tmp_path, "print('no new output')")
    with pytest.raises(dnpsoup.DnpsoupRunError, match="wrote no result"):
        dnpsoup.run(sim, executable=exe.name, workdir="runs/first")
    assert result_file.read_text() == previous


def test_missing_executable(monkeypatch, tmp_path):
    monkeypatch.delenv("DNPSOUP_EXEC", raising=False)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr("dnpsoup.runner.BUNDLED_EXEC", tmp_path / "none" / "dnpsoup_exec")
    with pytest.raises(dnpsoup.DnpsoupNotFound):
        dnpsoup.find_executable()


def test_bundled_executable_comes_after_the_environment(monkeypatch, tmp_path):
    bundled = tmp_path / "_engine" / "dnpsoup_exec"
    bundled.parent.mkdir()
    bundled.write_text("#!/bin/sh\n")
    bundled.chmod(0o644)  # as an installer that drops the executable bit leaves it
    monkeypatch.setattr("dnpsoup.runner.BUNDLED_EXEC", bundled)
    monkeypatch.delenv("DNPSOUP_EXEC", raising=False)
    assert dnpsoup.find_executable() == bundled.resolve()
    assert os.access(bundled, os.X_OK)

    override = tmp_path / "custom_exec"
    override.write_text("#!/bin/sh\n")
    override.chmod(0o755)
    monkeypatch.setenv("DNPSOUP_EXEC", str(override))
    assert dnpsoup.find_executable() == override.resolve()


# $DNPSOUP_EXEC, else the engine bundled in an installed platform wheel, else a local build.
REAL_EXEC = str(os.environ.get("DNPSOUP_EXEC") or dnpsoup.runner.bundled_executable()
                or DNPSOUP_SRC / "build/dnpsoup_cli/dnpsoup_exec")


@pytest.mark.skipif(not os.access(REAL_EXEC, os.X_OK), reason="dnpsoup_exec not built")
def test_real_engine_accepts_canonical_output(tmp_path):
    """The engine must run what the SDK writes (canonical form, not the legacy one)."""
    sim = build_solid_effect()
    sim.settings.field_range = Range(begin=9.385, end=9.395, step=0.005)
    run = dnpsoup.run(sim, executable=REAL_EXEC, workdir=tmp_path, timeout=300)
    assert run.result.task == "FieldProfile"
    expected = sim.settings.sweep_values()
    assert run.result.data.shape == (len(expected), 2)
    np.testing.assert_allclose(run.result["x"], expected)
    assert np.all(np.isfinite(run.result.data))


@pytest.mark.skipif(not os.access(REAL_EXEC, os.X_OK), reason="dnpsoup_exec not built")
def test_real_engine_intensity_without_pulses(tmp_path):
    sim = build_solid_effect()
    sim.pulseseq = PulseSequence.from_dict({})
    sim.settings = IntensitySettings(
        task="Intensity", acq="H", magnet=Magnet(b0=9.34),
        gyrotron=Gyrotron(em_frequency=263 * GHz), probe=Probe(),
    )
    result = dnpsoup.run(sim, executable=REAL_EXEC, workdir=tmp_path, timeout=30).result
    assert result.task == "Intensity" and np.isfinite(result.value)


@pytest.mark.skipif(not os.access(REAL_EXEC, os.X_OK), reason="dnpsoup_exec not built")
def test_real_engine_buildup(tmp_path):
    sim = build_solid_effect()
    sim.pulseseq.sections["cw"].size = 8
    sim.settings = BuildUpSettings(
        task="BuildUp", acq="H", magnet=Magnet(b0=9.34),
        gyrotron=Gyrotron(em_frequency=263 * GHz), probe=Probe(mas_increment=1 * ns),
    )
    result = dnpsoup.run(sim, executable=REAL_EXEC, workdir=tmp_path, timeout=30).result
    assert len(result["time"]) == 9
    assert result["time"][-1] == pytest.approx(8 * ns)


@pytest.mark.skipif(not os.access(REAL_EXEC, os.X_OK), reason="dnpsoup_exec not built")
def test_real_engine_scan_matches_preview(tmp_path):
    sim = build_solid_effect()
    sim.pulseseq.sections["cw"].size = 8
    sim.settings = dnpsoup.Scan1dSettings(
        task="scan1d", acq="H", magnet=Magnet(b0=9.34),
        gyrotron=Gyrotron(em_frequency=263 * GHz), probe=Probe(), eulers=[Euler()],
        task_details=dnpsoup.Scan1dDetails(
            type="GammaB1", name="mw", spin="e", range=Range(begin=0, end=3, step=0),
        ),
    )
    result = dnpsoup.run(sim, executable=REAL_EXEC, workdir=tmp_path, timeout=30).result
    np.testing.assert_array_equal(result["value"], sim.settings.task_details.sweep_values())


# --------------------------------------------------------------------------- cli


def test_cli_validate_and_normalize(tmp_path, capsys):
    assert cli_main(["validate", str(FIXTURES / "input_scan1d.json")]) == 0
    assert cli_main(["validate", str(FIXTURES / "input_scalar_typo.json")]) == 1
    assert "did you mean 'scalar'" in capsys.readouterr().out
    out = tmp_path / "n.json"
    assert cli_main(["normalize", str(FIXTURES / "input_scan1d.json"), "-o", str(out)]) == 0
    jsonschema.validate(json.loads(out.read_text()), dnpsoup.json_schema())
