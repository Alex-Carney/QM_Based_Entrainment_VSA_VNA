# VNA Module Design

**Date:** 2026-02-25
**Status:** Approved

## Overview

A VNA (Vector Network Analyzer) module that uses the QM OPX+ as a software-defined VNA for
room-temperature RF/microwave spectroscopy. This module is a Python API — no GUI.
A GUI and experiment scripts will consume this API later.

## Design Principles

1. **Simplicity** — minimal QUA code, constant waveforms, `demod.full` only
2. **No shorthand names** — all variables fully descriptive
3. **Interfaces prefixed with `I`** — e.g. `ILocalOscillator`
4. **Composition over ownership** — VNA does NOT create or destroy the LO or QM objects
5. **All raw data returned** — every individual average is available for Allan deviation analysis

## File Structure

```
vna/
    __init__.py          # Exports: VectorNetworkAnalyzer, VNASettings, TraceResult,
                         #          ILocalOscillator, SignalCoreLO, build_config
    config.py            # build_config() → minimal QM config dict
    lo.py                # ILocalOscillator protocol + SignalCoreLO implementation
    vna.py               # VectorNetworkAnalyzer class
    results.py           # TraceResult dataclass
```

## LO Interface (`lo.py`)

```python
@runtime_checkable
class ILocalOscillator(Protocol):
    def set_frequency(self, frequency_hz: float) -> None: ...
    def set_power(self, power_dbm: float) -> None: ...
    def set_output(self, enabled: bool) -> None: ...

class SignalCoreLO:
    def __init__(self, serial_number: str): ...
    def set_frequency(self, frequency_hz: float) -> None: ...
    def set_power(self, power_dbm: float) -> None: ...
    def set_output(self, enabled: bool) -> None: ...
    def close(self) -> None: ...  # NOT on protocol — VNA never calls this
```

- SignalCore import is lazy (inside `__init__`)
- VNA receives an already-instantiated LO via constructor injection
- VNA never calls `close()` on the LO

## Settings Dataclass (`vna.py`)

```python
@dataclass
class VNASettings:
    center_frequency_hz: float
    span_frequency_hz: float
    frequency_step_hz: float = 1e6
    number_of_averages: int = 100
    readout_length_ns: int = 1000
    readout_amplitude: float = 0.2
    wait_between_points_ns: int = 10000
    attenuation_db: float = 0.0
    if_min_hz: float = 2e6
```

- Uses center/span scheme (not start/stop)
- `if_min_hz` is the minimum IF the OPX supports (default 2 MHz)
- `attenuation_db` is added to dBm conversion to account for external attenuation

## Result Dataclass (`results.py`)

```python
@dataclass
class TraceResult:
    frequency_axis_hz: np.ndarray        # [n_frequencies]
    i_raw: np.ndarray                     # [n_averages, n_frequencies]
    q_raw: np.ndarray                     # [n_averages, n_frequencies]
    i_averaged: np.ndarray                # [n_frequencies]
    q_averaged: np.ndarray                # [n_frequencies]
    power_dbm_averaged: np.ndarray        # [n_frequencies]
    phase_radians_averaged: np.ndarray    # [n_frequencies]
    power_dbm_per_sweep: np.ndarray       # [n_averages, n_frequencies]
    phase_radians_per_sweep: np.ndarray   # [n_averages, n_frequencies]
    elapsed_seconds: float
    sampling_time_per_average: float
```

- Raw per-sweep data enables Allan deviation analysis
- Power computed from incoherent average: mean(|S|^2) converted to dBm
- Phase is unwrapped and detrended

## VNA Class (`vna.py`)

```python
class VectorNetworkAnalyzer:
    def __init__(self, quantum_machine, local_oscillator: ILocalOscillator, config: dict):
        """Injected dependencies — VNA owns nothing."""

    def sweep(self, settings: VNASettings) -> TraceResult:
        """Run a frequency sweep. Returns all data including per-sweep raw I/Q."""

    def store_thru(self, settings: VNASettings) -> None:
        """Run a sweep and store as baseline reference."""

    def clear_baseline(self) -> None:
        """Clear stored baseline."""

    def apply_baseline(self, result: TraceResult) -> TraceResult:
        """Subtract baseline in complex domain, return new TraceResult."""

    @property
    def has_baseline(self) -> bool: ...

    @property
    def baseline(self) -> TraceResult | None: ...
```

### sweep() implementation

1. Compute `lo_frequency = center - span/2 - if_min`
2. Compute IF frequencies: `np.arange(if_min, if_min + span + step/2, step)`
3. Set LO frequency via injected `local_oscillator.set_frequency(lo_frequency)`
4. Build QUA program (see below)
5. Execute on injected `quantum_machine`
6. Fetch all four streams
7. Reshape raw data to `[n_averages, n_frequencies]`
8. Compute power (dBm) and phase (unwrapped, detrended)
9. Return `TraceResult`

### QUA Program

```python
with program() as sweep_program:
    n = declare(int)
    f = declare(int)
    i_result = declare(fixed)
    q_result = declare(fixed)
    i_stream = declare_stream()
    q_stream = declare_stream()

    with for_(n, 0, n < number_of_averages, n + 1):
        with for_(*from_array(f, frequencies)):
            update_frequency("resonator", f)
            measure("readout", "resonator", None,
                    dual_demod.full("cos", "out1", "sin", "out2", i_result),
                    dual_demod.full("minus_sin", "out1", "cos", "out2", q_result))
            wait(wait_cycles)
            save(i_result, i_stream)
            save(q_result, q_stream)

    with stream_processing():
        i_stream.save_all("i_all")
        q_stream.save_all("q_all")
        i_stream.buffer(n_frequencies).average().save("i_averaged")
        q_stream.buffer(n_frequencies).average().save("q_averaged")
```

### Post-processing

```python
# Per-sweep
complex_signal = i_raw + 1j * q_raw
amplitude = np.abs(complex_signal)
power_linear = amplitude**2 / 50.0
power_dbm_per_sweep = 10 * np.log10(power_linear * 1000) + attenuation_db
phase_per_sweep = detrend(unwrap(angle(complex_signal)))

# Averaged
power_linear_averaged = np.mean(power_linear, axis=0)
power_dbm_averaged = 10 * np.log10(power_linear_averaged * 1000) + attenuation_db
phase_averaged = detrend(unwrap(angle(i_averaged + 1j * q_averaged)))
```

### Baseline subtraction (apply_baseline)

Subtraction happens in the complex domain:
```python
corrected_complex = (result_I + 1j * result_Q) / (baseline_I + 1j * baseline_Q)
```
Then recompute power/phase from the corrected complex signal.

## Config Builder (`config.py`)

```python
def build_config(
    resonator_lo_frequency_hz=6e9,
    resonator_if_frequency_hz=0.0,
    readout_length_ns=1000,
    readout_amplitude=0.2,
    time_of_flight_ns=352,
    smearing_ns=0,
    mixer_correction=(1.0, 0.0, 0.0, 1.0),
    analog_input_offset_1=0.0,
    analog_input_offset_2=0.0,
    analog_output_offset_i=0.0,
    analog_output_offset_q=0.0,
    analog_input_gain_db=0,
) -> dict:
```

Produces a minimal config with:
- One controller (`con1`, type `opx1`)
- One element (`resonator`) with mixInputs on ports 3/4, outputs on inputs 1/2
- One measurement pulse (`readout`) with constant waveform
- Integration weights: cos, sin, minus_sin (auto-sized to readout_length)
- Digital waveform: ON
- One mixer entry

No qubit, no DRAG, no gaussian pulses.

## Usage Example

```python
from vna import (VectorNetworkAnalyzer, VNASettings, SignalCoreLO,
                  build_config, ILocalOscillator)
from qm import QuantumMachinesManager

# 1. Set up hardware (user owns these objects)
local_oscillator = SignalCoreLO("10002F3E")
local_oscillator.set_power(15)
local_oscillator.set_output(True)

config = build_config(readout_length_ns=1000, readout_amplitude=0.2)
qmm = QuantumMachinesManager(host="192.168.88.10")
quantum_machine = qmm.open_qm(config)

# 2. Create VNA (injected dependencies)
vna = VectorNetworkAnalyzer(quantum_machine, local_oscillator, config)

# 3. Define sweep and run
settings = VNASettings(
    center_frequency_hz=6e9,
    span_frequency_hz=200e6,
    frequency_step_hz=0.5e6,
    number_of_averages=500,
)

result = vna.sweep(settings)

# 4. Use results
import matplotlib.pyplot as plt
fig, (ax1, ax2) = plt.subplots(2, 1)
ax1.plot(result.frequency_axis_hz / 1e9, result.power_dbm_averaged)
ax1.set_ylabel("Power [dBm]")
ax2.plot(result.frequency_axis_hz / 1e9, result.phase_radians_averaged)
ax2.set_ylabel("Phase [rad]")
ax2.set_xlabel("Frequency [GHz]")

# 5. Baseline calibration
vna.store_thru(settings)
result = vna.sweep(settings)
corrected = vna.apply_baseline(result)

# 6. Cleanup (user's responsibility)
local_oscillator.set_output(False)
local_oscillator.close()
quantum_machine.close()
```
