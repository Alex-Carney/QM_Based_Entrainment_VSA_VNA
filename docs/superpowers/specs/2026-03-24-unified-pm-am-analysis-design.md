# Unified PM/AM Analysis — Design Spec

**Date:** 2026-03-24
**Status:** Draft (v3 — incorporates 3 rounds of reviewer feedback)
**For expert review:** This spec documents the complete mathematical pipeline
for both phase modulation (PM) and amplitude modulation (AM) noise analysis.
Every computation step is specified so domain experts can verify correctness.

---

## Problem

AM noise is currently a second-class citizen:

1. **No AM stitching.** PM has two-tier composite PSD and Allan variance
   stitching. AM only uses the slow tier.
2. **No shared DSP parameters.** PM and AM extraction happen at different
   points in the script. Welch parameters could drift between the two.
3. **Cluttered plot.** The 3x2 panel wastes space on diagnostic plots
   (raw phase, phase residuals) that aren't the primary output.

The fix: treat PM and AM as **equal, synchronized outputs** of the same
measurement, with shared DSP parameters, identical stitching architecture,
and a clean 2x2 panel. The goal is a **cleaner publication-quality panel**,
not forced absolute visual comparability between PM and AM (which live on
very different scales).

---

## Mathematical Pipeline (Expert-Reviewable)

### 1. Signal Extraction from I/Q

**Input:** I(t) and Q(t) arrays from OPX+ demodulation.

**Phase Modulation — instantaneous phase:**
```
φ(t) = unwrap( arctan2(Q(t), I(t)) )
```

**Phase Modulation — detrending (PM only):**
```
δφ(t) = φ(t) - polyfit(t, φ(t), degree=1)
```
Removes the carrier frequency ramp. Result is in radians, zero-mean.
Detrending is PM-only — see below for why AM does not use it.

**Amplitude Modulation — instantaneous amplitude:**
```
A(t) = sqrt( I(t)² + Q(t)² )
```

**Amplitude Modulation — normalization:**
```
A₀ = mean( A(t) )
m(t) = ( A(t) - A₀ ) / A₀
```
Converts to dimensionless fractional deviation. Without this, you get
voltage noise (dBV/Hz), not AM noise (dBc/Hz).

**Why AM does not use polynomial detrending:** Mean subtraction removes
DC. Unlike phase (which contains a massive carrier frequency ramp that
MUST be removed), amplitude has no analogous deterministic ramp. Slow
thermal drift could bias long-tau Allan points, but for the YIG oscillator
under test the amplitude is sufficiently stable over 10-second captures.
This is an explicit simplification — if future measurements show drift
contamination, linear detrending of m(t) can be added.

**Per-tier A₀:** When stitching, each tier computes its own A₀
independently. This is an acceptable simplification under the assumption
of negligible inter-tier amplitude drift. It is NOT a mathematical
guarantee — if the carrier amplitude drifts between the fast burst (~1 ms)
and slow capture (~10 s), the two A₀ values would differ, creating an
offset at the stitch boundary. For the current setup this is not a concern.

### 2. Power Spectral Density (Welch's Method)

**Welch PSD computation:**
```
f, S(f) = welch(signal, fs=f_s, nperseg=N, window=W, detrend=False,
                return_onesided=True)
```

**Shared parameters (must be identical for PM and AM within each tier):**

The two tiers have different nperseg because they have different sample
rates and sample counts:
- Fast tier: `fast_welch_nperseg` (default 1024, ~20K demod samples)
- Slow tier: `slow_welch_nperseg` (default 8192, 10M+ samples)
- Window: `welch_window` (default `'hann'`), same for both tiers

Both PM and AM use the same nperseg and window within each tier. There is
no code path where PM and AM diverge on these parameters.

**`detrend=False` is set explicitly.** Our signals are already zero-mean
(PM by polynomial detrend, AM by mean subtraction). scipy's default
`detrend='constant'` would remove the per-segment mean — a negligible
correction for noise signals, but not a true no-op. Setting
`detrend=False` makes the math contract exact: what goes into Welch is
exactly what gets transformed.

**One-sided PSD and SSB conversion:**

scipy's `welch()` with `return_onesided=True` folds negative frequencies
onto positive: `S_one_sided(f) = 2 × S_two_sided(f)` for f > 0.

```
L(f) = 10 * log10( S_one_sided_φ(f) / 2 )     [dBc/Hz]    — Phase Noise
M(f) = 10 * log10( S_one_sided_m(f) / 2 )     [dBc/Hz]    — AM Noise
```

The /2 converts scipy's one-sided PSD to the IEEE 1139 SSB convention:
`L(f) = S_one_sided(f) / 2 = S_two_sided(f)` for f > 0.

**AM SSB convention note:** IEEE 1139 defines the /2 convention explicitly
for phase noise L(f). AM noise M(f) follows the same /2 here by design
choice so PM and AM can be compared directly. Some references define M(f)
without the /2. When comparing to external AM data, verify which convention
was used — mismatch gives a 3 dB systematic offset.

**DC bin exclusion:** f=0 is removed from both to avoid log10(0).

### 3. Two-Tier PSD Stitching

Both PM and AM follow identical architecture.

**Stitching procedure (identical for PM and AM):**
1. Extract signal from fast-tier I/Q → Welch → spectral density
2. Extract signal from slow-tier I/Q → Welch → spectral density
3. Validate overlap (see below)
4. Hard cut: slow tier below crossover, fast tier at/above
5. Gap-closing: slow tier extends to the first fast-tier Welch bin,
   preventing a gap from the fast tier's coarser frequency grid
6. Concatenate into a single stitched array

**Overlap validation (fully specified):**
- Overlap region = intersection of the two frequency supports:
  `[max(f_slow_min, f_fast_min), min(f_slow_max, f_fast_max)]`
- The fast tier is interpolated onto the slow tier's frequency grid
  using linear interpolation in dB space (`np.interp`)
- Median absolute difference is computed in dB
- If median difference > `overlap_tolerance_db` (default 3 dB):
  **print a warning and continue**. The stitch always proceeds.
- If the overlap region contains fewer than 3 points, validation is
  skipped with a warning

**Note on fast-tier resolution:** With fast_welch_nperseg=1024 at 20 MHz,
bins are ~19.5 kHz apart. A crossover of 10 kHz means the first fast-tier
bin is at ~19.5 kHz. The gap-closing logic extends the slow tier to
19.5 kHz. The crossover is a target, not an exact stitch point.

**The stitched array is for downstream analysis** (power-law fitting, etc.).
The **plot always shows both tiers overlaid** in two colors (solid blue =
slow, dashed red = fast) so the scientist sees the true data directly.
No data is hidden by the stitch.

### 4. Allan Variance Stitching

Both PM and AM follow identical architecture.

**For PM:**
1. δφ(t) → time error x(t) = δφ(t) / (2π × f_carrier)
2. `allantools.oadev(x, rate=f_s, data_type="phase")` per tier
3. Square deviation to get variance
4. Hard cut at crossover tau, concatenate

**For AM:**
1. m(t) from each tier
2. `allantools.oadev(m, rate=f_s, data_type="freq")` per tier
3. Square deviation to get variance
4. Hard cut at same crossover tau, concatenate

**Why `data_type="freq"` for AM:** m(t) is a dimensionless fractional
quantity, analogous to y(t) in frequency stability. `data_type="freq"`
computes OADEV via first differences of block-averaged values — giving
σ_α(τ), the stability of fractional amplitude. `data_type="phase"` would
compute second differences, giving stability of the rate of change of
amplitude — not the desired quantity.

**Why AM does not need `detrend_degree`:** See Section 1.

**Stitching returns variance.** For a hard-cut pointwise selection, you
could concatenate either variance or deviation — the nonlinearity of sqrt
is not an issue for pointwise concatenation (only for averaging/blending).
The API returns variance as a convention for consistency and because
variance is the more fundamental quantity for downstream computation.
The caller takes sqrt for plotting.

**Auto crossover tau:** When `crossover_tau_seconds=None` (default), the
crossover is set to `slow_taus[0]` — the shortest tau in the slow tier.
This is the natural boundary: the fast tier covers everything below, the
slow tier everything above.

**Tau grid alignment:** The fast and slow tiers produce tau arrays from
different sample rates, so their tau grids do not align exactly. The
gap-closing logic (fast_taus < first_slow_tau) ensures monotonicity.
The concatenated tau array is strictly increasing.

**Known limitation — bandwidth discontinuity:** The fast tier has higher
Nyquist bandwidth (~10 MHz) than the slow tier (~500 kHz). Allan variance
integrates noise to the Nyquist, so the fast tier includes high-frequency
noise the slow tier filters out. This can create a visible offset at the
crossover. This is a property of multi-rate Allan measurements, not a bug.

**Plot overlay:** Like the PSD, the Allan plot shows both tiers overlaid
(solid blue = slow, dashed red = fast). The stitched array is for fitting.

### 5. Shared DSP Parameters

| Parameter | Scope | Description | Default |
|-----------|-------|-------------|---------|
| `fast_welch_nperseg` | PM & AM, fast tier | Welch segment length | 1024 |
| `slow_welch_nperseg` | PM & AM, slow tier | Welch segment length | 8192 |
| `welch_window` | PM & AM, both tiers | Welch window function | `'hann'` |
| `crossover_frequency_hz` | PM & AM | PSD stitching crossover | 10,000 |
| `crossover_tau_seconds` | PM & AM | Allan crossover (None = auto) | None |
| `overlap_tolerance_db` | PM & AM | Overlap warning threshold | 3.0 |

**PM-only:**

| Parameter | Description | Default |
|-----------|-------------|---------|
| `detrend_degree` | Phase detrending polynomial order | 1 |

---

## Architecture: Pre-Extracted Signals

A key design choice: **stitching functions take pre-extracted signals
(δφ(t) or m(t)), NOT raw I/Q.** Extraction happens once via
`extract_pm_and_am`, and the results are passed to all downstream
functions. This guarantees a single extraction code path — no risk of
one stitching function tweaking normalization independently.

```
I/Q data (per tier)
    │
    ▼
extract_pm_and_am()              ← single extraction, both signals
    │              │
    δφ(t)          m(t)
    │              │
    ▼              ▼
compute_psd_dbc_per_hz()        ← per-tier PSD (shared Welch helper)
compute_oadev() / amplitude_oadev()   ← per-tier Allan
    │              │
    ├──── plot (per-tier overlaid, two colors)
    │
    ├──── stitch (concatenate for fitting)
    │
    └──── fit (power-law model on stitched array)
```

---

## Package Structure Changes

### New file: `frequency_stability/pm_am_extraction.py`

```python
def extract_pm_and_am(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (phase_residuals_radians, fractional_amplitude)
```

Internally **delegates to** `extract_phase_residuals()` from
`phase_noise.py` and `compute_fractional_amplitude()` from
`amplitude_noise.py` — no duplicated math. Those remain the canonical
implementations; this function is purely coordination.

### Modified: `frequency_stability/psd_stitching.py`

**Refactor both PM and AM PSD stitching to take pre-computed per-tier
PSD arrays** (not raw signals). The Welch computation happens once at the
script level via `compute_psd_dbc_per_hz`, and the same arrays go to both
the stitcher and the plotter. No duplication.

```python
def stitch_psd(
    slow_frequency_hz: np.ndarray,
    slow_dbc_per_hz: np.ndarray,
    fast_frequency_hz: np.ndarray,
    fast_dbc_per_hz: np.ndarray,
    crossover_frequency_hz: float = 10_000.0,
    overlap_tolerance_db: float = 3.0,
    label: str = "PSD",
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (stitched_frequency_hz, stitched_dbc_per_hz)
    # Generic — works for both PM and AM
```

This replaces both `compute_and_stitch_phase_noise` and
`compute_and_stitch_am_noise` with a single generic function. It doesn't
know or care whether the input is L(f) or M(f) — it just stitches two
PSD arrays at a crossover frequency. The `label` parameter customizes
the overlap validation warning message.

The existing `compute_and_stitch_phase_noise` (which takes raw I/Q and
does extraction + Welch + stitch in one call) becomes a **convenience
wrapper** that calls `extract_phase_residuals` → `compute_psd_dbc_per_hz`
→ `stitch_psd` internally.

Generalize `_validate_overlap` with a `label` parameter.

**Shared internal helper:** Both PM and AM stitching functions call the
same private helper to compute Welch PSD from a pre-extracted signal:

```python
def compute_psd_dbc_per_hz(
    signal: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int,
    welch_window: str,
) -> tuple[np.ndarray, np.ndarray]:
    # welch() with detrend=False, return_onesided=True
    # Skip DC bin
    # Convert: 10 * log10(S / 2)
    # Returns (offset_frequency_hz, dbc_per_hz)
```

This ensures PM and AM Welch calls are literally the same code path,
not just the same parameters. Both stitching functions call this helper.

**Note:** `compute_and_stitch_phase_noise` is kept as a **legacy
convenience wrapper** with the old I/Q signature for backward
compatibility. `vsa/vsa.py` callers are unaffected. The wrapper
internally delegates to `extract_phase_residuals` →
`compute_psd_dbc_per_hz` → `stitch_psd`. New code should call the
generic functions directly.

### Modified: `frequency_stability/allan_stitching.py`

**Change existing `compute_and_stitch_allan_variance` to take
pre-extracted phase residuals:**

```python
def compute_and_stitch_allan_variance(
    fast_phase_residuals: np.ndarray,
    fast_sample_rate_hz: float,
    slow_phase_residuals: np.ndarray,
    slow_sample_rate_hz: float,
    carrier_frequency_hz: float,
    crossover_tau_seconds: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (taus, allan_variance)
```

**Add new `compute_and_stitch_am_allan_variance`:**

```python
def compute_and_stitch_am_allan_variance(
    fast_fractional_amplitude: np.ndarray,
    fast_sample_rate_hz: float,
    slow_fractional_amplitude: np.ndarray,
    slow_sample_rate_hz: float,
    crossover_tau_seconds: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    # Returns (taus, allan_variance)
```

### Modified: `frequency_stability/plotting.py`

Add `plot_pm_am_panel()`:

```python
def plot_pm_am_panel(
    # PM PSD — per-tier arrays for two-color overlay
    pm_slow_frequency_hz: np.ndarray,
    pm_slow_dbc_per_hz: np.ndarray,
    pm_fast_frequency_hz: np.ndarray,
    pm_fast_dbc_per_hz: np.ndarray,
    # AM PSD — per-tier arrays
    am_slow_frequency_hz: np.ndarray,
    am_slow_dbc_per_hz: np.ndarray,
    am_fast_frequency_hz: np.ndarray,
    am_fast_dbc_per_hz: np.ndarray,
    # PM Allan — per-tier arrays
    pm_slow_taus: np.ndarray,
    pm_slow_adev: np.ndarray,
    pm_fast_taus: np.ndarray,
    pm_fast_adev: np.ndarray,
    # AM Allan — per-tier arrays
    am_slow_taus: np.ndarray,
    am_slow_adev: np.ndarray,
    am_fast_taus: np.ndarray,
    am_fast_adev: np.ndarray,
    title: str | None = None,
) -> None:
```

**Layout:** 2x2 grid.
```
┌──────────────────────┬──────────────────────┐
│  PM Allan σ_y(τ)     │  PM PSD L(f)         │
├──────────────────────┼──────────────────────┤
│  AM Allan σ_α(τ)     │  AM PSD M(f)         │
└──────────────────────┘──────────────────────┘
```

**Each subplot shows both tiers overlaid:**
- Solid blue line: slow tier (FPGA demod, 1 MHz)
- Dashed red line: fast tier (raw ADC, software demod)

No data is hidden. The scientist sees exactly what each tier measured.
The stitched arrays (used for fitting) are separate from the plot.

**Axis scaling:** Each subplot auto-scales to its data with padding.
X-axes shared within columns. Y-axes independent — PM and AM live on
different absolute scales.

**Formatting:** Axis labels fontsize 14, tick labels 12, title 16.

### Modified: `vsa/vsa.py`

Update `capture_composite_phase_noise` to extract phase residuals before
calling `compute_and_stitch_phase_noise` (to match the new pre-extracted
signal API).

### Modified: `frequency_stability/__init__.py`

Export: `extract_pm_and_am`, `compute_psd_dbc_per_hz`, `stitch_psd`,
`stitch_allan_variance`, `compute_and_stitch_am_allan_variance`,
`plot_pm_am_panel`.

### Modified: `pink_osc_composite_psd.py`

Script flow:
1. Step 0: Coarse sweep
2. Step 1: Raw ADC burst test
3. Step 2: Composite capture (gets both tiers' I/Q)
4. Step 3: Extract PM+AM from both tiers using `extract_pm_and_am`
5. Step 4: Compute per-tier PSDs and OADEVs using `compute_psd_dbc_per_hz`
   and `compute_oadev` / `compute_amplitude_oadev` directly. These
   per-tier arrays serve two purposes: (a) fed into stitching functions
   to produce stitched arrays for fitting, (b) passed directly to
   `plot_pm_am_panel` for the two-color overlay.
6. Step 5: Stitch PM PSD + AM PSD (from per-tier arrays, shared params)
7. Step 6: Stitch PM Allan + AM Allan (from per-tier arrays, shared params)
8. Step 7: PM power-law fit (on stitched PSD)
9. Step 8: 2x2 panel (per-tier arrays overlaid)

---

## What Does NOT Change

| File | Status |
|------|--------|
| `phase_noise.py` | Unchanged (extraction, PSD, fitting, log-binning) |
| `amplitude_noise.py` | Unchanged (extraction, PSD, OADEV) |
| `noise_model.py` | Unchanged |
| `allan_deviation.py` | Unchanged |
| `software_demodulation.py` | Unchanged |

---

## Verification Checklist

1. **Single extraction path:** `extract_pm_and_am` is the only place
   where I/Q → δφ(t) and I/Q → m(t) happen. Stitching functions receive
   pre-extracted signals, never raw I/Q.

2. **Welch parity:** PM and AM use identical nperseg, window, and
   `detrend=False` within each tier. All `welch()` calls pass
   `window=welch_window` and `detrend=False` explicitly.

3. **SSB convention:** L(f) and M(f) both use /2. AM follows the PM
   convention by design choice (noted for external comparison).

4. **Stitching parity:** Same crossover, same gap-closing. PSD stitching
   uses overlap validation (with label parameter, warn-and-continue).
   Allan stitching skips overlap validation — tau grids from different
   sample rates are too sparse for meaningful overlap comparison.

5. **Allan parity:** PM = `data_type="phase"`, AM = `data_type="freq"`.
   Returns variance. Caller takes sqrt for plotting.

6. **Plot shows true data:** Both tiers overlaid (solid blue slow,
   dashed red fast). Stitched array is separate, used for fitting only.

7. **No parameter drift:** Shared params defined once, threaded through.

---

## Known Limitations

1. **Allan bandwidth discontinuity:** Fast and slow tiers have different
   Nyquist bandwidths, creating possible offset at crossover tau.

2. **Per-tier A₀:** Acceptable simplification assuming negligible
   inter-tier amplitude drift.

3. **AM SSB convention:** /2 by design choice. External data may differ
   by 3 dB.
