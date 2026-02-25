# Power Sweep & Unified Sweep API — Design

## Summary

Replace the current `sweep()` method with a unified `frequency_sweep()` that supports all
four measurement modes via one QUA program and one Python wrapper. Add power sweep capability
using QUA's `amp()` modifier. Replace `TraceResult` with `PowerFrequencySweep`.

## Naming

- **FrequencyTrace** — one single frequency sweep: `[n_frequencies]` of I/Q
- **FrequencyTraceSet** — N repeated traces at one power level: `[n_averages, n_frequencies]`
- **PowerFrequencySweep** — the full result cube: `[n_powers, n_averages, n_frequencies]`

These are conceptual names. Only `PowerFrequencySweep` is a dataclass. The other two are
array slices accessed via convenience properties.

## Data Model: PowerFrequencySweep

```python
@dataclass
class PowerFrequencySweep:
    # Axes
    power_axis_dbm: np.ndarray           # [n_powers]
    frequency_axis_hz: np.ndarray        # [n_frequencies]

    # Raw I/Q data — full cube
    # Axis order: [n_powers, n_averages, n_frequencies]
    i_raw: np.ndarray
    q_raw: np.ndarray

    # Derived per-trace (not averaged)
    # Axis order: [n_powers, n_averages, n_frequencies]
    power_dbm_per_trace: np.ndarray
    phase_radians_per_trace: np.ndarray

    # Averaged over the averaging axis (axis=1)
    # Shape: [n_powers, n_frequencies]
    power_dbm_averaged: np.ndarray
    phase_radians_averaged: np.ndarray

    # Timing
    elapsed_seconds: float
    sampling_time_per_average: float
```

### Convenience properties/methods

```python
# Get a FrequencyTraceSet (all averages at one power)
def frequency_trace_set(self, power_index=0) -> dict
    # Returns {"i": [n_avg, n_freq], "q": ..., "power_dbm": ..., "phase_radians": ...}

# Get the averaged trace at one power
def averaged_trace(self, power_index=0) -> dict
    # Returns {"power_dbm": [n_freq], "phase_radians": [n_freq]}

# Get homodyne data (all powers, all averages at one frequency)
def homodyne_trace_set(self, frequency_index=0) -> dict
    # Returns {"i": [n_powers, n_avg], "q": ..., "power_dbm": ..., "phase_radians": ...}
```

## QUA Program: Loop Order

```
for_each_(amplitude_variable, amplitude_scale_factors):       # outermost: power
    for_(averaging_counter, 0, < number_of_averages, +1):     # middle: averages
        for_(*from_array(frequency_variable, if_frequencies)): # innermost: frequency
            update_frequency("resonator", frequency_variable)
            measure("readout" * amp(amplitude_variable), "resonator", None,
                    dual_demod.full("cos", "out1", "sin", "out2", i_result),
                    dual_demod.full("minus_sin", "out1", "cos", "out2", q_result))
            wait(wait_cycles, "resonator")
            save(i_result, i_stream)
            save(q_result, q_stream)

stream_processing:
    i_stream.save_all("i_all")
    q_stream.save_all("q_all")
```

No `.average()` in stream processing — averaging happens in Python so we keep
per-trace data for Allan deviation analysis.

Reshape in Python: `[n_powers * n_averages * n_frequencies]` → `[n_powers, n_averages, n_frequencies]`

## dB to Linear Conversion

`amplitude_scale_factor = 10 ** (power_dbm / 20)`

- 0 dB = scale factor 1.0 = full config readout_amplitude
- -6 dB = scale factor ~0.5 = half amplitude
- +6 dB = scale factor ~2.0 = max (amp() limit is [-2, 2))

The user specifies powers in dB. The conversion happens in the Python wrapper before
building the QUA program.

## VNASettings Changes

Add one field:
- `power_dbm_list: list[float] | None = None` — if None, defaults to `[0.0]`

## Four Use Cases (all handled by one function)

1. **Frequency sweep** — `power_dbm_list=None`, normal span → n_powers=1
2. **Homodyne trace** — `span_frequency_hz=0`, `power_dbm_list=None` → n_powers=1, n_freq=1
3. **Frequency + power sweep** — `power_dbm_list=[...]`, normal span → full 2D
4. **Homodyne power sweep** — `power_dbm_list=[...]`, `span_frequency_hz=0` → n_freq=1

## Method Rename

- `sweep()` → `frequency_sweep()` (even though it returns power and phase too)
- `store_thru()` calls `frequency_sweep()` internally
- `_build_sweep_program()` stays as internal name

## Breaking Changes

- `TraceResult` deleted, replaced by `PowerFrequencySweep`
- `sweep()` renamed to `frequency_sweep()`
- All callers (basic_sweep.py, basic_baseline_sweep.py) need updating
- `BaselineCache` integration updated to work with new result type
