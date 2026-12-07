# DNPSOUP input schema (v2)

These files are the contract for DNPSOUP input JSON, shared by the C++ engine
([dnpsoup](https://github.com/cyang019/dnpsoup)), the GUI
([dnpsoup_gui](https://github.com/cyang019/dnpsoup_gui)) and this SDK.

| File | Describes |
| --- | --- |
| `dnpsoup-input.schema.json` | A complete input: `{"spinsys", "pulseseq", "settings"}` |
| `spinsys.schema.json` | A spin-system file on its own |
| `pulseseq.schema.json` | A pulse-sequence file on its own |
| `settings.schema.json` | A settings file on its own |

All are JSON Schema draft 2020-12. They are **generated** from the Python models in
`src/dnpsoup/` with `dnpsoup schema`; do not edit them by hand. CI fails if they are
out of date.

## Spellings

The schema accepts every spelling the engine reads. They are domain terms, not legacy
forms: `H1` and `H` are both names for a proton. Files keep the spelling they were
written with; the SDK reads and writes them unchanged. What the schema rejects is what
the engine would ignore: unknown keys, and the same setting given twice in two
spellings (`t1` and `T1`, `Magnet` and `b0`).

| Thing | Accepted spellings |
| --- | --- |
| Spin type | `e` `E`; `H` `H1` `h` `h1`; `D` `D1` `d` `d1`; `C13` `c13`; `N14` `n14`; `N15` `n15`; `O17` `o17`; `BulkH` `HBulk` |
| Relaxation time | `t1` or `T1`, `t2` or `T2` (one of each) |
| Section type | `Pulse` `pulse`, `Delay` `delay`, `Chirp` `chirp`, `Section` `section` |
| Task | as listed below; also `Scan1d`, `Scan2d` |
| Scan type | `GammaB1`, `EmrPhase`, `EmrLength`, and their variants such as `EmrGammaB1Type`, `EMRLength`, `emr-phase` (the full list is in the schema) |
| Hardware | `"Magnet": {"b0"}` or top-level `b0`; `"Gyrotron": {"em_frequency"}` or top-level `em_frequency` |
| FieldProfile sweep | in `task details` or at the top level, not both |
| Channel offset | a number, or `null` (read as 0) |
| `averaging_scheme` | `simple`, `Simple` or `SIMPLE` |
| Spin ID key | decimal digits without leading zeros |

Two things are optional labels the engine does not read: an interaction's `id`, which
tells interactions of the same kind apart (all hyperfine couplings share the name
`hyperfine`), and a pulse sequence's `name`.

A scan's `"spin": ""` is rejected: leave `spin` out when the scan type needs none. The
SDK drops an empty spin when it reads a file.

Optional fields are omitted rather than `null`, except a channel `offset`. Units: Hz, s,
T, K, Å and radians (channel `phase` is in degrees).

## Settings: `task` and `task details`

`task` says what is computed. `task details` holds the parameters that belong to that
task alone, and is omitted when the task has none. (A FieldProfile sweep may also stay
at the top level, as files written before schema v2 have it.) Everything shared by all tasks stays
at the top level: `acq`, `Magnet`, `Gyrotron`, `Probe`, `euler`, `euler_scheme` or
`eulers`, `averaging_scheme` and `ncores`.

| `task` | `task details` |
| --- | --- |
| `EigenValues`, `Intensity`, `PowderIntensity` | omitted |
| `BuildUp`, `PowderBuildUp`, `PowderBuildUpEnhancement` | `sampling_step_size` (default 1); may be omitted |
| `FieldProfile` | exactly one of `fields`, `field range`, `emrs`, `emr range` |
| `scan1d` | `type`, `name`, `spin`, `range` |
| `scan2d` | `type1`, `name1`, `spin1`, `range1`, `type2`, `name2`, `spin2`, `range2` |

Powder averaging is part of the task name (`PowderIntensity`, ...), not of
`task details`.

Use `pulseseq: {}` or `pulseseq: {"sequence": []}` for a simulation without pulses.
The SDK writes an empty `sequence` for either form.

Field-profile ranges accept equal bounds for a single point. A zero step
targets 100 points for distinct bounds. Scans use an exclusive upper bound and
a zero step selects a step of one. Use `FieldProfileSettings.sweep_values()` or
`Scan1dDetails.sweep_values()` and `Scan2dDetails.sweep_values()` to preview the
points for each axis.

## Validation rules

The SDK enforces these rules, with cases in `tests/test_rules.py`. Consumers
should also check any rules that depend on numeric relationships or references
across the document after schema validation.

**Spin system**

- S1. Every spin id referenced by an interaction, `spin-groups` or
  `custom-relaxation` term exists in `spins`. The engine accepts IDs from 0 to
  2147483647. Legacy keys that resolve to the same numeric ID are rejected.
- S2. A two-spin interaction couples two different spins.
- S3. `irradiation` lists each spin type at most once.

**Pulse sequence**

- P1. Every name in `sequence` is a key of `sections`.
- P2. `Pulse` and `Chirp` sections name exactly one key of `components`.
- P3. `Section` sections name only keys of `sections`, and sections never nest in a cycle.
- P4. A `Chirp`'s `spin type` is a channel of its component.

**Settings** (by `task`; the schema encodes which fields each task requires)

- T1. FieldProfile `task details` has exactly one of `fields`, `field range`, `emrs`,
  `emr range`.
  Field sweeps need `Gyrotron`; frequency sweeps need `Magnet`.
- T2. Powder tasks (everything except `EigenValues`, `Intensity`, `BuildUp`) need
  `euler_scheme` or a non-empty `eulers`, and not both.
- T3. Ranges have `end >= begin` and `step >= 0`. The effective step must
  advance for distinct bounds. `EmrLength` ranges contain unsigned integers.
- T4. `GammaB1` and `EmrPhase` scans need a spin channel.

The JSON Schema also enforces the field profile sweep and hardware requirements
in T1, the orientation source in T2, and the dependency of `gamma_cnt` on `sphere`.

**Across the document**

- X1. `settings.acq` is a spin type present in `spinsys`.
- X2. Every component channel is a spin type present in `spinsys`.
- X3. A `GammaB1`/`EmrPhase` scan names a component that has the scanned spin channel;
  an `EmrLength` scan names a section.

## Things the SDK rejects that the C++ silently ignores

- Unknown keys anywhere, such as a misspelled `"Gyroton"`. The C++ ignores them.
- Keys a task never reads, such as `field range` on a `BuildUp` task or a scan in the
  `task details` of a `FieldProfile` task.

The C++ rejects unknown interaction names, such as `"Scalar"` for `"scalar"`, and unknown
tasks, such as `"BuildUpEnhancement"`. The SDK rejects them too, with a hint at the right
spelling.

## Versioning

v2.0.0 added `task details` for the FieldProfile sweep. v2.1.0 accepts every spelling
the engine reads, kept as written, and the FieldProfile sweep at the top level again.

`x-dnpsoup-schema-version` follows semver. A change that rejects documents that used to
be valid is a major bump. A new optional field is minor. Descriptions are patch.
