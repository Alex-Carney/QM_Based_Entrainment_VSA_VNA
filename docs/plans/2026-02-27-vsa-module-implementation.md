# VSA Module Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Create a Vector Signal Analyzer module for passive RF sensing of a YIG oscillator using the OPX+ as a listen-only receiver.

**Architecture:** New `vsa/` module parallel to `vna/`. Outputs-only QM config element ("sensor") with no DAC mapping. Two measurement modes: emission_sweep (IF spectrum) and capture_emission_gapless (contiguous I/Q time series for Allan deviation). Reuses `ILocalOscillator` from `vna.lo`.

**Tech Stack:** qm-qua 1.2.3, qualang_tools, numpy, scipy

**IMPORTANT:** NO testing code. This is a lab hardware project, not a software project.

---

### Task 1: Create `vsa/results.py` — Data Structures

**Files:**
- Create: `vsa/results.py`

**Step 1: Write the file**

```python
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


# Result of an emission frequency sweep (spectrum analyzer mode).
# Contains averaged I/Q data and derived power/phase across IF frequencies.
@dataclass
class EmissionSweepResult:

    # IF frequencies swept by the OPX NCO. Shape: [n_frequencies]
    if_frequency_axis_hz: np.ndarray

    # Absolute RF frequencies (LO + IF) for plotting. Shape: [n_frequencies]
    absolute_frequency_axis_hz: np.ndarray

    # Coherent mean of I quadrature across averages. Shape: [n_frequencies]
    i_averaged: np.ndarray

    # Coherent mean of Q quadrature across averages. Shape: [n_frequencies]
    q_averaged: np.ndarray

    # Incoherent average power in dBm. Shape: [n_frequencies]
    power_dbm_averaged: np.ndarray

    # Phase from averaged I/Q in radians. Shape: [n_frequencies]
    phase_radians_averaged: np.ndarray

    # Total wall-clock time for the acquisition
    elapsed_seconds: float


# Result of a gapless time-domain capture at a single IF frequency.
# Contains contiguous I/Q time series for Allan deviation analysis.
# The NCO runs freely (no phase resets) so phase history is preserved.
@dataclass
class GaplessTrackingResult:

    # Contiguous I quadrature time series. Shape: [n_samples]
    i_raw: np.ndarray

    # Contiguous Q quadrature time series. Shape: [n_samples]
    q_raw: np.ndarray

    # Time between consecutive samples in nanoseconds (= readout pulse length)
    sampling_interval_ns: int

    # The IF frequency the NCO was parked at during capture
    if_frequency_hz: float

    # Total wall-clock time for the acquisition
    elapsed_seconds: float
```

**Step 2: Commit**

```bash
git add vsa/results.py
git commit -m "feat(vsa): add EmissionSweepResult and GaplessTrackingResult dataclasses"
```

---

### Task 2: Create `vsa/config.py` — VSA Configuration

**Files:**
- Create: `vsa/config.py`

**Step 1: Write the file**

```python
from __future__ import annotations


# Build a minimal QM config for VSA (listen-only) operation.
#
# Defines one element ('sensor') with ONLY analog inputs (outputs in QM terms).
# No mixInputs, no singleInput, no mixers block — the OPX DACs are physically
# disconnected. Dummy 0.0 waveforms are included because QUA requires them
# for measurement pulse timing.
#
# Returns the config dict ready for QuantumMachinesManager.open_qm().
def build_vsa_config(
    sensor_intermediate_frequency_hz: float = 50e6,
    readout_length_ns: int = 10_000,
    time_of_flight_ns: int = 24,
    smearing_ns: int = 0,
    analog_input_offset_1: float = 0.0,
    analog_input_offset_2: float = 0.0,
    analog_input_gain_db: int = 0,
) -> dict:
    return {
        "version": 1,
        "controllers": {
            "con1": {
                "analog_outputs": {},
                "digital_outputs": {},
                "analog_inputs": {
                    1: {"offset": analog_input_offset_1, "gain_db": analog_input_gain_db},
                    2: {"offset": analog_input_offset_2, "gain_db": analog_input_gain_db},
                },
            },
        },
        "elements": {
            "sensor": {
                "intermediate_frequency": sensor_intermediate_frequency_hz,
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
                    "I": "zero_waveform",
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
    }
```

**Step 2: Commit**

```bash
git add vsa/config.py
git commit -m "feat(vsa): add build_vsa_config() for listen-only QM config"
```

**NOTE:** If QM rejects this config at runtime (no DAC port mapping for waveforms),
the fallback is to add `singleInput` pointing to an unused analog output:
```python
"sensor": {
    "singleInput": {"port": ("con1", 1)},
    ...
}
```
and add `1: {"offset": 0.0}` to `analog_outputs`. Do NOT make this change preemptively.

---

### Task 3: Create `vsa/vsa.py` — EmissionSweepSettings and VectorSignalAnalyzer

**Files:**
- Create: `vsa/vsa.py`

**Reference:** Mirror the patterns in `vna/vna.py` — same constructor shape, same
settings dataclass style, same QUA program builder pattern, same result handle
fetching idiom.

**Step 1: Write the file**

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
from vna.processing import compute_phase_radians, compute_power_dbm
from vsa.results import EmissionSweepResult, GaplessTrackingResult

# OPX+ firmware IF ceiling — not user-configurable
_MAX_IF_HZ = 100e6


# Parameters for a VSA emission frequency sweep.
# Uses center/span frequency scheme, identical to VNASettings.
# The LO frequency and IF frequency array are computed automatically.
@dataclass
class EmissionSweepSettings:

    # Center of the RF frequency sweep in Hz
    center_frequency_hz: float

    # Total width of the sweep in Hz
    span_frequency_hz: float

    # Step size between frequency points in Hz
    frequency_step_hz: float = 1e6

    # Number of averaging passes
    number_of_averages: int = 100

    # Wait time between measurement points in nanoseconds
    wait_between_points_ns: int = 10_000

    # Minimum IF frequency in Hz (keeps away from DC)
    if_min_hz: float = 50e6

    # Compute the LO frequency from center, span, and if_min
    def compute_lo_frequency(self) -> float:
        return self.center_frequency_hz - self.span_frequency_hz / 2 - self.if_min_hz

    # Compute the array of IF frequencies for the QUA sweep loop
    def compute_if_frequencies(self) -> np.ndarray:
        return np.arange(
            self.if_min_hz,
            self.if_min_hz + self.span_frequency_hz + self.frequency_step_hz / 2,
            self.frequency_step_hz,
        )

    # Compute the absolute RF frequencies (LO + IF) for each sweep point
    def compute_absolute_frequencies(self) -> np.ndarray:
        lo_frequency = self.compute_lo_frequency()
        if_frequencies = self.compute_if_frequencies()
        return lo_frequency + if_frequencies

    # Check all settings against hardware limits before running a sweep.
    def validate(self) -> None:
        assert self.if_min_hz >= 20e6, (
            f"if_min_hz = {self.if_min_hz / 1e6:.1f} MHz is too low — "
            f"must be >= 20.0 MHz to stay above the 1/f noise corner"
        )

        max_if_hz = self.if_min_hz + self.span_frequency_hz
        assert max_if_hz <= _MAX_IF_HZ, (
            f"Highest IF = {max_if_hz / 1e6:.1f} MHz exceeds firmware ceiling of "
            f"{_MAX_IF_HZ / 1e6:.1f} MHz — reduce span or if_min"
        )

        lo_frequency_hz = self.compute_lo_frequency()
        assert lo_frequency_hz > 0, (
            f"LO frequency = {lo_frequency_hz / 1e6:.1f} MHz is not positive — "
            f"check center_frequency_hz, span_frequency_hz, and if_min_hz"
        )

        assert self.span_frequency_hz > 0, (
            f"span_frequency_hz = {self.span_frequency_hz / 1e6:.1f} MHz — must be > 0"
        )

        assert self.frequency_step_hz > 0, (
            f"frequency_step_hz = {self.frequency_step_hz / 1e6:.4f} MHz — must be > 0"
        )

        assert self.number_of_averages >= 1, (
            f"number_of_averages = {self.number_of_averages} — must be >= 1"
        )


# OPX+-based Vector Signal Analyzer for passive RF sensing.
# Listen-only architecture: no DAC output, only ADC capture and demodulation.
# Receives all hardware dependencies via constructor injection.
# Does NOT own or manage the lifecycle of the QM or LO objects.
class VectorSignalAnalyzer:

    def __init__(
        self,
        quantum_machine,
        local_oscillator: ILocalOscillator,
        config: dict,
    ):
        self._quantum_machine = quantum_machine
        self._local_oscillator = local_oscillator
        self._config = config

    # Sweep IF frequencies to find emission peaks (spectrum analyzer mode).
    # Sets the LO frequency, builds and executes a QUA program, and returns
    # averaged I/Q data with derived power and phase.
    def emission_sweep(self, settings: EmissionSweepSettings) -> EmissionSweepResult:
        settings.validate()

        if_frequencies = settings.compute_if_frequencies()
        lo_frequency = settings.compute_lo_frequency()
        absolute_frequencies = settings.compute_absolute_frequencies()
        number_of_frequencies = len(if_frequencies)
        wait_cycles = max(4, settings.wait_between_points_ns // 4)

        # Set LO frequency
        self._local_oscillator.set_frequency(lo_frequency)

        # Build and execute QUA program
        sweep_program = self._build_emission_sweep_QUA_program(
            if_frequencies, settings.number_of_averages, wait_cycles
        )
        start_time = time.time()
        job = self._quantum_machine.execute(sweep_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch averaged I/Q from FPGA-side averaging
        i_averaged = np.array(result_handles.get("i_averaged").fetch_all())
        q_averaged = np.array(result_handles.get("q_averaged").fetch_all())

        # Compute power: incoherent average from averaged I/Q
        # (FPGA did coherent averaging; we compute power from the result)
        amplitude = np.sqrt(i_averaged**2 + q_averaged**2)
        power_watts = amplitude**2 / 50.0
        power_dbm_averaged = 10.0 * np.log10(power_watts * 1000.0)

        # Phase from averaged I/Q
        phase_radians_averaged = compute_phase_radians(i_averaged, q_averaged)

        return EmissionSweepResult(
            if_frequency_axis_hz=if_frequencies,
            absolute_frequency_axis_hz=absolute_frequencies,
            i_averaged=i_averaged,
            q_averaged=q_averaged,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            elapsed_seconds=elapsed_seconds,
        )

    # Capture a contiguous I/Q time series at a single IF frequency.
    # The NCO runs freely with NO phase resets and NO wait commands inside the
    # loop, preserving phase history for Allan deviation analysis.
    # Does NOT set the LO frequency — caller must set it before calling.
    def capture_emission_gapless(
        self,
        if_frequency_hz: float = 50e6,
        number_of_samples: int = 1_000_000,
    ) -> GaplessTrackingResult:
        if_frequency_hz_int = int(if_frequency_hz)

        gapless_program = self._build_gapless_QUA_program(
            if_frequency_hz_int, number_of_samples
        )
        start_time = time.time()
        job = self._quantum_machine.execute(gapless_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        i_raw = np.array(result_handles.get("i_raw").fetch_all())
        q_raw = np.array(result_handles.get("q_raw").fetch_all())

        # Sampling interval = readout pulse length from config
        sampling_interval_ns = self._config["pulses"]["readout_pulse"]["length"]

        return GaplessTrackingResult(
            i_raw=i_raw,
            q_raw=q_raw,
            sampling_interval_ns=sampling_interval_ns,
            if_frequency_hz=if_frequency_hz,
            elapsed_seconds=elapsed_seconds,
        )

    def _build_emission_sweep_QUA_program(
        self,
        if_frequencies: np.ndarray,
        number_of_averages: int,
        wait_cycles: int,
    ):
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
                    update_frequency("sensor", frequency_variable)
                    measure(
                        "readout",
                        "sensor",
                        None,
                        dual_demod.full("cos", "out1", "sin", "out2", i_result),
                        dual_demod.full("minus_sin", "out1", "cos", "out2", q_result),
                    )
                    wait(wait_cycles, "sensor")
                    save(i_result, i_stream)
                    save(q_result, q_stream)

            with stream_processing():
                i_stream.buffer(number_of_frequencies).average().save("i_averaged")
                q_stream.buffer(number_of_frequencies).average().save("q_averaged")

        return sweep_program

    def _build_gapless_QUA_program(
        self,
        if_frequency_hz: int,
        number_of_samples: int,
    ):
        with program() as gapless_program:
            sample_counter = declare(int)
            i_result = declare(fixed)
            q_result = declare(fixed)
            i_stream = declare_stream()
            q_stream = declare_stream()

            # Set IF frequency ONCE before the loop
            update_frequency("sensor", if_frequency_hz)

            # Gapless acquisition loop — NO wait(), NO reset_phase()
            # NCO runs freely to preserve phase history
            with for_(sample_counter, 0, sample_counter < number_of_samples, sample_counter + 1):
                measure(
                    "readout",
                    "sensor",
                    None,
                    dual_demod.full("cos", "out1", "sin", "out2", i_result),
                    dual_demod.full("minus_sin", "out1", "cos", "out2", q_result),
                )
                save(i_result, i_stream)
                save(q_result, q_stream)

            with stream_processing():
                i_stream.buffer(number_of_samples).save("i_raw")
                q_stream.buffer(number_of_samples).save("q_raw")

        return gapless_program
```

**Step 2: Commit**

```bash
git add vsa/vsa.py
git commit -m "feat(vsa): add VectorSignalAnalyzer with emission_sweep and capture_emission_gapless"
```

---

### Task 4: Create `vsa/__init__.py` — Module Exports

**Files:**
- Create: `vsa/__init__.py`

**Step 1: Write the file**

```python
# VSA module — OPX+-based Vector Signal Analyzer for passive RF sensing.
#
# Listen-only architecture: no DAC output, only ADC capture and demodulation.
# Used for sensing self-emitting sources like YIG oscillators.
#
# SignalCoreLO is NOT exported here because it requires the sc5511a
# hardware driver. Import it directly: from vna.signalcore import SignalCoreLO

from vsa.config import build_vsa_config
from vsa.results import EmissionSweepResult, GaplessTrackingResult
from vsa.vsa import EmissionSweepSettings, VectorSignalAnalyzer

__all__ = [
    "VectorSignalAnalyzer",
    "EmissionSweepSettings",
    "EmissionSweepResult",
    "GaplessTrackingResult",
    "build_vsa_config",
]
```

**Step 2: Commit**

```bash
git add vsa/__init__.py
git commit -m "feat(vsa): add module exports"
```

---

### Task 5: Verify imports work

**Step 1: Run a quick import check**

```bash
cd "C:\Users\AlexPHD\Dartmouth College Dropbox\Alexander Carney\ENTRAINMENT_uv"
uv run python -c "from vsa import VectorSignalAnalyzer, EmissionSweepSettings, EmissionSweepResult, GaplessTrackingResult, build_vsa_config; print('All VSA imports OK')"
```

Expected: `All VSA imports OK`

If QM imports fail (no hardware), that's expected — the import check confirms
the module structure is correct and all cross-references resolve.

**Step 2: Final commit if any fixups were needed**

---
