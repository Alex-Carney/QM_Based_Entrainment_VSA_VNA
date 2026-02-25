from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from qm.qua import (
    amp,
    declare,
    declare_stream,
    dual_demod,
    fixed,
    for_,
    for_each_,
    measure,
    program,
    save,
    stream_processing,
    update_frequency,
    wait,
)
from qualang_tools.loops import from_array

from vna.lo import ILocalOscillator
from vna.processing import compute_baseline_corrected, compute_phase_radians, compute_power_dbm
from vna.results import TraceResult


# Parameters for a VNA frequency sweep.
# Uses center/span frequency scheme. The LO frequency and IF frequency
# array are computed automatically from these parameters.
@dataclass
class VNASettings:

    # Center of the RF frequency sweep in Hz
    center_frequency_hz: float

    # Total width of the sweep in Hz
    span_frequency_hz: float

    # Step size between frequency points in Hz
    frequency_step_hz: float = 1e6

    # Number of averaging passes
    number_of_averages: int = 100

    # Readout pulse length in nanoseconds
    readout_length_ns: int = 1000

    # Readout pulse amplitude in volts
    readout_amplitude: float = 0.2

    # Wait time between measurement points in nanoseconds
    wait_between_points_ns: int = 10000

    # External attenuation to add when computing power in dBm
    attenuation_db: float = 0.0

    # Minimum IF frequency in Hz (keeps away from DC)
    if_min_hz: float = 2e6

    # List of power levels in dB relative to config readout_amplitude.
    # 0 dB = full amplitude, -6 dB ≈ half amplitude, +6 dB ≈ double (max).
    # If None, defaults to [0.0] (single power level, full amplitude).
    power_dbm_list: list[float] | None = None

    # Compute the LO frequency from center, span, and if_min
    def compute_lo_frequency(self) -> float:
        return self.center_frequency_hz - self.span_frequency_hz / 2 - self.if_min_hz

    # Compute the array of IF frequencies for the QUA sweep loop
    def compute_if_frequencies(self) -> np.ndarray:
        return np.arange(
            self.if_min_hz,
            self.if_min_hz + self.span_frequency_hz + self.frequency_step_hz / 2,
            self.frequency_step_hz,
        )

    # Compute the absolute RF frequencies (LO + IF) for each sweep point
    def compute_absolute_frequencies(self) -> np.ndarray:
        lo_frequency = self.compute_lo_frequency()
        if_frequencies = self.compute_if_frequencies()
        return lo_frequency + if_frequencies

    # Convert power_dbm_list to linear amplitude scale factors for QUA amp().
    # 0 dB → 1.0, -6 dB → ~0.5, +6 dB → ~2.0.
    # amp() range is [-2, 2), so max is ~+6 dB.
    def compute_amplitude_scale_factors(self) -> np.ndarray:
        power_list = self.power_dbm_list if self.power_dbm_list is not None else [0.0]
        return np.array([10.0 ** (power_db / 20.0) for power_db in power_list])

    # Return the effective power_dbm_list (defaults to [0.0] if None).
    def compute_power_axis_dbm(self) -> np.ndarray:
        power_list = self.power_dbm_list if self.power_dbm_list is not None else [0.0]
        return np.array(power_list)


# OPX+-based Vector Network Analyzer for RF spectroscopy.
# Receives all hardware dependencies via constructor injection.
# Does NOT own or manage the lifecycle of the QM or LO objects.
class VectorNetworkAnalyzer:

    def __init__(
        self,
        quantum_machine,
        local_oscillator: ILocalOscillator,
        config: dict,
        baseline_cache=None,
    ):
        self._quantum_machine = quantum_machine
        self._local_oscillator = local_oscillator
        self._config = config
        self._stored_baseline: TraceResult | None = None
        self._baseline_cache = baseline_cache

    @property
    def has_baseline(self) -> bool:
        return self._stored_baseline is not None

    @property
    def baseline(self) -> TraceResult | None:
        return self._stored_baseline

    # Run a frequency sweep and return all data.
    # Sets the LO frequency, builds and executes a QUA program that sweeps
    # the IF frequency, collects both per-sweep raw I/Q data and averaged data.
    def sweep(self, settings: VNASettings) -> TraceResult:
        if_frequencies = settings.compute_if_frequencies()
        lo_frequency = settings.compute_lo_frequency()
        absolute_frequencies = settings.compute_absolute_frequencies()
        number_of_frequencies = len(if_frequencies)
        wait_cycles = max(4, settings.wait_between_points_ns // 4)

        # Set LO frequency
        self._local_oscillator.set_frequency(lo_frequency)

        # Build and execute QUA program
        sweep_program = self._build_sweep_QUA_program(
            if_frequencies, settings.number_of_averages, wait_cycles
        )
        start_time = time.time()
        job = self._quantum_machine.execute(sweep_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch results
        i_all_raw = result_handles.get("i_all").fetch_all()
        q_all_raw = result_handles.get("q_all").fetch_all()
        i_averaged_raw = result_handles.get("i_averaged").fetch_all()
        q_averaged_raw = result_handles.get("q_averaged").fetch_all()

        # Extract values from structured arrays if needed
        if hasattr(i_all_raw, "dtype") and i_all_raw.dtype.names is not None:
            i_all_raw = i_all_raw["value"]
        if hasattr(q_all_raw, "dtype") and q_all_raw.dtype.names is not None:
            q_all_raw = q_all_raw["value"]
        if hasattr(i_averaged_raw, "dtype") and i_averaged_raw.dtype.names is not None:
            i_averaged_raw = i_averaged_raw["value"]
        if hasattr(q_averaged_raw, "dtype") and q_averaged_raw.dtype.names is not None:
            q_averaged_raw = q_averaged_raw["value"]

        # Reshape raw data to [n_averages, n_frequencies]
        i_all = np.array(i_all_raw).reshape(settings.number_of_averages, number_of_frequencies)
        q_all = np.array(q_all_raw).reshape(settings.number_of_averages, number_of_frequencies)
        i_averaged = np.array(i_averaged_raw)
        q_averaged = np.array(q_averaged_raw)

        # Compute derived quantities
        power_dbm_per_sweep = compute_power_dbm(i_all, q_all, settings.attenuation_db)
        phase_radians_per_sweep = compute_phase_radians(i_all, q_all)

        # Averaged power: incoherent average (mean of linear power, then to dBm)
        amplitude_all = np.sqrt(i_all**2 + q_all**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=0)
        power_dbm_averaged = (
            10.0 * np.log10(power_linear_averaged * 1000.0) + settings.attenuation_db
        )
        phase_radians_averaged = compute_phase_radians(i_averaged, q_averaged)

        return TraceResult(
            frequency_axis_hz=absolute_frequencies,
            i_raw=i_all,
            q_raw=q_all,
            i_averaged=i_averaged,
            q_averaged=q_averaged,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            power_dbm_per_sweep=power_dbm_per_sweep,
            phase_radians_per_sweep=phase_radians_per_sweep,
            elapsed_seconds=elapsed_seconds,
            sampling_time_per_average=elapsed_seconds / max(settings.number_of_averages, 1),
        )

    # Run a sweep and store the result as a baseline reference.
    # If a BaselineCache is attached, also persists to the cache DB.
    def store_thru(self, settings: VNASettings) -> None:
        self._stored_baseline = self.sweep(settings)
        if self._baseline_cache is not None:
            self._baseline_cache.store(
                self._stored_baseline.frequency_axis_hz,
                self._stored_baseline.power_dbm_averaged,
                self._stored_baseline.phase_radians_averaged,
            )

    # Clear the stored baseline
    def clear_baseline(self) -> None:
        self._stored_baseline = None

    # Subtract baseline from result.
    # If a BaselineCache is attached, retrieves an interpolated baseline
    # (works even if the frequency grid doesn't match the original store-thru).
    # Falls back to in-memory baseline with complex division if no cache.
    # Raises ValueError if neither cache nor in-memory baseline exists.
    def apply_baseline(self, result: TraceResult) -> TraceResult:
        if self._baseline_cache is not None:
            baseline_power, baseline_phase = self._baseline_cache.retrieve(
                result.frequency_axis_hz
            )
            corrected_power = result.power_dbm_averaged - baseline_power
            corrected_phase = result.phase_radians_averaged - baseline_phase
            corrected_power_per_sweep = result.power_dbm_per_sweep - baseline_power
            corrected_phase_per_sweep = result.phase_radians_per_sweep - baseline_phase

            return TraceResult(
                frequency_axis_hz=result.frequency_axis_hz,
                i_raw=result.i_raw,
                q_raw=result.q_raw,
                i_averaged=result.i_averaged,
                q_averaged=result.q_averaged,
                power_dbm_averaged=corrected_power,
                phase_radians_averaged=corrected_phase,
                power_dbm_per_sweep=corrected_power_per_sweep,
                phase_radians_per_sweep=corrected_phase_per_sweep,
                elapsed_seconds=result.elapsed_seconds,
                sampling_time_per_average=result.sampling_time_per_average,
            )

        if self._stored_baseline is None:
            raise ValueError("No baseline stored. Call store_thru() first.")

        baseline = self._stored_baseline

        # Fallback: in-memory complex division (original behavior)
        corrected_i_averaged, corrected_q_averaged = compute_baseline_corrected(
            result.i_averaged, result.q_averaged,
            baseline.i_averaged, baseline.q_averaged,
        )
        corrected_i_raw, corrected_q_raw = compute_baseline_corrected(
            result.i_raw, result.q_raw,
            baseline.i_averaged, baseline.q_averaged,
        )

        power_dbm_per_sweep = compute_power_dbm(corrected_i_raw, corrected_q_raw)
        phase_radians_per_sweep = compute_phase_radians(corrected_i_raw, corrected_q_raw)

        amplitude_all = np.sqrt(corrected_i_raw**2 + corrected_q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=0)
        power_dbm_averaged = 10.0 * np.log10(power_linear_averaged * 1000.0)
        phase_radians_averaged = compute_phase_radians(
            corrected_i_averaged, corrected_q_averaged
        )

        return TraceResult(
            frequency_axis_hz=result.frequency_axis_hz,
            i_raw=corrected_i_raw,
            q_raw=corrected_q_raw,
            i_averaged=corrected_i_averaged,
            q_averaged=corrected_q_averaged,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            power_dbm_per_sweep=power_dbm_per_sweep,
            phase_radians_per_sweep=phase_radians_per_sweep,
            elapsed_seconds=result.elapsed_seconds,
            sampling_time_per_average=result.sampling_time_per_average,
        )

    def _build_sweep_QUA_program(
        self,
        if_frequencies: np.ndarray,
        number_of_averages: int,
        wait_cycles: int,
        amplitude_scale_factors: np.ndarray,
    ):
        with program() as sweep_program:
            averaging_counter = declare(int)
            frequency_variable = declare(int)
            amplitude_variable = declare(fixed)
            i_result = declare(fixed)
            q_result = declare(fixed)
            i_stream = declare_stream()
            q_stream = declare_stream()

            # Loop order: power (outer) → averages (middle) → frequency (inner).
            # Power is outside averaging so each power level gets its own trace set.
            with for_each_(amplitude_variable, amplitude_scale_factors.tolist()):
                with for_(averaging_counter, 0, averaging_counter < number_of_averages, averaging_counter + 1):
                    with for_(*from_array(frequency_variable, if_frequencies)):
                        update_frequency("resonator", frequency_variable)
                        measure(
                            "readout" * amp(amplitude_variable),
                            "resonator",
                            None,
                            dual_demod.full("cos", "out1", "sin", "out2", i_result),
                            dual_demod.full("minus_sin", "out1", "cos", "out2", q_result),
                        )
                        wait(wait_cycles, "resonator")
                        save(i_result, i_stream)
                        save(q_result, q_stream)

            with stream_processing():
                i_stream.save_all("i_all")
                q_stream.save_all("q_all")

        return sweep_program
