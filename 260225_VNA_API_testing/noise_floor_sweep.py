import matplotlib.pyplot as plt
import numpy as np
from qm import QuantumMachinesManager

from vna import VectorNetworkAnalyzer, VNASettings, build_config
from vna.signalcore import SignalCoreLO

# ── Hardware connection ──
QOP_IP = "192.168.88.10"
LO_SERIAL_NUMBER = "10002F1B"

# ── Sweep parameters ──
# Sweep IF from 1 MHz to 99 MHz to see both the 1/f region and the white noise floor.
IF_MIN_HZ = 1e6
IF_MAX_HZ = 50e6
FREQUENCY_STEP_HZ = 100e3
NUMBER_OF_AVERAGES = 100
LO_POWER_DBM = 21.0

SPAN_HZ = IF_MAX_HZ - IF_MIN_HZ
CENTER_FREQUENCY_HZ = 6e9

# ── Build config and settings ──
settings = VNASettings(
    center_frequency_hz=CENTER_FREQUENCY_HZ,
    span_frequency_hz=SPAN_HZ,
    frequency_step_hz=FREQUENCY_STEP_HZ,
    number_of_averages=NUMBER_OF_AVERAGES,
    if_min_hz=IF_MIN_HZ,
)

lo_frequency_hz = settings.compute_lo_frequency()
config = build_config(resonator_lo_frequency_hz=lo_frequency_hz)

# ── Print sweep info ──
if_frequencies = settings.compute_if_frequencies()
frequencies_mhz = if_frequencies / 1e6
print(f"IF range: {IF_MIN_HZ / 1e6:.1f} - {IF_MAX_HZ / 1e6:.1f} MHz")
print(f"Step: {FREQUENCY_STEP_HZ / 1e6:.2f} MHz")
print(f"Number of IF points: {len(if_frequencies)}")
print(f"Number of averages: {NUMBER_OF_AVERAGES}")
print(f"LO frequency: {lo_frequency_hz / 1e9:.6f} GHz")
print(f"DAC drive: OFF (amp=0, ADC noise only)")

# ── Connect to hardware ──
local_oscillator = SignalCoreLO(LO_SERIAL_NUMBER)
local_oscillator.set_frequency(lo_frequency_hz)
local_oscillator.set_power(LO_POWER_DBM)

quantum_machines_manager = QuantumMachinesManager(host=QOP_IP)
quantum_machine = quantum_machines_manager.open_qm(config)
print("QM connected")

vna = VectorNetworkAnalyzer(quantum_machine, local_oscillator, config)

# ── Sweep 1: LO OFF (pure ADC detector noise) ──
local_oscillator.set_output(False)
print("\n── Sweep 1: LO OFF ──")
print("Running noise floor sweep (LO off)...")
result_lo_off = vna.noise_floor_sweep(settings)
print(f"Sweep complete in {result_lo_off.elapsed_seconds:.1f} s")

noise_lo_off_dbm = result_lo_off.power_dbm_averaged[0]
print(f"Mean noise: {np.mean(noise_lo_off_dbm):.1f} dBm")

# ── Sweep 2: LO ON (detector noise + any LO leakage) ──
local_oscillator.set_output(True)
print(f"\n── Sweep 2: LO ON at {LO_POWER_DBM} dBm ──")
print("Running noise floor sweep (LO on)...")
result_lo_on = vna.noise_floor_sweep(settings)
print(f"Sweep complete in {result_lo_on.elapsed_seconds:.1f} s")

noise_lo_on_dbm = result_lo_on.power_dbm_averaged[0]
print(f"Mean noise: {np.mean(noise_lo_on_dbm):.1f} dBm")

# ── Turn LO back off ──
local_oscillator.set_output(False)

# ── Analyze ──
leakage_dbm = noise_lo_on_dbm - noise_lo_off_dbm
max_leakage_dbm = np.max(leakage_dbm)
max_leakage_index = np.argmax(leakage_dbm)

print(f"\n── LO Leakage Analysis ──")
print(f"Max leakage: {max_leakage_dbm:.2f} dB above noise floor at {frequencies_mhz[max_leakage_index]:.1f} MHz IF")
print(f"Mean leakage: {np.mean(leakage_dbm):.2f} dB")
if max_leakage_dbm > 1.0:
    print("WARNING: Significant LO leakage detected — check shielding and cable routing")
else:
    print("LO leakage is negligible")

# ── Plot ──
figure, (noise_axis, LO_adc_noise_axis, leakage_axis) = plt.subplots(3, 1, sharex=True, figsize=(10, 7))

# Top: both noise traces overlaid
noise_axis.plot(frequencies_mhz, noise_lo_off_dbm, "b", linewidth=0.8, label="LO OFF (pure ADC noise)")
noise_axis.axvline(x=20, color="k", linestyle="--", alpha=0.3, label="20 MHz (1/f boundary)")
noise_axis.set_ylabel("Noise Power (dBm)")
noise_axis.set_title("ADC Noise Floor — Zero DAC Drive")
noise_axis.legend()
noise_axis.grid(True)

# Middle: LO ADC noise (LO ON minus LO OFF)
LO_adc_noise_axis.plot(frequencies_mhz, noise_lo_on_dbm, "g", linewidth=0.8, label="LO ON with ADC noise")
LO_adc_noise_axis.axvline(x=20, color="k", linestyle="--", alpha=0.3)
LO_adc_noise_axis.set_ylabel("Noise Power (dBm)")
LO_adc_noise_axis.set_title("ADC Noise from LO (when LO is ON)")
LO_adc_noise_axis.legend()
LO_adc_noise_axis.grid(True)

# Bottom: difference (LO ON minus LO OFF)
leakage_axis.plot(frequencies_mhz, leakage_dbm, "purple", linewidth=0.8)
leakage_axis.axhline(y=0, color="k", linestyle="-", alpha=0.3)
leakage_axis.axhline(y=1, color="r", linestyle="--", alpha=0.3, label="1 dB threshold")
leakage_axis.axvline(x=20, color="k", linestyle="--", alpha=0.3)
leakage_axis.set_xlabel("IF Frequency (MHz)")
leakage_axis.set_ylabel("LO ON - LO OFF (dB)")
leakage_axis.set_title("LO Leakage into ADC")
leakage_axis.legend()
leakage_axis.grid(True)

plt.tight_layout()
plt.show()

# ── Cleanup ──
local_oscillator.close()
print("Connection closed")
