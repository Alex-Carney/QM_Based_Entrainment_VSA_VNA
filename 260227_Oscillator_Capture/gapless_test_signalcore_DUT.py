import matplotlib.pyplot as plt
import numpy as np
import scipy.signal as signal
from matplotlib.colors import LogNorm
from qm import QuantumMachinesManager

from vna.signalcore import SignalCoreLO
from vsa import VectorSignalAnalyzer, WindowType, build_vsa_config
from frequency_stability.allan_frequency_analysis import compute_and_plot_oadev

# ── Hardware serial numbers ──
READOUT_LO_SERIAL_NUMBER = "10002F1B"
DUT_LO_SERIAL_NUMBER = "10002F26"

# ── Gapless Tracking Parameters ──
# 1 microsecond integration = 1 MHz sampling rate (1,000,000 points = 1 second)
READOUT_LENGTH_NS = 1000
NUMBER_OF_SAMPLES = 10_000

# ── RF Settings ──
# 1. Define the "Center" of your experiment
NOMINAL_CENTER_HZ = 6.682780e9

# 2. Park the Readout LO permanently 50 MHz below the center
TARGET_IF_HZ = 50e6
READOUT_LO_FREQUENCY_HZ = NOMINAL_CENTER_HZ - TARGET_IF_HZ
READOUT_LO_POWER_DBM = 21.0

# 3. Move the DUT relative to the center
# Moving it by -300 kHz will physically change the IF to 49.7 MHz.
# Because the OPX NCO is parked at 50.0 MHz, the peak will appear at +/- 300 kHz.
DUT_FREQUENCY_HZ = NOMINAL_CENTER_HZ + 50e3
DUT_POWER_DBM = 0

# ── Hardware DSP Correction (Gram-Schmidt) ──
def apply_gram_schmidt_correction(i_raw: np.ndarray, q_raw: np.ndarray):
    """
    Corrects hardware IQ mixer imbalances (gain mismatch and phase skew)
    using global Gram-Schmidt orthogonalization.
    """
    # 1. Remove DC offsets
    i_centered = i_raw - np.mean(i_raw)
    q_centered = q_raw - np.mean(q_raw)
    
    # 2. Correct Phase Skew (Project Q to be perfectly orthogonal to I)
    # The dot product finds how much of I has "leaked" into Q
    leakage = np.sum(i_centered * q_centered) / np.sum(i_centered**2)
    q_ortho = q_centered - leakage * i_centered
    
    # 3. Correct Amplitude Imbalance (Force Q variance to match I variance)
    gain_correction = np.std(i_centered) / np.std(q_ortho)
    q_final = q_ortho * gain_correction
    
    return i_centered, q_final

# ── Connect to hardware ──
readout_lo = SignalCoreLO(READOUT_LO_SERIAL_NUMBER)
readout_lo.set_frequency(READOUT_LO_FREQUENCY_HZ)
readout_lo.set_power(READOUT_LO_POWER_DBM)
readout_lo.set_output(True)

# dut_lo = SignalCoreLO(DUT_LO_SERIAL_NUMBER)
# dut_lo.set_frequency(DUT_FREQUENCY_HZ)
# dut_lo.set_power(DUT_POWER_DBM)
# dut_lo.set_output(True)

# Build config specifically for gapless: MUST be Rectangular window
config = build_vsa_config(
    sensor_intermediate_frequency_hz=TARGET_IF_HZ,
    readout_length_ns=READOUT_LENGTH_NS,
    # MUST BE RECTANGULAR for gapless tracking — no windowing or we won't capture the true limit cycle!
    window_type=WindowType.RECTANGULAR, 
)

quantum_machines_manager = QuantumMachinesManager(host="192.168.88.10")
quantum_machine = quantum_machines_manager.open_qm(config)
vsa = VectorSignalAnalyzer(quantum_machine, readout_lo, config)

# ── Run Gapless Capture ──
print(f"Starting 1-second gapless capture at {TARGET_IF_HZ / 1e6:.1f} MHz IF...")
result = vsa.capture_emission_gapless(
    if_frequency_hz=TARGET_IF_HZ,
    number_of_samples=NUMBER_OF_SAMPLES
)
print(f"Capture complete in {result.elapsed_seconds:.1f} s")

# ── Data Processing ──
# 1. Apply Hardware Correction
# I, Q = apply_gram_schmidt_correction(result.i_raw, result.q_raw)
I, Q = result.i_raw, result.q_raw  # For now, skip correction to see raw limit cycle shape

# 2. Compute Phase Kicks
phase_radians = np.unwrap(np.arctan2(Q, I))
time_axis_seconds = np.arange(NUMBER_OF_SAMPLES) * (result.sampling_interval_ns * 1e-9)

# The IF will not perfectly match the NCO, causing a constant phase spin.
# We remove the linear trend to find the pure phase residuals (the "kicks").
slope, intercept = np.polyfit(time_axis_seconds, phase_radians, 1)
phase_residuals = phase_radians - (slope * time_axis_seconds + intercept)

# 3. Compute Welch PSD (Software FFT)
sampling_rate_hz = 1.0 / (result.sampling_interval_ns * 1e-9)
complex_signal = I + 1j * Q

# scipy.signal.welch applies a Hann window automatically!
f, psd = signal.welch(
    complex_signal, 
    fs=sampling_rate_hz, 
    nperseg=8192,       # Defines resolution bandwidth
    return_onesided=False
)
f_shifted = np.fft.fftshift(f)
psd_shifted = np.fft.fftshift(psd)

# ── Plotting ──
fig = plt.figure(figsize=(15, 5))

# --- Replace Plot 1 with this block ---
# Plot 1: The Limit Cycle (Hexbin Density)
ax1 = plt.subplot(1, 3, 1)
hb = ax1.hexbin(I, Q, gridsize=50, cmap='inferno', norm=LogNorm())

# --- THE SQUARE AXES FIX ---
# Find the absolute maximum value across BOTH arrays to make a perfect bounding box
max_val = max(np.max(np.abs(I)), np.max(np.abs(Q)))
padding = max_val * 0.15 # Add 15% breathing room around the edges
axis_limit = max_val + padding

# Force the X and Y limits to be perfectly identical and centered on zero
ax1.set_xlim(-axis_limit, axis_limit)
ax1.set_ylim(-axis_limit, axis_limit)
ax1.set_aspect('equal', adjustable='box')
# ---------------------------

# Calculate the ellipse axes using Covariance (PCA)
cov_matrix = np.cov(I, Q)
eigenvalues, eigenvectors = np.linalg.eig(cov_matrix)

sort_indices = np.argsort(eigenvalues)[::-1]
eigenvalues = eigenvalues[sort_indices]
eigenvectors = eigenvectors[:, sort_indices]

major_axis_len = 2.0 * np.sqrt(eigenvalues[0])
minor_axis_len = 2.0 * np.sqrt(eigenvalues[1])
imbalance_ratio = major_axis_len / minor_axis_len

print(f"Hardware IQ Imbalance Ratio (Major/Minor): {imbalance_ratio:.4f}")

# Draw the crosshairs on the plot
center_i, center_q = np.mean(I), np.mean(Q)
for i, length in enumerate([major_axis_len, minor_axis_len]):
    vector = eigenvectors[:, i] * length
    ax1.plot([center_i - vector[0], center_i + vector[0]], 
             [center_q - vector[1], center_q + vector[1]], 
             color='cyan' if i==0 else 'lime', linestyle='--', linewidth=2)

ax1.set_title("Limit Cycle (Uncorrected)")
ax1.set_xlabel("I (Raw)")
ax1.set_ylabel("Q (Raw)")
plt.colorbar(hb, ax=ax1, label='Density')

# Plot 2: Unwrapped Phase Residuals
ax2 = plt.subplot(1, 3, 2)
# Plotting just the first 10,000 points to see the fast dynamics
ax2.plot(time_axis_seconds[:10000] * 1e6, phase_residuals[:10000])
ax2.set_title("Phase Residuals (First 10 ms)")
ax2.set_xlabel("Time (µs)")
ax2.set_ylabel("Phase Deviation $\Delta\\theta$ (rad)")
ax2.grid(True)

# Plot 3: Power Spectral Density
ax3 = plt.subplot(1, 3, 3)
ax3.plot(f_shifted / 1e3, 10 * np.log10(psd_shifted))
ax3.set_title("Welch PSD (Software FFT)")
ax3.set_xlabel("Frequency Offset from IF (kHz)")
ax3.set_ylabel("Power (dB/Hz)")
ax3.grid(True)

plt.tight_layout()
plt.show()

# --- The ADC Saturation Check ---
fig_adc = plt.figure(figsize=(10, 4))
ax_adc = fig_adc.add_subplot(111)

# Convert the first 50 points (50 us) of raw data to physical Volts 
# (OPX full scale is +/- 0.5V)
volts_i = result.i_raw[:50] * 0.5
volts_q = result.q_raw[:50] * 0.5
time_us = time_axis_seconds[:50] * 1e6

ax_adc.plot(time_us, volts_i, label="I Channel", marker='o', markersize=3)
ax_adc.plot(time_us, volts_q, label="Q Channel", marker='o', markersize=3)

# Draw the absolute OPX ADC hardware rails
ax_adc.axhline(0.5, color='red', linestyle='--', linewidth=2, label="ADC Max (+0.5V)")
ax_adc.axhline(-0.5, color='red', linestyle='--', linewidth=2, label="ADC Min (-0.5V)")

ax_adc.set_title("Raw ADC Time Domain (Checking for Clipping)")
ax_adc.set_xlabel("Time (µs)")
ax_adc.set_ylabel("ADC Input Voltage (V)")
ax_adc.legend(loc="upper right")
ax_adc.grid(True)
plt.tight_layout()
plt.show()

taus, ad, noise_model = compute_and_plot_oadev(
    phase_residuals_rad=phase_residuals,
    sample_rate_hz=sampling_rate_hz,
    carrier_frequency_hz=DUT_FREQUENCY_HZ
)

# ── Cleanup ──
dut_lo.set_output(False)
readout_lo.set_output(False)
dut_lo.close()
readout_lo.close()


