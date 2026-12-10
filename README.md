# dnpsoup-python

Python SDK for [DNPSOUP](https://github.com/cyang019/dnpsoup), the dynamic nuclear
polarization (DNP) simulator. Use it to build, check and run DNPSOUP inputs from Python
or Jupyter and read their results. It provides:

- **Typed, validated models** for the simulator input: spin system, pulse sequence and
  settings. Mistakes are caught before a simulation runs: a hyperfine coupling to a
  spin that doesn't exist, a section nobody defined, a scan of a missing channel, a
  misspelled key.
- **The JSON Schema** in [`schema/`](https://github.com/cyang019/dnpsoup-python/tree/main/schema), shared with the C++ engine and the GUI,
  plus the list of rules JSON Schema can't express.
- **A runner** for the DNPSOUP engine, `dnpsoup_exec`, and a reader for its `.result` files.

To edit inputs in a form instead, use the desktop app
[dnpsoup-gui](https://github.com/cyang019/dnpsoup-gui); it reads and writes the same files.

DNPSOUP site: [cyang019.github.io/dnpsoup](https://cyang019.github.io/dnpsoup/) ·
PyPI: [pypi.org/project/dnpsoup](https://pypi.org/project/dnpsoup/) ·
DOI: [10.1016/j.jmr.2021.107107](https://doi.org/10.1016/j.jmr.2021.107107)

## Install

With Python 3.10 or newer:

```bash
pip install dnpsoup
```

On macOS 12+ (Apple silicon and Intel), Linux x86_64 (glibc 2.28+, e.g. Ubuntu 20.04,
RHEL 8) and 64-bit Windows 10+, the package includes the DNPSOUP engine, so simulations
run right away. Elsewhere it installs without the engine: download or build it from
[dnpsoup](https://github.com/cyang019/dnpsoup), then put `dnpsoup_exec` on `PATH` or set
`DNPSOUP_EXEC` to its path. `DNPSOUP_EXEC` also takes priority over the included engine,
for example to use your own build:

```bash
export DNPSOUP_EXEC=/path/to/dnpsoup/build/dnpsoup_cli/dnpsoup_exec      # macOS, Linux
```

```powershell
$env:DNPSOUP_EXEC = "C:\path\to\dnpsoup_exec.exe"                       # Windows
```

`python -c "import dnpsoup as ds; print(ds.find_executable())"` shows which engine is used.

## Examples

The package includes one example input for each DNP mechanism, from DNPSOUP's
[published examples](https://github.com/cyang019/dnpsoup/tree/main/examples) (the same
ones as the GUI's **Examples** menu). They use the current layout: a field profile's
sweep is in `task details`, so `sim.settings.task_details.field_range` (or `emr_range`)
is where to change it.

| Name | Mechanism | Task |
| --- | --- | --- |
| `solid_effect` | Solid effect: BDPA and one ¹H, 263 GHz, static | field profile |
| `overhauser_effect` | Overhauser effect: BDPA and one ¹H, 263 GHz, static | field profile |
| `cross_effect` | Cross effect: TEKPol electron pair and one ¹H, 263 GHz, 8 kHz MAS | field profile |
| `novel` | NOVEL: electron, two ¹H and bulk ¹H, X-band | scan of γB₁ |
| `off_resonance_novel` | Off-resonance NOVEL: electron and one ¹H, X-band | powder intensity |
| `integrated_solid_effect` | Integrated solid effect: chirped pulses, 94 GHz | microwave frequency profile |
| `top_dnp` | TOP-DNP: electron and two ¹H, X-band pulse train | microwave frequency profile |

```python
import dnpsoup as ds

ds.examples()                          # the names above
sim = ds.load_example("cross_effect")  # a DnpsoupInput, ready to change or run
sim.settings.probe.mas_frequency = 10e3
run = ds.run(sim)
```

From the command line, `dnpsoup examples` lists them and
`dnpsoup examples top_dnp -o top.json` writes one to a file.

## Notebooks

[`notebooks/`](https://github.com/cyang019/dnpsoup-python/tree/main/notebooks) has worked examples, stored with their output:

- [01_quick_start](https://github.com/cyang019/dnpsoup-python/blob/main/notebooks/01_quick_start.ipynb): build an electron–proton system,
  simulate a solid-effect field profile and plot it.
- [02_reproduce_bdpa_overhauser](https://github.com/cyang019/dnpsoup-python/blob/main/notebooks/02_reproduce_bdpa_overhauser.ipynb): load a
  published dnpsoup example, rerun it and compare with its published result.

To run them, install the extras they use, then open them in Jupyter:

```bash
pip install "dnpsoup[notebooks]" jupyterlab
```

## Quick start

The electron g-tensor comes from DNPSOUP’s [BDPA solid-effect field-profile input](https://github.com/cyang019/dnpsoup/blob/main/examples/01_solid_effect_and_overhauser_effect/inputs/BDPA_400MHz_263GHz_fp.json).

```python
import dnpsoup as ds
from dnpsoup.units import GHz, MHz, ns

# Spin system: one electron with an anisotropic g-tensor and a proton 4 Å away
ss = ds.SpinSystem()
e = ss.add_spin("e", (0, 0, 0), t1=1e-3, t2=1e-6)
h = ss.add_spin("H", (0, 0, 4.0), t1=1.0, t2=1e-3)
ss.add_shielding(e, g=(2.00263, 2.00259, 2.00234)).add_csa(h, ppm=(0, 0, 0))
ss.add_hyperfine(e, h).irradiate("e")

# Continuous-wave microwave irradiation for 100 µs
seq = ds.PulseSequence.new(increment=1 * ns)
seq.add_component("mw", e=ds.Channel(frequency=0.85 * MHz, phase=0))
seq.add_section("cw", ds.PulseSection(type="Pulse", size=100_000, names=["mw"]))
seq.set_sequence("cw")

# Field profile, powder-averaged
settings = ds.FieldProfileSettings(
    task="FieldProfile", acq="H",
    gyrotron=ds.Gyrotron(em_frequency=263 * GHz), probe=ds.Probe(temperature=100),
    euler_scheme=ds.EulerScheme(zcw=2),
    task_details=ds.FieldProfileDetails(field_range=ds.Range(begin=9.36, end=9.41, step=0.0005)),
)

sim = ds.DnpsoupInput(spinsys=ss, pulseseq=seq, settings=settings)
sim.save("se.json")            # always validated, always canonical
run = ds.run(sim)              # or ds.run_many([...]) for sweeps
field, intensity = run.result["x"], run.result["intensity"]
```

While it runs, the engine's output prints as it arrives, in a terminal or a Jupyter
cell: which task and how many points, then a status line with the percentage done,
elapsed time and estimated time left. Field profiles also print each finished point.
`ds.run_many` tags each line with its run number (`[run 3] ...`). Pass `quiet=True` to
either for a silent run; the output is kept in `run.log` and in `dnpsoup.log` in the run
folder either way. Set `DNPSOUP_PROGRESS_INTERVAL` (seconds, default 10) to change
how often the status line prints.

Existing files load the same way, including ones from the GUI:

```python
sim = ds.load("input.json")
sim.settings.probe.mas_frequency = 8e3
sim.lint()                     # physics warnings, e.g. a driven spin not in irradiation
```

Builders and attribute assignment do not validate step by step, so you can assemble
objects in any order. Validation runs on `load`, when building `DnpsoupInput`, and in
`validated()`, `to_json()` and `save()`. An invalid input is never written.

## Command line

The package also installs a `dnpsoup` command:

```bash
dnpsoup validate inputs/*.json --lint   # check files; exits non-zero if any has a problem
dnpsoup run input.json                  # check, run the engine (--quiet hides its output)
dnpsoup normalize old.json -o new.json  # rewrite an older file so it passes the schema
dnpsoup examples                        # list the bundled examples; add a name to write one
```

`normalize` is for files written before the schema existed, for example by an older GUI.
It keeps their spellings (such as `H1` for a proton) and drops what the schema no
longer allows. `dnpsoup <command> --help` lists the options.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check src tests
```

The tests load the examples in a sibling `../dnpsoup` checkout or `$DNPSOUP_SRC`.
Set `DNPSOUP_EXEC` to test with a particular engine build. CI builds a pinned engine
revision and runs SDK-generated Intensity, BuildUp, FieldProfile and scan1d inputs
through it.

The SDK's models are the source of the JSON Schema. After changing a model, regenerate
the schema and commit it; then copy `schema/` to dnpsoup and dnpsoup-gui, which check
that their copies match:

```bash
dnpsoup schema schema/
```

### Releasing

1. Set `version` in `pyproject.toml` and `__version__` in `src/dnpsoup/__init__.py`.
2. To include a newer engine, update `[tool.dnpsoup.engine]` in `pyproject.toml`: the
   dnpsoup release version, and the checksums that `python scripts/fetch_engine.py --sums`
   prints.
3. Merge to `main`, then tag:

   ```bash
   git fetch origin
   git tag -a v<version> -m "dnpsoup <version>" origin/main
   git push origin v<version>
   ```

The `release` workflow builds the sdist, a pure-Python wheel and a wheel with the engine
for each platform. It tests each wheel on its platform, then publishes them all to PyPI
with Trusted Publishing (environment `pypi`). Running the workflow by hand publishes to
TestPyPI (environment `testpypi`) instead. If a test job is cancelled for lack of a
macOS runner, use **Re-run failed jobs**.

## License

BSD-3-Clause
