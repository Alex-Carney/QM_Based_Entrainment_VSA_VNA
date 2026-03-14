# Composite Phase Noise Capture — Design Spec

**Date:** 2026-03-13
**Status:** Draft

---

## Problem

The VSA's existing `capture_emission_gapless` method demodulates I/Q on the
FPGA in real time, streaming only 2 values per sample. This enables captures of
10M+ samples but is limited to a minimum readout of ~1000 ns (1 MHz sample
rate, 500 kHz Nyquist). Below 1000 ns, the per-sample `save()` overhead inside
the QUA loop creates timing gaps that corrupt phase coherence — producing
invalid Allan deviation and PSD plots.

Phase noise analysis requires spectral coverage from near-DC offsets (< 1 Hz)
to multi-MHz offsets (> 1 MHz). No single OPX acquisition mode can cover this
range:

- **FPGA demod (gapless):** Runs indefinitely but maxes out at ~500 kHz offset.
- **Raw ADC:** Captures at the full 1 GSPS hardware rate but is limited in
  duration by FPGA stream buffer memory.

The solution is a two-tier "patching" approach — identical to how commercial
phase noise analyzers (Keysight E5052B, R&S FSWP) work.

---

## Design

### Overview

Add a third VSA acquisition mode (`capture_raw_adc_burst`) that captures raw
ADC samples at 1 GSPS, plus an orchestrator method
(`capture_composite_phase_noise`) that runs both tiers and stitches the PSDs.

| Tier | Method | Sample rate | Duration | Offset coverage |
|------|--------|-------------|----------|-----------------|
| Fast | `capture_raw_adc_burst` | ~10 MHz effective (after software demod from 1 GSPS) | ~1-10 ms | ~1 kHz to ~5 MHz |
| Slow | `capture_emission_gapless` | 1 MHz (FPGA demod) | 10+ seconds | ~0.1 Hz to ~500 kHz |

Overlap region (~1 kHz to 500 kHz) is validated for consistency, then hard-cut
at a configurable crossover frequency.

### Architecture

```
VectorSignalAnalyzer (vsa/vsa.py)
  - capture_raw_adc_burst()         → RawADCBurstResult
  (Note: all new files follow CLAUDE.md conventions: # comments, long
   descriptive variable names, all imports at top of file)
  - capture_emission_gapless()      → GaplessTrackingResult  (existing)
  - capture_composite_phase_noise() → CompositePhaseNoiseResult
        |
        | delegates signal processing to:
        v
frequency_stability/
  - software_demodulation.py  → demodulate_raw_adc()
  - psd_stitching.py          → compute_and_stitch_phase_noise()
```

The VSA stays acquisition-focused. Signal processing lives in
`frequency_stability/`. The orchestrator on VSA is a thin wrapper that calls
both captures and delegates PSD computation/stitching to `frequency_stability/`.

---

### Result Types (vsa/results.py)

```python
@dataclass
class RawADCBurstResult:

    # Raw ADC samples from analog input 1. Shape: [n_samples]
    adc_input_1: np.ndarray

    # Raw ADC samples from analog input 2. Shape: [n_samples]
    adc_input_2: np.ndarray

    # Native ADC sample interval in nanoseconds (1 ns at 1 GSPS)
    adc_sample_interval_ns: int

    # The IF frequency the NCO was parked at during capture
    if_frequency_hz: float

    # Total wall-clock time for the acquisition
    elapsed_seconds: float


@dataclass
class CompositePhaseNoiseResult:

    # Offset frequency axis in Hz (stitched). Shape: [n_points]
    offset_frequency_hz: np.ndarray

    # Single-sideband phase noise L(f) in dBc/Hz. Shape: [n_points]
    phase_noise_dbc_per_hz: np.ndarray

    # The individual tier results, kept for inspection/debugging
    raw_adc_result: RawADCBurstResult
    gapless_result: GaplessTrackingResult

    # Total wall-clock time for both captures
    elapsed_seconds: float
```

Follows existing conventions: `#` comments above fields, `Shape:` annotations,
`elapsed_seconds` last, field names match `RawADCResult` in `vna/results.py`.

---

### Config Changes (vsa/config.py)

Add a `burst_readout_length_ns` parameter to `build_vsa_config()`. This creates
a second pulse definition (`"burst_readout_pulse"`) alongside the existing
`"readout_pulse"`. Both pulses are defined in a single config so the quantum
machine does not need to be re-initialized when switching between modes.

```python
def build_vsa_config(
    sensor_intermediate_frequency_hz: float = 50e6,
    readout_length_ns: int = 50_000,
    burst_readout_length_ns: int = 1_000_000,   # NEW — 1 ms default
    window_type: WindowType = WindowType.HANN,
    # ... existing params unchanged
) -> dict:
```

The burst pulse:
- Operation: `"measurement"`
- Length: `burst_readout_length_ns`
- Waveform: `"zero_waveform"` (same dummy DAC waveform — listen-only)
- Integration weights: rectangular only (raw ADC mode ignores weights, but QM
  config schema requires them)
- Digital marker: `"ON"` (required for `adc_trace=True` to gate ADC capture)
- Registered as operation `"burst_readout"` on the `"sensor"` element

---

### Raw ADC Burst Method (vsa/vsa.py)

```python
def capture_raw_adc_burst(
    self,
    if_frequency_hz: float = 50e6,
) -> RawADCBurstResult:
```

The burst duration is determined by the `burst_readout_length_ns` parameter
set at config build time — read from
`self._config["pulses"]["burst_readout_pulse"]["length"]`. This is consistent
with how `capture_emission_gapless` reads its readout length from the config
(line 223 of current `vsa.py`). No sync problem between method params and
config.

**QUA program:**

```python
with program() as burst_program:
    adc_stream = declare_stream(adc_trace=True)
    update_frequency("sensor", int(if_frequency_hz))
    measure("burst_readout", "sensor", adc_stream)

    with stream_processing():
        adc_stream.input1().save("adc_input_1")
        adc_stream.input2().save("adc_input_2")
```

Single `measure()` call — no loop, no `save()` overhead, no timing gaps. The
FPGA captures raw samples at 1 GSPS for the pulse duration, buffers them, and
ships them to the PC after the measurement completes.

**Note:** The FPGA buffer size for raw ADC on OPX+ is not precisely documented.
The maximum burst duration needs empirical testing. Expected range: 1-10 ms.
If the FPGA rejects a burst as too long, the QM compilation/execution will
raise an error.

---

### Software Demodulation (frequency_stability/software_demodulation.py)

New file.

```python
def demodulate_raw_adc(
    raw_adc: np.ndarray,
    if_frequency_hz: float,
    adc_sample_rate_hz: float = 1e9,
    effective_sample_rate_hz: float = 10e6,
) -> tuple[np.ndarray, np.ndarray, float]:
    # Returns (i_decimated, q_decimated, effective_sample_interval_ns)
```

**Single-channel demodulation:** The function takes one raw ADC channel (a
real-valued signal at IF frequency) and produces baseband I/Q via software
cos/sin mixing. The second ADC channel (`adc_input_2`) is stored in the result
for diagnostic use but is not used in the demod pipeline. Both OPX+ ADC inputs
carry the same IF-frequency signal from the mixer; the FPGA normally separates
them into I/Q via `dual_demod`, but in raw ADC mode we do that in software.

**Steps:**

1. Build time axis: `t = np.arange(len(raw_adc)) / adc_sample_rate_hz`
2. Demodulate to baseband:
   - `i_baseband = raw_adc * np.cos(2 * np.pi * if_frequency_hz * t)`
   - `q_baseband = raw_adc * np.sin(2 * np.pi * if_frequency_hz * t)`
3. Compute decimation factor: `int(adc_sample_rate_hz / effective_sample_rate_hz)`
   (e.g., 1 GSPS / 10 MHz = 100)
4. Apply anti-alias filter + decimate using `scipy.signal.decimate`:
   - For large decimation factors (> 13), apply in stages
     (e.g., factor 100 = decimate by 10 twice)
   - `scipy.signal.decimate` handles filter design internally
     (Chebyshev Type I IIR by default, good stopband rejection)
5. Return `(i_decimated, q_decimated, effective_sample_interval_ns)`

**Performance:** At 1M raw samples, the cos/sin multiply + filter + decimate
takes ~50-100 ms on a modern CPU. Negligible compared to acquisition time.

**Parameters are general-purpose:** Takes raw arrays and scalars, not result
objects. The orchestrator unpacks `RawADCBurstResult` fields when calling.

---

### PSD Stitching (frequency_stability/psd_stitching.py)

New file.

```python
def compute_and_stitch_phase_noise(
    fast_i: np.ndarray,
    fast_q: np.ndarray,
    fast_sample_rate_hz: float,
    slow_i: np.ndarray,
    slow_q: np.ndarray,
    slow_sample_rate_hz: float,
    crossover_frequency_hz: float = 10_000.0,
    fast_welch_nperseg: int = 1024,
    slow_welch_nperseg: int = 8192,
    overlap_tolerance_db: float = 3.0,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (offset_frequency_hz, phase_noise_dbc_per_hz)
```

**Steps:**

1. For each tier (fast and slow):
   - Compute instantaneous phase: `np.unwrap(np.arctan2(q, i))`
   - Remove linear trend (carrier frequency drift): `np.polyfit` + subtract
   - Compute one-sided PSD of phase residuals: `scipy.signal.welch`
     (using `fast_welch_nperseg` for fast tier, `slow_welch_nperseg` for slow
     tier — fast tier has ~10k samples so needs smaller segments)
   - Convert to L(f): `10 * np.log10(psd_rad2 / 2.0)`
2. Validate overlap: check that the two PSDs agree within
   `overlap_tolerance_db` (default 3 dB) in the overlap region. Print a
   warning if they diverge — could indicate non-stationarity or calibration
   mismatch between captures.
3. Hard cut at `crossover_frequency_hz`:
   - Slow tier: all points where `f < crossover_frequency_hz`
   - Fast tier: all points where `f >= crossover_frequency_hz`
4. Concatenate and return.

**Parameters are general-purpose:** Takes I/Q arrays and sample rates, not
result objects.

---

### Orchestrator Method (vsa/vsa.py)

```python
def capture_composite_phase_noise(
    self,
    if_frequency_hz: float = 50e6,
    effective_sample_rate_hz: float = 10e6,
    gapless_number_of_samples: int = 10_000_000,
    crossover_frequency_hz: float = 10_000.0,
    fast_welch_nperseg: int = 1024,
    slow_welch_nperseg: int = 8192,
) -> CompositePhaseNoiseResult:
```

**Steps:**

1. `raw_adc_result = self.capture_raw_adc_burst(if_frequency_hz)`
2. `fast_i, fast_q, fast_interval = demodulate_raw_adc(raw_adc_result.adc_input_1, ...)`
3. `gapless_result = self.capture_emission_gapless(if_frequency_hz, gapless_number_of_samples)`
4. Slow-tier sample rate is derived from
   `self._config["pulses"]["readout_pulse"]["length"]`, consistent with
   `capture_emission_gapless`.
5. `offset_freq, phase_noise = compute_and_stitch_phase_noise(fast_i, fast_q, ..., gapless_result.i_raw, gapless_result.q_raw, ...)`
6. Return `CompositePhaseNoiseResult(...)`

Fast tier runs first (milliseconds), then slow tier (seconds/minutes). Both
tiers use the same `if_frequency_hz` value so the demodulation targets the same
carrier. LO must be set by the caller before invoking — same contract as
existing methods.

Phase coherence between tiers is not required — each tier's PSD is computed
independently before stitching. The NCO phase resets between the two separate
QUA program executions, but this is irrelevant since PSD is a power quantity.

---

### Exports (vsa/__init__.py)

Add to existing exports:
- `RawADCBurstResult`
- `CompositePhaseNoiseResult`

---

## File Inventory

| File | Change type | Description |
|------|-------------|-------------|
| `vsa/results.py` | Modify | Add `RawADCBurstResult`, `CompositePhaseNoiseResult` |
| `vsa/config.py` | Modify | Add `burst_readout_length_ns` param, second pulse + operation |
| `vsa/vsa.py` | Modify | Add `capture_raw_adc_burst()`, `capture_composite_phase_noise()` |
| `vsa/__init__.py` | Modify | Export new result types |
| `frequency_stability/software_demodulation.py` | New | `demodulate_raw_adc()` |
| `frequency_stability/psd_stitching.py` | New | `compute_and_stitch_phase_noise()` |

---

## Open Questions

1. **FPGA buffer limit:** The maximum raw ADC burst duration on OPX+ needs
   empirical testing. If the default 1 ms fails, reduce `burst_readout_length_ns`
   until it works.
2. **Two-channel raw ADC:** The `adc_trace=True` stream may have limits on
   simultaneous dual-channel capture. If only one channel is available, use
   `adc_input_1` only and note the limitation.
3. **Integration weights for burst pulse:** The burst pulse needs integration
   weight definitions in the config (QM schema requirement) even though raw ADC
   mode ignores them. Use rectangular weights sized to `burst_readout_length_ns`.
