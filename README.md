# dnpsoup-python

Python SDK for [DNPSOUP](https://github.com/cyang019/dnpsoup), the dynamic nuclear
polarization simulator. It provides:

- **Typed, validated models** for the simulator input: spin system, pulse sequence and
  settings. Mistakes are caught before a simulation runs: a hyperfine coupling to a
  spin that doesn't exist, a section nobody defined, a scan of a missing channel, a
  misspelled key.
- **The JSON Schema** in [`schema/`](schema/), shared with the C++ engine and the GUI,
  plus the list of rules JSON Schema can't express.
- **A runner** for `dnpsoup_exec` and a reader for its `.result` files.

## Install

```bash
pip install -e ".[dev]"
```

To run simulations, point the SDK at the engine. Set `DNPSOUP_EXEC` or put
`dnpsoup_exec` on `PATH`:

```bash
export DNPSOUP_EXEC=/path/to/dnpsoup/build/dnpsoup_cli/dnpsoup_exec
```

## Quick start

```python
import dnpsoup as ds
from dnpsoup.units import GHz, MHz, ns

# Spin system: one electron, one proton 4 Å away
ss = ds.SpinSystem()
e = ss.add_spin("e", (0, 0, 0), t1=1e-3, t2=1e-6)
h = ss.add_spin("H", (0, 0, 4.0), t1=1.0, t2=1e-3)
ss.add_shielding(e, g=(2.0023, 2.0023, 2.0023)).add_csa(h, ppm=(0, 0, 0))
ss.add_hyperfine(e, h).irradiate("e")

# Continuous-wave microwave irradiation
seq = ds.PulseSequence.new(increment=1 * ns)
seq.add_component("mw", e=ds.Channel(frequency=0.85 * MHz, phase=0))
seq.add_section("cw", ds.PulseSection(type="Pulse", size=1000, names=["mw"]))
seq.set_sequence("cw")

# Field profile, powder-averaged
settings = ds.FieldProfileSettings(
    task="FieldProfile", acq="H",
    gyrotron=ds.Gyrotron(em_frequency=263 * GHz), probe=ds.Probe(temperature=100),
    euler_scheme=ds.EulerScheme(zcw=2),
    task_details=ds.FieldProfileDetails(field_range=ds.Range(begin=9.36, end=9.42, step=0.002)),
)

sim = ds.DnpsoupInput(spinsys=ss, pulseseq=seq, settings=settings)
sim.save("se.json")            # always validated, always canonical
run = ds.run(sim)              # or ds.run_many([...]) for sweeps
field, intensity = run.result["x"], run.result["intensity"]
```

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

```bash
dnpsoup validate inputs/*.json --lint   # check files; non-zero exit on failure
dnpsoup normalize old.json -o new.json  # rewrite so it passes the schema (spellings kept)
dnpsoup schema schema/                  # regenerate the JSON Schema files
dnpsoup run input.json                  # validate, run dnpsoup_exec, report result path
```

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check src tests
```

The tests load the examples in a sibling `../dnpsoup` checkout or `$DNPSOUP_SRC`.
Set `DNPSOUP_EXEC` to test with a particular simulator binary. CI builds a pinned
simulator revision and runs SDK-generated Intensity, BuildUp, FieldProfile, and
scan1d inputs through it. After changing a model, run `dnpsoup schema schema/`
and commit the regenerated files.

## License

BSD-3-Clause
