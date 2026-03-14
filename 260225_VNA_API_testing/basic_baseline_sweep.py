import matplotlib.pyplot as plt
import numpy as np
from qm import QuantumMachinesManager

from vna import VectorNetworkAnalyzer, VNASettings, BaselineCache, build_config
from vna.signalcore import SignalCoreLO

# ── SignalCore LO serial number ──
LO_SERIAL_NUMBER = "10002F1B"
LO_POWER_DBM = 15.0

# ── Sweep parameters ──
CENTER_FREQUENCY_HZ = 6e9
SPAN_FREQUENCY_HZ = 10e6
FREQUENCY_STEP_HZ = 100e3  # 100 kHz steps -> 101 points
NUMBER_OF_AVERAGES = 100

# ── Build config and settings ──
settings = VNASettings(
    center_frequency_hz=CENTER_FREQUENCY_HZ,
    span_frequency_hz=SPAN_FREQUENCY_HZ,
    frequency_step_hz=FREQUENCY_STEP_HZ,
    number_of_averages=NUMBER_OF_AVERAGES,
)

lo_frequency_hz = settings.compute_lo_frequency()
config = build_config(resonator_lo_frequency_hz=lo_frequency_hz)

# ── Connect to hardware ──
local_oscillator = SignalCoreLO(LO_SERIAL_NUMBER)
local_oscillator.set_power(LO_POWER_DBM)
local_oscillator.set_output(True)
print(f"LO output ON at {LO_POWER_DBM} dBm")

quantum_machines_manager = QuantumMachinesManager(host="192.168.88.10")
quantum_machine = quantum_machines_manager.open_qm(config)
print("QM connected")

# ── Create VNA with baseline cache ──
cache = BaselineCache()
vna = VectorNetworkAnalyzer(quantum_machine, local_oscillator, config, baseline_cache=cache)

coverage = cache.get_frequency_coverage()
if coverage[2] > 0:
    print(f"Existing cache: {coverage[0]/1e9:.6f} - {coverage[1]/1e9:.6f} GHz, {coverage[2]} points")
else:
    print("Cache is empty (fresh start)")

# ══════════════════════════════════════════════════════════════════════
# TEST 1: Store a baseline, then sweep the same window and subtract
# ══════════════════════════════════════════════════════════════════════
print("\n=== TEST 1: Store thru + apply baseline (same window) ===")

print("Taking baseline (store thru)...")
vna.store_thru(settings)
print("Baseline stored to cache")

coverage = cache.get_frequency_coverage()
print(f"Cache now: {coverage[0]/1e9:.6f} - {coverage[1]/1e9:.6f} GHz, {coverage[2]} points")

print("Taking measurement sweep...")
raw_result = vna.frequency_sweep(settings)
print(f"Sweep done in {raw_result.elapsed_seconds:.1f} s")

corrected_result = vna.apply_baseline(raw_result)

frequencies_ghz = raw_result.frequency_axis_hz / 1e9

# Plot: raw vs corrected, 2x2 grid
figure_1, axes_1 = plt.subplots(2, 2, figsize=(14, 8))
figure_1.suptitle("TEST 1: Same-window baseline subtraction", fontsize=14)

axes_1[0, 0].plot(frequencies_ghz, raw_result.power_dbm_averaged[0])
axes_1[0, 0].set_ylabel("Power (dBm)")
axes_1[0, 0].set_title("Raw power")
axes_1[0, 0].grid(True)

axes_1[0, 1].plot(frequencies_ghz, corrected_result.power_dbm_averaged[0])
axes_1[0, 1].set_ylabel("Power (dB)")
axes_1[0, 1].set_title("Corrected power (should be ~0 dB)")
axes_1[0, 1].grid(True)

axes_1[1, 0].plot(frequencies_ghz, np.degrees(raw_result.phase_radians_averaged[0]))
axes_1[1, 0].set_xlabel("Frequency (GHz)")
axes_1[1, 0].set_ylabel("Phase (degrees)")
axes_1[1, 0].set_title("Raw phase")
axes_1[1, 0].grid(True)

axes_1[1, 1].plot(frequencies_ghz, np.degrees(corrected_result.phase_radians_averaged[0]))
axes_1[1, 1].set_xlabel("Frequency (GHz)")
axes_1[1, 1].set_ylabel("Phase (degrees)")
axes_1[1, 1].set_title("Corrected phase (should be ~0 deg)")
axes_1[1, 1].grid(True)

plt.tight_layout()
plt.show(block=False)

# ══════════════════════════════════════════════════════════════════════
# TEST 2: Sweep a NARROWER window and apply cached baseline
#         This tests the interpolation — the sweep grid doesn't match
#         the cached grid, so the cache must interpolate.
# ══════════════════════════════════════════════════════════════════════
print("\n=== TEST 2: Narrower window with interpolated baseline ===")

narrow_settings = VNASettings(
    center_frequency_hz=CENTER_FREQUENCY_HZ,
    span_frequency_hz=5e6,           # half the original span
    frequency_step_hz=50e3,          # different step size
    number_of_averages=NUMBER_OF_AVERAGES,
)

# Need to rebuild config for the new LO frequency
narrow_lo_frequency_hz = narrow_settings.compute_lo_frequency()
narrow_config = build_config(resonator_lo_frequency_hz=narrow_lo_frequency_hz)
narrow_quantum_machine = quantum_machines_manager.open_qm(narrow_config)

# New VNA instance pointing at same cache
narrow_vna = VectorNetworkAnalyzer(
    narrow_quantum_machine, local_oscillator, narrow_config, baseline_cache=cache
)

print(f"Narrow sweep: {narrow_settings.compute_absolute_frequencies()[0]/1e9:.6f} - "
      f"{narrow_settings.compute_absolute_frequencies()[-1]/1e9:.6f} GHz, "
      f"{len(narrow_settings.compute_absolute_frequencies())} points")

print("Taking narrow sweep...")
narrow_raw = narrow_vna.frequency_sweep(narrow_settings)
print(f"Sweep done in {narrow_raw.elapsed_seconds:.1f} s")

narrow_corrected = narrow_vna.apply_baseline(narrow_raw)
narrow_frequencies_ghz = narrow_raw.frequency_axis_hz / 1e9

figure_2, axes_2 = plt.subplots(2, 2, figsize=(14, 8))
figure_2.suptitle("TEST 2: Narrower window — baseline interpolated from cache", fontsize=14)

axes_2[0, 0].plot(narrow_frequencies_ghz, narrow_raw.power_dbm_averaged[0])
axes_2[0, 0].set_ylabel("Power (dBm)")
axes_2[0, 0].set_title("Raw power (narrow)")
axes_2[0, 0].grid(True)

axes_2[0, 1].plot(narrow_frequencies_ghz, narrow_corrected.power_dbm_averaged[0])
axes_2[0, 1].set_ylabel("Power (dB)")
axes_2[0, 1].set_title("Corrected power (interpolated baseline)")
axes_2[0, 1].grid(True)

axes_2[1, 0].plot(narrow_frequencies_ghz, np.degrees(narrow_raw.phase_radians_averaged[0]))
axes_2[1, 0].set_xlabel("Frequency (GHz)")
axes_2[1, 0].set_ylabel("Phase (degrees)")
axes_2[1, 0].set_title("Raw phase (narrow)")
axes_2[1, 0].grid(True)

axes_2[1, 1].plot(narrow_frequencies_ghz, np.degrees(narrow_corrected.phase_radians_averaged[0]))
axes_2[1, 1].set_xlabel("Frequency (GHz)")
axes_2[1, 1].set_ylabel("Phase (degrees)")
axes_2[1, 1].set_title("Corrected phase (interpolated baseline)")
axes_2[1, 1].grid(True)

plt.tight_layout()
plt.show(block=False)

# ══════════════════════════════════════════════════════════════════════
# TEST 3: Show what's in the cache — plot the raw cached baseline
# ══════════════════════════════════════════════════════════════════════
print("\n=== TEST 3: Visualize cached baseline ===")

# Retrieve the baseline at the original grid to see what's stored
baseline_power, baseline_phase = cache.retrieve(raw_result.frequency_axis_hz)

figure_3, (cache_power_axis, cache_phase_axis) = plt.subplots(2, 1, sharex=True, figsize=(10, 6))
figure_3.suptitle("TEST 3: Cached baseline data", fontsize=14)

cache_power_axis.plot(frequencies_ghz, baseline_power)
cache_power_axis.set_ylabel("Power (dBm)")
cache_power_axis.set_title("Baseline power from cache")
cache_power_axis.grid(True)

cache_phase_axis.plot(frequencies_ghz, np.degrees(baseline_phase))
cache_phase_axis.set_xlabel("Frequency (GHz)")
cache_phase_axis.set_ylabel("Phase (degrees)")
cache_phase_axis.set_title("Baseline phase from cache")
cache_phase_axis.grid(True)

plt.tight_layout()
plt.show()

# ── Cleanup ──
local_oscillator.set_output(False)
local_oscillator.close()
print("\nLO output OFF, connection closed")
print("Done! Cache file lives at: cache/baseline_store_thru.db")
