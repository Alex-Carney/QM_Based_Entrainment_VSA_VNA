import matplotlib.pyplot as plt
import numpy as np
import scipy.signal as signal
from matplotlib.colors import LogNorm
from qm import QuantumMachinesManager

from vna.signalcore import SignalCoreLO
from vsa import VectorSignalAnalyzer, WindowType, build_vsa_config

# Import the stability analysis modules
from frequency_stability.allan_frequency_analysis import compute_and_plot_oadev
from frequency_stability.allan_amplitude_analysis import compute_amplitude_oadev

# ── Hardware serial numbers ──
READOUT_LO_SERIAL_NUMBER = "10002F1B"
DUT_LO_SERIAL_NUMBER = "10002F26"

# ── Gapless Tracking Parameters ──
# 1 microsecond integration = 1 MHz sampling rate (1,000,000 points = 1 second)
# Using 1000 ns prevents QUA loop dead-time bias in the Allan Deviation.
READOUT_LENGTH_NS = 1000
NUMBER_OF_SAMPLES = 10_000_000

# ── RF Settings ──
# 1. Define the "Center" of your experiment
NOMINAL_CENTER_HZ = 6.683680e9

# 2. Park the Readout LO permanently 50 MHz below the center
TARGET_IF_HZ = 50e6
READOUT_LO_FREQUENCY_HZ = NOMINAL_CENTER_HZ - TARGET_IF_HZ
READOUT_LO_POWER_DBM = 21.0

# 3. Move the DUT relative to the center
DUT_FREQUENCY_HZ = NOMINAL_CENTER_HZ + 50e3
DUT_POWER_DBM = 0

# ── Hardware DSP Correction (Gram-Schmidt) ──
def apply_gram_schmidt_correction(i_raw: np.ndarray, q_raw: np.ndarray):
    """
    Corrects hardware IQ mixer imbalances (gain mismatch and phase skew)
    using global Gram-Schmidt orthogonalization.
    """
    i_centered = i_raw - np.mean(i_raw)
    q_centered = q_raw - np.mean(q_raw)
    
    leakage = np.sum(i_centered * q_centered) / np.sum(i_centered**2)
    q_ortho = q_centered - leakage * i_centered
    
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

config = build_vsa_config(
    sensor_intermediate_frequency_hz=TARGET_IF_HZ,
    readout_length_ns=READOUT_LENGTH_NS,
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
# I, Q = apply_gram_schmidt_correction(result.i_raw, result.q_raw)
I, Q = result.i_raw, result.q_raw

# Extract Phase array
phase_radians = np.unwrap(np.arctan2(Q, I))
time_axis_seconds = np.arange(NUMBER_OF_SAMPLES) * (result.sampling_interval_ns * 1e-9)

slope, intercept = np.polyfit(time_axis_seconds, phase_radians, 1)
phase_residuals = phase_radians - (slope * time_axis_seconds + intercept)

# Extract Amplitude array
amplitude_volts = np.sqrt(I**2 + Q**2)
A_0 = np.mean(amplitude_volts)
alpha_t = (amplitude_volts - A_0) / A_0

sampling_rate_hz = 1.0 / (result.sampling_interval_ns * 1e-9)

# ── Calculate Frequency Domain Metrics (Phase Noise & AM Noise) ──
# 1. Phase Noise L(f)
f_pn, psd_phase = signal.welch(phase_residuals, fs=sampling_rate_hz, nperseg=16384, return_onesided=True)
valid_pn = f_pn > 0
f_pn = f_pn[valid_pn]
phase_noise_dBc_Hz = 10 * np.log10(psd_phase[valid_pn] / 2.0)

# 2. AM Noise M(f)
f_am, psd_am = signal.welch(alpha_t, fs=sampling_rate_hz, nperseg=16384, return_onesided=True)
valid_am = f_am > 0
f_am = f_am[valid_am]
am_noise_dBc_Hz = 10 * np.log10(psd_am[valid_am] / 2.0)

# ── Calculate Time Domain Metrics (Allan Deviations) ──
# 3. Fractional Frequency OADEV (Calls your existing plotting function, we will capture its return values)
taus_freq, ad_freq, noise_model = compute_and_plot_oadev(
    phase_residuals_rad=phase_residuals,
    sample_rate_hz=sampling_rate_hz,
    carrier_frequency_hz=DUT_FREQUENCY_HZ
)

# 4. Fractional Amplitude OADEV
taus_amp, ad_amp, ade_amp, ns_amp = compute_amplitude_oadev(alpha_t, sampling_rate_hz)


# ── The Master 3x2 Subplot Panel ──
fig, axs = plt.subplots(3, 2, figsize=(16, 14))
fig.suptitle(f"Oscillator Stability Analysis (Carrier: {DUT_FREQUENCY_HZ / 1e9:.3f} GHz)", fontsize=16)

# Top Left: Phase Allan Deviation
axs[0, 0].loglog(taus_freq, ad_freq, marker='o', color='blue', linestyle='none')
axs[0, 0].set_title("Fractional Frequency Stability $\sigma_y(\\tau)$")
axs[0, 0].set_xlabel("Observation Time $\\tau$ (s)")
axs[0, 0].set_ylabel("Allan Deviation")
axs[0, 0].grid(True, which="both", ls="--", alpha=0.5)

# Top Right: Phase Noise L(f)
axs[0, 1].semilogx(f_pn, phase_noise_dBc_Hz, color='blue', linewidth=1.5)
axs[0, 1].set_title("Single-Sideband Phase Noise $\\mathcal{L}(f)$")
axs[0, 1].set_xlabel("Frequency Offset (Hz)")
axs[0, 1].set_ylabel("dBc/Hz")
axs[0, 1].grid(True, which="both", ls="--", alpha=0.5)

# Middle Left: Amplitude Allan Deviation
axs[1, 0].loglog(taus_amp, ad_amp, marker='o', color='darkorange', linestyle='-')
axs[1, 0].fill_between(taus_amp, ad_amp - ade_amp, ad_amp + ade_amp, color='darkorange', alpha=0.2)
axs[1, 0].set_title("Fractional Amplitude Stability $\sigma_\\alpha(\\tau)$")
axs[1, 0].set_xlabel("Observation Time $\\tau$ (s)")
axs[1, 0].set_ylabel("Allan Deviation")
axs[1, 0].grid(True, which="both", ls="--", alpha=0.5)

# Middle Right: AM Noise M(f)
axs[1, 1].semilogx(f_am, am_noise_dBc_Hz, color='darkorange', linewidth=1.5)
axs[1, 1].set_title("AM Noise $\\mathscr{M}(f)$")
axs[1, 1].set_xlabel("Frequency Offset (Hz)")
axs[1, 1].set_ylabel("dBc/Hz")
axs[1, 1].grid(True, which="both", ls="--", alpha=0.5)

# Bottom Left: Raw Unwrapped Phase
axs[2, 0].plot(time_axis_seconds, phase_radians, linewidth=0.5, color='green')
axs[2, 0].set_title("Raw Unwrapped Phase $\\phi(t)$")
axs[2, 0].set_xlabel("Time (s)")
axs[2, 0].set_ylabel("Phase (rad)")
axs[2, 0].grid(True, which="both", ls="--", alpha=0.5)

# Bottom Right: Phase Residuals
axs[2, 1].plot(time_axis_seconds, phase_residuals, linewidth=0.5, color='red')
axs[2, 1].set_title("Phase Residuals $\\Delta\\phi(t)$")
axs[2, 1].set_xlabel("Time (s)")
axs[2, 1].set_ylabel("Phase (rad)")
axs[2, 1].grid(True, which="both", ls="--", alpha=0.5)

plt.tight_layout()
plt.subplots_adjust(top=0.94)
plt.show()

# ── Cleanup ──
dut_lo.set_output(False)
readout_lo.set_output(False)
dut_lo.close()
readout_lo.close()