import matplotlib.pyplot as plt
import numpy as np
import scipy.signal as signal
from qm import QuantumMachinesManager
import time

from frequency_stability import (
    PhaseNoiseSlope,
    compute_amplitude_oadev,
    compute_oadev,
    compute_phase_noise_corner_frequencies,
    compute_psd_dbc_per_hz,
    demodulate_raw_adc,
    extract_pm_and_am,
    fit_phase_noise_model,
    plot_phase_noise_with_fit,
    plot_pm_am_panel,
    stitch_allan_variance,
    stitch_psd,
)
from vna.signalcore import SignalCoreLO
from vsa import (
    EmissionSweepSettings,
    VectorSignalAnalyzer,
    WindowType,
    build_vsa_config,
)

# ── Hardware ──
READOUT_LO_SERIAL_NUMBER = "10002F1B"

# ── RF Settings ──
# Park the LO 50 MHz below the pink oscillator's emission frequency.
# Adjust NOMINAL_CENTER_HZ to match your oscillator's actual frequency.
NOMINAL_CENTER_HZ = 6.744099e9
TARGET_IF_HZ = 50e6
READOUT_LO_FREQUENCY_HZ = NOMINAL_CENTER_HZ - TARGET_IF_HZ
READOUT_LO_POWER_DBM = 21.0

# ── Capture Parameters ──
# Slow tier: 1 MHz sample rate (1000 ns readout), 10M samples = 10 seconds
READOUT_LENGTH_NS = 1000
GAPLESS_NUMBER_OF_SAMPLES = 10_000_000

# Fast tier: 5 ms raw ADC burst at 1 GSPS
BURST_READOUT_LENGTH_NS = 10_000_000

# Software demod target: 20 MHz effective rate → 10 MHz Nyquist
EFFECTIVE_SAMPLE_RATE_HZ = 30e6

# Fast tier VBW averaging: number of independent bursts to capture and
# average. Each burst is ~5 ms, so 10 bursts = ~50 ms total hardware time.
# More bursts = smoother fast-tier PSD without losing frequency resolution.
# (The slow tier already has ~2400 Welch segments — it doesn't need this.)
NUMBER_OF_FAST_BURSTS = 3

# PSD stitching crossover: 10 kHz (well inside the overlap region)
CROSSOVER_FREQUENCY_HZ = 100_000.0

# AM stitching: disabled by default. The fast tier (software demod) and
# slow tier (FPGA demod) produce I/Q at different absolute scales. Phase
# is scale-invariant (arctan2 cancels gain), but amplitude is not
# (sqrt(I²+Q²) depends on gain). Until the two demod paths are
# cross-calibrated, AM stitching shows a ~20 dB systematic offset.
ENABLE_AM_STITCHING = False

# ── Phase Noise Fit Configuration ──
# Which power-law slopes to include in the L(f) fit.
# Comment/uncomment to enable/disable individual terms.
FIT_SLOPES = frozenset({
    PhaseNoiseSlope.F0,   # b_0:   white phase (flat floor)
    # PhaseNoiseSlope.F1, # b_{-1}: flicker phase (1/f)
    PhaseNoiseSlope.F2,   # b_{-2}: white frequency (1/f^2)
    PhaseNoiseSlope.F3,   # b_{-3}: flicker frequency (1/f^3)
    # PhaseNoiseSlope.F4,   # b_{-4}: frequency random walk (1/f^4)
})

# ── Coarse Sweep Parameters ──
# Quick emission sweep to find the actual carrier peak before phase noise
COARSE_SWEEP_SPAN_HZ = 5e6
COARSE_SWEEP_STEP_HZ = 10e3
COARSE_SWEEP_AVERAGES = 50


# ── Connect to hardware ──
print("Connecting to hardware...")
readout_lo = SignalCoreLO(READOUT_LO_SERIAL_NUMBER)
readout_lo.set_frequency(READOUT_LO_FREQUENCY_HZ)
readout_lo.set_power(READOUT_LO_POWER_DBM)
readout_lo.set_output(True)

config = build_vsa_config(
    sensor_intermediate_frequency_hz=TARGET_IF_HZ,
    readout_length_ns=READOUT_LENGTH_NS,
    burst_readout_length_ns=BURST_READOUT_LENGTH_NS,
    window_type=WindowType.RECTANGULAR,
)

quantum_machines_manager = QuantumMachinesManager(host="192.168.88.10")
quantum_machine = quantum_machines_manager.open_qm(config)
vsa = VectorSignalAnalyzer(quantum_machine, readout_lo, config)

time.sleep(2)


# ══════════════════════════════════════════════════════════════════════
# STEP 0: Coarse emission sweep — find the actual carrier peak
# ══════════════════════════════════════════════════════════════════════
print(f"\n=== Coarse emission sweep ({COARSE_SWEEP_SPAN_HZ / 1e6:.0f} MHz span) ===")
sweep_settings = EmissionSweepSettings(
    center_frequency_hz=NOMINAL_CENTER_HZ,
    span_frequency_hz=COARSE_SWEEP_SPAN_HZ,
    frequency_step_hz=COARSE_SWEEP_STEP_HZ,
    number_of_averages=COARSE_SWEEP_AVERAGES,
    readout_length_ns=READOUT_LENGTH_NS,
)
sweep_result = vsa.emission_sweep(sweep_settings)

# Find the peak
peak_index = np.argmax(sweep_result.power_dbm_averaged)
peak_frequency_hz = sweep_result.absolute_frequency_axis_hz[peak_index]
peak_power_dbm = sweep_result.power_dbm_averaged[peak_index]
frequency_offset_from_nominal = peak_frequency_hz - NOMINAL_CENTER_HZ

print(f"  Peak found at {peak_frequency_hz / 1e9:.6f} GHz ({peak_power_dbm:.1f} dBm)")
print(f"  Offset from NOMINAL_CENTER_HZ: {frequency_offset_from_nominal / 1e3:+.1f} kHz")

# If peak is far from nominal, warn but continue
if abs(frequency_offset_from_nominal) > 100e3:
    print(f"  WARNING: Peak is {frequency_offset_from_nominal / 1e3:+.0f} kHz from nominal!")
    print(f"  Consider updating NOMINAL_CENTER_HZ to {peak_frequency_hz:.0f}")


# ══════════════════════════════════════════════════════════════════════
# STEP 1: Test the raw ADC burst FIRST (find FPGA buffer limit)
# ══════════════════════════════════════════════════════════════════════
print(f"\n=== Testing raw ADC burst ({BURST_READOUT_LENGTH_NS / 1e6:.1f} ms) ===")
try:
    raw_result = vsa.capture_raw_adc_burst(if_frequency_hz=TARGET_IF_HZ)
    print(f"Raw ADC burst OK: {len(raw_result.adc_input_1)} samples in {raw_result.elapsed_seconds:.2f} s")
    print(f"  Channel 1 range: [{raw_result.adc_input_1.min():.4f}, {raw_result.adc_input_1.max():.4f}]")
    print(f"  Channel 2 range: [{raw_result.adc_input_2.min():.4f}, {raw_result.adc_input_2.max():.4f}]")
except Exception as error:
    print(f"Raw ADC burst FAILED: {error}")
    print("Try reducing BURST_READOUT_LENGTH_NS (e.g., 100_000 for 100 us)")
    readout_lo.set_output(False)
    readout_lo.close()
    raise

# Plot the raw IF spectrum — shows the carrier peak as the ADC sees it
raw_sample_rate_hz = 1e9 / raw_result.adc_sample_interval_ns
f_raw, psd_raw = signal.welch(
    raw_result.adc_input_1,
    fs=raw_sample_rate_hz,
    nperseg=min(8192, len(raw_result.adc_input_1)),
    return_onesided=True,
)
valid_raw = f_raw > 0
f_raw = f_raw[valid_raw]
psd_raw = psd_raw[valid_raw]

raw_figure, raw_axes = plt.subplots(figsize=(10, 5))
raw_axes.plot(f_raw / 1e6, 10 * np.log10(psd_raw), color="purple", linewidth=1)
raw_axes.axvline(TARGET_IF_HZ / 1e6, color="red", ls="--", alpha=0.7,
                  label=f"Expected IF: {TARGET_IF_HZ / 1e6:.0f} MHz")
raw_axes.set_title("Raw ADC Burst — IF Spectrum (carrier should be visible here)")
raw_axes.set_xlabel("Frequency (MHz)")
raw_axes.set_ylabel("PSD (dB)")
raw_axes.legend()
raw_axes.grid(True, which="both", ls="--", alpha=0.5)
plt.tight_layout()
plt.show(block=False)


# ══════════════════════════════════════════════════════════════════════
# STEP 2: Run the full composite phase noise measurement
# ══════════════════════════════════════════════════════════════════════
print(f"\n=== Running composite phase noise measurement ===")
print(f"  Fast tier: {BURST_READOUT_LENGTH_NS / 1e6:.1f} ms raw ADC burst")
print(f"  Slow tier: {GAPLESS_NUMBER_OF_SAMPLES} samples at {1e9 / READOUT_LENGTH_NS / 1e6:.0f} MHz")
print(f"  Crossover: {CROSSOVER_FREQUENCY_HZ / 1e3:.1f} kHz")

composite_result = vsa.capture_composite_phase_noise(
    if_frequency_hz=TARGET_IF_HZ,
    effective_sample_rate_hz=EFFECTIVE_SAMPLE_RATE_HZ,
    gapless_number_of_samples=GAPLESS_NUMBER_OF_SAMPLES,
    crossover_frequency_hz=CROSSOVER_FREQUENCY_HZ,
)
print(f"Composite capture complete in {composite_result.elapsed_seconds:.1f} s")


# ══════════════════════════════════════════════════════════════════════
# STEP 3: Extract slow tier PM + AM (single capture, already done)
# ══════════════════════════════════════════════════════════════════════
print("\n=== Extracting PM and AM ===")

slow_result = composite_result.gapless_result
slow_sample_rate_hz = 1e9 / slow_result.sampling_interval_ns

slow_phase_residuals, slow_fractional_amplitude = extract_pm_and_am(
    slow_result.i_raw, slow_result.q_raw, slow_sample_rate_hz
)
print(f"  Slow tier: {len(slow_phase_residuals)} samples at {slow_sample_rate_hz / 1e6:.1f} MHz")


# ══════════════════════════════════════════════════════════════════════
# STEP 4: Fast tier VBW averaging — multiple bursts, averaged PSDs
# ══════════════════════════════════════════════════════════════════════
print(f"\n=== Fast tier: {NUMBER_OF_FAST_BURSTS} bursts for VBW averaging ===")

FAST_WELCH_NPERSEG = 1024
SLOW_WELCH_NPERSEG = 8192
WELCH_WINDOW = "hann"

# Accumulate fast-tier PSDs in LINEAR power across bursts, then average.
# Averaging in linear power is correct; averaging in dB would bias the result.
fast_pm_psd_accumulator = None
fast_am_psd_accumulator = None
fast_pm_frequency_hz = None

# Also accumulate Allan variances across bursts (variance is additive
# for independent captures — averaging N estimates reduces uncertainty by sqrt(N))
fast_pm_avar_accumulator = None
fast_am_avar_accumulator = None
fast_pm_taus = None
fast_sample_rate_hz = None

for burst_index in range(NUMBER_OF_FAST_BURSTS):
    # Capture a fresh burst
    raw_burst = vsa.capture_raw_adc_burst(if_frequency_hz=TARGET_IF_HZ)

    # Software demodulate
    burst_i, burst_q, burst_sample_interval_ns = demodulate_raw_adc(
        raw_adc=raw_burst.adc_input_1,
        if_frequency_hz=TARGET_IF_HZ,
        adc_sample_rate_hz=1e9 / raw_burst.adc_sample_interval_ns,
        effective_sample_rate_hz=EFFECTIVE_SAMPLE_RATE_HZ,
    )
    fast_sample_rate_hz = 1e9 / burst_sample_interval_ns

    # Extract PM + AM
    burst_pm, burst_am = extract_pm_and_am(burst_i, burst_q, fast_sample_rate_hz)

    # Compute PSDs for this burst (in dBc/Hz)
    freq_pm, dbc_pm = compute_psd_dbc_per_hz(
        burst_pm, fast_sample_rate_hz, FAST_WELCH_NPERSEG, WELCH_WINDOW
    )
    freq_am, dbc_am = compute_psd_dbc_per_hz(
        burst_am, fast_sample_rate_hz, FAST_WELCH_NPERSEG, WELCH_WINDOW
    )

    # Convert dBc/Hz to linear power for accumulation
    linear_pm = 10.0 ** (dbc_pm / 10.0)
    linear_am = 10.0 ** (dbc_am / 10.0)

    # Compute Allan variance for this burst
    burst_pm_taus, burst_pm_adev, _, _ = compute_oadev(
        burst_pm, fast_sample_rate_hz, NOMINAL_CENTER_HZ
    )
    burst_am_taus, burst_am_adev, _, _ = compute_amplitude_oadev(
        burst_am, fast_sample_rate_hz
    )
    burst_pm_avar = burst_pm_adev ** 2
    burst_am_avar = burst_am_adev ** 2

    if fast_pm_psd_accumulator is None:
        fast_pm_psd_accumulator = linear_pm
        fast_am_psd_accumulator = linear_am
        fast_pm_frequency_hz = freq_pm
        fast_pm_avar_accumulator = burst_pm_avar
        fast_am_avar_accumulator = burst_am_avar
        fast_pm_taus = burst_pm_taus
    else:
        fast_pm_psd_accumulator += linear_pm
        fast_am_psd_accumulator += linear_am
        fast_pm_avar_accumulator += burst_pm_avar
        fast_am_avar_accumulator += burst_am_avar

    print(f"  Burst {burst_index + 1}/{NUMBER_OF_FAST_BURSTS} done")

# Average PSDs (linear power → dBc/Hz)
fast_pm_dbc_per_hz = 10.0 * np.log10(fast_pm_psd_accumulator / NUMBER_OF_FAST_BURSTS)
fast_am_frequency_hz = fast_pm_frequency_hz  # same frequency grid
fast_am_dbc_per_hz = 10.0 * np.log10(fast_am_psd_accumulator / NUMBER_OF_FAST_BURSTS)

# Average Allan variances → deviation
fast_pm_avar_averaged = fast_pm_avar_accumulator / NUMBER_OF_FAST_BURSTS
fast_am_avar_averaged = fast_am_avar_accumulator / NUMBER_OF_FAST_BURSTS
fast_pm_adev = np.sqrt(fast_pm_avar_averaged)
fast_am_adev = np.sqrt(fast_am_avar_averaged)
fast_am_taus = fast_pm_taus  # same tau grid

# Diagnostic: compare amplitude scales between tiers
fast_amplitude_mean = np.mean(np.sqrt(burst_i ** 2 + burst_q ** 2))
slow_amplitude_mean = np.mean(np.sqrt(slow_result.i_raw ** 2 + slow_result.q_raw ** 2))
print(f"  Fast tier A0 (mean amplitude): {fast_amplitude_mean:.6f}")
print(f"  Slow tier A0 (mean amplitude): {slow_amplitude_mean:.6f}")
print(f"  Ratio (fast/slow): {fast_amplitude_mean / slow_amplitude_mean:.2f}x")

# Slow tier PSDs (single capture, already has ~2400 Welch segments)
slow_pm_frequency_hz, slow_pm_dbc_per_hz = compute_psd_dbc_per_hz(
    slow_phase_residuals, slow_sample_rate_hz, SLOW_WELCH_NPERSEG, WELCH_WINDOW
)
slow_am_frequency_hz, slow_am_dbc_per_hz = compute_psd_dbc_per_hz(
    slow_fractional_amplitude, slow_sample_rate_hz, SLOW_WELCH_NPERSEG, WELCH_WINDOW
)

print(f"\n  Fast PM PSD: {len(fast_pm_frequency_hz)} bins, "
      f"{fast_pm_frequency_hz[0]:.1f} - {fast_pm_frequency_hz[-1]:.0f} Hz "
      f"({NUMBER_OF_FAST_BURSTS} bursts averaged)")
print(f"  Slow PM PSD: {len(slow_pm_frequency_hz)} bins, "
      f"{slow_pm_frequency_hz[0]:.3f} - {slow_pm_frequency_hz[-1]:.0f} Hz")


# ══════════════════════════════════════════════════════════════════════
# STEP 5: Stitch PSDs for PM and AM
# ══════════════════════════════════════════════════════════════════════
print("\n=== Stitching PSDs ===")

stitched_pm_frequency_hz, stitched_pm_dbc_per_hz = stitch_psd(
    slow_pm_frequency_hz, slow_pm_dbc_per_hz,
    fast_pm_frequency_hz, fast_pm_dbc_per_hz,
    crossover_frequency_hz=CROSSOVER_FREQUENCY_HZ,
    label="Phase noise",
)

if ENABLE_AM_STITCHING:
    stitched_am_frequency_hz, stitched_am_dbc_per_hz = stitch_psd(
        slow_am_frequency_hz, slow_am_dbc_per_hz,
        fast_am_frequency_hz, fast_am_dbc_per_hz,
        crossover_frequency_hz=CROSSOVER_FREQUENCY_HZ,
        label="AM noise",
    )
else:
    print("  AM stitching disabled (ENABLE_AM_STITCHING=False) — using slow tier only")


# ══════════════════════════════════════════════════════════════════════
# STEP 6: Slow-tier Allan deviations + stitching
# (Fast-tier Allan variances already averaged across bursts in Step 4)
# ══════════════════════════════════════════════════════════════════════
print("\n=== Computing slow-tier Allan deviations ===")

# Slow tier PM OADEV
slow_pm_taus, slow_pm_adev, _, _ = compute_oadev(
    slow_phase_residuals, slow_sample_rate_hz, NOMINAL_CENTER_HZ
)

# Slow tier AM OADEV
slow_am_taus, slow_am_adev, _, _ = compute_amplitude_oadev(
    slow_fractional_amplitude, slow_sample_rate_hz
)

print(f"  Fast tier Allan: {len(fast_pm_taus)} tau points "
      f"({NUMBER_OF_FAST_BURSTS} bursts averaged)")
print(f"  Slow tier Allan: {len(slow_pm_taus)} tau points (single capture)")

# Stitch PM Allan variance
stitched_pm_taus, stitched_pm_avar = stitch_allan_variance(
    fast_pm_taus, fast_pm_adev,
    slow_pm_taus, slow_pm_adev,
    label="PM Allan variance",
)
stitched_pm_adev = np.sqrt(stitched_pm_avar)

if ENABLE_AM_STITCHING:
    # Stitch AM Allan variance
    stitched_am_taus, stitched_am_avar = stitch_allan_variance(
        fast_am_taus, fast_am_adev,
        slow_am_taus, slow_am_adev,
        label="AM Allan variance",
    )
    stitched_am_adev = np.sqrt(stitched_am_avar)


# ══════════════════════════════════════════════════════════════════════
# STEP 7: PM power-law fit on stitched PSD
# ══════════════════════════════════════════════════════════════════════
print("\n=== Fitting phase noise power-law model ===")
phase_noise_coefficients = fit_phase_noise_model(
    stitched_pm_frequency_hz,
    stitched_pm_dbc_per_hz,
    fit_slopes=FIT_SLOPES,
)
corner_frequencies = compute_phase_noise_corner_frequencies(phase_noise_coefficients)

print(f"  b_0  (white phase):    {phase_noise_coefficients.white_phase:.2e}")
print(f"  b_-1 (flicker phase):  {phase_noise_coefficients.flicker_phase:.2e}")
print(f"  b_-2 (white freq):     {phase_noise_coefficients.white_frequency:.2e}")
print(f"  b_-3 (flicker freq):   {phase_noise_coefficients.flicker_frequency:.2e}")
print(f"  b_-4 (freq RW):        {phase_noise_coefficients.frequency_random_walk:.2e}")
print("  Corner frequencies:")
for corner_name, corner_value in corner_frequencies.items():
    if corner_value is not None:
        print(f"    {corner_name}: {corner_value:.0f} Hz")

# Show the dedicated fit plot
plot_phase_noise_with_fit(
    stitched_pm_frequency_hz,
    stitched_pm_dbc_per_hz,
    phase_noise_coefficients,
    title=f"Phase Noise Fit — {NOMINAL_CENTER_HZ / 1e9:.6f} GHz",
    y_min_dbc=-140,
    fit_slopes=FIT_SLOPES,
)


# ══════════════════════════════════════════════════════════════════════
# STEP 8: Publication 2x2 panel — PM and AM, PSD and Allan
# ══════════════════════════════════════════════════════════════════════
print("\n=== Plotting 2x2 PM/AM panel ===")

# When AM stitching is disabled, pass empty arrays for fast AM tier
# so the plot only shows slow-tier AM (no misleading fast-tier overlay)
if ENABLE_AM_STITCHING:
    plot_am_fast_freq = fast_am_frequency_hz
    plot_am_fast_dbc = fast_am_dbc_per_hz
    plot_am_fast_taus = fast_am_taus
    plot_am_fast_adev = fast_am_adev
else:
    plot_am_fast_freq = np.array([])
    plot_am_fast_dbc = np.array([])
    plot_am_fast_taus = np.array([])
    plot_am_fast_adev = np.array([])

plot_pm_am_panel(
    # PM PSD per-tier
    pm_slow_frequency_hz=slow_pm_frequency_hz,
    pm_slow_dbc_per_hz=slow_pm_dbc_per_hz,
    pm_fast_frequency_hz=fast_pm_frequency_hz,
    pm_fast_dbc_per_hz=fast_pm_dbc_per_hz,
    # AM PSD per-tier (fast tier empty when stitching disabled)
    am_slow_frequency_hz=slow_am_frequency_hz,
    am_slow_dbc_per_hz=slow_am_dbc_per_hz,
    am_fast_frequency_hz=plot_am_fast_freq,
    am_fast_dbc_per_hz=plot_am_fast_dbc,
    # PM Allan per-tier
    pm_slow_taus=slow_pm_taus,
    pm_slow_adev=slow_pm_adev,
    pm_fast_taus=fast_pm_taus,
    pm_fast_adev=fast_pm_adev,
    # AM Allan per-tier (fast tier empty when stitching disabled)
    am_slow_taus=slow_am_taus,
    am_slow_adev=slow_am_adev,
    am_fast_taus=plot_am_fast_taus,
    am_fast_adev=plot_am_fast_adev,
    title=(
        f"Pink Oscillator PM/AM — Composite "
        f"(Carrier: {NOMINAL_CENTER_HZ / 1e9:.6f} GHz)"
    ),
)

# ── Cleanup ──
readout_lo.set_output(False)
readout_lo.close()
