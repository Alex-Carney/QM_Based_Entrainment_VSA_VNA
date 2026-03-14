# VSA Acquisition Modes — How Data Flows Through the OPX+

This document explains the three acquisition modes of the Vector Signal Analyzer
and, critically, **where the signal processing happens** (FPGA vs. Python) and
what that means for speed, memory, and spectral coverage.

---


## Key Concepts: RBW, VBW, ENBW, and Window Functions

These four concepts show up in every acquisition mode. Understanding them once
makes all three modes click.

### RBW — Resolution Bandwidth

How close two signals can be in frequency and still be resolved as separate
peaks. Narrower RBW = better resolution = can distinguish tighter frequency
spacing. RBW is fundamentally set by **how long you integrate** — longer
integration = narrower filter = finer resolution:

```
RBW ≈ ENBW / integration_time_seconds
```

**RBW is NOT the frequency step size.** You can have 1 kHz frequency steps but
10 kHz RBW — you'd be oversampling the spectrum (fine, just redundant). Or
10 kHz steps with 1 kHz RBW — you'd be undersampling (might miss narrow peaks
between grid points). The step size controls how densely you sample; the RBW
controls how much you can actually resolve.

### VBW — Video Bandwidth

How much the displayed trace is smoothed. Lower VBW = smoother trace = less
noise on the measurement. VBW is controlled by **averaging** — more averages
(or more Welch segments) = smoother result. VBW does NOT improve resolution
(can't separate two peaks that RBW can't resolve), it just reduces the
variance of each measurement point.

### ENBW — Equivalent Noise Bandwidth

A property of the window function that scales the RBW. Each window shape has a
characteristic ENBW (measured in "bins"):

| Window      | ENBW (bins) | Sidelobes | Use case |
|-------------|-------------|-----------|----------|
| Rectangular | 1.00        | -13 dB    | Best resolution, worst sidelobes. Use only when resolving tightly spaced peaks (e.g., mode splitting). |
| Hann        | 1.50        | -31 dB    | Gold standard default. Good resolution, good sidelobes. |
| Blackman    | 1.73        | -58 dB    | High dynamic range — seeing tiny signals next to massive ones. Wider main lobe. |
| Flat-top    | 3.77        | -44 dB    | Accurate amplitude/power calibration (no scallop loss). Very fat main lobe. |

A Hann window widens the effective filter by 1.5x compared to rectangular, but
suppresses sidelobe leakage by 18 dB more. This trade-off is the same in every
mode — only where the window is applied differs.

### Window Functions — Where They Live

The window function shapes the frequency-domain response of each measurement.
The same math applies everywhere, but in different modes the window is applied
in different places:

| Mode | Where the window lives | Who applies it |
|------|----------------------|----------------|
| Emission Sweep | Integration weights on FPGA | OPX+ hardware (set at config time) |
| Gapless Tracking | `window` parameter in `scipy.signal.welch` | Python (post-capture) |
| Raw ADC Burst | `window` parameter in `scipy.signal.welch` | Python (post-capture) |

In the emission sweep, the window is baked into the FPGA's integration weights
before acquisition — you choose it up front. In Modes 2 and 3, the window is
applied in software after capture, so you can re-process the same data with
different windows without re-acquiring.

### How the Same Concepts Map Across Modes

```
                    Emission Sweep          Gapless / Raw ADC (Welch PSD)
                    ──────────────          ─────────────────────────────
RBW             =   1 / readout_time        sample_rate / nperseg
                    × ENBW of window        × ENBW of Welch window

VBW             =   number_of_averages      number of Welch segments
                                            (= total_samples / nperseg)

Window          =   integration weights     Welch window parameter
                    (set in QM config)      (default: Hann)

Frequency grid  =   frequency_step_hz       automatic: sample_rate / nperseg
                    (user-defined)
```

The emission sweep and Welch's PSD are doing **the same math** — multiply by a
windowed sinusoid, accumulate, compute power. The emission sweep does it one
frequency at a time on the FPGA. Welch does it for all frequencies at once via
FFT in software.

---


## Mode 1: Emission Sweep (`emission_sweep`)

**Purpose:** Wide-band frequency scanning to find emission peaks. Think
"spectrum analyzer" — you get power vs. frequency across a large span (50 MHz+,
or even GHz if you re-tune the external LO between sweeps).

**How it works:**

```
For each IF frequency in the sweep array:
  1. update_frequency("sensor", f)     ← retune the OPX NCO
  2. measure("readout", "sensor", ...) ← fire a CW tone, demodulate
  3. FPGA multiplies raw ADC by cos/sin integration weights ON-CHIP
  4. Produces TWO numbers: I and Q (fixed-point)
  5. save(I) and save(Q) → stream to PC
  6. wait() → settle time before next frequency
```

**Key characteristics:**

- The NCO is **retuned at every point** (`update_frequency`), so there are phase
  discontinuities between points. This is fine — you only care about power at
  each frequency, not phase continuity across the sweep.
- Each point gets its own demodulation, so you get amplitude and phase at each
  discrete frequency.
- **Incoherent averaging** is used because a free-running oscillator has random
  phase on each sweep pass. Power is computed per-trace first
  (`I^2 + Q^2`), then averaged across traces. This prevents destructive
  interference from random phase.
- Arbitrarily many frequency points and averages — memory is not a concern
  because only 2 values (I, Q) are streamed per point per average.

**RBW, VBW, and windowing in this mode:**

- **RBW** = `ENBW / readout_time_seconds`. With a 50 us readout and Hann
  window (ENBW = 1.50): RBW = 1.50 / 50e-6 = 30 kHz. With rectangular
  (ENBW = 1.00): RBW = 20 kHz — better resolution but -13 dB sidelobes.
- **VBW** = controlled by `number_of_averages`. More averages = smoother trace.
  Does not improve resolution — just reduces variance.
- **Window function** = the integration weights on the FPGA. Set at config time
  via the `window_type` parameter in `build_vsa_config()`. Changing the window
  produces a **massive qualitative difference** — rectangular vs. Blackman is
  the difference between -13 dB sidelobes (every strong signal smears across
  the spectrum) and -58 dB sidelobes (clean baseline, but peaks are 1.7x wider).
- **`frequency_step_hz`** is NOT the RBW. It's how densely you sample the
  frequency axis. Set it fine enough that you don't miss narrow features, but
  understand that the actual resolving power comes from `readout_length_ns`
  and the window choice.

**Good for:** Finding where oscillators are emitting, mapping mode structure,
checking for spurious signals across a wide band.

**Not good for:** Time-domain analysis, phase noise, Allan deviation — there's
no continuous time series.

**Data rate to PC:** `2 values x 4 bytes x (points/sec)` — trivially small.

---

## Mode 2: Gapless Tracking (`capture_emission_gapless`)

**Purpose:** Capture a long, continuous I/Q time series at a single frequency
for phase noise PSD and Allan deviation analysis.

**How it works:**

```
Set IF frequency ONCE (no retuning inside the loop)

For each of N samples (millions):
  1. measure("readout", "sensor", ...) ← fire readout pulse
  2. FPGA captures [readout_length_ns] raw ADC samples at 1 GSPS
  3. FPGA multiplies by cos/sin weights ON-CHIP, accumulates
  4. Produces exactly TWO numbers: I and Q
  5. save(I) and save(Q) → stream to PC
  6. Next measure() fires IMMEDIATELY (no wait, no phase reset)
```

**The critical insight:** The FPGA never stores the raw ADC samples. It
processes them **on the fly** — multiplying by integration weights and
accumulating — and only streams the 2 resulting demodulated values (I, Q) to
the PC. The raw samples are consumed and discarded in real time.

This is why you can run **10 million+ iterations**: the data rate to the PC is
only `2 values x 4 bytes x sample_rate`. At 1000 ns readout (1 MHz sample
rate), that's just **8 MB/s**.

**The NCO runs freely** with no phase resets between samples, preserving the
continuous phase history needed for Allan deviation.

**Sample rate = 1 / readout_length_ns.** With 1000 ns readout, you get 1 MHz
sampling, giving a Nyquist frequency of 500 kHz. This means you can measure
phase noise offset frequencies from near-DC (limited by total capture duration)
up to 500 kHz.

**Why it breaks below ~1000 ns readout:** The `save()` calls inside the QUA
loop add per-sample FPGA overhead (a few clock cycles). At 1000 ns readout,
this overhead is negligible compared to the measurement time. At shorter readout
times (e.g., 100 ns), the `save()` overhead becomes a significant fraction of
the total per-sample time, creating timing jitter or gaps that destroy phase
coherence — which shows up as corrupted Allan deviation and PSD plots.

**RBW, VBW, and windowing in this mode:**

The I/Q time series is converted to a phase noise PSD using Welch's method
in Python after capture. This is where RBW, VBW, and windowing come in — but
they are all controlled in software, not on the FPGA.

- **RBW** = `sample_rate / nperseg × ENBW`. At 1 MHz sample rate with
  `nperseg=8192` and Hann window: RBW = (1e6 / 8192) × 1.50 = 183 Hz.
  Larger `nperseg` = finer resolution but fewer segments to average.
- **VBW** = number of Welch segments = `total_samples / nperseg`. With 10M
  samples and nperseg=8192: ~1220 segments are averaged. More segments =
  smoother PSD. This is why long captures produce cleaner phase noise plots —
  you get more averaging for free.
- **Window function** = the `window` parameter in `scipy.signal.welch`.
  Default is Hann. You can change it to `'blackman'`, `'boxcar'`
  (rectangular), `'flattop'`, etc. The effect is the same as in the emission
  sweep (sidelobe rejection vs. resolution trade-off), but less dramatic
  because Welch already defaults to Hann and the segment averaging smooths
  things further.
- **Note on FPGA integration weights:** The FPGA integration weights
  (`window_type` in config) are also applied during demodulation. For gapless
  tracking, **use rectangular** — the FPGA window here sets the anti-aliasing
  bandwidth of each I/Q sample, and you want a flat passband. The spectral
  shaping for the PSD should be done by the Welch window in software, where
  you can experiment freely without re-acquiring data.

**Good for:** Phase noise at low-to-moderate offset frequencies (0.1 Hz to
500 kHz), Allan deviation, long-term frequency stability.

**Not good for:** High offset frequencies (> 500 kHz) — limited by the
minimum practical readout time of ~1000 ns.

**Data rate to PC:** ~8 MB/s at 1 MHz. Runs indefinitely.

---

## Mode 3: Raw ADC Burst (`capture_raw_adc_burst`) — NEW

**Purpose:** Capture raw ADC samples at the full 1 GSPS hardware rate for
phase noise at **high offset frequencies** (1 kHz to ~5 MHz).

**How it works:**

```
ONE measure() call with a long pulse (e.g., 1 ms = 1,000,000 ns):
  1. FPGA captures 1,000,000 raw ADC samples at 1 GSPS (1 ns spacing)
  2. ALL raw samples are buffered in FPGA stream memory
  3. After measure() completes, all samples are shipped to PC
  4. Python does the demodulation in software:
       i_demod = raw * cos(2*pi*f_IF*t)
       q_demod = raw * sin(2*pi*f_IF*t)
       → lowpass filter → decimate to effective sample rate
```

**The fundamental difference:** In Modes 1 and 2, the FPGA does the
demodulation and only streams 2 numbers per measurement. In Mode 3, the FPGA
acts as a **pure digitizer** — it captures and ships ALL the raw samples, and
Python does the math.

**Why this is fast but short:** At 1 GSPS, every millisecond produces 1 million
samples (~2 MB per channel). The FPGA has a finite stream buffer, so the burst
duration is limited (exact limit depends on OPX+ model — needs empirical
testing, likely in the 1-10 ms range). You cannot pause mid-burst to ship data
to the PC and resume — that would break the continuous time series.

**Why this complements Mode 2:** Mode 2 (gapless demod) can run for seconds or
minutes but is limited to ~500 kHz max offset. Mode 3 (raw ADC) reaches ~5 MHz
offset but can only run for milliseconds. Together, they cover the full phase
noise spectrum:

| Tier | Method | Effective sample rate | Duration | Offset coverage |
|------|--------|----------------------|----------|-----------------|
| Fast | Raw ADC burst (Mode 3) | ~10 MHz (after software demod) | ~1-10 ms | ~1 kHz to ~5 MHz |
| Slow | Gapless tracking (Mode 2) | 1 MHz (FPGA demod) | 10+ seconds | ~0.1 Hz to ~500 kHz |

The overlap region (~1 kHz to 500 kHz) is where the two PSDs are stitched.
This is exactly how commercial phase noise analyzers work (Keysight E5052B,
R&S FSWP) — multiple sample rates, stitched PSDs.

**RBW, VBW, and windowing in this mode:**

After software demodulation and decimation, the I/Q time series is converted
to a phase noise PSD using Welch's method — identical to Mode 2. The same
parameters apply, just at higher sample rates.

- **RBW** = `effective_sample_rate / nperseg × ENBW`. At 10 MHz effective
  rate with `nperseg=1024` and Hann window: RBW = (10e6 / 1024) × 1.50 =
  14.6 kHz. This is coarser than Mode 2 — the trade-off for reaching higher
  offset frequencies.
- **VBW** = number of Welch segments = `total_demod_samples / nperseg`. With
  a 1 ms burst at 10 MHz effective rate: 10,000 samples / 1024 ≈ 10 segments.
  This is much less averaging than Mode 2, so the fast-tier PSD will be
  noisier. Longer bursts (if FPGA allows) help.
- **Window function** = `window` parameter in `scipy.signal.welch`, same as
  Mode 2. Default Hann. Can experiment with Blackman for cleaner baselines
  at the cost of resolution.
- **No FPGA window** — the FPGA captures raw samples with no windowing or
  demodulation. All spectral shaping happens in Python during software demod
  and Welch PSD computation.

**Good for:** High offset frequency phase noise, fast spectral features,
short-timescale Allan deviation.

**Not good for:** Low offset frequencies — burst is too short.

---

## Summary: Why You Need Multiple Modes

The OPX+ FPGA is fundamentally a **real-time demodulator**, not a bulk data
recorder. It is optimized to multiply-accumulate on the fly and stream tiny
results, not to buffer and ship gigabytes of raw samples. This architecture
gives you two extremes:

1. **FPGA demod (Modes 1 & 2):** Low data rate, runs forever, limited bandwidth
   (max ~500 kHz offset at 1000 ns readout).

2. **Raw ADC (Mode 3):** Full 1 GSPS bandwidth, but limited duration because
   the FPGA must buffer all raw samples before shipping.

No single mode covers the full phase noise spectrum from near-DC to multi-MHz
offsets. The patching method — fast raw burst for high offsets, slow gapless
demod for low offsets, stitched in post-processing — is the standard solution
used by every commercial phase noise analyzer on the market.

---

## Quick Reference: RBW / VBW / Window Across All Modes

| | Emission Sweep | Gapless Tracking | Raw ADC Burst |
|---|---|---|---|
| **RBW set by** | `readout_length_ns` | `nperseg` in Welch | `nperseg` in Welch |
| **RBW formula** | ENBW / readout_time | (sample_rate / nperseg) × ENBW | (eff_sample_rate / nperseg) × ENBW |
| **VBW set by** | `number_of_averages` | total_samples / nperseg | total_demod_samples / nperseg |
| **Window applied** | On FPGA (integration weights) | In Python (Welch) | In Python (Welch) |
| **Window default** | Hann (config) | Hann (scipy) | Hann (scipy) |
| **Can change window without re-acquiring?** | No — must re-run | Yes | Yes |
