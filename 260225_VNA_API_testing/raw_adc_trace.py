import matplotlib.pyplot as plt
import numpy as np
from qm import QuantumMachinesManager

from vna import VectorNetworkAnalyzer, build_config
from vna.signalcore import SignalCoreLO

# ── Hardware connection ──
QOP_IP = "192.168.88.10"  # TODO: replace with your OPX+ IP
LO_SERIAL_NUMBER = "10002F1B"  # TODO: replace with your actual serial

# ── Measurement parameters ──
TARGET_FREQUENCY_HZ = 6e9  # RF frequency to measure at
INTERMEDIATE_FREQUENCY_HZ = 20e6  # IF frequency (must be > 0 to avoid DC)
LO_FREQUENCY_HZ = TARGET_FREQUENCY_HZ - INTERMEDIATE_FREQUENCY_HZ
LO_POWER_DBM = 21.0
NUMBER_OF_AVERAGES = 100

# ── Build config at the target frequency ──
config = build_config(
    resonator_lo_frequency_hz=LO_FREQUENCY_HZ,
    resonator_if_frequency_hz=INTERMEDIATE_FREQUENCY_HZ,
)

# ── Print info ──
print(f"Target RF: {TARGET_FREQUENCY_HZ / 1e9:.3f} GHz")
print(f"LO: {LO_FREQUENCY_HZ / 1e9:.6f} GHz")
print(f"IF: {INTERMEDIATE_FREQUENCY_HZ / 1e6:.1f} MHz")
print(f"Number of averages: {NUMBER_OF_AVERAGES}")

# ── Connect to hardware ──
local_oscillator = SignalCoreLO(LO_SERIAL_NUMBER)
local_oscillator.set_frequency(LO_FREQUENCY_HZ)
local_oscillator.set_power(LO_POWER_DBM)
local_oscillator.set_output(True)
print(f"LO output ON at {LO_POWER_DBM} dBm")

quantum_machines_manager = QuantumMachinesManager(host=QOP_IP)
quantum_machine = quantum_machines_manager.open_qm(config)
print("QM connected")

# ── Create VNA and capture raw ADC ──
vna = VectorNetworkAnalyzer(quantum_machine, local_oscillator, config)

print("Capturing raw ADC traces...")
result = vna.raw_adc_trace(number_of_averages=NUMBER_OF_AVERAGES)
print(f"Capture complete in {result.elapsed_seconds:.1f} s")

# ── Analyze signal levels ──
ADC_SATURATION_VOLTS = 0.5

peak_input_1 = np.max(np.abs(result.adc_input_1_averaged))
peak_input_2 = np.max(np.abs(result.adc_input_2_averaged))
dc_offset_input_1 = np.mean(result.adc_input_1_averaged)
dc_offset_input_2 = np.mean(result.adc_input_2_averaged)

print(f"\n── ADC Signal Levels ──")
print(f"Input 1 (I) peak: {peak_input_1:.4f} V  ({peak_input_1 / ADC_SATURATION_VOLTS * 100:.1f}% of rail)")
print(f"Input 2 (Q) peak: {peak_input_2:.4f} V  ({peak_input_2 / ADC_SATURATION_VOLTS * 100:.1f}% of rail)")
print(f"Input 1 (I) DC offset: {dc_offset_input_1:.6f} V")
print(f"Input 2 (Q) DC offset: {dc_offset_input_2:.6f} V")

if peak_input_1 > 0.45 or peak_input_2 > 0.45:
    print("WARNING: Signal near ADC saturation (+/- 0.5V)! Reduce LO power or add attenuation.")
if peak_input_1 < 0.01 and peak_input_2 < 0.01:
    print("WARNING: Signal very weak — may be buried in noise floor. Increase LO power or gain.")

print(f"\nSuggested config offset corrections:")
print(f"  analog_input_offset_1 = {-dc_offset_input_1:.6f}")
print(f"  analog_input_offset_2 = {-dc_offset_input_2:.6f}")

# ── Plot: single run on left, averaged on right ──
figure, (single_axis, averaged_axis) = plt.subplots(1, 2, figsize=(14, 5))

# Single run (last trace)
single_axis.set_title("Single Run (last trace)")
single_axis.plot(result.time_axis_ns, result.adc_input_1_single_run, "b", alpha=0.7, label="Input 1 (I)")
single_axis.plot(result.time_axis_ns, result.adc_input_2_single_run, "r", alpha=0.7, label="Input 2 (Q)")
single_axis.axhline(y=ADC_SATURATION_VOLTS, color="k", linestyle="--", alpha=0.4, label="+/- 0.5V rail")
single_axis.axhline(y=-ADC_SATURATION_VOLTS, color="k", linestyle="--", alpha=0.4)
single_axis.set_xlabel("Time (ns)")
single_axis.set_ylabel("Amplitude (V)")
single_axis.legend()
single_axis.grid(True)

# Averaged
averaged_axis.set_title(f"Averaged ({NUMBER_OF_AVERAGES} traces)")
averaged_axis.plot(result.time_axis_ns, result.adc_input_1_averaged, "b", label="Input 1 (I)")
averaged_axis.plot(result.time_axis_ns, result.adc_input_2_averaged, "r", label="Input 2 (Q)")
averaged_axis.axhline(y=ADC_SATURATION_VOLTS, color="k", linestyle="--", alpha=0.4, label="+/- 0.5V rail")
averaged_axis.axhline(y=-ADC_SATURATION_VOLTS, color="k", linestyle="--", alpha=0.4)
averaged_axis.set_xlabel("Time (ns)")
averaged_axis.set_ylabel("Amplitude (V)")
averaged_axis.legend()
averaged_axis.grid(True)

plt.suptitle(f"Raw ADC Traces — {TARGET_FREQUENCY_HZ / 1e9:.3f} GHz")
plt.tight_layout()
plt.show()

# ── Cleanup ──
local_oscillator.set_output(False)
local_oscillator.close()
print("LO output OFF, connection closed")
