"""One test per validation rule (see schema/README.md). Each starts from a valid input
and breaks exactly one thing."""

import copy

import jsonschema
import pytest

from dnpsoup import DnpsoupInput, PulseSequence, json_schema


def _check(data, match):
    with pytest.raises(ValueError, match=match):
        DnpsoupInput.model_validate(data)


@pytest.fixture
def base(scan1d_input):
    DnpsoupInput.model_validate(scan1d_input)  # sanity: the base is valid
    return copy.deepcopy(scan1d_input)


# --------------------------------------------------------- spellings the engine reads


def _round_trips(data):
    out = DnpsoupInput.model_validate(data).to_dict()
    assert out == data
    jsonschema.validate(out, json_schema())
    return out


def test_engine_spellings_kept_as_written(base):
    base = DnpsoupInput.model_validate(base).to_dict()
    base["settings"]["task"] = "Scan1d"
    base["settings"]["task details"]["type"] = "emr-gamma-b1"
    base["settings"]["task details"]["spin"] = "E"
    base["settings"]["averaging_scheme"] = "SIMPLE"
    for spin in base["spinsys"]["spins"].values():
        spin["T1"] = spin.pop("t1")
        spin["type"] = {"e": "E", "H": "H1"}.get(spin["type"], spin["type"])
    base["spinsys"]["irradiation"] = ["E"]
    for n, inter in enumerate(base["spinsys"]["interactions"]):
        inter["id"] = n
    for sec in base["pulseseq"]["sections"].values():
        sec["type"] = sec["type"].lower()
    for comp in base["pulseseq"]["components"].values():
        for key in list(comp):
            comp[key]["offset"] = None
            comp[{"e": "E", "H": "H1"}.get(key, key)] = comp.pop(key)
    _round_trips(base)


def test_spin_names_mean_the_same_spin(base):
    base["spinsys"]["irradiation"] = ["e", "E"]
    _check(base, "irradiation lists a spin type more than once")


@pytest.mark.parametrize("alias", ["ChirpPulse", "chirp-pulse"])
def test_legacy_chirp_spellings_round_trip(base, alias):
    base = DnpsoupInput.model_validate(base).to_dict()
    seq = base["pulseseq"]
    component = next(name for name, channels in seq["components"].items() if "e" in channels)
    seq["sections"]["legacy_chirp"] = {
        "type": alias, "size": 8, "params": {}, "names": [component],
        "span": 1e6, "spin type": "e",
    }
    seq["sequence"].append("legacy_chirp")
    _round_trips(base)


def test_relaxation_time_spelled_once(base):
    spin = next(iter(base["spinsys"]["spins"].values()))
    spin["T1"] = spin["t1"]
    _check(base, "'t1' or 'T1', not both")


def test_flat_hardware_keys_kept(base):
    base = DnpsoupInput.model_validate(base).to_dict()
    s = base["settings"]
    s["b0"] = s.pop("Magnet")["b0"]
    s["em_frequency"] = s.pop("Gyrotron")["em_frequency"]
    _round_trips(base)
    s["Magnet"] = {"b0": s["b0"]}
    _check(base, "'Magnet' or 'b0', not both")
    assert not jsonschema.Draft202012Validator(json_schema()).is_valid(base)


def test_empty_scan_spin_is_dropped(base):
    base["settings"]["task details"]["type"] = "EmrLength"
    base["settings"]["task details"]["name"] = next(iter(base["pulseseq"]["sections"]))
    base["settings"]["task details"]["range"] = {"begin": 1, "end": 5, "step": 1}
    base["settings"]["task details"]["spin"] = ""
    out = DnpsoupInput.model_validate(base).to_dict()
    assert "spin" not in out["settings"]["task details"]
    assert not jsonschema.Draft202012Validator(json_schema()).is_valid(base)


# ------------------------------------------------------------------- spin system


def test_unknown_key_rejected(base):
    base["settings"]["Gyroton"] = {"em_frequency": 1e9}  # README typo
    _check(base, "Gyroton")


def test_scalar_capitalized_rejected(base):
    ids = [int(k) for k in base["spinsys"]["spins"]][:2]
    base["spinsys"]["interactions"].append(
        {"name": "Scalar", "entries": {"id1": ids[0], "id2": ids[1], "value": 1.0}})
    _check(base, "did you mean 'scalar'")


def test_interaction_unknown_spin(base):
    base["spinsys"]["interactions"].append(
        {"name": "dipole", "entries": {"id1": 0, "id2": 999}})
    _check(base, "unknown spin 999")


def test_interaction_self_coupling(base):
    base["spinsys"]["interactions"].append({"name": "dipole", "entries": {"id1": 0, "id2": 0}})
    _check(base, "itself")


def test_spin_id_must_be_integer(base):
    base["spinsys"]["spins"]["e1"] = base["spinsys"]["spins"]["0"]
    _check(base, "e1")


def test_bad_spin_type(base):
    base["spinsys"]["spins"]["0"]["type"] = "P31"
    _check(base, "unknown spin type 'P31'")


def test_spin_group_unknown_spin(base):
    base["spinsys"]["spin-groups"] = [[0, 42]]
    _check(base, "spin-groups.*42")


def test_custom_relaxation_unknown_spin(base):
    base["spinsys"]["custom-relaxation"] = [
        {"operator": [{"scale": 1.0, "terms": [{"id": 77, "type": "+"}]}], "t": 1.0}]
    _check(base, "custom-relaxation.*77")


# ---------------------------------------------------------------- pulse sequence


def test_sequence_unknown_section(base):
    base["pulseseq"]["sequence"].append("nope")
    _check(base, "unknown section 'nope'")


def test_pulse_unknown_component(base):
    base["pulseseq"]["sections"]["bad"] = {"type": "Pulse", "size": 1, "names": ["ghost"]}
    _check(base, "unknown component 'ghost'")


def test_pulse_needs_exactly_one_component(base):
    comp = next(iter(base["pulseseq"]["components"]))
    base["pulseseq"]["sections"]["bad"] = {"type": "Pulse", "size": 1, "names": [comp, comp]}
    _check(base, "at most 1")


def test_delay_has_no_names(base):
    base["pulseseq"]["sections"]["bad"] = {"type": "Delay", "size": 1, "names": ["x"]}
    _check(base, "at most 0")


def test_section_cycle(base):
    secs = base["pulseseq"]["sections"]
    secs["a"] = {"type": "Section", "size": 1, "names": ["b"]}
    secs["b"] = {"type": "Section", "size": 1, "names": ["a"]}
    _check(base, "cycle")


def test_negative_size(base):
    next(iter(base["pulseseq"]["sections"].values()))["size"] = -1
    _check(base, "greater than or equal to 0")


def test_component_drives_absent_spin(base):
    base["pulseseq"]["components"]["extra"] = {"C13": {"frequency": 1e5, "phase": 0}}
    _check(base, "drives 'C13'")


def test_chirp_channel_must_exist(base):
    comp = next(iter(base["pulseseq"]["components"]))
    base["pulseseq"]["sections"]["ch"] = {
        "type": "Chirp", "size": 1, "names": [comp], "span": 1e6, "spin type": "H"}
    _check(base, "no such channel")


# ---------------------------------------------------------------------- settings


def test_acq_must_be_present(base):
    base["settings"]["acq"] = "C13"
    _check(base, "acq 'C13'")


def test_unknown_task(base):
    base["settings"]["task"] = "BuildUpEnhancement"
    _check(base, "unknown task")


def test_powder_needs_orientations(base):
    base["settings"].pop("euler_scheme", None)
    base["settings"].pop("eulers", None)
    _check(base, "euler_scheme")


def test_both_orientation_sources(base):
    base["settings"]["eulers"] = [{"alpha": 0, "beta": 0, "gamma": 0}]
    base["settings"]["euler_scheme"] = {"zcw": 2}
    _check(base, "not both")


def test_probe_required(base):
    del base["settings"]["Probe"]
    _check(base, "Probe")


def test_field_profile_exactly_one_sweep(base):
    base = DnpsoupInput.model_validate(base).to_dict()
    schema = jsonschema.Draft202012Validator(json_schema())
    s = base["settings"]
    s.pop("task details")
    s["task"] = "FieldProfile"
    _check(base, "task details")
    assert not schema.is_valid(base)
    s["task details"] = {}
    _check(base, "exactly one")
    assert not schema.is_valid(base)
    s["task details"] = {"field range": {"begin": 9.3, "end": 9.4, "step": 0.01},
                         "emrs": [263e9]}
    _check(base, "exactly one")
    assert not schema.is_valid(base)
    del s["task details"]["emrs"]
    DnpsoupInput.model_validate(base)
    assert schema.is_valid(base)
    del s["Gyrotron"]
    _check(base, "needs Gyrotron")
    assert not schema.is_valid(base)
    s["task details"] = {"emrs": [263e9]}
    assert schema.is_valid(base)
    del s["Magnet"]
    _check(base, "needs Magnet")
    assert not schema.is_valid(base)


def test_field_profile_sweep_at_top_level(base):
    base = DnpsoupInput.model_validate(base).to_dict()
    s = base["settings"]
    s.pop("task details")
    s["task"] = "FieldProfile"
    s["field range"] = {"begin": 9.3, "end": 9.4, "step": 0.01}
    _round_trips(base)
    schema = jsonschema.Draft202012Validator(json_schema())
    s["emrs"] = [263e9]
    _check(base, "exactly one")
    assert not schema.is_valid(base)
    del s["emrs"]
    s["task details"] = {"emrs": [263e9]}
    _check(base, "put the sweep in one place")
    assert not schema.is_valid(base)
    del s["task details"]
    del s["Gyrotron"]
    _check(base, "needs Gyrotron")
    assert not schema.is_valid(base)


def test_range_order(base):
    base["settings"]["task details"]["range"] = {"begin": 5, "end": 1, "step": 1}
    _check(base, "before begin")


@pytest.mark.parametrize("task", ["FieldProfile", "scan1d"])
def test_range_that_cannot_advance_is_rejected(base, task):
    settings = base["settings"]
    settings["task"] = task
    stalled = {"begin": 263e9, "end": 263e9 + 1, "step": 1e-6}
    if task == "FieldProfile":
        settings["task details"] = {"emr range": stalled}
    else:
        settings["task details"]["range"] = stalled
    _check(base, "step is too small to advance")


def test_gamma_count_requires_sphere(base):
    base = DnpsoupInput.model_validate(base).to_dict()
    schema = jsonschema.Draft202012Validator(json_schema())
    base["settings"]["euler_scheme"] = {"zcw": 2, "gamma_cnt": 3}
    _check(base, "gamma_cnt requires sphere")
    assert not schema.is_valid(base)
    base["settings"]["euler_scheme"]["sphere"] = 0
    assert schema.is_valid(base)
    DnpsoupInput.model_validate(base)


def test_spin_ids_normalize_without_collisions(base):
    base = DnpsoupInput.model_validate(base).to_dict()
    schema = jsonschema.Draft202012Validator(json_schema())
    spins = base["spinsys"]["spins"]
    sid = next(iter(spins))
    duplicate = "0" + sid
    spins[duplicate] = spins[sid]
    _check(base, "duplicate numeric spin ID")
    assert not schema.is_valid(base)
    del spins[sid]
    assert sid in DnpsoupInput.model_validate(base).to_dict()["spinsys"]["spins"]
    spins["2147483648"] = spins[duplicate]
    _check(base, "exceeds the engine maximum")


def test_reject_duplicate_channels_before_normalization(base):
    component = next(iter(base["pulseseq"]["components"].values()))
    component["E"] = component["e"]
    _check(base, "duplicate pulse channel")
    with pytest.raises(ValueError, match="duplicate pulse channel"):
        PulseSequence.new().add_component("mw", **component)


def test_nonfinite_value_is_rejected_on_load_and_after_mutation(base):
    sim = DnpsoupInput.model_validate(base)
    spin = next(iter(sim.spinsys.spins.values()))
    spin.t1 = float("inf")
    with pytest.raises(ValueError, match="finite"):
        sim.to_json()
    next(iter(base["spinsys"]["spins"].values()))["t1"] = float("inf")
    _check(base, "finite")


@pytest.mark.parametrize("raw", [{}, {"sequence": []}])
def test_empty_pulse_schema_and_sdk(raw):
    schema = jsonschema.Draft202012Validator(json_schema("pulseseq"))
    assert schema.is_valid(raw)
    seq = PulseSequence.from_dict(raw)
    assert seq.duration() == 0
    assert seq.to_dict()["sequence"] == []
    assert schema.is_valid(seq.to_dict())


def test_scan_gamma_b1_needs_spin(base):
    td = base["settings"]["task details"]
    td["type"] = "GammaB1"
    td["spin"] = ""
    _check(base, "needs a spin")


def test_scan_name_must_exist(base):
    td = base["settings"]["task details"]
    td["type"] = "EmrLength"
    td["name"] = "ghost"
    td["range"] = {"begin": 1, "end": 5, "step": 1}
    _check(base, "not a pulseseq section")


def test_scan_length_range_integer(base):
    td = base["settings"]["task details"]
    td["type"] = "EmrLength"
    td["name"] = next(iter(base["pulseseq"]["sections"]))
    td["range"] = {"begin": 1, "end": 5, "step": 0.5}
    _check(base, "integer")


def test_lint_flags_unirradiated_channel(base):
    base["spinsys"]["irradiation"] = []
    notes = DnpsoupInput.model_validate(base).lint()
    assert any("irradiation" in n for n in notes)
