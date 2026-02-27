# VSA Module Design — Vector Signal Analyzer for YIG Oscillator Sensing

Date: 2026-02-27

## Context

We need a Vector Signal Analyzer (VSA) module for classical RF sensing of a self-emitting
YIG oscillator. Unlike the VNA, this is a **listen-only architecture** — the OPX DACs are
physically disconnected. The physical setup: YIG oscillator + external LO feed into a
readout IQ mixer, whose IF outputs go through pre-amps into OPX analog inputs 1 and 2.

## Architecture Decision: Outputs-Only Element

The QM config element ("sensor") uses ONLY `outputs` mapped to analog inputs.
No `mixInputs`, no `singleInput`, no `mixers` block. Dummy 0.0 waveforms are included
because QUA requires them for measurement pulse timing, but nothing drives the DACs.

If QM's config validator rejects this at runtime, fallback is to add a minimal
`singleInput` pointing to an unused analog output with 0.0 waveform.

## Module Structure

```
vsa/
  __init__.py          # exports
  config.py            # build_vsa_config()
  results.py           # EmissionSweepResult, GaplessTrackingResult
  vsa.py               # VectorSignalAnalyzer class, EmissionSweepSettings
```

Reuses `ILocalOscillator` from `vna.lo` (import, don't duplicate).

## Config: `build_vsa_config()`

Parameters:
- `sensor_intermediate_frequency_hz: float = 50e6`
- `readout_length_ns: int = 10_000` (10 us, 100 kHz effective sample rate)
- `time_of_flight_ns: int = 24` (hardware minimum)
- `smearing_ns: int = 0`
- `analog_input_offset_1: float = 0.0`
- `analog_input_offset_2: float = 0.0`
- `analog_input_gain_db: int = 0`

Element "sensor":
- `intermediate_frequency` from parameter
- `outputs`: out1 -> (con1, 1), out2 -> (con1, 2)
- `operations`: readout -> readout_pulse
- Pulse: dummy 0.0 constant waveforms for I/Q, standard cos/sin/minus_sin weights
- No mixInputs, no mixers block

## Data Structures

### EmissionSweepResult
- `if_frequency_axis_hz: np.ndarray` — [n_frequencies]
- `absolute_frequency_axis_hz: np.ndarray` — [n_frequencies], IF + LO
- `i_averaged: np.ndarray` — [n_frequencies], coherent mean
- `q_averaged: np.ndarray` — [n_frequencies], coherent mean
- `power_dbm_averaged: np.ndarray` — [n_frequencies], incoherent average
- `phase_radians_averaged: np.ndarray` — [n_frequencies]
- `elapsed_seconds: float`

### GaplessTrackingResult
- `i_raw: np.ndarray` — [n_samples], contiguous time series
- `q_raw: np.ndarray` — [n_samples], contiguous time series
- `sampling_interval_ns: int` — readout pulse length (10,000 ns)
- `if_frequency_hz: float` — the parked IF frequency
- `elapsed_seconds: float`

## VectorSignalAnalyzer Class

Constructor mirrors VNA:
```python
VectorSignalAnalyzer(quantum_machine, local_oscillator, config)
```

### Method A: emission_sweep(settings) -> EmissionSweepResult

Settings via `EmissionSweepSettings` dataclass (mirrors VNASettings, no power sweep):
- center_frequency_hz, span_frequency_hz, frequency_step_hz (1 MHz default)
- number_of_averages (100 default), wait_between_points_ns (10,000 default)
- if_min_hz (50 MHz default)
- Same compute_lo/if/absolute methods and validate() as VNASettings

QUA program: outer averaging loop, inner frequency loop.
Stream processing uses .buffer(n_freq).average().save() — averages on FPGA.
Sets LO frequency via local_oscillator.set_frequency().

### Method B: capture_emission_gapless(if_frequency_hz, number_of_samples) -> GaplessTrackingResult

Direct parameters (no settings object):
- if_frequency_hz: float = 50e6
- number_of_samples: int = 1_000_000

QUA program critical constraints:
- update_frequency("sensor", freq) BEFORE the loop (set once)
- Inside loop: ONLY measure() + save(). NO wait(), NO reset_phase()
- NCO runs freely to preserve phase history for Allan deviation
- Stream: .buffer(number_of_samples).save()

Does NOT set LO frequency — caller must set it before calling this method,
since this method only controls the IF. (Same as how the VNA's noise_floor_sweep
does not set LO.)
