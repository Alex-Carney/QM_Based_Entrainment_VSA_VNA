from __future__ import annotations

import time

import matplotlib.pyplot as plt
import numpy as np
import scipy.signal as signal
from qm import QuantumMachinesManager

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


# Run the full composite phase noise measurement pipeline.
#
# This is the reusable analysis core — hardware configuration happens
# BEFORE calling this function. All oscillator-specific info (center
# frequency, plot label) is passed as arguments.
#
# Pipeline: coarse sweep → raw ADC burst check → composite capture →
# PM/AM extraction → fast-tier VBW averaging → PSD stitching →
# Allan stitching → power-law fit → plots.
def run_composite_phase_noise(
    nominal_center_hz: float,
    mode_label: str,
    readout_lo_serial: str = "10002F1B",
    readout_lo_power_dbm: float = 21.0,
    target_if_hz: float = 50e6,
    readout_length_ns: int = 1000,
    gapless_number_of_samples: int = 10_000_000,
    burst_readout_length_ns: int = 10_000_000,
    effective_sample_rate_hz: float = 30e6,
    number_of_fast_bursts: int = 3,
    crossover_frequency_hz: float = 100_000.0,
    enable_am_stitching: bool = False,
    coarse_sweep_span_hz: float = 5e6,
    coarse_sweep_step_hz: float = 10e3,
    coarse_sweep_averages: int = 50,
    fit_slopes: frozenset[PhaseNoiseSlope] = frozenset({
        PhaseNoiseSlope.F0,
        PhaseNoiseSlope.F2,
        PhaseNoiseSlope.F3,
    }),
    y_min_dbc: float = -140.0,
) -> None:
    readout_lo_frequency_hz = nominal_center_hz - target_if_hz

    # ── Connect to hardware ──
    print("Connecting to OPX and LO...")
    readout_lo = SignalCoreLO(readout_lo_serial)
    readout_lo.set_frequency(readout_lo_frequency_hz)
    readout_lo.set_power(readout_lo_power_dbm)
    readout_lo.set_output(True)

    config = build_vsa_config(
        sensor_intermediate_frequency_hz=target_if_hz,
        readout_length_ns=readout_length_ns,
        burst_readout_length_ns=burst_readout_length_ns,
        window_type=WindowType.RECTANGULAR,
    )

    quantum_machines_manager = QuantumMachinesManager(host="192.168.88.10")
    quantum_machine = quantum_machines_manager.open_qm(config)
    vsa = VectorSignalAnalyzer(quantum_machine, readout_lo, config)

    time.sleep(5)

    try:
        _run_pipeline(
            vsa=vsa,
            nominal_center_hz=nominal_center_hz,
            mode_label=mode_label,
            target_if_hz=target_if_hz,
            readout_length_ns=readout_length_ns,
            gapless_number_of_samples=gapless_number_of_samples,
            effective_sample_rate_hz=effective_sample_rate_hz,
            number_of_fast_bursts=number_of_fast_bursts,
            crossover_frequency_hz=crossover_frequency_hz,
            enable_am_stitching=enable_am_stitching,
            coarse_sweep_span_hz=coarse_sweep_span_hz,
            coarse_sweep_step_hz=coarse_sweep_step_hz,
            coarse_sweep_averages=coarse_sweep_averages,
            fit_slopes=fit_slopes,
            y_min_dbc=y_min_dbc,
        )
    finally:
        readout_lo.set_output(False)
        readout_lo.close()


def _run_pipeline(
    vsa: VectorSignalAnalyzer,
    nominal_center_hz: float,
    mode_label: str,
    target_if_hz: float,
    readout_length_ns: int,
    gapless_number_of_samples: int,
    effective_sample_rate_hz: float,
    number_of_fast_bursts: int,
    crossover_frequency_hz: float,
    enable_am_stitching: bool,
    coarse_sweep_span_hz: float,
    coarse_sweep_step_hz: float,
    coarse_sweep_averages: int,
    fit_slopes: frozenset[PhaseNoiseSlope],
    y_min_dbc: float,
) -> None:
    FAST_WELCH_NPERSEG = 1024
    SLOW_WELCH_NPERSEG = 8192
    WELCH_WINDOW = "hann"

    # ══════════════════════════════════════════════════════════════════
    # STEP 0: Coarse emission sweep — find the actual carrier peak
    # ══════════════════════════════════════════════════════════════════
    print(f"\n=== Coarse emission sweep ({coarse_sweep_span_hz / 1e6:.0f} MHz span) ===")
    sweep_settings = EmissionSweepSettings(
        center_frequency_hz=nominal_center_hz,
        span_frequency_hz=coarse_sweep_span_hz,
        frequency_step_hz=coarse_sweep_step_hz,
        number_of_averages=coarse_sweep_averages,
        readout_length_ns=readout_length_ns,
    )
    sweep_result = vsa.emission_sweep(sweep_settings)

    peak_index = np.argmax(sweep_result.power_dbm_averaged)
    peak_frequency_hz = sweep_result.absolute_frequency_axis_hz[peak_index]
    peak_power_dbm = sweep_result.power_dbm_averaged[peak_index]
    frequency_offset_from_nominal = peak_frequency_hz - nominal_center_hz

    print(f"  Peak found at {peak_frequency_hz / 1e9:.6f} GHz ({peak_power_dbm:.1f} dBm)")
    print(f"  Offset from nominal: {frequency_offset_from_nominal / 1e3:+.1f} kHz")

    if abs(frequency_offset_from_nominal) > 100e3:
        print(f"  WARNING: Peak is {frequency_offset_from_nominal / 1e3:+.0f} kHz from nominal!")
        print(f"  Consider updating nominal_center_hz to {peak_frequency_hz:.0f}")

    # ══════════════════════════════════════════════════════════════════
    # STEP 1: Test the raw ADC burst
    # ══════════════════════════════════════════════════════════════════
    print(f"\n=== Testing raw ADC burst ===")
    raw_result = vsa.capture_raw_adc_burst(if_frequency_hz=target_if_hz)
    print(f"Raw ADC burst OK: {len(raw_result.adc_input_1)} samples "
          f"in {raw_result.elapsed_seconds:.2f} s")

    raw_sample_rate_hz = 1e9 / raw_result.adc_sample_interval_ns
    f_raw, psd_raw = signal.welch(
        raw_result.adc_input_1,
        fs=raw_sample_rate_hz,
        nperseg=min(8192, len(raw_result.adc_input_1)),
        return_onesided=True,
    )
    valid_raw = f_raw > 0

    raw_figure, raw_axes = plt.subplots(figsize=(10, 5))
    raw_axes.plot(f_raw[valid_raw] / 1e6, 10 * np.log10(psd_raw[valid_raw]),
                  color="purple", linewidth=1)
    raw_axes.axvline(target_if_hz / 1e6, color="red", ls="--", alpha=0.7,
                     label=f"Expected IF: {target_if_hz / 1e6:.0f} MHz")
    raw_axes.set_title(f"Raw ADC Burst — {mode_label}")
    raw_axes.set_xlabel("Frequency (MHz)")
    raw_axes.set_ylabel("PSD (dB)")
    raw_axes.legend()
    raw_axes.grid(True, which="both", ls="--", alpha=0.5)
    plt.tight_layout()
    plt.show(block=False)

    # ══════════════════════════════════════════════════════════════════
    # STEP 2: Composite capture
    # ══════════════════════════════════════════════════════════════════
    print(f"\n=== Running composite phase noise measurement ===")
    composite_result = vsa.capture_composite_phase_noise(
        if_frequency_hz=target_if_hz,
        effective_sample_rate_hz=effective_sample_rate_hz,
        gapless_number_of_samples=gapless_number_of_samples,
        crossover_frequency_hz=crossover_frequency_hz,
    )
    print(f"Composite capture complete in {composite_result.elapsed_seconds:.1f} s")

    # ══════════════════════════════════════════════════════════════════
    # STEP 3: Slow tier PM + AM extraction
    # ══════════════════════════════════════════════════════════════════
    print("\n=== Extracting PM and AM ===")
    slow_result = composite_result.gapless_result
    slow_sample_rate_hz = 1e9 / slow_result.sampling_interval_ns

    slow_phase_residuals, slow_fractional_amplitude = extract_pm_and_am(
        slow_result.i_raw, slow_result.q_raw, slow_sample_rate_hz
    )
    print(f"  Slow tier: {len(slow_phase_residuals)} samples at "
          f"{slow_sample_rate_hz / 1e6:.1f} MHz")

    # ══════════════════════════════════════════════════════════════════
    # STEP 4: Fast tier VBW averaging
    # ══════════════════════════════════════════════════════════════════
    print(f"\n=== Fast tier: {number_of_fast_bursts} bursts for VBW averaging ===")

    fast_pm_psd_accumulator = None
    fast_am_psd_accumulator = None
    fast_pm_frequency_hz = None
    fast_pm_avar_accumulator = None
    fast_am_avar_accumulator = None
    fast_pm_taus = None
    fast_sample_rate_hz = None

    for burst_index in range(number_of_fast_bursts):
        raw_burst = vsa.capture_raw_adc_burst(if_frequency_hz=target_if_hz)

        burst_i, burst_q, burst_sample_interval_ns = demodulate_raw_adc(
            raw_adc=raw_burst.adc_input_1,
            if_frequency_hz=target_if_hz,
            adc_sample_rate_hz=1e9 / raw_burst.adc_sample_interval_ns,
            effective_sample_rate_hz=effective_sample_rate_hz,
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

        burst_pm_taus, burst_pm_adev, _, _ = compute_oadev(
            burst_pm, fast_sample_rate_hz, nominal_center_hz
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

        print(f"  Burst {burst_index + 1}/{number_of_fast_bursts} done")

    fast_pm_dbc_per_hz = 10.0 * np.log10(fast_pm_psd_accumulator / number_of_fast_bursts)
    fast_am_frequency_hz = fast_pm_frequency_hz
    fast_am_dbc_per_hz = 10.0 * np.log10(fast_am_psd_accumulator / number_of_fast_bursts)

    fast_pm_avar_averaged = fast_pm_avar_accumulator / number_of_fast_bursts
    fast_am_avar_averaged = fast_am_avar_accumulator / number_of_fast_bursts
    fast_pm_adev = np.sqrt(fast_pm_avar_averaged)
    fast_am_adev = np.sqrt(fast_am_avar_averaged)
    fast_am_taus = fast_pm_taus

    # Slow tier PSDs
    slow_pm_frequency_hz, slow_pm_dbc_per_hz = compute_psd_dbc_per_hz(
        slow_phase_residuals, slow_sample_rate_hz, SLOW_WELCH_NPERSEG, WELCH_WINDOW
    )
    slow_am_frequency_hz, slow_am_dbc_per_hz = compute_psd_dbc_per_hz(
        slow_fractional_amplitude, slow_sample_rate_hz, SLOW_WELCH_NPERSEG, WELCH_WINDOW
    )

    # ══════════════════════════════════════════════════════════════════
    # STEP 5: Stitch PSDs
    # ══════════════════════════════════════════════════════════════════
    print("\n=== Stitching PSDs ===")
    stitched_pm_frequency_hz, stitched_pm_dbc_per_hz = stitch_psd(
        slow_pm_frequency_hz, slow_pm_dbc_per_hz,
        fast_pm_frequency_hz, fast_pm_dbc_per_hz,
        crossover_frequency_hz=crossover_frequency_hz,
        label="Phase noise",
    )

    if enable_am_stitching:
        stitch_psd(
            slow_am_frequency_hz, slow_am_dbc_per_hz,
            fast_am_frequency_hz, fast_am_dbc_per_hz,
            crossover_frequency_hz=crossover_frequency_hz,
            label="AM noise",
        )

    # ══════════════════════════════════════════════════════════════════
    # STEP 6: Allan deviations + stitching
    # ══════════════════════════════════════════════════════════════════
    print("\n=== Computing slow-tier Allan deviations ===")
    slow_pm_taus, slow_pm_adev, _, _ = compute_oadev(
        slow_phase_residuals, slow_sample_rate_hz, nominal_center_hz
    )
    slow_am_taus, slow_am_adev, _, _ = compute_amplitude_oadev(
        slow_fractional_amplitude, slow_sample_rate_hz
    )

    stitch_allan_variance(
        fast_pm_taus, fast_pm_adev,
        slow_pm_taus, slow_pm_adev,
        label="PM Allan variance",
    )

    # ══════════════════════════════════════════════════════════════════
    # STEP 7: Power-law fit
    # ══════════════════════════════════════════════════════════════════
    print("\n=== Fitting phase noise power-law model ===")
    phase_noise_coefficients = fit_phase_noise_model(
        stitched_pm_frequency_hz,
        stitched_pm_dbc_per_hz,
        fit_slopes=fit_slopes,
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

    plot_phase_noise_with_fit(
        stitched_pm_frequency_hz,
        stitched_pm_dbc_per_hz,
        phase_noise_coefficients,
        title=f"Phase Noise Fit — {mode_label} ({nominal_center_hz / 1e9:.6f} GHz)",
        y_min_dbc=y_min_dbc,
        fit_slopes=fit_slopes,
    )

    # ══════════════════════════════════════════════════════════════════
    # STEP 8: 2x2 PM/AM panel
    # ══════════════════════════════════════════════════════════════════
    print("\n=== Plotting 2x2 PM/AM panel ===")

    if enable_am_stitching:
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
        pm_slow_frequency_hz=slow_pm_frequency_hz,
        pm_slow_dbc_per_hz=slow_pm_dbc_per_hz,
        pm_fast_frequency_hz=fast_pm_frequency_hz,
        pm_fast_dbc_per_hz=fast_pm_dbc_per_hz,
        am_slow_frequency_hz=slow_am_frequency_hz,
        am_slow_dbc_per_hz=slow_am_dbc_per_hz,
        am_fast_frequency_hz=plot_am_fast_freq,
        am_fast_dbc_per_hz=plot_am_fast_dbc,
        pm_slow_taus=slow_pm_taus,
        pm_slow_adev=slow_pm_adev,
        pm_fast_taus=fast_pm_taus,
        pm_fast_adev=fast_pm_adev,
        am_slow_taus=slow_am_taus,
        am_slow_adev=slow_am_adev,
        am_fast_taus=plot_am_fast_taus,
        am_fast_adev=plot_am_fast_adev,
        title=f"{mode_label} PM/AM — Composite ({nominal_center_hz / 1e9:.6f} GHz)",
    )
