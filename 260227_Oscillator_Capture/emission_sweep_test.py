import matplotlib.pyplot as plt
import numpy as np
from qm import QuantumMachinesManager

from vsa import VectorSignalAnalyzer, EmissionSweepSettings, WindowType, build_vsa_config
from vna.signalcore import SignalCoreLO

# ── Hardware serial numbers ──
READOUT_LO_SERIAL_NUMBER = "10002F1B"  # LO that feeds the readout IQ mixer
DUT_LO_SERIAL_NUMBER = "10002F26"  # TODO: replace with your second SignalCore serial

# ── DUT (device under test) settings ──
# This is the LO we're trying to measure — set it to a known frequency at low power
DUT_FREQUENCY_HZ = 6e9
DUT_POWER_DBM = -30

# ── Readout LO power ──
READOUT_LO_POWER_DBM = 21.0

# ── Sweep parameters ──
# Center the sweep on the DUT frequency so its tone lands in the IF window
CENTER_FREQUENCY_HZ = DUT_FREQUENCY_HZ
SPAN_FREQUENCY_HZ = 5e6
FREQUENCY_STEP_HZ = 10e3
NUMBER_OF_AVERAGES = 10
READOUT_LENGTH_NS = 100_000
WINDOW_TYPE = WindowType.HANN

# ── Build VSA config and sweep settings ──
settings = EmissionSweepSettings(
    center_frequency_hz=CENTER_FREQUENCY_HZ,
    span_frequency_hz=SPAN_FREQUENCY_HZ,
    frequency_step_hz=FREQUENCY_STEP_HZ,
    number_of_averages=NUMBER_OF_AVERAGES,
    readout_length_ns=READOUT_LENGTH_NS,
    window_type=WINDOW_TYPE,
)

readout_lo_frequency_hz = settings.compute_lo_frequency()
config = build_vsa_config(
    sensor_intermediate_frequency_hz=settings.if_min_hz,
    readout_length_ns=READOUT_LENGTH_NS,
    window_type=WINDOW_TYPE,
)

# ── Print sweep info ──
absolute_frequencies = settings.compute_absolute_frequencies()
expected_if_of_dut = DUT_FREQUENCY_HZ - readout_lo_frequency_hz
print(f"DUT frequency: {DUT_FREQUENCY_HZ / 1e9:.3f} GHz at {DUT_POWER_DBM} dBm")
print(f"Readout LO: {readout_lo_frequency_hz / 1e9:.6f} GHz at {READOUT_LO_POWER_DBM} dBm")
print(f"IF range: {settings.if_min_hz / 1e6:.1f} - {(settings.if_min_hz + SPAN_FREQUENCY_HZ) / 1e6:.1f} MHz")
print(f"Expected DUT IF: {expected_if_of_dut / 1e6:.1f} MHz")
print(f"Sweep: {absolute_frequencies[0] / 1e9:.6f} - {absolute_frequencies[-1] / 1e9:.6f} GHz")
print(f"Number of frequency points: {len(absolute_frequencies)}")
print(f"Number of averages: {NUMBER_OF_AVERAGES}")

# ── Connect to hardware ──
readout_lo = SignalCoreLO(READOUT_LO_SERIAL_NUMBER)
readout_lo.set_power(READOUT_LO_POWER_DBM)
readout_lo.set_output(True)
print(f"Readout LO output ON")

dut_lo = SignalCoreLO(DUT_LO_SERIAL_NUMBER)
dut_lo.set_frequency(DUT_FREQUENCY_HZ)
dut_lo.set_power(DUT_POWER_DBM)
dut_lo.set_output(True)
print(f"DUT LO output ON at {DUT_FREQUENCY_HZ / 1e9:.3f} GHz, {DUT_POWER_DBM} dBm")

quantum_machines_manager = QuantumMachinesManager(host="192.168.88.10")
quantum_machine = quantum_machines_manager.open_qm(config)
print("QM connected")

# ── Create VSA and run emission sweep ──
vsa = VectorSignalAnalyzer(quantum_machine, readout_lo, config)

print("Running emission sweep...")
result = vsa.emission_sweep(settings)
print(f"Sweep complete in {result.elapsed_seconds:.1f} s")

# ── Find the peak ──
peak_index = np.argmax(result.power_dbm_averaged)
peak_frequency_ghz = result.absolute_frequency_axis_hz[peak_index] / 1e9
peak_power_dbm = result.power_dbm_averaged[peak_index]
print(f"Peak: {peak_power_dbm:.1f} dBm at {peak_frequency_ghz:.6f} GHz")

# ── Plot: power on top, phase on bottom ──
frequencies_ghz = result.absolute_frequency_axis_hz / 1e9

figure, (power_axis, phase_axis) = plt.subplots(2, 1, sharex=True, figsize=(10, 6))

power_axis.plot(frequencies_ghz, result.power_dbm_averaged)
power_axis.axvline(x=DUT_FREQUENCY_HZ / 1e9, color="r", linestyle="--", alpha=0.5, label="DUT frequency")
power_axis.set_ylabel("Power (dBm)")
power_axis.set_title(
    f"VSA Emission Sweep — DUT at {DUT_FREQUENCY_HZ / 1e9:.3f} GHz, "
    f"{DUT_POWER_DBM:.0f} dBm, {SPAN_FREQUENCY_HZ / 1e6:.0f} MHz span"
)
power_axis.legend()
power_axis.grid(True)

phase_axis.plot(frequencies_ghz, np.degrees(result.phase_radians_averaged))
phase_axis.set_xlabel("Frequency (GHz)")
phase_axis.set_ylabel("Phase (degrees)")
phase_axis.grid(True)

plt.tight_layout()
plt.show()

# ── Cleanup ──
dut_lo.set_output(False)
dut_lo.close()
print("DUT LO output OFF, closed")

readout_lo.set_output(False)
readout_lo.close()
print("Readout LO output OFF, closed")
