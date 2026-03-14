# Phase Noise and Allan Deviation — An Operator's Guide

This document explains the two standard ways to characterize oscillator
instability, how they relate to each other through the power-law noise model,
and the practical pitfalls (detrending, windowing) that will corrupt your
measurements if you get them wrong.

Everything here applies to any oscillator measured with the OPX+ acting as a
software-defined VSA — gapless I/Q tracking (Mode 2) or raw ADC burst
(Mode 3). The acquisition mechanics are covered in
[vsa-acquisition-modes.md](vsa-acquisition-modes.md); this guide covers what
you do with the data after capture.

---

## 1. What Phase Noise L(f) Measures

Phase noise is the **frequency-domain** view of oscillator instability. You
have a carrier at some nominal frequency f_0, and L(f) tells you how much
noise power exists at each offset frequency f from that carrier.

Formally:

```
L(f) = single-sideband phase noise power spectral density, in dBc/Hz
     = 10 * log10( S_phi(f) / 2 )

where S_phi(f) is the double-sideband PSD of the phase fluctuations phi(t).
```

The units "dBc/Hz" mean: noise power relative to the carrier, normalized to a
1 Hz measurement bandwidth. A spec like "-110 dBc/Hz at 10 kHz offset" means
that in a 1 Hz band centered 10 kHz away from the carrier, the noise is 110 dB
below the carrier power.

**What it looks like:** An L(f) plot is log-log — offset frequency on the
x-axis, dBc/Hz on the y-axis. A good oscillator slopes steeply downward at
close offsets (dominated by 1/f noise) and flattens out at far offsets (thermal
noise floor). Spurs show up as sharp peaks rising above the continuous noise.

**Good for:**

- Comparing your oscillator against a datasheet spec (datasheets always quote
  L(f) at specific offset frequencies)
- Spotting discrete spurs (power supply harmonics, PLL reference leakage,
  mechanical vibration tones)
- Identifying noise slope regions (f^{-1}, f^{-2}, f^{-3}) to diagnose what
  type of noise dominates at each offset range

**Computed from:** The I/Q time series captured in gapless tracking or raw ADC
burst mode. Extract instantaneous phase phi(t) = atan2(Q, I), detrend it
(Section 5), then compute the Welch PSD of the detrended phase.

---

## 2. What Allan Deviation sigma_y(tau) Measures

Allan deviation (ADEV) is the **time-domain** view of the same underlying
instability. Instead of asking "how much noise at each offset frequency?", it
asks "how stable is the frequency over observation time tau?"

Formally:

```
sigma_y(tau) = overlapping Allan deviation of fractional frequency y(t)
             = sqrt( (1/2) * <(y_{n+1} - y_n)^2> )

where y(t) = (f(t) - f_0) / f_0 is the fractional frequency deviation.
```

The variable tau is the **observation time** (also called averaging time or
gate time). At each tau, ADEV tells you the expected fractional frequency
fluctuation between two adjacent measurements of duration tau.

**What it looks like:** An ADEV plot is also log-log — tau on the x-axis,
sigma_y(tau) on the y-axis. Different noise processes produce different slopes
(see Section 3). A good oscillator has a "bathtub" shape: decreasing at short
tau (white/flicker noise averages down), flat or minimum at some optimal tau,
then increasing at long tau (drift takes over).

**Good for:**

- Comparing oscillators head-to-head ("oscillator A is 10x more stable than B
  at 1-second gate time")
- Identifying the dominant noise type from the slope (Section 3)
- Determining how long you can meaningfully average before drift takes over
  (the tau at the ADEV minimum)
- Answering practical questions like "if I gate my counter for 100 ms, what
  frequency uncertainty should I expect?"

**Computed from:** The same I/Q time series. Extract instantaneous frequency
f(t) = (1/2*pi) * d(phi)/dt, compute fractional frequency y(t), then pass to
`allantools.oadev()`. Use OADEV (overlapping Allan deviation) — it uses all
possible overlapping samples at each tau, giving better confidence than
non-overlapping ADEV with no statistical penalty.

---

## 3. How They Relate — The Power-Law Noise Model

Phase noise and Allan deviation are **two views of the same underlying noise
process**. Any oscillator's noise can be decomposed into a sum of power-law
terms, each with a characteristic slope in both L(f) and ADEV. This is the
Rubiola power-law model (see: E. Rubiola, "Phase Noise and Frequency
Stability in Oscillators", Cambridge University Press).

| Noise Type | L(f) slope | ADEV slope | Physical Source |
|---|---|---|---|
| White phase (WPM) | f^0 (flat) | tau^{-1} | Additive broadband noise (amplifier thermal noise) |
| White frequency (WFM) | f^{-1} | tau^{-1/2} | Random frequency jitter |
| Flicker frequency (FFM) | f^{-2} | tau^0 (flat) | 1/f processes in the oscillator loop |
| Frequency random walk (RWFM) | f^{-3} | tau^{+1/2} | Environmental perturbation (vibration, temperature) |
| Frequency drift | f^{-4} | tau^{+1} | Aging, thermal drift |

**How to read this table:** If you see a region of your L(f) plot that falls
as f^{-2} (20 dB/decade), that's flicker frequency noise. The same noise will
show up as a flat region (tau^0) in your ADEV plot. The table lets you
cross-reference between the two domains.

**The WPM/flicker PM ambiguity:** ADEV cannot distinguish white phase
modulation (WPM, f^0 in L(f)) from flicker phase modulation (flicker PM,
f^{-1} in L(f)) — both produce a tau^{-1} slope in ADEV. If you see tau^{-1}
in your ADEV and need to know which one it is, you need **Modified Allan
Deviation (MDEV)** from `allantools.mdev()`. MDEV gives tau^{-3/2} for WPM
and tau^{-1} for flicker PM. In practice, for room-temperature RF work, the
tau^{-1} region is almost always dominated by the thermal noise floor of your
measurement system (WPM), so this ambiguity rarely matters — but it's good to
know the tool exists.

**Practical use of the table:** When you compute both L(f) and ADEV from the
same capture, the slopes should be consistent according to this table. If they
are not, something is wrong with your processing — usually a detrending
problem (Section 5).

---

## 4. When to Use Which

**Use L(f) when:**

- You need to check against a datasheet (datasheets quote phase noise as
  L(f) at specific offsets — e.g., "-110 dBc/Hz at 10 kHz")
- You are looking for discrete spurs (PLL reference feedthrough, power supply
  harmonics, vibration-induced sidebands) — these show up as sharp peaks in
  L(f) but get averaged into the continuum in ADEV
- You need to see exactly what is happening at a specific offset frequency
- You are debugging a noise source and want to see the slope break points
  where one noise type hands off to another

**Use OADEV when:**

- You are comparing two oscillators and need a single stability number at a
  given gate time ("which one is better at tau = 1 ms?")
- You need to identify the dominant noise type over a range of time scales
  (the slope of ADEV vs tau tells you directly)
- You care about long-term stability (drift, environmental sensitivity) —
  ADEV at long tau captures this naturally
- You are designing a measurement and need to know the optimal averaging time
  (the tau at the ADEV minimum)

**Best practice: compute BOTH from the same capture.** They are complementary
views of the same data. L(f) gives you spectral detail (spurs, slope breaks).
ADEV gives you the stability summary and tells you when drift takes over.
Computing both takes negligible extra time and there is no reason not to.

---

## 5. The Critical Role of Detrending

This is the single most important processing step and the #1 source of
corrupted results. Get this wrong and everything downstream is garbage.

### Why detrending is necessary

When you capture I/Q data from a free-running oscillator, the instantaneous
phase phi(t) contains a **massive linear ramp** from the carrier frequency
offset. Even if the oscillator is nominally at f_0, it will be offset by some
amount delta_f (could be Hz, could be kHz). Over a 10-second capture, that
offset accumulates as:

```
phi_ramp(t) = 2 * pi * delta_f * t
```

This ramp has nothing to do with oscillator noise — it is just the static
frequency offset between the oscillator and your measurement reference. If you
compute the PSD of phi(t) without removing it, the ramp dominates everything
and you see a massive f^{-2} slope (it looks like flicker frequency noise, but
it is not — it is just the DC offset masquerading as noise).

### Detrending in practice

Detrending means fitting and subtracting a polynomial from phi(t) before
computing the PSD or ADEV.

**degree=1 (linear detrend) — the default:**
Removes the mean frequency offset (the linear phase ramp). This is correct
for short-to-moderate captures where the oscillator frequency is approximately
constant over the capture duration. Use this unless you have a specific reason
to go higher.

```python
# Standard linear detrend
import numpy as np
phase_detrended = scipy.signal.detrend(phase, type='linear')
# equivalent to: fit a line, subtract it
```

**degree=2 (quadratic detrend) — for long captures:**
Removes both the mean frequency offset AND a linear frequency drift (the
frequency itself is changing over the capture). Use this when:
- Captures are longer than ~1 second
- The oscillator has measurable drift (e.g., warm-up, temperature ramp)
- You see a suspiciously steep low-frequency slope in your L(f) even after
  linear detrending

```python
# Quadratic detrend using numpy
coefficients = np.polyfit(time_array, phase, deg=2)
trend = np.polyval(coefficients, time_array)
phase_detrended = phase - trend
```

**degree > 2 — NEVER:**
Do not use cubic or higher polynomial detrending. Higher-order polynomials
have enough degrees of freedom to fit and remove **real low-frequency noise**,
not just deterministic trends. This corrupts your measurement by artificially
suppressing the very thing you are trying to measure.

### What happens if you get it wrong

**Too little detrending (no detrend, or degree=0 on data with frequency offset):**

- L(f) shows a steep f^{-2} or f^{-3} slope at low offsets that is NOT real
  noise — it is the frequency offset leaking through
- ADEV shows an artificial tau^{+1} (drift) slope even if the oscillator is
  stable
- The entire low-frequency portion of your measurement is dominated by the
  offset artifact, hiding the real noise
- **Diagnosis:** If L(f) at 1 Hz offset is 40+ dB higher than you expect from
  the datasheet, you probably forgot to detrend

**Too much detrending (degree=3 or higher):**

- L(f) shows an artificial "knee" or rolloff at low offsets — the polynomial
  has absorbed real noise and made the spectrum look cleaner than reality
- ADEV at long tau drops below what is physically possible — the polynomial
  subtracted out real low-frequency fluctuations
- You will underestimate the oscillator's noise at close-in offsets
- **Diagnosis:** If your L(f) at low offsets looks suspiciously good compared
  to the datasheet, or if ADEV keeps decreasing at long tau when it should
  flatten or rise, you are over-detrending

**The safe protocol:**

1. Always start with degree=1 (linear detrend)
2. Look at the L(f) result — does it make sense? Compare to datasheet if
   available.
3. If you see a suspiciously steep low-frequency slope, try degree=2 and see
   if the slope moderates to something physically reasonable
4. Never go above degree=2. If degree=2 does not fix a suspicious slope, the
   problem is elsewhere (capture too short, insufficient averaging, systematic
   errors)

---

## 6. Windowing in PSD vs. Emission Sweep

Windowing comes up in two very different contexts in the OPX+ measurement
system, and the impact is dramatically different between them. Understanding
why prevents you from either over-optimizing or under-thinking your window
choice.

### Emission sweep: window is baked into FPGA integration weights

In the emission sweep (Mode 1), the OPX+ steps through frequencies and at each
point multiplies the raw ADC data by integration weights on the FPGA. Those
weights ARE the window function — they are set at config time and cannot be
changed without re-acquiring.

**The window choice has a massive effect here** because the emission sweep
resolves **discrete spectral features** — carrier peaks, spurs, harmonics. The
sidelobes of the window function determine whether a small spur 30 dB below the
carrier is visible or buried under the sidelobe skirt of the carrier itself:

- Rectangular window (-13 dB sidelobes): A spur at -30 dBc sitting 2 bins away
  from the carrier is invisible — swamped by the carrier's sidelobes
- Hann window (-31 dB sidelobes): The same spur is just barely visible
- Blackman window (-58 dB sidelobes): The spur stands out clearly above the
  sidelobe floor

This is the classic dynamic range vs. resolution trade-off, and for discrete
peak measurements it is critical.

### Welch PSD (gapless/raw ADC): window applied per-segment in software

In Modes 2 and 3, you capture a continuous I/Q time series and compute the
phase noise PSD using Welch's method in Python. The window is applied to each
Welch segment in software (`scipy.signal.welch`, default Hann).

**The window choice matters much less here** because you are measuring a
**continuous noise floor**, not resolving discrete peaks against a clean
baseline. When noise leaks through sidelobes, it leaks into... more noise at
a similar level. The sidelobe leakage adds a small bias to nearby bins, but
because the noise is broadband and continuous, the effect is modest — typically
a fraction of a dB, not the 20-40 dB difference you see with discrete peaks.

The scipy default (Hann) is the standard choice and is correct for phase noise
PSD. There is rarely a reason to change it. If you do want to experiment:

- **Blackman:** Slightly cleaner far-offset floor at the cost of ~15% wider
  main lobe. Useful if you suspect a spur is contaminating your noise floor
  measurement.
- **Rectangular (boxcar):** Narrowest possible frequency bins but worst
  sidelobe leakage. Almost never a good choice for noise PSD.
- **Flat-top:** Designed for accurate amplitude measurement of discrete tones.
  Not useful for noise PSD.

### The key insight

The emission sweep and Welch PSD are doing the same underlying math (windowed
Fourier analysis), but the nature of the signal they are analyzing is
fundamentally different:

- **Emission sweep:** Resolves discrete peaks (carriers, spurs) against a
  quiet background. Sidelobes determine dynamic range. Window choice is
  critical.
- **Welch PSD:** Measures a continuous noise spectrum. Sidelobes cause noise
  to leak into noise. Window choice is minor — use Hann and move on.

Do not spend time optimizing the Welch window for phase noise PSD. Spend that
time on detrending (Section 5) and capture duration — those have orders of
magnitude more impact on your result.

---

## Quick Reference

| | L(f) Phase Noise | ADEV sigma_y(tau) |
|---|---|---|
| **Domain** | Frequency (offset from carrier) | Time (observation interval) |
| **Units** | dBc/Hz | Dimensionless (fractional) |
| **X-axis** | Offset frequency f [Hz] | Averaging time tau [s] |
| **Shows spurs?** | Yes (sharp peaks) | No (averaged in) |
| **Identifies noise type?** | By slope of L(f) vs f | By slope of ADEV vs tau |
| **Datasheet format?** | Yes (standard) | Sometimes (less common) |
| **Computed from** | PSD of detrended phi(t) | OADEV of fractional frequency y(t) |
| **Key pitfall** | Detrending (Section 5) | Detrending (Section 5) |
| **Tool** | `scipy.signal.welch` | `allantools.oadev` |
