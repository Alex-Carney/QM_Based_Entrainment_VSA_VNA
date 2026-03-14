# frequency_stability Package Rewrite — Design Spec

**Date:** 2026-03-13
**Status:** Draft
**For expert review:** This spec documents the complete mathematical pipeline
for phase noise and frequency stability analysis. Every computation step is
specified so domain experts can verify correctness.

---

## Problem

The `frequency_stability/` package has four legacy files that violate project
conventions (docstrings instead of `#` comments, short variable names, imports
inside functions, mixed computation+plotting). The phase noise PSD computation
is duplicated between `phase_noise_anlaysis.py` (typo in filename) and the
newer `psd_stitching.py`. The package needs a full rewrite to:

1. Follow CLAUDE.md conventions consistently
2. Separate computation from plotting (experts review math, not matplotlib)
3. Eliminate duplicated phase noise logic
4. Expose the detrending step as a reviewable, parameterized function
5. Make the mathematical pipeline explicit and auditable

---

## Mathematical Pipeline (Expert-Reviewable)

This section documents every computation step. The code is a direct translation
of this pipeline.

### Phase Noise L(f) from I/Q Time Series

**Input:** I(t), Q(t) arrays from OPX+ demodulation, sample rate f_s.

**Step 1 — Instantaneous phase extraction:**
```
φ(t) = unwrap( arctan2(Q(t), I(t)) )
```
`arctan2` produces wrapped phase in [-π, π]. `unwrap` removes 2π
discontinuities to produce a continuous phase trajectory. This is exact for
any SNR where the signal doesn't cross zero amplitude.

**Step 2 — Detrending (CRITICAL — most important step):**
```
φ_residual(t) = φ(t) - polyfit(t, φ(t), degree)
```
The raw phase contains a large linear ramp from the carrier frequency offset
(Δf between the oscillator and the NCO). This must be removed before PSD
estimation, otherwise the carrier dominates the entire spectrum.

- **degree=1 (linear, default):** Removes mean frequency offset. Appropriate
  for short captures where oscillator drift is negligible. This is the
  standard approach and should be the default.
- **degree=2 (quadratic):** Also removes linear frequency drift (frequency
  changing over time). Use for long captures (> 1 second) where the
  oscillator drifts significantly.
- **degree > 2: NEVER.** Higher-order polynomial detrending suppresses real
  low-frequency phase noise. The detrending polynomial "eats" the very signal
  you're trying to measure. This is a well-known pitfall in phase noise
  measurement (Rubiola, Chapter 5).

**Why detrending matters:**
- Too little detrending → carrier leaks into PSD → spectrum is dominated by
  a massive peak at DC, obscuring the actual noise floor.
- Too much detrending → low-frequency noise is artificially suppressed →
  the PSD floor looks cleaner than reality.
- The detrending degree determines the lowest trustworthy offset frequency
  in the PSD. Linear detrend makes frequencies below ~1/(capture_duration)
  unreliable. Quadratic detrend makes frequencies below ~2/(capture_duration)
  unreliable.

**Step 3 — Power Spectral Density via Welch's method:**
```
f, S_φ(f) = welch(φ_residual, fs=f_s, nperseg=N, window='hann')
```
Welch's method chops the time series into overlapping segments of length N,
applies a window function to each, computes the periodogram (|FFT|^2), and
averages all periodograms. This produces a consistent PSD estimate.

Parameters:
- `nperseg` controls RBW: RBW = (f_s / nperseg) × ENBW_window.
  Larger nperseg = finer resolution but fewer segments to average.
- `window` controls sidelobe rejection. Default 'hann' (-31 dB sidelobes,
  ENBW = 1.50) is the standard choice for phase noise PSD. The effect is
  less dramatic than in emission sweeps because phase noise is a continuous
  spectrum (noise leaks into noise), not discrete peaks.
- Number of averaged segments = total_samples / nperseg. More segments =
  lower variance (smoother PSD).

**Step 4 — Convert to L(f):**
```
L(f) = 10 * log10( S_φ(f) / 2 )    [dBc/Hz]
```
IEEE definition: L(f) = S_φ(f) / 2, where S_φ is the one-sided PSD of phase
fluctuations in rad²/Hz. The factor of 2 converts from double-sideband to
single-sideband.

**Step 5 — Skip DC bin:**
The f=0 bin is removed to avoid log10(0). The lowest meaningful offset
frequency is f_s / nperseg (the first non-DC Welch bin).

### Allan Deviation from Phase Residuals

**Input:** φ_residual(t) in radians, sample rate f_s, carrier frequency f_0.

**Step 1 — Convert phase to time error:**
```
x(t) = φ_residual(t) / (2π × f_0)    [seconds]
```
This converts from phase fluctuations (radians) to time fluctuations (seconds),
which is what `allantools` expects as "phase" data type.

**Step 2 — Compute OADEV:**
```
τ, σ_y(τ), σ_err, N = allantools.oadev(x, rate=f_s, data_type="phase", taus="decade")
```
Overlapping Allan Deviation. `taus="decade"` gives ~10 points per decade.
N is the number of overlapping averages at each tau.

**Step 3 — Filter unreliable points:**
Remove tau points where N < 10 (insufficient overlapping averages for a
meaningful estimate). These points have large, poorly-characterized
uncertainty.

### Rubiola Power-Law Noise Model

**Important note on OADEV vs ADEV:** The code computes Overlapping Allan
Deviation (OADEV) via `allantools.oadev()`, but fits the standard ADEV
variance functional form as an empirical model:

```
σ²_y(τ) = h_{-2}·τ^{-2} + h_{-1}·τ^{-1} + h_0 + h_{+1}·τ + h_{+2}·τ^{+2}
```

This functional form is the standard ADEV variance model. The exact OADEV
transfer function has different numerical prefactors for each noise type
(particularly for white phase and flicker phase noise, where the OADEV and
ADEV slopes differ). We use the ADEV functional form as an empirical curve
fit to OADEV data, which works well in practice for identifying dominant
noise types and interpolating. However, the fitted h-coefficients are
**effective/empirical** values — they should NOT be directly compared to
S_y(f) power-law coefficients without applying the correct OADEV transfer
function per IEEE 1139.

The table below shows the standard ADEV slope-to-noise mapping. For OADEV,
the slopes for white phase noise and flicker phase noise differ (OADEV gives
τ^{-3/2} for WPM instead of τ^{-1}, and τ^{-1} for flicker PM instead of
τ^{-1}). The fitting procedure handles this empirically by letting the
optimizer find the best-fit coefficients regardless of the exact transfer
function.

| Coefficient | Noise type                    | ADEV slope | S_y(f) slope |
|-------------|------------------------------|------------|--------------|
| h_{-2}      | White phase / flicker phase  | τ^{-1}    | f^{+2}       |
| h_{-1}      | White frequency (WFM)        | τ^{-1/2}  | f^{0}        |
| h_0         | Flicker frequency (FFM)      | τ^{0}     | f^{-1}       |
| h_{+1}      | Frequency random walk (RWFM) | τ^{+1/2}  | f^{-2}       |
| h_{+2}      | Frequency drift              | τ^{+1}    | f^{-3}       |

**Note:** The h_{-2} term conflates white phase noise (WPM) and flicker
phase noise because they produce the same τ^{-1} slope in standard ADEV.
Distinguishing them requires modified Allan deviation (MDEV), which is not
implemented. The `NoiseModelCoefficients.white_phase` field represents the
combined WPM/flicker-PM contribution.

**Fitting approach:** Fit in log10 space (log10(σ_y) vs log10(τ)) so all
decades of tau contribute equally. Uses `differential_evolution` for global
search (avoids local minima in the 5-parameter space), polished with
`curve_fit`. Coefficients are parameterized as 10^x to enforce positivity.

### Confidence Intervals (Simplified Greenhall)

For each tau point, the Equivalent Degrees of Freedom (EDF) determines the
chi-squared confidence interval width:

```
For tau/tau_0 = 1:  edf = N - 1
For tau/tau_0 > 1:  edf = max(1, (3(N-1) / 2n) × (1 - n/(3N)))
```

where N is the sample count and n = tau/tau_0. The 68% CI is then:

```
ci_lower = σ_y × sqrt(edf / χ²_{0.84}(edf))
ci_upper = σ_y × sqrt(edf / χ²_{0.16}(edf))
```

This is a conservative approximation. For exact EDF, you need to know the
dominant noise type at each tau, which requires the Greenhall table lookup
(not implemented — the approximation is sufficient for our purposes).

### Amplitude Noise M(f)

**Input:** I(t), Q(t) arrays.

**Step 1 — Fractional amplitude fluctuations:**
```
A(t) = sqrt(I² + Q²)
α(t) = (A(t) - A_0) / A_0
```
where A_0 = mean(A(t)). α(t) is the fractional amplitude deviation.

**Step 2 — AM noise PSD:**
```
f, S_α(f) = welch(α(t), fs=f_s, nperseg=N)
M(f) = 10 * log10( S_α(f) / 2 )    [dBc/Hz]
```
Same IEEE convention as phase noise: single-sideband = S/2.

---

## Package Structure

```
frequency_stability/
  phase_noise.py              # detrend_phase(), extract_phase_residuals(),
                              #   compute_phase_noise_psd()
  noise_model.py              # NoiseModelCoefficients, fit_noise_model(),
                              #   evaluate_allan_deviation_model(),
                              #   compute_confidence_intervals()
  allan_deviation.py          # compute_oadev()
  amplitude_noise.py          # compute_fractional_amplitude(),
                              #   compute_amplitude_noise_psd(),
                              #   compute_amplitude_oadev()
  plotting.py                 # plot_phase_noise(), plot_oadev(),
                              #   plot_amplitude_noise(),
                              #   plot_composite_phase_noise()
  psd_stitching.py            # compute_and_stitch_phase_noise() (updated)
  software_demodulation.py    # demodulate_raw_adc() (unchanged)
  __init__.py                 # updated exports
```

All new files follow CLAUDE.md conventions: `#` comments (not docstrings), all
imports at top of file, long descriptive variable names.

---

## API Specification

### phase_noise.py

```python
def detrend_phase(
    phase_radians: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> np.ndarray:
    # Returns phase_residuals_radians
    # Takes already-unwrapped phase. Use extract_phase_residuals() for the
    # full I/Q → residuals pipeline.

def extract_phase_residuals(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> np.ndarray:
    # Convenience: arctan2 → unwrap → detrend in one call.
    # Returns phase_residuals_radians.
    # This is the primary entry point for analysis scripts that need
    # phase residuals for BOTH PSD and OADEV computation.

def compute_phase_noise_psd(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int = 8192,
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (offset_frequency_hz, phase_noise_dbc_per_hz)
    # Calls extract_phase_residuals() internally, then Welch + L(f).
```

**Typical analysis script workflow:**
```python
# Extract phase residuals ONCE, use for multiple analyses
residuals = extract_phase_residuals(i_raw, q_raw, sample_rate, detrend_degree=1)

# Phase noise PSD (can also call compute_phase_noise_psd directly with I/Q)
f, L_f = compute_phase_noise_psd(i_raw, q_raw, sample_rate)

# Allan deviation (needs the same residuals)
taus, adev, _, _ = compute_oadev(residuals, sample_rate, carrier_freq)
```

`compute_phase_noise_psd` is the single source of truth for L(f). It calls
`extract_phase_residuals` internally. Both `psd_stitching.py` and standalone
analysis scripts can call it. Scripts that need the intermediate phase
residuals (for OADEV, plotting, etc.) call `extract_phase_residuals` directly.

### noise_model.py

```python
@dataclass
class NoiseModelCoefficients:
    # h_{-2}: white phase noise, tau^-2 in OADEV variance
    white_phase: float
    # h_{-1}: white frequency noise, tau^-1 in OADEV variance
    white_frequency: float
    # h_0: flicker frequency noise, tau^0 in OADEV variance
    flicker_frequency: float
    # h_{+1}: frequency random walk, tau^+1 in OADEV variance
    frequency_random_walk: float
    # h_{+2}: frequency drift, tau^+2 in OADEV variance
    frequency_drift: float

def evaluate_allan_deviation_model(
    taus: np.ndarray,
    coefficients: NoiseModelCoefficients,
) -> np.ndarray:
    # Returns allan_deviation values (not variance — takes sqrt)

def fit_noise_model(
    taus: np.ndarray,
    allan_deviation: np.ndarray,
) -> NoiseModelCoefficients:
    # Returns fitted coefficients

def compute_confidence_intervals(
    allan_deviation: np.ndarray,
    sample_counts: np.ndarray,
    taus: np.ndarray,
    confidence: float = 0.68,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (ci_lower, ci_upper)
    # sample_counts corresponds to the 4th return value (ns) from
    # allantools.oadev() — the number of overlapping pairs at each tau
```

### allan_deviation.py

```python
def compute_oadev(
    phase_residuals_radians: np.ndarray,
    sample_rate_hz: float,
    carrier_frequency_hz: float,
    min_samples: int = 10,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    # Returns (taus, allan_deviation, allan_deviation_error, sample_counts)
    # Unreliable points (N < min_samples) are filtered out
```

### amplitude_noise.py

```python
def compute_fractional_amplitude(
    i_raw: np.ndarray,
    q_raw: np.ndarray,
) -> np.ndarray:
    # Returns alpha_t = (A - A_0) / A_0

def compute_amplitude_noise_psd(
    alpha_t: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int = 8192,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (offset_frequency_hz, am_noise_dbc_per_hz)

def compute_amplitude_oadev(
    alpha_t: np.ndarray,
    sample_rate_hz: float,
    min_samples: int = 10,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    # Returns (taus, allan_deviation, allan_deviation_error, sample_counts)
    # Uses allantools.oadev with data_type="freq" because alpha_t is already
    # a dimensionless fractional quantity (like fractional frequency)
```

### plotting.py

```python
def plot_phase_noise(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    title: str | None = None,
) -> None:

def plot_oadev(
    taus: np.ndarray,
    allan_deviation: np.ndarray,
    ci_lower: np.ndarray | None = None,
    ci_upper: np.ndarray | None = None,
    coefficients: NoiseModelCoefficients | None = None,
    carrier_frequency_hz: float | None = None,
    title: str | None = None,
) -> None:

def plot_amplitude_noise(
    offset_frequency_hz: np.ndarray,
    am_noise_dbc_per_hz: np.ndarray,
    title: str | None = None,
) -> None:

def plot_composite_phase_noise(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    crossover_frequency_hz: float,
    title: str | None = None,
) -> None:
    # Draws slow tier and fast tier in different colors with a vertical
    # line at crossover_frequency_hz for visual verification
```

`plot_oadev` optionally overlays the fitted noise model curve and individual
noise components (WPM, WFM, FFM, RWFM, Drift) if `coefficients` is provided.
Includes chi-squared confidence band if `ci_lower`/`ci_upper` are provided.
Uses `carrier_frequency_hz` in the title if provided.

### psd_stitching.py (updated)

Replace the private `_compute_phase_noise_psd()` with a call to
`phase_noise.compute_phase_noise_psd()`. The public API of
`compute_and_stitch_phase_noise()` is backward-compatible — the new
`detrend_degree` parameter has a default value matching the previous
hardcoded behavior (degree=1). Existing callers are unaffected.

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
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (offset_frequency_hz, phase_noise_dbc_per_hz)
```

---

## Files to Delete

| File | Reason |
|------|--------|
| `phase_noise_anlaysis.py` | Replaced by `phase_noise.py` (also fixes filename typo) |
| `allan_frequency_analysis.py` | Replaced by `noise_model.py` + `allan_deviation.py` |
| `amplitude_analysis.py` | Replaced by `amplitude_noise.py` + `plotting.py` |
| `allan_amplitude_analysis.py` | Replaced by `amplitude_noise.py` |

---

## Operator-Level Guide

A separate guide at `docs/guides/phase-noise-and-allan-deviation.md` will
cover:

1. What phase noise L(f) measures (frequency domain view of oscillator
   instability)
2. What Allan deviation σ_y(τ) measures (time domain view of the same thing)
3. How they relate via the Rubiola power-law model (same noise process,
   different representations)
4. When to use which (L(f) for spectral features and spurs, OADEV for
   long-term stability and noise type identification)
5. The critical role of detrending (with practical guidance: use degree=1 for
   short captures, degree=2 for long captures, never higher)
6. How windowing applies (Hann is correct for PSD, window choice matters less
   than in emission sweeps because noise is continuous)

This guide is for operators, not reviewers. The spec above is the
reviewer-facing document.

---

## Open Questions

1. **Detrend degree in orchestrator:** Should `capture_composite_phase_noise`
   expose `detrend_degree`? The fast tier (ms-scale) should always use
   degree=1. The slow tier (seconds-scale) might benefit from degree=2.
   Could use different degrees per tier.
2. **Window parameter exposure:** Currently Welch uses the default Hann
   window. Should `compute_phase_noise_psd` expose a `window` parameter?
   The answer is probably no for now (Hann is standard), but experts may
   have opinions.
