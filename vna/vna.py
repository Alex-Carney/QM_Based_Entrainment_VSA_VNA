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
    reset_phase,
    save,
    stream_processing,
    update_frequency,
    wait,
)
from qualang_tools.loops import from_array
from qualang_tools.units import unit

from vna.lo import ILocalOscillator
from vna.processing import compute_baseline_corrected, compute_phase_radians, compute_power_dbm
from vna.results import PowerFrequencySweep, RawADCResult

# OPX+ firmware IF ceiling — not user-configurable
_MAX_IF_HZ = 100e6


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

    # Readout pulse amplitude in volts
    readout_amplitude: float = 0.2

    # Wait time between measurement points in nanoseconds
    wait_between_points_ns: int = 10000

    # External attenuation to add when computing power in dBm
    attenuation_db: float = 0.0

    # Minimum IF frequency in Hz (keeps away from DC)
    if_min_hz: float = 50e6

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

    # Check all settings against hardware limits before running a sweep.
    # Raises ValueError with a descriptive message if any check fails.
    def validate(self) -> None:
        assert self.if_min_hz >= 20e6, (
            f"if_min_hz = {self.if_min_hz / 1e6:.1f} MHz is too low — "
            f"must be >= 20.0 MHz to stay above the 1/f noise corner"
        )

        max_if_hz = self.if_min_hz + self.span_frequency_hz
        assert max_if_hz <= _MAX_IF_HZ, (
            f"Highest IF = {max_if_hz / 1e6:.1f} MHz exceeds firmware ceiling of "
            f"{_MAX_IF_HZ / 1e6:.1f} MHz — reduce span or if_min"
        )

        lo_frequency_hz = self.compute_lo_frequency()
        assert lo_frequency_hz > 0, (
            f"LO frequency = {lo_frequency_hz / 1e6:.1f} MHz is not positive — "
            f"check center_frequency_hz, span_frequency_hz, and if_min_hz"
        )

        amplitude_scale_factors = self.compute_amplitude_scale_factors()
        for index, factor in enumerate(amplitude_scale_factors):
            assert abs(factor) < 2.0, (
                f"Amplitude scale factor [{index}] = {factor:.4f} (abs >= 2.0) — "
                f"amp() hardware range is [-2, 2). Max power_dbm_list entry is ~+6 dB"
            )

        assert self.span_frequency_hz > 0, (
            f"span_frequency_hz = {self.span_frequency_hz / 1e6:.1f} MHz — must be > 0"
        )

        assert self.frequency_step_hz > 0, (
            f"frequency_step_hz = {self.frequency_step_hz / 1e6:.4f} MHz — must be > 0"
        )

        assert self.number_of_averages >= 1, (
            f"number_of_averages = {self.number_of_averages} — must be >= 1"
        )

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
        self._stored_baseline: PowerFrequencySweep | None = None
        self._baseline_cache = baseline_cache

    @property
    def has_baseline(self) -> bool:
        return self._stored_baseline is not None

    @property
    def baseline(self) -> PowerFrequencySweep | None:
        return self._stored_baseline

    # Run a frequency sweep (with optional power sweep) and return all data.
    # Sets the LO frequency, builds and executes a QUA program, collects
    # raw I/Q data, and computes power/phase from the 3D data cube.
    # Readout pulse length is set in the QM config, not derived from sweep settings.
    def frequency_sweep(self, settings: VNASettings) -> PowerFrequencySweep:
        settings.validate()

        if_frequencies = settings.compute_if_frequencies()
        lo_frequency = settings.compute_lo_frequency()
        absolute_frequencies = settings.compute_absolute_frequencies()
        number_of_frequencies = len(if_frequencies)
        wait_cycles = max(4, settings.wait_between_points_ns // 4)
        amplitude_scale_factors = settings.compute_amplitude_scale_factors()
        power_axis_dbm = settings.compute_power_axis_dbm()
        number_of_powers = len(amplitude_scale_factors)

        # Set LO frequency
        self._local_oscillator.set_frequency(lo_frequency)

        # Build and execute QUA program
        sweep_program = self._build_sweep_QUA_program(
            if_frequencies, settings.number_of_averages, wait_cycles, amplitude_scale_factors
        )
        start_time = time.time()
        job = self._quantum_machine.execute(sweep_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch flat arrays
        i_all_raw = result_handles.get("i_all").fetch_all()
        q_all_raw = result_handles.get("q_all").fetch_all()

        # Extract values from structured arrays if needed
        if hasattr(i_all_raw, "dtype") and i_all_raw.dtype.names is not None:
            i_all_raw = i_all_raw["value"]
        if hasattr(q_all_raw, "dtype") and q_all_raw.dtype.names is not None:
            q_all_raw = q_all_raw["value"]

        # Reshape to [n_powers, n_averages, n_frequencies]
        i_raw = np.array(i_all_raw).reshape(number_of_powers, settings.number_of_averages, number_of_frequencies)
        q_raw = np.array(q_all_raw).reshape(number_of_powers, settings.number_of_averages, number_of_frequencies)

        # Compute per-trace derived quantities (3D)
        power_dbm_per_trace = compute_power_dbm(i_raw, q_raw, settings.attenuation_db)
        phase_radians_per_trace = compute_phase_radians(i_raw, q_raw)

        # Compute averaged quantities over the averaging axis (axis=1)
        # Incoherent average: mean of linear power, then to dBm
        amplitude_all = np.sqrt(i_raw**2 + q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=1)
        power_dbm_averaged = (
            10.0 * np.log10(power_linear_averaged * 1000.0) + settings.attenuation_db
        )

        # Coherent average for phase: mean I and Q, then phase
        i_averaged = np.mean(i_raw, axis=1)
        q_averaged = np.mean(q_raw, axis=1)
        phase_radians_averaged = compute_phase_radians(i_averaged, q_averaged)

        return PowerFrequencySweep(
            power_axis_dbm=power_axis_dbm,
            frequency_axis_hz=absolute_frequencies,
            i_raw=i_raw,
            q_raw=q_raw,
            power_dbm_per_trace=power_dbm_per_trace,
            phase_radians_per_trace=phase_radians_per_trace,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            elapsed_seconds=elapsed_seconds,
            sampling_time_per_average=elapsed_seconds / max(settings.number_of_averages, 1),
        )

    # Run a sweep and store the result as a baseline reference.
    # Uses power_index=0 for the baseline (store-thru is always single power).
    # If a BaselineCache is attached, also persists to the cache DB.
    def store_thru(self, settings: VNASettings) -> None:
        settings.validate()
        self._stored_baseline = self.frequency_sweep(settings)
        if self._baseline_cache is not None:
            self._baseline_cache.store(
                self._stored_baseline.frequency_axis_hz,
                self._stored_baseline.power_dbm_averaged[0],
                self._stored_baseline.phase_radians_averaged[0],
            )

    # Clear the stored baseline
    def clear_baseline(self) -> None:
        self._stored_baseline = None

    # Subtract baseline from result.
    # If a BaselineCache is attached, retrieves an interpolated baseline
    # and subtracts in dB/radians domain (works with any frequency grid).
    # Falls back to in-memory baseline with complex division if no cache.
    # Raises ValueError if neither cache nor in-memory baseline exists.
    def apply_baseline(self, result: PowerFrequencySweep) -> PowerFrequencySweep:
        if self._baseline_cache is not None:
            baseline_power, baseline_phase = self._baseline_cache.retrieve(
                result.frequency_axis_hz
            )
            # Broadcast baseline [n_freq] across power axis [n_powers, n_freq]
            corrected_power_averaged = result.power_dbm_averaged - baseline_power
            corrected_phase_averaged = result.phase_radians_averaged - baseline_phase
            # Broadcast baseline [n_freq] across [n_powers, n_averages, n_freq]
            corrected_power_per_trace = result.power_dbm_per_trace - baseline_power
            corrected_phase_per_trace = result.phase_radians_per_trace - baseline_phase

            return PowerFrequencySweep(
                power_axis_dbm=result.power_axis_dbm,
                frequency_axis_hz=result.frequency_axis_hz,
                i_raw=result.i_raw,
                q_raw=result.q_raw,
                power_dbm_per_trace=corrected_power_per_trace,
                phase_radians_per_trace=corrected_phase_per_trace,
                power_dbm_averaged=corrected_power_averaged,
                phase_radians_averaged=corrected_phase_averaged,
                elapsed_seconds=result.elapsed_seconds,
                sampling_time_per_average=result.sampling_time_per_average,
            )

        if self._stored_baseline is None:
            raise ValueError("No baseline stored. Call store_thru() first.")

        baseline = self._stored_baseline

        # In-memory fallback: complex division using baseline's first power level
        baseline_i_averaged = np.mean(baseline.i_raw[0], axis=0)
        baseline_q_averaged = np.mean(baseline.q_raw[0], axis=0)

        # Correct raw I/Q for every power and every trace
        corrected_i_raw = np.empty_like(result.i_raw)
        corrected_q_raw = np.empty_like(result.q_raw)
        for power_index in range(result.i_raw.shape[0]):
            corrected_i_raw[power_index], corrected_q_raw[power_index] = compute_baseline_corrected(
                result.i_raw[power_index], result.q_raw[power_index],
                baseline_i_averaged, baseline_q_averaged,
            )

        # Recompute derived quantities from corrected I/Q
        power_dbm_per_trace = compute_power_dbm(corrected_i_raw, corrected_q_raw)
        phase_radians_per_trace = compute_phase_radians(corrected_i_raw, corrected_q_raw)

        amplitude_all = np.sqrt(corrected_i_raw**2 + corrected_q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=1)
        power_dbm_averaged = 10.0 * np.log10(power_linear_averaged * 1000.0)

        corrected_i_averaged = np.mean(corrected_i_raw, axis=1)
        corrected_q_averaged = np.mean(corrected_q_raw, axis=1)
        phase_radians_averaged = compute_phase_radians(corrected_i_averaged, corrected_q_averaged)

        return PowerFrequencySweep(
            power_axis_dbm=result.power_axis_dbm,
            frequency_axis_hz=result.frequency_axis_hz,
            i_raw=corrected_i_raw,
            q_raw=corrected_q_raw,
            power_dbm_per_trace=power_dbm_per_trace,
            phase_radians_per_trace=phase_radians_per_trace,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            elapsed_seconds=result.elapsed_seconds,
            sampling_time_per_average=result.sampling_time_per_average,
        )

    # Capture raw ADC traces to inspect signal levels and DC offsets.
    # Measures at the current config IF frequency (no frequency sweep).
    # Returns both averaged and single-run traces in volts for both inputs.
    def raw_adc_trace(
        self,
        number_of_averages: int = 100,
        wait_between_traces_ns: int = 10_000,
    ) -> RawADCResult:
        wait_cycles = max(4, wait_between_traces_ns // 4)

        raw_adc_program = self._build_raw_adc_QUA_program(number_of_averages, wait_cycles)

        start_time = time.time()
        job = self._quantum_machine.execute(raw_adc_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch and convert raw ADC counts to volts
        units = unit()
        adc_input_1_averaged = units.raw2volts(
            result_handles.get("adc_input_1_averaged").fetch_all()
        )
        adc_input_2_averaged = units.raw2volts(
            result_handles.get("adc_input_2_averaged").fetch_all()
        )
        adc_input_1_single_run = units.raw2volts(
            result_handles.get("adc_input_1_single_run").fetch_all()
        )
        adc_input_2_single_run = units.raw2volts(
            result_handles.get("adc_input_2_single_run").fetch_all()
        )

        # Time axis: 1 sample = 1 ns at OPX 1 GSPS ADC rate
        number_of_samples = len(adc_input_1_averaged)
        time_axis_ns = np.arange(number_of_samples)

        return RawADCResult(
            adc_input_1_averaged=adc_input_1_averaged,
            adc_input_2_averaged=adc_input_2_averaged,
            adc_input_1_single_run=adc_input_1_single_run,
            adc_input_2_single_run=adc_input_2_single_run,
            time_axis_ns=time_axis_ns,
            elapsed_seconds=elapsed_seconds,
        )

    # Sweep IF frequencies with zero DAC drive to measure the ADC noise floor.
    # No validation — intentionally allows sweeping into the 1/f region.
    # Does NOT set the LO frequency — caller controls LO state.
    # Uses amp(0) so the DACs output nothing; only ADC noise is captured.
    def noise_floor_sweep(self, settings: VNASettings) -> PowerFrequencySweep:
        if_frequencies = settings.compute_if_frequencies()
        absolute_frequencies = settings.compute_absolute_frequencies()
        number_of_frequencies = len(if_frequencies)
        wait_cycles = max(4, settings.wait_between_points_ns // 4)

        noise_program = self._build_noise_floor_QUA_program(
            if_frequencies, settings.number_of_averages, wait_cycles
        )

        start_time = time.time()
        job = self._quantum_machine.execute(noise_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch flat arrays
        i_all_raw = result_handles.get("i_all").fetch_all()
        q_all_raw = result_handles.get("q_all").fetch_all()

        # Extract values from structured arrays if needed
        if hasattr(i_all_raw, "dtype") and i_all_raw.dtype.names is not None:
            i_all_raw = i_all_raw["value"]
        if hasattr(q_all_raw, "dtype") and q_all_raw.dtype.names is not None:
            q_all_raw = q_all_raw["value"]

        # Reshape to [1, n_averages, n_frequencies] — single power level (zero drive)
        i_raw = np.array(i_all_raw).reshape(1, settings.number_of_averages, number_of_frequencies)
        q_raw = np.array(q_all_raw).reshape(1, settings.number_of_averages, number_of_frequencies)

        # Compute per-trace derived quantities
        power_dbm_per_trace = compute_power_dbm(i_raw, q_raw)
        phase_radians_per_trace = compute_phase_radians(i_raw, q_raw)

        # Incoherent average: mean of linear power, then to dBm
        amplitude_all = np.sqrt(i_raw**2 + q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=1)
        power_dbm_averaged = 10.0 * np.log10(power_linear_averaged * 1000.0)

        # Coherent average for phase
        i_averaged = np.mean(i_raw, axis=1)
        q_averaged = np.mean(q_raw, axis=1)
        phase_radians_averaged = compute_phase_radians(i_averaged, q_averaged)

        return PowerFrequencySweep(
            power_axis_dbm=np.array([0.0]),
            frequency_axis_hz=absolute_frequencies,
            i_raw=i_raw,
            q_raw=q_raw,
            power_dbm_per_trace=power_dbm_per_trace,
            phase_radians_per_trace=phase_radians_per_trace,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            elapsed_seconds=elapsed_seconds,
            sampling_time_per_average=elapsed_seconds / max(settings.number_of_averages, 1),
        )

    def _build_noise_floor_QUA_program(
        self,
        if_frequencies: np.ndarray,
        number_of_averages: int,
        wait_cycles: int,
    ):
        with program() as noise_program:
            averaging_counter = declare(int)
            frequency_variable = declare(int)
            i_result = declare(fixed)
            q_result = declare(fixed)
            i_stream = declare_stream()
            q_stream = declare_stream()

            # No power loop — single zero-drive measurement at each IF
            with for_(averaging_counter, 0, averaging_counter < number_of_averages, averaging_counter + 1):
                with for_(*from_array(frequency_variable, if_frequencies)):
                    update_frequency("resonator", frequency_variable)
                    measure(
                        "readout" * amp(0),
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

        return noise_program

    def _build_raw_adc_QUA_program(self, number_of_averages: int, wait_cycles: int):
        with program() as raw_adc_program:
            averaging_counter = declare(int)
            adc_stream = declare_stream(adc_trace=True)

            with for_(averaging_counter, 0, averaging_counter < number_of_averages, averaging_counter + 1):
                reset_phase("resonator")
                measure("readout", "resonator", adc_stream)
                wait(wait_cycles, "resonator")

            with stream_processing():
                adc_stream.input1().average().save("adc_input_1_averaged")
                adc_stream.input2().average().save("adc_input_2_averaged")
                # Without .average(), saves the last iteration only (single run)
                adc_stream.input1().save("adc_input_1_single_run")
                adc_stream.input2().save("adc_input_2_single_run")

        return raw_adc_program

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
