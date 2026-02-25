# VNA Module Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a VNA API module (`vna/`) that uses the QM OPX+ as a software-defined vector network analyzer for RF spectroscopy.

**Architecture:** Flat module with 4 files: LO interface + SignalCore impl, config builder, result dataclass, and main VNA class. All hardware dependencies (QM, LO) are injected. Tests mock the hardware layer and verify pure-Python logic (config building, math, baseline subtraction).

**Tech Stack:** Python 3.11, qm-qua, qualang-tools, numpy, scipy, pytest

---

### Task 1: Project scaffolding

**Files:**
- Create: `vna/__init__.py`
- Create: `tests/__init__.py`
- Create: `tests/vna/__init__.py`
- Modify: `pyproject.toml` (add pytest dev dependency)

**Step 1: Add pytest as dev dependency**

Run: `cd "C:\Users\AlexPHD\Dartmouth College Dropbox\Alexander Carney\ENTRAINMENT_uv" && uv add --dev pytest`

**Step 2: Create directory structure**

```bash
mkdir -p vna tests/vna
```

**Step 3: Create empty `__init__.py` files**

Create `vna/__init__.py`:
```python
"""VNA module — OPX+-based Vector Network Analyzer for RF spectroscopy."""
```

Create `tests/__init__.py`: empty file.
Create `tests/vna/__init__.py`: empty file.

**Step 4: Verify pytest runs**

Run: `uv run pytest tests/ -v`
Expected: "no tests ran" / 0 collected, exit 0 (no errors)

**Step 5: Commit**

```bash
git add vna/ tests/ pyproject.toml uv.lock
git commit -m "scaffold: add vna module and tests directory with pytest"
```

---

### Task 2: TraceResult dataclass

**Files:**
- Create: `vna/results.py`
- Create: `tests/vna/test_results.py`

**Step 1: Write the failing test**

Create `tests/vna/test_results.py`:
```python
import numpy as np
from vna.results import TraceResult


def test_trace_result_creation():
    """TraceResult can be instantiated with numpy arrays."""
    number_of_frequencies = 5
    number_of_averages = 3

    result = TraceResult(
        frequency_axis_hz=np.linspace(1e9, 2e9, number_of_frequencies),
        i_raw=np.zeros((number_of_averages, number_of_frequencies)),
        q_raw=np.zeros((number_of_averages, number_of_frequencies)),
        i_averaged=np.zeros(number_of_frequencies),
        q_averaged=np.zeros(number_of_frequencies),
        power_dbm_averaged=np.zeros(number_of_frequencies),
        phase_radians_averaged=np.zeros(number_of_frequencies),
        power_dbm_per_sweep=np.zeros((number_of_averages, number_of_frequencies)),
        phase_radians_per_sweep=np.zeros((number_of_averages, number_of_frequencies)),
        elapsed_seconds=1.5,
        sampling_time_per_average=0.5,
    )

    assert result.frequency_axis_hz.shape == (number_of_frequencies,)
    assert result.i_raw.shape == (number_of_averages, number_of_frequencies)
    assert result.elapsed_seconds == 1.5
    assert result.sampling_time_per_average == 0.5
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/vna/test_results.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'vna.results'`

**Step 3: Write implementation**

Create `vna/results.py`:
```python
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class TraceResult:
    """Result of a single VNA sweep acquisition.

    Contains both per-sweep raw data (for Allan deviation analysis)
    and pre-computed averaged power/phase traces.
    """

    frequency_axis_hz: np.ndarray
    """Absolute frequencies in Hz. Shape: [n_frequencies]."""

    i_raw: np.ndarray
    """Raw I quadrature for every sweep. Shape: [n_averages, n_frequencies]."""

    q_raw: np.ndarray
    """Raw Q quadrature for every sweep. Shape: [n_averages, n_frequencies]."""

    i_averaged: np.ndarray
    """Coherently averaged I quadrature. Shape: [n_frequencies]."""

    q_averaged: np.ndarray
    """Coherently averaged Q quadrature. Shape: [n_frequencies]."""

    power_dbm_averaged: np.ndarray
    """Incoherent average power in dBm. Shape: [n_frequencies]."""

    phase_radians_averaged: np.ndarray
    """Unwrapped, detrended phase in radians. Shape: [n_frequencies]."""

    power_dbm_per_sweep: np.ndarray
    """Power in dBm for each individual sweep. Shape: [n_averages, n_frequencies]."""

    phase_radians_per_sweep: np.ndarray
    """Unwrapped, detrended phase per sweep in radians. Shape: [n_averages, n_frequencies]."""

    elapsed_seconds: float
    """Total wall-clock time for the acquisition."""

    sampling_time_per_average: float
    """Approximate time per single sweep (elapsed / n_averages)."""
```

**Step 4: Run test to verify it passes**

Run: `uv run pytest tests/vna/test_results.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add vna/results.py tests/vna/test_results.py
git commit -m "feat(vna): add TraceResult dataclass"
```

---

### Task 3: LO interface and mock implementation

**Files:**
- Create: `vna/lo.py`
- Create: `tests/vna/test_lo.py`

**Step 1: Write the failing test**

Create `tests/vna/test_lo.py`:
```python
from vna.lo import ILocalOscillator


class FakeLocalOscillator:
    """A fake LO for testing that implements the ILocalOscillator protocol."""

    def __init__(self):
        self.current_frequency_hz = 0.0
        self.current_power_dbm = 0.0
        self.output_enabled = False

    def set_frequency(self, frequency_hz: float) -> None:
        self.current_frequency_hz = frequency_hz

    def set_power(self, power_dbm: float) -> None:
        self.current_power_dbm = power_dbm

    def set_output(self, enabled: bool) -> None:
        self.output_enabled = enabled


def test_fake_lo_satisfies_protocol():
    """A class implementing the three methods satisfies ILocalOscillator."""
    fake_lo = FakeLocalOscillator()
    assert isinstance(fake_lo, ILocalOscillator)


def test_fake_lo_set_frequency():
    fake_lo = FakeLocalOscillator()
    fake_lo.set_frequency(5e9)
    assert fake_lo.current_frequency_hz == 5e9


def test_fake_lo_set_power():
    fake_lo = FakeLocalOscillator()
    fake_lo.set_power(15.0)
    assert fake_lo.current_power_dbm == 15.0


def test_fake_lo_set_output():
    fake_lo = FakeLocalOscillator()
    fake_lo.set_output(True)
    assert fake_lo.output_enabled is True


def test_object_without_methods_fails_protocol():
    """An object missing protocol methods does NOT satisfy ILocalOscillator."""

    class NotAnLO:
        pass

    assert not isinstance(NotAnLO(), ILocalOscillator)
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/vna/test_lo.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'vna.lo'`

**Step 3: Write implementation**

Create `vna/lo.py`:
```python
from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class ILocalOscillator(Protocol):
    """Interface for any local oscillator source.

    Any object implementing these three methods can be used as the LO
    for the VectorNetworkAnalyzer. The VNA will never call close() or
    manage the lifecycle of the LO.
    """

    def set_frequency(self, frequency_hz: float) -> None: ...
    def set_power(self, power_dbm: float) -> None: ...
    def set_output(self, enabled: bool) -> None: ...


class SignalCoreLO:
    """SignalCore SC5511A local oscillator implementing ILocalOscillator.

    The sc5511a driver is imported lazily so this module can be imported
    even when the hardware driver is not installed.
    """

    def __init__(self, serial_number: str):
        from sc5511a import SignalCore_SC5511A

        self._device = SignalCore_SC5511A("SC1", serial_number)

    def set_frequency(self, frequency_hz: float) -> None:
        self._device.set_frequency(frequency_hz)

    def set_power(self, power_dbm: float) -> None:
        self._device.set_level(power_dbm)

    def set_output(self, enabled: bool) -> None:
        self._device.set_output(1 if enabled else 0)

    def close(self) -> None:
        """Close the hardware connection. NOT part of ILocalOscillator —
        the VNA never calls this. Caller is responsible for cleanup."""
        self._device.close()
```

**Step 4: Run test to verify it passes**

Run: `uv run pytest tests/vna/test_lo.py -v`
Expected: PASS (5 tests)

**Step 5: Commit**

```bash
git add vna/lo.py tests/vna/test_lo.py
git commit -m "feat(vna): add ILocalOscillator protocol and SignalCoreLO"
```

---

### Task 4: Config builder

**Files:**
- Create: `vna/config.py`
- Create: `tests/vna/test_config.py`

**Step 1: Write the failing tests**

Create `tests/vna/test_config.py`:
```python
from vna.config import build_config


def test_build_config_returns_dict():
    """build_config returns a dictionary."""
    config = build_config()
    assert isinstance(config, dict)


def test_build_config_has_version():
    config = build_config()
    assert config["version"] == 1


def test_build_config_has_controller():
    config = build_config()
    assert "con1" in config["controllers"]
    controller = config["controllers"]["con1"]
    assert controller["analog_outputs"][3]["offset"] == 0.0
    assert controller["analog_outputs"][4]["offset"] == 0.0
    assert controller["analog_inputs"][1]["offset"] == 0.0
    assert controller["analog_inputs"][2]["offset"] == 0.0


def test_build_config_has_resonator_element():
    config = build_config()
    assert "resonator" in config["elements"]
    resonator = config["elements"]["resonator"]
    assert resonator["mixInputs"]["I"] == ("con1", 3)
    assert resonator["mixInputs"]["Q"] == ("con1", 4)
    assert "readout" in resonator["operations"]
    assert resonator["outputs"]["out1"] == ("con1", 1)
    assert resonator["outputs"]["out2"] == ("con1", 2)


def test_build_config_has_readout_pulse():
    config = build_config(readout_length_ns=2000, readout_amplitude=0.3)
    pulse = config["pulses"]["readout_pulse"]
    assert pulse["operation"] == "measurement"
    assert pulse["length"] == 2000
    assert config["waveforms"]["readout_waveform"]["sample"] == 0.3


def test_build_config_integration_weights_match_readout_length():
    readout_length = 4000
    config = build_config(readout_length_ns=readout_length)
    cosine_weights = config["integration_weights"]["cosine_weights"]
    assert cosine_weights["cosine"] == [(1.0, readout_length)]
    assert cosine_weights["sine"] == [(0.0, readout_length)]


def test_build_config_custom_offsets():
    config = build_config(
        analog_output_offset_i=-0.008,
        analog_output_offset_q=0.004,
        analog_input_offset_1=0.014,
        analog_input_offset_2=0.003,
    )
    assert config["controllers"]["con1"]["analog_outputs"][3]["offset"] == -0.008
    assert config["controllers"]["con1"]["analog_outputs"][4]["offset"] == 0.004
    assert config["controllers"]["con1"]["analog_inputs"][1]["offset"] == 0.014
    assert config["controllers"]["con1"]["analog_inputs"][2]["offset"] == 0.003


def test_build_config_custom_mixer_correction():
    correction = (0.9, 0.003, 0.0, 1.05)
    config = build_config(mixer_correction=correction)
    mixer_entry = config["mixers"]["mixer_resonator"][0]
    assert mixer_entry["correction"] == list(correction)


def test_build_config_no_qubit_elements():
    """Config should only have resonator, no qubit."""
    config = build_config()
    assert "qubit" not in config["elements"]
    assert len(config["elements"]) == 1
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/vna/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Write implementation**

Create `vna/config.py`:
```python
from __future__ import annotations


def build_config(
    resonator_lo_frequency_hz: float = 6e9,
    resonator_if_frequency_hz: float = 0.0,
    readout_length_ns: int = 1000,
    readout_amplitude: float = 0.2,
    time_of_flight_ns: int = 352,
    smearing_ns: int = 0,
    mixer_correction: tuple = (1.0, 0.0, 0.0, 1.0),
    analog_input_offset_1: float = 0.0,
    analog_input_offset_2: float = 0.0,
    analog_output_offset_i: float = 0.0,
    analog_output_offset_q: float = 0.0,
    analog_input_gain_db: int = 0,
) -> dict:
    """Build a minimal QM config for VNA operation.

    Defines one element ('resonator') with mixed I/Q inputs on analog outputs 3/4,
    dual outputs on analog inputs 1/2, and a single constant-waveform measurement
    pulse called 'readout'.

    Returns the config dict ready for QuantumMachinesManager.open_qm().
    """
    return {
        "version": 1,
        "controllers": {
            "con1": {
                "analog_outputs": {
                    3: {"offset": analog_output_offset_i},
                    4: {"offset": analog_output_offset_q},
                },
                "digital_outputs": {},
                "analog_inputs": {
                    1: {"offset": analog_input_offset_1, "gain_db": analog_input_gain_db},
                    2: {"offset": analog_input_offset_2, "gain_db": analog_input_gain_db},
                },
            },
        },
        "elements": {
            "resonator": {
                "mixInputs": {
                    "I": ("con1", 3),
                    "Q": ("con1", 4),
                    "lo_frequency": resonator_lo_frequency_hz,
                    "mixer": "mixer_resonator",
                },
                "intermediate_frequency": resonator_if_frequency_hz,
                "operations": {
                    "readout": "readout_pulse",
                },
                "outputs": {
                    "out1": ("con1", 1),
                    "out2": ("con1", 2),
                },
                "time_of_flight": time_of_flight_ns,
                "smearing": smearing_ns,
            },
        },
        "pulses": {
            "readout_pulse": {
                "operation": "measurement",
                "length": readout_length_ns,
                "waveforms": {
                    "I": "readout_waveform",
                    "Q": "zero_waveform",
                },
                "integration_weights": {
                    "cos": "cosine_weights",
                    "sin": "sine_weights",
                    "minus_sin": "minus_sine_weights",
                },
                "digital_marker": "ON",
            },
        },
        "waveforms": {
            "readout_waveform": {"type": "constant", "sample": readout_amplitude},
            "zero_waveform": {"type": "constant", "sample": 0.0},
        },
        "digital_waveforms": {
            "ON": {"samples": [(1, 0)]},
        },
        "integration_weights": {
            "cosine_weights": {
                "cosine": [(1.0, readout_length_ns)],
                "sine": [(0.0, readout_length_ns)],
            },
            "sine_weights": {
                "cosine": [(0.0, readout_length_ns)],
                "sine": [(1.0, readout_length_ns)],
            },
            "minus_sine_weights": {
                "cosine": [(0.0, readout_length_ns)],
                "sine": [(-1.0, readout_length_ns)],
            },
        },
        "mixers": {
            "mixer_resonator": [
                {
                    "intermediate_frequency": resonator_if_frequency_hz,
                    "lo_frequency": resonator_lo_frequency_hz,
                    "correction": list(mixer_correction),
                },
            ],
        },
    }
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/vna/test_config.py -v`
Expected: PASS (9 tests)

**Step 5: Commit**

```bash
git add vna/config.py tests/vna/test_config.py
git commit -m "feat(vna): add build_config for minimal VNA configuration"
```

---

### Task 5: Post-processing helpers (power/phase math)

**Files:**
- Create: `vna/processing.py`
- Create: `tests/vna/test_processing.py`

**Step 1: Write the failing tests**

Create `tests/vna/test_processing.py`:
```python
import numpy as np
import pytest
from vna.processing import (
    compute_power_dbm,
    compute_phase_radians,
    compute_baseline_corrected,
)


def test_compute_power_dbm_known_value():
    """1 Vrms into 50 ohm = 20 mW = 13.01 dBm."""
    # amplitude = 1.0 V => power = 1^2/50 = 0.02 W = 20 mW => 10*log10(20) = 13.01 dBm
    i_data = np.array([1.0])
    q_data = np.array([0.0])
    result = compute_power_dbm(i_data, q_data, attenuation_db=0.0)
    np.testing.assert_allclose(result, 13.0103, atol=0.01)


def test_compute_power_dbm_with_attenuation():
    """Attenuation is added to the result."""
    i_data = np.array([1.0])
    q_data = np.array([0.0])
    result = compute_power_dbm(i_data, q_data, attenuation_db=10.0)
    np.testing.assert_allclose(result, 23.0103, atol=0.01)


def test_compute_power_dbm_2d_array():
    """Works with 2D arrays [n_averages, n_frequencies]."""
    i_data = np.ones((3, 5))
    q_data = np.zeros((3, 5))
    result = compute_power_dbm(i_data, q_data, attenuation_db=0.0)
    assert result.shape == (3, 5)


def test_compute_phase_radians_constant_signal():
    """A pure I signal (Q=0) should have ~0 phase after detrend."""
    i_data = np.ones(10)
    q_data = np.zeros(10)
    result = compute_phase_radians(i_data, q_data)
    np.testing.assert_allclose(result, 0.0, atol=1e-10)


def test_compute_phase_radians_pure_q():
    """A pure Q signal (I=0) should have ~pi/2 phase."""
    i_data = np.zeros(10) + 1e-15  # avoid exact zero for arctan
    q_data = np.ones(10)
    result = compute_phase_radians(i_data, q_data)
    # After detrend of a constant, result should be near zero (detrend removes mean)
    # But the unwrapped angle before detrend should be pi/2
    # detrend of a constant removes the constant, leaving zeros
    np.testing.assert_allclose(result, 0.0, atol=1e-6)


def test_compute_baseline_corrected():
    """Dividing signal by baseline in complex domain."""
    # Signal: 2+0j at all freqs, baseline: 1+0j => corrected: 2+0j
    signal_i = np.array([2.0, 2.0])
    signal_q = np.array([0.0, 0.0])
    baseline_i = np.array([1.0, 1.0])
    baseline_q = np.array([0.0, 0.0])

    corrected_i, corrected_q = compute_baseline_corrected(
        signal_i, signal_q, baseline_i, baseline_q
    )
    np.testing.assert_allclose(corrected_i, [2.0, 2.0])
    np.testing.assert_allclose(corrected_q, [0.0, 0.0])


def test_compute_baseline_corrected_phase_cancellation():
    """Baseline with 90-degree phase shift should cancel that shift."""
    # Signal: 0+1j, baseline: 0+1j => corrected: 1+0j
    signal_i = np.array([0.0])
    signal_q = np.array([1.0])
    baseline_i = np.array([0.0])
    baseline_q = np.array([1.0])

    corrected_i, corrected_q = compute_baseline_corrected(
        signal_i, signal_q, baseline_i, baseline_q
    )
    np.testing.assert_allclose(corrected_i, [1.0], atol=1e-10)
    np.testing.assert_allclose(corrected_q, [0.0], atol=1e-10)
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/vna/test_processing.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Write implementation**

Create `vna/processing.py`:
```python
from __future__ import annotations

import numpy as np
from scipy.signal import detrend


def compute_power_dbm(
    i_data: np.ndarray,
    q_data: np.ndarray,
    attenuation_db: float = 0.0,
) -> np.ndarray:
    """Convert I/Q data to power in dBm (assuming 50 ohm impedance).

    Args:
        i_data: In-phase component. Any shape.
        q_data: Quadrature component. Same shape as i_data.
        attenuation_db: External attenuation to add to the result.

    Returns:
        Power in dBm, same shape as input.
    """
    amplitude = np.sqrt(i_data**2 + q_data**2)
    power_watts = amplitude**2 / 50.0
    power_milliwatts = power_watts * 1000.0
    power_dbm = 10.0 * np.log10(power_milliwatts) + attenuation_db
    return power_dbm


def compute_phase_radians(
    i_data: np.ndarray,
    q_data: np.ndarray,
) -> np.ndarray:
    """Compute unwrapped, detrended phase from I/Q data.

    Args:
        i_data: In-phase component. 1D array [n_frequencies] or 2D [n_avg, n_freq].
        q_data: Quadrature component. Same shape as i_data.

    Returns:
        Phase in radians, unwrapped and detrended. Same shape as input.
    """
    raw_phase = np.angle(i_data + 1j * q_data)
    unwrapped_phase = np.unwrap(raw_phase, axis=-1)
    detrended_phase = detrend(unwrapped_phase, axis=-1)
    return detrended_phase


def compute_baseline_corrected(
    signal_i: np.ndarray,
    signal_q: np.ndarray,
    baseline_i: np.ndarray,
    baseline_q: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Divide signal by baseline in the complex domain.

    Args:
        signal_i: Signal I component.
        signal_q: Signal Q component.
        baseline_i: Baseline I component (same frequency axis).
        baseline_q: Baseline Q component.

    Returns:
        Tuple of (corrected_i, corrected_q).
    """
    signal_complex = signal_i + 1j * signal_q
    baseline_complex = baseline_i + 1j * baseline_q
    corrected_complex = signal_complex / baseline_complex
    return corrected_complex.real, corrected_complex.imag
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/vna/test_processing.py -v`
Expected: PASS (7 tests)

**Step 5: Commit**

```bash
git add vna/processing.py tests/vna/test_processing.py
git commit -m "feat(vna): add post-processing helpers for power, phase, baseline"
```

---

### Task 6: VNA class

**Files:**
- Create: `vna/vna.py`
- Create: `tests/vna/test_vna.py`

**Step 1: Write the failing tests**

Note: We cannot test the actual QUA program execution without hardware.
We test construction, frequency math, settings validation, and baseline logic.

Create `tests/vna/test_vna.py`:
```python
import numpy as np
import pytest
from unittest.mock import MagicMock
from vna.vna import VectorNetworkAnalyzer, VNASettings
from vna.results import TraceResult


def _make_fake_lo():
    """Create a mock LO that tracks calls."""
    lo = MagicMock()
    lo.set_frequency = MagicMock()
    lo.set_power = MagicMock()
    lo.set_output = MagicMock()
    return lo


def _make_fake_quantum_machine():
    """Create a mock QM object."""
    return MagicMock()


def _make_fake_config():
    """Minimal config dict for tests."""
    return {"version": 1, "controllers": {}, "elements": {}}


class TestVNASettings:
    def test_default_values(self):
        settings = VNASettings(
            center_frequency_hz=6e9,
            span_frequency_hz=200e6,
        )
        assert settings.frequency_step_hz == 1e6
        assert settings.number_of_averages == 100
        assert settings.if_min_hz == 2e6

    def test_computed_number_of_frequencies(self):
        settings = VNASettings(
            center_frequency_hz=6e9,
            span_frequency_hz=100e6,
            frequency_step_hz=1e6,
        )
        # span/step + 1 = 100e6/1e6 + 1 = 101
        expected_number_of_frequencies = 101
        frequencies = settings.compute_if_frequencies()
        assert len(frequencies) == expected_number_of_frequencies

    def test_computed_lo_frequency(self):
        settings = VNASettings(
            center_frequency_hz=6e9,
            span_frequency_hz=200e6,
            if_min_hz=2e6,
        )
        # lo = center - span/2 - if_min = 6e9 - 100e6 - 2e6 = 5.898e9
        expected_lo = 6e9 - 100e6 - 2e6
        assert settings.compute_lo_frequency() == expected_lo

    def test_computed_absolute_frequencies(self):
        settings = VNASettings(
            center_frequency_hz=6e9,
            span_frequency_hz=200e6,
            frequency_step_hz=1e6,
            if_min_hz=2e6,
        )
        absolute_frequencies = settings.compute_absolute_frequencies()
        # First freq = lo + if_min = (6e9 - 100e6 - 2e6) + 2e6 = 5.9e9
        np.testing.assert_allclose(absolute_frequencies[0], 5.9e9, atol=1)
        # Last freq = lo + if_min + span = 5.9e9 + 200e6 = 6.1e9
        np.testing.assert_allclose(absolute_frequencies[-1], 6.1e9, atol=1)


class TestVNAConstruction:
    def test_construction(self):
        vna = VectorNetworkAnalyzer(
            _make_fake_quantum_machine(),
            _make_fake_lo(),
            _make_fake_config(),
        )
        assert vna.has_baseline is False
        assert vna.baseline is None


class TestVNABaseline:
    def _make_dummy_result(self, number_of_frequencies=5, number_of_averages=2):
        return TraceResult(
            frequency_axis_hz=np.linspace(5.9e9, 6.1e9, number_of_frequencies),
            i_raw=np.ones((number_of_averages, number_of_frequencies)),
            q_raw=np.zeros((number_of_averages, number_of_frequencies)),
            i_averaged=np.ones(number_of_frequencies),
            q_averaged=np.zeros(number_of_frequencies),
            power_dbm_averaged=np.zeros(number_of_frequencies),
            phase_radians_averaged=np.zeros(number_of_frequencies),
            power_dbm_per_sweep=np.zeros((number_of_averages, number_of_frequencies)),
            phase_radians_per_sweep=np.zeros((number_of_averages, number_of_frequencies)),
            elapsed_seconds=1.0,
            sampling_time_per_average=0.5,
        )

    def test_apply_baseline_without_stored_baseline_raises(self):
        vna = VectorNetworkAnalyzer(
            _make_fake_quantum_machine(),
            _make_fake_lo(),
            _make_fake_config(),
        )
        result = self._make_dummy_result()
        with pytest.raises(ValueError, match="No baseline"):
            vna.apply_baseline(result)

    def test_clear_baseline(self):
        vna = VectorNetworkAnalyzer(
            _make_fake_quantum_machine(),
            _make_fake_lo(),
            _make_fake_config(),
        )
        vna._stored_baseline = self._make_dummy_result()
        assert vna.has_baseline is True
        vna.clear_baseline()
        assert vna.has_baseline is False
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/vna/test_vna.py -v`
Expected: FAIL — `ModuleNotFoundError`

**Step 3: Write implementation**

Create `vna/vna.py`:
```python
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from qm.qua import (
    declare,
    declare_stream,
    dual_demod,
    fixed,
    for_,
    measure,
    program,
    save,
    stream_processing,
    update_frequency,
    wait,
)
from qualang_tools.loops import from_array

from vna.lo import ILocalOscillator
from vna.processing import compute_baseline_corrected, compute_phase_radians, compute_power_dbm
from vna.results import TraceResult


@dataclass
class VNASettings:
    """Parameters for a VNA frequency sweep.

    Uses center/span frequency scheme. The LO frequency and IF frequency
    array are computed automatically from these parameters.
    """

    center_frequency_hz: float
    span_frequency_hz: float
    frequency_step_hz: float = 1e6
    number_of_averages: int = 100
    readout_length_ns: int = 1000
    readout_amplitude: float = 0.2
    wait_between_points_ns: int = 10000
    attenuation_db: float = 0.0
    if_min_hz: float = 2e6

    def compute_lo_frequency(self) -> float:
        """Compute the LO frequency from center, span, and if_min."""
        return self.center_frequency_hz - self.span_frequency_hz / 2 - self.if_min_hz

    def compute_if_frequencies(self) -> np.ndarray:
        """Compute the array of IF frequencies for the QUA sweep loop."""
        return np.arange(
            self.if_min_hz,
            self.if_min_hz + self.span_frequency_hz + self.frequency_step_hz / 2,
            self.frequency_step_hz,
        )

    def compute_absolute_frequencies(self) -> np.ndarray:
        """Compute the absolute RF frequencies (LO + IF) for each sweep point."""
        lo_frequency = self.compute_lo_frequency()
        if_frequencies = self.compute_if_frequencies()
        return lo_frequency + if_frequencies


class VectorNetworkAnalyzer:
    """OPX+-based Vector Network Analyzer for RF spectroscopy.

    Receives all hardware dependencies via constructor injection.
    Does NOT own or manage the lifecycle of the QM or LO objects.
    """

    def __init__(
        self,
        quantum_machine,
        local_oscillator: ILocalOscillator,
        config: dict,
    ):
        self._quantum_machine = quantum_machine
        self._local_oscillator = local_oscillator
        self._config = config
        self._stored_baseline: TraceResult | None = None

    @property
    def has_baseline(self) -> bool:
        """Whether a baseline (store thru) reference is stored."""
        return self._stored_baseline is not None

    @property
    def baseline(self) -> TraceResult | None:
        """The stored baseline result, or None."""
        return self._stored_baseline

    def sweep(self, settings: VNASettings) -> TraceResult:
        """Run a frequency sweep and return all data.

        Sets the LO frequency, builds and executes a QUA program that sweeps
        the IF frequency, collects both per-sweep raw I/Q data and averaged data.
        """
        if_frequencies = settings.compute_if_frequencies()
        lo_frequency = settings.compute_lo_frequency()
        absolute_frequencies = settings.compute_absolute_frequencies()
        number_of_frequencies = len(if_frequencies)
        wait_cycles = max(4, settings.wait_between_points_ns // 4)

        # Set LO frequency
        self._local_oscillator.set_frequency(lo_frequency)

        # Build QUA program
        sweep_program = self._build_sweep_program(
            if_frequencies, settings.number_of_averages, wait_cycles
        )

        # Execute
        start_time = time.time()
        job = self._quantum_machine.execute(sweep_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch results
        i_all_raw = result_handles.get("i_all").fetch_all()
        q_all_raw = result_handles.get("q_all").fetch_all()
        i_averaged_raw = result_handles.get("i_averaged").fetch_all()
        q_averaged_raw = result_handles.get("q_averaged").fetch_all()

        # Extract values from structured arrays if needed
        if hasattr(i_all_raw, "dtype") and i_all_raw.dtype.names is not None:
            i_all_raw = i_all_raw["value"]
        if hasattr(q_all_raw, "dtype") and q_all_raw.dtype.names is not None:
            q_all_raw = q_all_raw["value"]
        if hasattr(i_averaged_raw, "dtype") and i_averaged_raw.dtype.names is not None:
            i_averaged_raw = i_averaged_raw["value"]
        if hasattr(q_averaged_raw, "dtype") and q_averaged_raw.dtype.names is not None:
            q_averaged_raw = q_averaged_raw["value"]

        # Reshape raw data to [n_averages, n_frequencies]
        i_all = np.array(i_all_raw).reshape(settings.number_of_averages, number_of_frequencies)
        q_all = np.array(q_all_raw).reshape(settings.number_of_averages, number_of_frequencies)
        i_averaged = np.array(i_averaged_raw)
        q_averaged = np.array(q_averaged_raw)

        # Compute derived quantities
        power_dbm_per_sweep = compute_power_dbm(i_all, q_all, settings.attenuation_db)
        phase_radians_per_sweep = compute_phase_radians(i_all, q_all)

        # Averaged power: incoherent average (mean of linear power, then to dBm)
        amplitude_all = np.sqrt(i_all**2 + q_all**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=0)
        power_dbm_averaged = (
            10.0 * np.log10(power_linear_averaged * 1000.0) + settings.attenuation_db
        )
        phase_radians_averaged = compute_phase_radians(i_averaged, q_averaged)

        return TraceResult(
            frequency_axis_hz=absolute_frequencies,
            i_raw=i_all,
            q_raw=q_all,
            i_averaged=i_averaged,
            q_averaged=q_averaged,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            power_dbm_per_sweep=power_dbm_per_sweep,
            phase_radians_per_sweep=phase_radians_per_sweep,
            elapsed_seconds=elapsed_seconds,
            sampling_time_per_average=elapsed_seconds / max(settings.number_of_averages, 1),
        )

    def store_thru(self, settings: VNASettings) -> None:
        """Run a sweep and store the result as a baseline reference."""
        self._stored_baseline = self.sweep(settings)

    def clear_baseline(self) -> None:
        """Clear the stored baseline."""
        self._stored_baseline = None

    def apply_baseline(self, result: TraceResult) -> TraceResult:
        """Divide result by stored baseline in the complex domain.

        Returns a new TraceResult with corrected I/Q and recomputed power/phase.
        Raises ValueError if no baseline is stored.
        """
        if self._stored_baseline is None:
            raise ValueError("No baseline stored. Call store_thru() first.")

        baseline = self._stored_baseline

        # Correct averaged data
        corrected_i_averaged, corrected_q_averaged = compute_baseline_corrected(
            result.i_averaged, result.q_averaged,
            baseline.i_averaged, baseline.q_averaged,
        )

        # Correct per-sweep data (broadcast baseline across averages axis)
        corrected_i_raw, corrected_q_raw = compute_baseline_corrected(
            result.i_raw, result.q_raw,
            baseline.i_averaged, baseline.q_averaged,
        )

        # Recompute derived quantities from corrected data
        power_dbm_per_sweep = compute_power_dbm(corrected_i_raw, corrected_q_raw)
        phase_radians_per_sweep = compute_phase_radians(corrected_i_raw, corrected_q_raw)

        amplitude_all = np.sqrt(corrected_i_raw**2 + corrected_q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=0)
        power_dbm_averaged = 10.0 * np.log10(power_linear_averaged * 1000.0)
        phase_radians_averaged = compute_phase_radians(
            corrected_i_averaged, corrected_q_averaged
        )

        return TraceResult(
            frequency_axis_hz=result.frequency_axis_hz,
            i_raw=corrected_i_raw,
            q_raw=corrected_q_raw,
            i_averaged=corrected_i_averaged,
            q_averaged=corrected_q_averaged,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            power_dbm_per_sweep=power_dbm_per_sweep,
            phase_radians_per_sweep=phase_radians_per_sweep,
            elapsed_seconds=result.elapsed_seconds,
            sampling_time_per_average=result.sampling_time_per_average,
        )

    def _build_sweep_program(
        self,
        if_frequencies: np.ndarray,
        number_of_averages: int,
        wait_cycles: int,
    ):
        """Build the QUA program for a frequency sweep."""
        number_of_frequencies = len(if_frequencies)

        with program() as sweep_program:
            averaging_counter = declare(int)
            frequency_variable = declare(int)
            i_result = declare(fixed)
            q_result = declare(fixed)
            i_stream = declare_stream()
            q_stream = declare_stream()

            with for_(averaging_counter, 0, averaging_counter < number_of_averages, averaging_counter + 1):
                with for_(*from_array(frequency_variable, if_frequencies)):
                    update_frequency("resonator", frequency_variable)
                    measure(
                        "readout",
                        "resonator",
                        None,
                        dual_demod.full("cos", "out1", "sin", "out2", i_result),
                        dual_demod.full("minus_sin", "out1", "cos", "out2", q_result),
                    )
                    wait(wait_cycles, "resonator")
                    save(i_result, i_stream)
                    save(q_result, q_stream)

            with stream_processing():
                i_stream.save_all("i_all")
                q_stream.save_all("q_all")
                i_stream.buffer(number_of_frequencies).average().save("i_averaged")
                q_stream.buffer(number_of_frequencies).average().save("q_averaged")

        return sweep_program
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/vna/test_vna.py -v`
Expected: PASS (6 tests)

**Step 5: Commit**

```bash
git add vna/vna.py tests/vna/test_vna.py
git commit -m "feat(vna): add VectorNetworkAnalyzer class with sweep and baseline"
```

---

### Task 7: Module exports (`__init__.py`)

**Files:**
- Modify: `vna/__init__.py`

**Step 1: Write the failing test**

Create `tests/vna/test_exports.py`:
```python
def test_public_api_imports():
    """All public symbols are importable from the vna package."""
    from vna import (
        VectorNetworkAnalyzer,
        VNASettings,
        TraceResult,
        ILocalOscillator,
        SignalCoreLO,
        build_config,
    )
    assert VectorNetworkAnalyzer is not None
    assert VNASettings is not None
    assert TraceResult is not None
    assert ILocalOscillator is not None
    assert SignalCoreLO is not None
    assert build_config is not None
```

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/vna/test_exports.py -v`
Expected: FAIL — `ImportError`

**Step 3: Write implementation**

Update `vna/__init__.py`:
```python
"""VNA module — OPX+-based Vector Network Analyzer for RF spectroscopy."""

from vna.config import build_config
from vna.lo import ILocalOscillator, SignalCoreLO
from vna.results import TraceResult
from vna.vna import VNASettings, VectorNetworkAnalyzer

__all__ = [
    "VectorNetworkAnalyzer",
    "VNASettings",
    "TraceResult",
    "ILocalOscillator",
    "SignalCoreLO",
    "build_config",
]
```

**Step 4: Run ALL tests**

Run: `uv run pytest tests/ -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add vna/__init__.py tests/vna/test_exports.py
git commit -m "feat(vna): wire up public API exports"
```

---

### Task 8: Final integration commit

**Files:**
- Modify: `CLAUDE.md` (already done — naming rules added)
- Verify: all tests pass

**Step 1: Run full test suite**

Run: `uv run pytest tests/ -v --tb=short`
Expected: All tests pass

**Step 2: Commit any remaining files**

```bash
git add -A
git status
# Only commit if there are changes
git commit -m "chore: final cleanup for vna module v1"
```
