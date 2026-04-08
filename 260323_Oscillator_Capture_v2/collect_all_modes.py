import os
import time
from datetime import datetime

import numpy as np
from qm import QuantumMachinesManager

from frequency_stability import (
    compute_psd_dbc_per_hz,
    demodulate_raw_adc,
    extract_pm_and_am,
    stitch_psd,
)
from hardware import (
    BlueHardwareSetpoints,
    HardwareController,
    MeasurementMode,
    PinkHardwareSetpoints,
)
from vna.signalcore import SignalCoreLO
from vsa import (
    EmissionSweepSettings,
    VectorSignalAnalyzer,
    WindowType,
    build_vsa_config,
)

# ══════════════════════════════════════════════════════════════════════
# CONFIGURATION — edit these as needed
# ══════════════════════════════════════════════════════════════════════

# Approximate center frequencies (coarse sweep will find the real peaks)
PINK_NOMINAL_CENTER_HZ = 6.742584e9
BLUE_NOMINAL_CENTER_HZ = 6.661476e9

# Hardware setpoints — phase shifter + current source only.
# LDAs are owned by MeasurementMode / configure().
PINK_SETPOINTS = PinkHardwareSetpoints(
    phase_shifter_degrees=310.0,
    magnetic_field_current_amps=-17e-3,
)
BLUE_SETPOINTS = BlueHardwareSetpoints(
    phase_shifter_degrees=221.0,
)

# Coarse sweep parameters — 50 MHz span (max allowed: if_min + span <= 100 MHz IF ceiling)
COARSE_SWEEP_SPAN_HZ = 50e6
COARSE_SWEEP_STEP_HZ = 50e3
COARSE_SWEEP_AVERAGES = 50

# Capture parameters
TARGET_IF_HZ = 50e6
READOUT_LENGTH_NS = 1000
GAPLESS_NUMBER_OF_SAMPLES = 10_000_000
BURST_READOUT_LENGTH_NS = 10_000_000
EFFECTIVE_SAMPLE_RATE_HZ = 30e6
NUMBER_OF_FAST_BURSTS = 3
CROSSOVER_FREQUENCY_HZ = 200_000.0

# Welch parameters
FAST_WELCH_NPERSEG = 1024
SLOW_WELCH_NPERSEG = 8192
WELCH_WINDOW = "hann"

# LO settings
READOUT_LO_SERIAL = "10002F1B"
READOUT_LO_POWER_DBM = 21.0

# Settling time after any hardware change (seconds)
HARDWARE_SETTLE_SECONDS = 20

# Output directory — timestamped
TIMESTAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), f"data_{TIMESTAMP}")

# Captures to collect, in order. Each entry is (mode, nominal_center_hz, label).
# The old 4-mode layout collapses to:
#   DRIVE_PINK  (replaces PINK_ISOLATED)
#   DRIVE_BLUE  (replaces BLUE_ISOLATED)
#   BOTH_FREE_RUNNING at pink center  (old PINK_COUPLED — no coupling path anymore)
#   BOTH_FREE_RUNNING at blue center  (old BLUE_COUPLED — no coupling path anymore)
# This keeps the 4-output file count but reflects the new circuit topology:
# "coupled" measurements are now "both free-running" with the measurement
# centered on whichever carrier is of interest.
CAPTURES_TO_COLLECT = [
    (MeasurementMode.DRIVE_PINK,        PINK_NOMINAL_CENTER_HZ, "drive_pink"),
    (MeasurementMode.DRIVE_BLUE,        BLUE_NOMINAL_CENTER_HZ, "drive_blue"),
    (MeasurementMode.BOTH_FREE_RUNNING, PINK_NOMINAL_CENTER_HZ, "both_at_pink"),
    (MeasurementMode.BOTH_FREE_RUNNING, BLUE_NOMINAL_CENTER_HZ, "both_at_blue"),
]


# ══════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ══════════════════════════════════════════════════════════════════════

def find_carrier_peak(
    vsa_instance: VectorSignalAnalyzer,
    nominal_center_hz: float,
) -> tuple[float, np.ndarray, np.ndarray]:
    # Run a coarse emission sweep and return the peak frequency + sweep data
    sweep_settings = EmissionSweepSettings(
        center_frequency_hz=nominal_center_hz,
        span_frequency_hz=COARSE_SWEEP_SPAN_HZ,
        frequency_step_hz=COARSE_SWEEP_STEP_HZ,
        number_of_averages=COARSE_SWEEP_AVERAGES,
        readout_length_ns=READOUT_LENGTH_NS,
    )
    sweep_result = vsa_instance.emission_sweep(sweep_settings)

    sweep_frequency_hz = sweep_result.absolute_frequency_axis_hz
    sweep_power_dbm = sweep_result.power_dbm_averaged

    peak_index = np.argmax(sweep_power_dbm)
    peak_frequency_hz = sweep_frequency_hz[peak_index]
    peak_power_dbm = sweep_power_dbm[peak_index]

    print(f"  Peak: {peak_frequency_hz / 1e9:.6f} GHz ({peak_power_dbm:.1f} dBm)")
    return peak_frequency_hz, sweep_frequency_hz, sweep_power_dbm


def collect_mode_data(
    vsa_instance: VectorSignalAnalyzer,
    readout_lo: SignalCoreLO,
    peak_frequency_hz: float,
    sweep_frequency_hz: np.ndarray,
    sweep_power_dbm: np.ndarray,
) -> dict:
    # Recenter the LO on the found peak
    readout_lo_frequency_hz = peak_frequency_hz - TARGET_IF_HZ
    readout_lo.set_frequency(readout_lo_frequency_hz)
    time.sleep(2)

    # ── Slow tier: gapless FPGA demod ──
    print("  Capturing slow tier (gapless)...")
    gapless_result = vsa_instance.capture_emission_gapless(
        if_frequency_hz=TARGET_IF_HZ,
        number_of_samples=GAPLESS_NUMBER_OF_SAMPLES,
    )
    slow_sample_rate_hz = 1e9 / gapless_result.sampling_interval_ns
    slow_phase_residuals, slow_fractional_amplitude = extract_pm_and_am(
        gapless_result.i_raw, gapless_result.q_raw, slow_sample_rate_hz
    )
    slow_pm_frequency_hz, slow_pm_dbc_per_hz = compute_psd_dbc_per_hz(
        slow_phase_residuals, slow_sample_rate_hz, SLOW_WELCH_NPERSEG, WELCH_WINDOW
    )
    slow_am_frequency_hz, slow_am_dbc_per_hz = compute_psd_dbc_per_hz(
        slow_fractional_amplitude, slow_sample_rate_hz, SLOW_WELCH_NPERSEG, WELCH_WINDOW
    )
    print(f"  Slow tier: {len(slow_phase_residuals)} samples at "
          f"{slow_sample_rate_hz / 1e6:.1f} MHz")

    # ── Fast tier: multiple raw ADC bursts with VBW averaging ──
    print(f"  Capturing fast tier ({NUMBER_OF_FAST_BURSTS} bursts)...")
    fast_pm_psd_accumulator = None
    fast_am_psd_accumulator = None
    fast_pm_frequency_hz = None

    for burst_index in range(NUMBER_OF_FAST_BURSTS):
        raw_burst = vsa_instance.capture_raw_adc_burst(if_frequency_hz=TARGET_IF_HZ)

        burst_i, burst_q, burst_sample_interval_ns = demodulate_raw_adc(
            raw_adc=raw_burst.adc_input_1,
            if_frequency_hz=TARGET_IF_HZ,
            adc_sample_rate_hz=1e9 / raw_burst.adc_sample_interval_ns,
            effective_sample_rate_hz=EFFECTIVE_SAMPLE_RATE_HZ,
        )
        fast_sample_rate_hz = 1e9 / burst_sample_interval_ns

        burst_pm, burst_am = extract_pm_and_am(burst_i, burst_q, fast_sample_rate_hz)

        freq_pm, dbc_pm = compute_psd_dbc_per_hz(
            burst_pm, fast_sample_rate_hz, FAST_WELCH_NPERSEG, WELCH_WINDOW
        )
        freq_am, dbc_am = compute_psd_dbc_per_hz(
            burst_am, fast_sample_rate_hz, FAST_WELCH_NPERSEG, WELCH_WINDOW
        )

        linear_pm = 10.0 ** (dbc_pm / 10.0)
        linear_am = 10.0 ** (dbc_am / 10.0)

        if fast_pm_psd_accumulator is None:
            fast_pm_psd_accumulator = linear_pm
            fast_am_psd_accumulator = linear_am
            fast_pm_frequency_hz = freq_pm
        else:
            fast_pm_psd_accumulator += linear_pm
            fast_am_psd_accumulator += linear_am

        print(f"    Burst {burst_index + 1}/{NUMBER_OF_FAST_BURSTS} done")

    fast_pm_dbc_per_hz = 10.0 * np.log10(fast_pm_psd_accumulator / NUMBER_OF_FAST_BURSTS)
    fast_am_dbc_per_hz = 10.0 * np.log10(fast_am_psd_accumulator / NUMBER_OF_FAST_BURSTS)

    # ── Stitch PM PSD ──
    stitched_pm_frequency_hz, stitched_pm_dbc_per_hz = stitch_psd(
        slow_pm_frequency_hz, slow_pm_dbc_per_hz,
        fast_pm_frequency_hz, fast_pm_dbc_per_hz,
        crossover_frequency_hz=CROSSOVER_FREQUENCY_HZ,
        label="Phase noise",
    )

    return {
        "peak_frequency_hz": peak_frequency_hz,
        "sweep_frequency_hz": sweep_frequency_hz,
        "sweep_power_dbm": sweep_power_dbm,
        "stitched_pm_frequency_hz": stitched_pm_frequency_hz,
        "stitched_pm_dbc_per_hz": stitched_pm_dbc_per_hz,
        "slow_pm_frequency_hz": slow_pm_frequency_hz,
        "slow_pm_dbc_per_hz": slow_pm_dbc_per_hz,
        "fast_pm_frequency_hz": fast_pm_frequency_hz,
        "fast_pm_dbc_per_hz": fast_pm_dbc_per_hz,
        "slow_am_frequency_hz": slow_am_frequency_hz,
        "slow_am_dbc_per_hz": slow_am_dbc_per_hz,
    }


def save_mode_data(mode_label: str, data: dict, output_directory: str) -> None:
    # Save each array pair as a 2-column CSV with headers
    prefix = os.path.join(output_directory, mode_label)

    # Scalar metadata
    np.savetxt(
        f"{prefix}_metadata.csv",
        [[data["peak_frequency_hz"]]],
        header="peak_frequency_hz",
        delimiter=",",
        comments="",
    )

    # Coarse sweep (for verification plot)
    np.savetxt(
        f"{prefix}_coarse_sweep.csv",
        np.column_stack([data["sweep_frequency_hz"], data["sweep_power_dbm"]]),
        header="frequency_hz,power_dbm",
        delimiter=",",
        comments="",
    )

    # Stitched PM PSD
    np.savetxt(
        f"{prefix}_stitched_pm_psd.csv",
        np.column_stack([data["stitched_pm_frequency_hz"], data["stitched_pm_dbc_per_hz"]]),
        header="offset_frequency_hz,phase_noise_dbc_per_hz",
        delimiter=",",
        comments="",
    )

    # Slow tier PM PSD
    np.savetxt(
        f"{prefix}_slow_pm_psd.csv",
        np.column_stack([data["slow_pm_frequency_hz"], data["slow_pm_dbc_per_hz"]]),
        header="offset_frequency_hz,phase_noise_dbc_per_hz",
        delimiter=",",
        comments="",
    )

    # Fast tier PM PSD
    np.savetxt(
        f"{prefix}_fast_pm_psd.csv",
        np.column_stack([data["fast_pm_frequency_hz"], data["fast_pm_dbc_per_hz"]]),
        header="offset_frequency_hz,phase_noise_dbc_per_hz",
        delimiter=",",
        comments="",
    )

    # Slow tier AM PSD
    np.savetxt(
        f"{prefix}_slow_am_psd.csv",
        np.column_stack([data["slow_am_frequency_hz"], data["slow_am_dbc_per_hz"]]),
        header="offset_frequency_hz,am_noise_dbc_per_hz",
        delimiter=",",
        comments="",
    )

    # Raw ADC burst (binary .npz for efficiency — millions of samples)
    np.savez_compressed(
        f"{prefix}_raw_adc.npz",
        adc_input_1=data["raw_adc_1"],
        sample_rate_hz=data["raw_adc_sample_rate_hz"],
    )

    print(f"  Saved to {prefix}_*.csv + *.npz")


# ══════════════════════════════════════════════════════════════════════
# MAIN COLLECTION LOOP
# ══════════════════════════════════════════════════════════════════════

os.makedirs(OUTPUT_DIR, exist_ok=True)
print(f"Output directory: {OUTPUT_DIR}")

# ── Initialize shared hardware ──
print("\nInitializing hardware...")
controller = HardwareController()
readout_lo = SignalCoreLO(READOUT_LO_SERIAL)
readout_lo.set_power(READOUT_LO_POWER_DBM)
readout_lo.set_output(True)

# Set initial LO frequency (will be updated per mode after peak finding)
readout_lo.set_frequency(PINK_NOMINAL_CENTER_HZ - TARGET_IF_HZ)

config = build_vsa_config(
    sensor_intermediate_frequency_hz=TARGET_IF_HZ,
    readout_length_ns=READOUT_LENGTH_NS,
    burst_readout_length_ns=BURST_READOUT_LENGTH_NS,
    window_type=WindowType.RECTANGULAR,
)

quantum_machines_manager = QuantumMachinesManager(host="192.168.88.10")
quantum_machine = quantum_machines_manager.open_qm(config)
vsa = VectorSignalAnalyzer(quantum_machine, readout_lo, config)

try:
    for mode, nominal_center, label in CAPTURES_TO_COLLECT:
        print(f"\n{'='*60}")
        print(f"  CAPTURE: {label.upper()}")
        print(f"  Mode: {mode.value}")
        print(f"  Nominal center: {nominal_center / 1e9:.6f} GHz")
        print(f"{'='*60}")

        # Configure switches + LDAs for this mode
        controller.configure(mode)
        # Program phase shifter + current source (configure() doesn't touch these)
        controller.apply_pink_setpoints(PINK_SETPOINTS)
        controller.apply_blue_setpoints(BLUE_SETPOINTS)

        # Park the LO near nominal for the coarse sweep
        readout_lo.set_frequency(nominal_center - TARGET_IF_HZ)

        # Let hardware settle
        print(f"  Waiting {HARDWARE_SETTLE_SECONDS}s for hardware to settle...")
        time.sleep(HARDWARE_SETTLE_SECONDS)

        # Find the actual carrier peak
        print("  Running coarse sweep to find carrier peak...")
        peak_frequency_hz, sweep_frequency_hz, sweep_power_dbm = find_carrier_peak(
            vsa, nominal_center
        )

        # Capture a raw ADC burst at current LO position (for verification)
        print("  Capturing raw ADC burst for verification...")
        raw_verification = vsa.capture_raw_adc_burst(if_frequency_hz=TARGET_IF_HZ)

        # Collect all data for this mode
        mode_data = collect_mode_data(
            vsa, readout_lo, peak_frequency_hz,
            sweep_frequency_hz, sweep_power_dbm,
        )

        # Add raw ADC verification data
        raw_sample_rate_hz = 1e9 / raw_verification.adc_sample_interval_ns
        mode_data["raw_adc_1"] = raw_verification.adc_input_1
        mode_data["raw_adc_sample_rate_hz"] = raw_sample_rate_hz

        # Save to disk
        save_mode_data(label, mode_data, OUTPUT_DIR)

    print(f"\n{'='*60}")
    print(f"  ALL MODES COLLECTED SUCCESSFULLY")
    print(f"  Data saved to: {OUTPUT_DIR}")
    print(f"{'='*60}")

finally:
    readout_lo.set_output(False)
    readout_lo.close()
    controller.close()
