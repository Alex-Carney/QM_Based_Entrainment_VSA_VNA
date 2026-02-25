# Power Sweep & Unified Sweep API — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace `TraceResult` with `PowerFrequencySweep`, add power sweep via QUA `amp()`, rename `sweep()` to `frequency_sweep()`, and update all callers.

**Architecture:** One QUA program with triple-nested loop (power outer → averages middle → frequency inner). One Python wrapper (`frequency_sweep()`) handles all four use cases (frequency-only, homodyne, 2D power+frequency, homodyne+power). Stream processing uses `.save_all()` only — no `.average()` — so per-trace data is preserved for Allan deviation analysis.

**Tech Stack:** `qm-qua` (for_each_, amp), `numpy` (reshape, averaging), existing `vna/processing.py` helpers.

**Design doc:** `docs/plans/2026-02-25-power-sweep-design.md`

---

### Task 1: Replace TraceResult with PowerFrequencySweep

**Files:**
- Rewrite: `vna/results.py`

**Step 1: Rewrite results.py**

Replace the entire `TraceResult` dataclass with `PowerFrequencySweep`. The new dataclass has a 3D data cube `[n_powers, n_averages, n_frequencies]` and convenience methods for slicing.

```python
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


# Full result of a VNA acquisition: power × averages × frequency.
# For a simple frequency sweep (no power list), n_powers=1.
# For a homodyne measurement (span=0), n_frequencies=1.
@dataclass
class PowerFrequencySweep:

    # Amplitude scale factors in dB relative to config readout_amplitude.
    # 0 dB = full amplitude. Shape: [n_powers]
    power_axis_dbm: np.ndarray

    # Absolute RF frequencies in Hz. Shape: [n_frequencies]
    frequency_axis_hz: np.ndarray

    # Raw I quadrature. Shape: [n_powers, n_averages, n_frequencies]
    i_raw: np.ndarray

    # Raw Q quadrature. Shape: [n_powers, n_averages, n_frequencies]
    q_raw: np.ndarray

    # Power in dBm for every single trace. Shape: [n_powers, n_averages, n_frequencies]
    power_dbm_per_trace: np.ndarray

    # Unwrapped, detrended phase for every single trace. Shape: [n_powers, n_averages, n_frequencies]
    phase_radians_per_trace: np.ndarray

    # Incoherent average power in dBm. Shape: [n_powers, n_frequencies]
    power_dbm_averaged: np.ndarray

    # Averaged phase in radians. Shape: [n_powers, n_frequencies]
    phase_radians_averaged: np.ndarray

    # Total wall-clock time for the acquisition
    elapsed_seconds: float

    # Approximate time per single averaging pass
    sampling_time_per_average: float

    # Get all averages at one power level (a FrequencyTraceSet).
    # Returns dict with keys: i, q, power_dbm, phase_radians.
    # Each has shape [n_averages, n_frequencies].
    def frequency_trace_set(self, power_index: int = 0) -> dict:
        return {
            "i": self.i_raw[power_index],
            "q": self.q_raw[power_index],
            "power_dbm": self.power_dbm_per_trace[power_index],
            "phase_radians": self.phase_radians_per_trace[power_index],
        }

    # Get the averaged trace at one power level.
    # Returns dict with keys: power_dbm, phase_radians.
    # Each has shape [n_frequencies].
    def averaged_trace(self, power_index: int = 0) -> dict:
        return {
            "power_dbm": self.power_dbm_averaged[power_index],
            "phase_radians": self.phase_radians_averaged[power_index],
        }

    # Get all powers and averages at one frequency (a homodyne trace set).
    # Returns dict with keys: i, q, power_dbm, phase_radians.
    # Each has shape [n_powers, n_averages].
    def homodyne_trace_set(self, frequency_index: int = 0) -> dict:
        return {
            "i": self.i_raw[:, :, frequency_index],
            "q": self.q_raw[:, :, frequency_index],
            "power_dbm": self.power_dbm_per_trace[:, :, frequency_index],
            "phase_radians": self.phase_radians_per_trace[:, :, frequency_index],
        }
```

**Step 2: Commit**

```bash
git add vna/results.py
git commit -m "feat: replace TraceResult with PowerFrequencySweep dataclass"
```

---

### Task 2: Add power_dbm_list to VNASettings

**Files:**
- Modify: `vna/vna.py` (VNASettings class only, lines 30-77)

**Step 1: Add field and conversion method to VNASettings**

Add `power_dbm_list` field and a method to convert dB values to linear amplitude scale factors.

Add after the `if_min_hz` field (line 58):

```python
    # List of power levels in dB relative to config readout_amplitude.
    # 0 dB = full amplitude, -6 dB ≈ half amplitude, +6 dB ≈ double (max).
    # If None, defaults to [0.0] (single power level, full amplitude).
    power_dbm_list: list[float] | None = None

    # Convert power_dbm_list to linear amplitude scale factors for QUA amp().
    # 0 dB → 1.0, -6 dB → ~0.5, +6 dB → ~2.0.
    # amp() range is [-2, 2), so max is ~+6 dB.
    def compute_amplitude_scale_factors(self) -> np.ndarray:
        power_list = self.power_dbm_list if self.power_dbm_list is not None else [0.0]
        return np.array([10.0 ** (power_db / 20.0) for power_db in power_list])

    # Return the effective power_dbm_list (defaults to [0.0] if None).
    def compute_power_axis_dbm(self) -> np.ndarray:
        power_list = self.power_dbm_list if self.power_dbm_list is not None else [0.0]
        return np.array(power_list)
```

**Step 2: Commit**

```bash
git add vna/vna.py
git commit -m "feat: add power_dbm_list to VNASettings with dB-to-linear conversion"
```

---

### Task 3: Rewrite _build_sweep_QUA_program with triple-nested loop

**Files:**
- Modify: `vna/vna.py` (imports + `_build_sweep_QUA_program` method, lines 1-19 and 259-296)

**Step 1: Add QUA imports for amp and for_each_**

Update the `from qm.qua import` block (lines 7-19) to include `amp` and `for_each_`:

```python
from qm.qua import (
    amp,
    declare,
    declare_stream,
    dual_demod,
    fixed,
    for_,
    for_each_,
    measure,
    program,
    save,
    stream_processing,
    update_frequency,
    wait,
)
```

**Step 2: Rewrite _build_sweep_QUA_program**

Replace the entire method with a new version that takes amplitude scale factors and uses a triple-nested loop. The key change is:
- Outermost: `for_each_(amplitude_variable, amplitude_scale_factors)` — power
- Middle: `for_(averaging_counter, 0, < number_of_averages, +1)` — averages
- Innermost: `for_(*from_array(frequency_variable, if_frequencies))` — frequency

Stream processing: only `.save_all()`, no `.average()`.

```python
    def _build_sweep_QUA_program(
        self,
        if_frequencies: np.ndarray,
        number_of_averages: int,
        wait_cycles: int,
        amplitude_scale_factors: np.ndarray,
    ):
        with program() as sweep_program:
            averaging_counter = declare(int)
            frequency_variable = declare(int)
            amplitude_variable = declare(fixed)
            i_result = declare(fixed)
            q_result = declare(fixed)
            i_stream = declare_stream()
            q_stream = declare_stream()

            # Loop order: power (outer) → averages (middle) → frequency (inner).
            # Power is outside averaging so each power level gets its own trace set.
            with for_each_(amplitude_variable, amplitude_scale_factors.tolist()):
                with for_(averaging_counter, 0, averaging_counter < number_of_averages, averaging_counter + 1):
                    with for_(*from_array(frequency_variable, if_frequencies)):
                        update_frequency("resonator", frequency_variable)
                        measure(
                            "readout" * amp(amplitude_variable),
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

        return sweep_program
```

**Step 3: Commit**

```bash
git add vna/vna.py
git commit -m "feat: rewrite QUA program with triple-nested power/average/frequency loop"
```

---

### Task 4: Rename sweep() to frequency_sweep() and return PowerFrequencySweep

**Files:**
- Modify: `vna/vna.py` (the `sweep` method, lines 108-174)
- Modify: `vna/results.py` (import reference)

**Step 1: Update the import at top of vna.py**

Change `from vna.results import TraceResult` to:

```python
from vna.results import PowerFrequencySweep
```

**Step 2: Replace sweep() with frequency_sweep()**

Replace the entire `sweep` method. Key changes:
- Name: `frequency_sweep` instead of `sweep`
- Compute amplitude scale factors from settings
- Pass them to `_build_sweep_QUA_program`
- Only fetch `i_all` and `q_all` (no `i_averaged`/`q_averaged` — we compute those in Python)
- Reshape flat arrays to `[n_powers, n_averages, n_frequencies]`
- Return `PowerFrequencySweep`

```python
    # Run a frequency sweep (with optional power sweep) and return all data.
    # Sets the LO frequency, builds and executes a QUA program, collects
    # raw I/Q data, and computes power/phase from the 3D data cube.
    def frequency_sweep(self, settings: VNASettings) -> PowerFrequencySweep:
        if_frequencies = settings.compute_if_frequencies()
        lo_frequency = settings.compute_lo_frequency()
        absolute_frequencies = settings.compute_absolute_frequencies()
        number_of_frequencies = len(if_frequencies)
        wait_cycles = max(4, settings.wait_between_points_ns // 4)
        amplitude_scale_factors = settings.compute_amplitude_scale_factors()
        power_axis_dbm = settings.compute_power_axis_dbm()
        number_of_powers = len(amplitude_scale_factors)

        # Set LO frequency
        self._local_oscillator.set_frequency(lo_frequency)

        # Build and execute QUA program
        sweep_program = self._build_sweep_QUA_program(
            if_frequencies, settings.number_of_averages, wait_cycles, amplitude_scale_factors
        )
        start_time = time.time()
        job = self._quantum_machine.execute(sweep_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch flat arrays
        i_all_raw = result_handles.get("i_all").fetch_all()
        q_all_raw = result_handles.get("q_all").fetch_all()

        # Extract values from structured arrays if needed
        if hasattr(i_all_raw, "dtype") and i_all_raw.dtype.names is not None:
            i_all_raw = i_all_raw["value"]
        if hasattr(q_all_raw, "dtype") and q_all_raw.dtype.names is not None:
            q_all_raw = q_all_raw["value"]

        # Reshape to [n_powers, n_averages, n_frequencies]
        i_raw = np.array(i_all_raw).reshape(number_of_powers, settings.number_of_averages, number_of_frequencies)
        q_raw = np.array(q_all_raw).reshape(number_of_powers, settings.number_of_averages, number_of_frequencies)

        # Compute per-trace derived quantities (3D)
        power_dbm_per_trace = compute_power_dbm(i_raw, q_raw, settings.attenuation_db)
        phase_radians_per_trace = compute_phase_radians(i_raw, q_raw)

        # Compute averaged quantities over the averaging axis (axis=1)
        # Incoherent average: mean of linear power, then to dBm
        amplitude_all = np.sqrt(i_raw**2 + q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=1)
        power_dbm_averaged = (
            10.0 * np.log10(power_linear_averaged * 1000.0) + settings.attenuation_db
        )

        # Coherent average for phase: mean I and Q, then phase
        i_averaged = np.mean(i_raw, axis=1)
        q_averaged = np.mean(q_raw, axis=1)
        phase_radians_averaged = compute_phase_radians(i_averaged, q_averaged)

        return PowerFrequencySweep(
            power_axis_dbm=power_axis_dbm,
            frequency_axis_hz=absolute_frequencies,
            i_raw=i_raw,
            q_raw=q_raw,
            power_dbm_per_trace=power_dbm_per_trace,
            phase_radians_per_trace=phase_radians_per_trace,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            elapsed_seconds=elapsed_seconds,
            sampling_time_per_average=elapsed_seconds / max(settings.number_of_averages, 1),
        )
```

**Step 3: Commit**

```bash
git add vna/vna.py
git commit -m "feat: rename sweep() to frequency_sweep(), return PowerFrequencySweep"
```

---

### Task 5: Update store_thru() and apply_baseline() for PowerFrequencySweep

**Files:**
- Modify: `vna/vna.py` (store_thru, apply_baseline, stored_baseline type, has_baseline)

**Step 1: Update stored baseline type and store_thru**

Change `_stored_baseline` type from `TraceResult | None` to `PowerFrequencySweep | None`.
Update `store_thru()` to call `frequency_sweep()` and index into the first power level for baseline storage (baselines are always single-power).

```python
    def __init__(
        self,
        quantum_machine,
        local_oscillator: ILocalOscillator,
        config: dict,
        baseline_cache=None,
    ):
        self._quantum_machine = quantum_machine
        self._local_oscillator = local_oscillator
        self._config = config
        self._stored_baseline: PowerFrequencySweep | None = None
        self._baseline_cache = baseline_cache

    @property
    def has_baseline(self) -> bool:
        return self._stored_baseline is not None

    @property
    def baseline(self) -> PowerFrequencySweep | None:
        return self._stored_baseline

    # Run a sweep and store the result as a baseline reference.
    # Uses power_index=0 for the baseline (store-thru is always single power).
    # If a BaselineCache is attached, also persists to the cache DB.
    def store_thru(self, settings: VNASettings) -> None:
        self._stored_baseline = self.frequency_sweep(settings)
        if self._baseline_cache is not None:
            self._baseline_cache.store(
                self._stored_baseline.frequency_axis_hz,
                self._stored_baseline.power_dbm_averaged[0],
                self._stored_baseline.phase_radians_averaged[0],
            )
```

**Step 2: Update apply_baseline**

Replace the entire `apply_baseline` method. Key changes:
- Accepts `PowerFrequencySweep`, returns `PowerFrequencySweep`
- Cache path: broadcasts baseline `[n_freq]` across all power levels
- In-memory path: same broadcast, uses complex division on the first-power averaged I/Q

```python
    # Subtract baseline from result.
    # If a BaselineCache is attached, retrieves an interpolated baseline
    # and subtracts in dB/radians domain (works with any frequency grid).
    # Falls back to in-memory baseline with complex division if no cache.
    # Raises ValueError if neither cache nor in-memory baseline exists.
    def apply_baseline(self, result: PowerFrequencySweep) -> PowerFrequencySweep:
        if self._baseline_cache is not None:
            baseline_power, baseline_phase = self._baseline_cache.retrieve(
                result.frequency_axis_hz
            )
            # Broadcast baseline [n_freq] across power axis [n_powers, n_freq]
            corrected_power_averaged = result.power_dbm_averaged - baseline_power
            corrected_phase_averaged = result.phase_radians_averaged - baseline_phase
            # Broadcast baseline [n_freq] across [n_powers, n_averages, n_freq]
            corrected_power_per_trace = result.power_dbm_per_trace - baseline_power
            corrected_phase_per_trace = result.phase_radians_per_trace - baseline_phase

            return PowerFrequencySweep(
                power_axis_dbm=result.power_axis_dbm,
                frequency_axis_hz=result.frequency_axis_hz,
                i_raw=result.i_raw,
                q_raw=result.q_raw,
                power_dbm_per_trace=corrected_power_per_trace,
                phase_radians_per_trace=corrected_phase_per_trace,
                power_dbm_averaged=corrected_power_averaged,
                phase_radians_averaged=corrected_phase_averaged,
                elapsed_seconds=result.elapsed_seconds,
                sampling_time_per_average=result.sampling_time_per_average,
            )

        if self._stored_baseline is None:
            raise ValueError("No baseline stored. Call store_thru() first.")

        baseline = self._stored_baseline

        # In-memory fallback: complex division using baseline's first power level
        baseline_i_averaged = np.mean(baseline.i_raw[0], axis=0)
        baseline_q_averaged = np.mean(baseline.q_raw[0], axis=0)

        # Correct raw I/Q for every power and every trace
        corrected_i_raw = np.empty_like(result.i_raw)
        corrected_q_raw = np.empty_like(result.q_raw)
        for power_index in range(result.i_raw.shape[0]):
            corrected_i_raw[power_index], corrected_q_raw[power_index] = compute_baseline_corrected(
                result.i_raw[power_index], result.q_raw[power_index],
                baseline_i_averaged, baseline_q_averaged,
            )

        # Recompute derived quantities from corrected I/Q
        power_dbm_per_trace = compute_power_dbm(corrected_i_raw, corrected_q_raw)
        phase_radians_per_trace = compute_phase_radians(corrected_i_raw, corrected_q_raw)

        amplitude_all = np.sqrt(corrected_i_raw**2 + corrected_q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=1)
        power_dbm_averaged = 10.0 * np.log10(power_linear_averaged * 1000.0)

        corrected_i_averaged = np.mean(corrected_i_raw, axis=1)
        corrected_q_averaged = np.mean(corrected_q_raw, axis=1)
        phase_radians_averaged = compute_phase_radians(corrected_i_averaged, corrected_q_averaged)

        return PowerFrequencySweep(
            power_axis_dbm=result.power_axis_dbm,
            frequency_axis_hz=result.frequency_axis_hz,
            i_raw=corrected_i_raw,
            q_raw=corrected_q_raw,
            power_dbm_per_trace=power_dbm_per_trace,
            phase_radians_per_trace=phase_radians_per_trace,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            elapsed_seconds=result.elapsed_seconds,
            sampling_time_per_average=result.sampling_time_per_average,
        )
```

**Step 3: Commit**

```bash
git add vna/vna.py
git commit -m "feat: update store_thru and apply_baseline for PowerFrequencySweep"
```

---

### Task 6: Update __init__.py exports

**Files:**
- Modify: `vna/__init__.py`

**Step 1: Replace TraceResult with PowerFrequencySweep**

```python
from vna.baseline_cache import BaselineCache
from vna.config import build_config
from vna.lo import ILocalOscillator
from vna.processing import compute_baseline_corrected, compute_phase_radians, compute_power_dbm
from vna.results import PowerFrequencySweep
from vna.vna import VNASettings, VectorNetworkAnalyzer

__all__ = [
    "VectorNetworkAnalyzer",
    "VNASettings",
    "PowerFrequencySweep",
    "ILocalOscillator",
    "BaselineCache",
    "build_config",
    "compute_power_dbm",
    "compute_phase_radians",
    "compute_baseline_corrected",
]
```

**Step 2: Commit**

```bash
git add vna/__init__.py
git commit -m "feat: export PowerFrequencySweep instead of TraceResult"
```

---

### Task 7: Update basic_sweep.py for new API

**Files:**
- Modify: `260225_VNA_API_testing/basic_sweep.py`

**Step 1: Update imports and method call**

Changes:
- Import `PowerFrequencySweep` instead of `TraceResult` (if it was imported — it isn't, but the code references `result` attributes)
- `vna.sweep(settings)` → `vna.frequency_sweep(settings)`
- `result.power_dbm_averaged` → `result.power_dbm_averaged[0]` (index into first power level)
- `result.phase_radians_averaged` → `result.phase_radians_averaged[0]` (same)

The key line changes:
```python
# Old
result = vna.sweep(settings)
# New
result = vna.frequency_sweep(settings)

# Old
power_axis.plot(frequencies_ghz, result.power_dbm_averaged)
# New
power_axis.plot(frequencies_ghz, result.power_dbm_averaged[0])

# Old
phase_axis.plot(frequencies_ghz, np.degrees(result.phase_radians_averaged))
# New
phase_axis.plot(frequencies_ghz, np.degrees(result.phase_radians_averaged[0]))
```

**Step 2: Commit**

```bash
git add 260225_VNA_API_testing/basic_sweep.py
git commit -m "fix: update basic_sweep.py for frequency_sweep() and PowerFrequencySweep"
```

---

### Task 8: Update basic_baseline_sweep.py for new API

**Files:**
- Modify: `260225_VNA_API_testing/basic_baseline_sweep.py`

**Step 1: Update all sweep calls and result access**

Changes throughout the file:
- `vna.sweep(settings)` → `vna.frequency_sweep(settings)` (line 62)
- `narrow_vna.sweep(narrow_settings)` → `narrow_vna.frequency_sweep(narrow_settings)` (line 127)
- All `.power_dbm_averaged` → `.power_dbm_averaged[0]`
- All `.phase_radians_averaged` → `.phase_radians_averaged[0]`

Affected lines (each `raw_result.power_dbm_averaged` etc.):
- Lines 73, 78: power plots
- Lines 83, 89: phase plots
- Lines 136, 141: narrow power plots
- Lines 148, 154: narrow phase plots

**Step 2: Commit**

```bash
git add 260225_VNA_API_testing/basic_baseline_sweep.py
git commit -m "fix: update basic_baseline_sweep.py for frequency_sweep() and PowerFrequencySweep"
```

---

## Notes

- **No `.average()` in stream processing.** All averaging is done in Python after reshape. This preserves per-trace data for Allan deviation.
- **`for_each_` needs a Python list**, not a numpy array. Use `.tolist()` on the amplitude scale factors array.
- **`amp()` range is [-2, 2).** Max power is ~+6 dB. The plan does not add validation — user responsibility.
- **Baseline always uses power_index=0.** Store-thru captures at whatever powers are in settings, but stores only the first power level's averaged data to the cache.
- **numpy broadcasting handles the baseline subtraction.** `[n_powers, n_frequencies] - [n_frequencies]` and `[n_powers, n_averages, n_frequencies] - [n_frequencies]` both broadcast correctly.
