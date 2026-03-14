import matplotlib.pyplot as plt
import numpy as np
from qm import QuantumMachinesManager

from vna import VectorNetworkAnalyzer, VNASettings, build_config
from vna.signalcore import SignalCoreLO

# ── SignalCore LO serial number ──
LO_SERIAL_NUMBER = "10002F1B"  # TODO: replace with your actual serial

# ── Sweep parameters ──
CENTER_FREQUENCY_HZ = 6e9
SPAN_FREQUENCY_HZ = 10e6
FREQUENCY_STEP_HZ = 10e3  # 100 kHz steps -> 101 points
NUMBER_OF_AVERAGES = 100
# If there is a power splitter (2 iq mixers), make this 21. Without a power splitter, you can use 18
LO_POWER_DBM = 21.0

# ── Build config and settings ──
settings = VNASettings(
    center_frequency_hz=CENTER_FREQUENCY_HZ,
    span_frequency_hz=SPAN_FREQUENCY_HZ,
    frequency_step_hz=FREQUENCY_STEP_HZ,
    number_of_averages=NUMBER_OF_AVERAGES,
)

lo_frequency_hz = settings.compute_lo_frequency()
config = build_config(resonator_lo_frequency_hz=lo_frequency_hz)

# ── Print sweep info ──
absolute_frequencies = settings.compute_absolute_frequencies()
print(f"Center: {CENTER_FREQUENCY_HZ / 1e9:.3f} GHz")
print(f"Span: {SPAN_FREQUENCY_HZ / 1e6:.1f} MHz")
print(f"LO frequency: {lo_frequency_hz / 1e9:.6f} GHz")
print(f"IF range: {settings.if_min_hz / 1e6:.1f} - {(settings.if_min_hz + SPAN_FREQUENCY_HZ) / 1e6:.1f} MHz")
print(f"Number of frequency points: {len(absolute_frequencies)}")
print(f"Number of averages: {NUMBER_OF_AVERAGES}")

# ── Connect to hardware ──
local_oscillator = SignalCoreLO(LO_SERIAL_NUMBER)
local_oscillator.set_power(LO_POWER_DBM)
local_oscillator.set_output(True)
print(f"LO output ON at {LO_POWER_DBM} dBm")

quantum_machines_manager = QuantumMachinesManager(host="192.168.88.10")
quantum_machine = quantum_machines_manager.open_qm(config)
print("QM connected")

# ── Create VNA and run sweep ──
vna = VectorNetworkAnalyzer(quantum_machine, local_oscillator, config)

print("Running sweep...")
result = vna.frequency_sweep(settings)
print(f"Sweep complete in {result.elapsed_seconds:.1f} s")

# ── Convert frequencies to GHz for plotting ──
frequencies_ghz = result.frequency_axis_hz / 1e9

# ── Plot: power on top, phase on bottom ──
figure, (power_axis, phase_axis) = plt.subplots(2, 1, sharex=True, figsize=(10, 6))

power_axis.plot(frequencies_ghz, result.power_dbm_averaged[0])
power_axis.set_ylabel("Power (dBm)")
power_axis.set_title(f"VNA Sweep — {CENTER_FREQUENCY_HZ / 1e9:.3f} GHz, {SPAN_FREQUENCY_HZ / 1e6:.0f} MHz span")
power_axis.grid(True)

phase_axis.plot(frequencies_ghz, np.degrees(result.phase_radians_averaged[0]))
phase_axis.set_xlabel("Frequency (GHz)")
phase_axis.set_ylabel("Phase (degrees)")
phase_axis.grid(True)

plt.tight_layout()
plt.show()

# ── Cleanup ──
local_oscillator.set_output(False)
local_oscillator.close()
print("LO output OFF, connection closed")
