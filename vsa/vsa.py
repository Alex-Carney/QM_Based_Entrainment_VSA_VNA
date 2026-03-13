from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from qm.qua import (
    declare,
    declare_stream,
    dual_demod,
    fixed,
    for_,
    measure,
    program,
    save,
    stream_processing,
    update_frequency,
    wait,
)
from qualang_tools.loops import from_array

from vna.lo import ILocalOscillator
from vna.processing import compute_phase_radians
from vsa.results import (
    CompositePhaseNoiseResult,
    EmissionSweepResult,
    GaplessTrackingResult,
    RawADCBurstResult,
    WindowType,
)
from frequency_stability.psd_stitching import compute_and_stitch_phase_noise
from frequency_stability.software_demodulation import demodulate_raw_adc

# OPX+ firmware IF ceiling — not user-configurable
_MAX_IF_HZ = 100e6


# Parameters for a VSA emission frequency sweep.
# Uses center/span frequency scheme, identical to VNASettings.
# The LO frequency and IF frequency array are computed automatically.
@dataclass
class EmissionSweepSettings:

    # Center of the RF frequency sweep in Hz
    center_frequency_hz: float

    # Total width of the sweep in Hz
    span_frequency_hz: float

    # Step size between frequency points in Hz
    frequency_step_hz: float = 1e6

    # Number of averaging passes
    number_of_averages: int = 100

    # Wait time between measurement points in nanoseconds
    wait_between_points_ns: int = 10_000

    # Readout pulse length in nanoseconds (must be a multiple of 4)
    readout_length_ns: int = 50_000

    # Integration window type for sidelobe suppression
    window_type: WindowType = WindowType.HANN

    # Minimum IF frequency in Hz (keeps away from DC)
    if_min_hz: float = 50e6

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

    # Check all settings against hardware limits before running a sweep.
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

        assert self.span_frequency_hz > 0, (
            f"span_frequency_hz = {self.span_frequency_hz / 1e6:.1f} MHz — must be > 0"
        )

        assert self.frequency_step_hz > 0, (
            f"frequency_step_hz = {self.frequency_step_hz / 1e6:.4f} MHz — must be > 0"
        )

        assert self.number_of_averages >= 1, (
            f"number_of_averages = {self.number_of_averages} — must be >= 1"
        )

        assert self.readout_length_ns % 4 == 0, (
            f"readout_length_ns = {self.readout_length_ns} — must be a multiple of 4"
        )


# OPX+-based Vector Signal Analyzer for passive RF sensing.
# Listen-only architecture: no DAC output, only ADC capture and demodulation.
# Receives all hardware dependencies via constructor injection.
# Does NOT own or manage the lifecycle of the QM or LO objects.
class VectorSignalAnalyzer:

    def __init__(
        self,
        quantum_machine,
        local_oscillator: ILocalOscillator,
        config: dict,

    ):
        self._quantum_machine = quantum_machine
        self._local_oscillator = local_oscillator
        self._config = config

    # Sweep IF frequencies to find emission peaks (spectrum analyzer mode).
    # Sets the LO frequency, builds and executes a QUA program, fetches
    # every individual trace, and computes incoherent average power.
    # Incoherent averaging: compute power per trace first (strips random phase
    # from free-running sources), then average the power across traces.
    def emission_sweep(self, settings: EmissionSweepSettings) -> EmissionSweepResult:
        settings.validate()

        if_frequencies = settings.compute_if_frequencies()
        lo_frequency = settings.compute_lo_frequency()
        absolute_frequencies = settings.compute_absolute_frequencies()
        number_of_frequencies = len(if_frequencies)
        wait_cycles = max(4, settings.wait_between_points_ns // 4)

        # Set LO frequency
        self._local_oscillator.set_frequency(lo_frequency)

        # Build and execute QUA program
        sweep_program = self._build_emission_sweep_QUA_program(
            if_frequencies, settings.number_of_averages, wait_cycles
        )
        start_time = time.time()
        job = self._quantum_machine.execute(sweep_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # Fetch all individual traces — shape: [n_averages, n_frequencies]
        i_all_raw = result_handles.get("i_all").fetch_all()
        q_all_raw = result_handles.get("q_all").fetch_all()

        # Extract values from structured arrays if needed
        if hasattr(i_all_raw, "dtype") and i_all_raw.dtype.names is not None:
            i_all_raw = i_all_raw["value"]
        if hasattr(q_all_raw, "dtype") and q_all_raw.dtype.names is not None:
            q_all_raw = q_all_raw["value"]

        i_raw = np.array(i_all_raw).reshape(settings.number_of_averages, number_of_frequencies)
        q_raw = np.array(q_all_raw).reshape(settings.number_of_averages, number_of_frequencies)

        # Incoherent average: compute power per trace first (strips random phase),
        # then average the linear power across all sweeps
        power_watts_per_trace = (i_raw**2 + q_raw**2) / 50.0
        power_watts_averaged = np.mean(power_watts_per_trace, axis=0)
        power_dbm_averaged = 10.0 * np.log10(power_watts_averaged * 1000.0)

        # Coherent averages (still useful for phase-stable signals)
        i_averaged = np.mean(i_raw, axis=0)
        q_averaged = np.mean(q_raw, axis=0)
        phase_radians_averaged = compute_phase_radians(i_averaged, q_averaged)

        return EmissionSweepResult(
            if_frequency_axis_hz=if_frequencies,
            absolute_frequency_axis_hz=absolute_frequencies,
            i_averaged=i_averaged,
            q_averaged=q_averaged,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            elapsed_seconds=elapsed_seconds,
        )

    # Capture a contiguous I/Q time series at a single IF frequency.
    # The NCO runs freely with NO phase resets and NO wait commands inside the
    # loop, preserving phase history for Allan deviation analysis.
    # Does NOT set the LO frequency — caller must set it before calling.
    def capture_emission_gapless(
        self,
        if_frequency_hz: float = 50e6,
        number_of_samples: int = 1_000_000,
    ) -> GaplessTrackingResult:
        if_frequency_hz_int = int(if_frequency_hz)

        gapless_program = self._build_gapless_QUA_program(
            if_frequency_hz_int, number_of_samples
        )
        start_time = time.time()
        job = self._quantum_machine.execute(gapless_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        # save_all returns structured arrays with "value" field — extract then flatten
        i_fetched = result_handles.get("i_raw").fetch_all()
        q_fetched = result_handles.get("q_raw").fetch_all()
        if hasattr(i_fetched, "dtype") and i_fetched.dtype.names is not None:
            i_fetched = i_fetched["value"]
        if hasattr(q_fetched, "dtype") and q_fetched.dtype.names is not None:
            q_fetched = q_fetched["value"]
        i_raw = np.array(i_fetched).flatten()
        q_raw = np.array(q_fetched).flatten()

        # Sampling interval = readout pulse length from config
        sampling_interval_ns = self._config["pulses"]["readout_pulse"]["length"]

        return GaplessTrackingResult(
            i_raw=i_raw,
            q_raw=q_raw,
            sampling_interval_ns=sampling_interval_ns,
            if_frequency_hz=if_frequency_hz,
            elapsed_seconds=elapsed_seconds,
        )

    # Capture raw ADC samples at the full 1 GSPS hardware rate.
    # The FPGA acts as a pure digitizer — no on-chip demodulation.
    # Burst duration is set by burst_readout_length_ns in the config.
    # Returns raw samples for software demodulation in Python.
    # Does NOT set the LO frequency — caller must set it before calling.
    def capture_raw_adc_burst(
        self,
        if_frequency_hz: float = 50e6,
    ) -> RawADCBurstResult:
        if_frequency_hz_int = int(if_frequency_hz)

        burst_program = self._build_raw_adc_burst_QUA_program(if_frequency_hz_int)
        start_time = time.time()
        job = self._quantum_machine.execute(burst_program)
        result_handles = job.result_handles
        result_handles.wait_for_all_values()
        elapsed_seconds = time.time() - start_time

        adc_input_1 = result_handles.get("adc_input_1").fetch_all()
        adc_input_2 = result_handles.get("adc_input_2").fetch_all()

        # Raw ADC streams return flat arrays at 1 GSPS (1 ns per sample).
        # NOTE: The structured array field name "value" is verified for
        # dual_demod streams but should be confirmed empirically for
        # adc_trace streams on first hardware test. If the field name
        # differs, update the key here.
        if hasattr(adc_input_1, "dtype") and adc_input_1.dtype.names is not None:
            adc_input_1 = adc_input_1["value"]
        if hasattr(adc_input_2, "dtype") and adc_input_2.dtype.names is not None:
            adc_input_2 = adc_input_2["value"]

        adc_input_1 = np.array(adc_input_1).flatten()
        adc_input_2 = np.array(adc_input_2).flatten()

        return RawADCBurstResult(
            adc_input_1=adc_input_1,
            adc_input_2=adc_input_2,
            adc_sample_interval_ns=1,
            if_frequency_hz=if_frequency_hz,
            elapsed_seconds=elapsed_seconds,
        )

    # Run a two-tier composite phase noise measurement.
    # Tier 1 (fast): raw ADC burst at 1 GSPS → software demod → high-offset PSD.
    # Tier 2 (slow): gapless FPGA demod at 1 MHz → low-offset PSD.
    # The two PSDs are validated for consistency, then hard-cut at the
    # crossover frequency and concatenated.
    # Does NOT set the LO frequency — caller must set it before calling.
    # Phase coherence between tiers is not required — each tier's PSD is
    # computed independently before stitching.
    def capture_composite_phase_noise(
        self,
        if_frequency_hz: float = 50e6,
        effective_sample_rate_hz: float = 10e6,
        gapless_number_of_samples: int = 10_000_000,
        crossover_frequency_hz: float = 10_000.0,
        fast_welch_nperseg: int = 1024,
        slow_welch_nperseg: int = 8192,
        overlap_tolerance_db: float = 3.0,
    ) -> CompositePhaseNoiseResult:
        overall_start_time = time.time()

        # Tier 1: fast raw ADC burst (milliseconds)
        raw_adc_result = self.capture_raw_adc_burst(if_frequency_hz)

        # Software demodulation: 1 GSPS → effective sample rate
        fast_i, fast_q, fast_sample_interval_ns = demodulate_raw_adc(
            raw_adc=raw_adc_result.adc_input_1,
            if_frequency_hz=if_frequency_hz,
            adc_sample_rate_hz=1e9 / raw_adc_result.adc_sample_interval_ns,
            effective_sample_rate_hz=effective_sample_rate_hz,
        )
        fast_sample_rate_hz = 1e9 / fast_sample_interval_ns

        # Tier 2: slow gapless FPGA demod (seconds/minutes)
        gapless_result = self.capture_emission_gapless(
            if_frequency_hz=if_frequency_hz,
            number_of_samples=gapless_number_of_samples,
        )
        # Slow-tier sample rate derived from result object (which itself
        # reads from config — same source as capture_emission_gapless)
        slow_sample_rate_hz = 1e9 / gapless_result.sampling_interval_ns

        # Stitch the two PSDs
        offset_frequency_hz, phase_noise_dbc_per_hz = compute_and_stitch_phase_noise(
            fast_i=fast_i,
            fast_q=fast_q,
            fast_sample_rate_hz=fast_sample_rate_hz,
            slow_i=gapless_result.i_raw,
            slow_q=gapless_result.q_raw,
            slow_sample_rate_hz=slow_sample_rate_hz,
            crossover_frequency_hz=crossover_frequency_hz,
            fast_welch_nperseg=fast_welch_nperseg,
            slow_welch_nperseg=slow_welch_nperseg,
            overlap_tolerance_db=overlap_tolerance_db,
        )

        elapsed_seconds = time.time() - overall_start_time

        return CompositePhaseNoiseResult(
            offset_frequency_hz=offset_frequency_hz,
            phase_noise_dbc_per_hz=phase_noise_dbc_per_hz,
            raw_adc_result=raw_adc_result,
            gapless_result=gapless_result,
            elapsed_seconds=elapsed_seconds,
        )

    def _build_emission_sweep_QUA_program(
        self,
        if_frequencies: np.ndarray,
        number_of_averages: int,
        wait_cycles: int,
    ):
        number_of_frequencies = len(if_frequencies)

        with program() as sweep_program:
            averaging_counter = declare(int)
            frequency_variable = declare(int)
            i_result = declare(fixed)
            q_result = declare(fixed)
            i_stream = declare_stream()
            q_stream = declare_stream()

            with for_(averaging_counter, 0, averaging_counter < number_of_averages, averaging_counter + 1):
                with for_(*from_array(frequency_variable, if_frequencies)):
                    update_frequency("sensor", frequency_variable)
                    measure(
                        "readout",
                        "sensor",
                        None,
                        dual_demod.full("cos", "out1", "sin", "out2", i_result),
                        dual_demod.full("minus_sin", "out1", "cos", "out2", q_result),
                    )
                    wait(wait_cycles, "sensor")
                    save(i_result, i_stream)
                    save(q_result, q_stream)

            with stream_processing():
                i_stream.buffer(number_of_frequencies).save_all("i_all")
                q_stream.buffer(number_of_frequencies).save_all("q_all")

        return sweep_program

    def _build_gapless_QUA_program(
        self,
        if_frequency_hz: int,
        number_of_samples: int,
    ):
        chunk_size = min(number_of_samples, 1_000_000)
        with program() as gapless_program:
            sample_counter = declare(int)
            i_result = declare(fixed)
            q_result = declare(fixed)
            i_stream = declare_stream()
            q_stream = declare_stream()

            # Set IF frequency ONCE before the loop
            update_frequency("sensor", if_frequency_hz)

            # Gapless acquisition loop — NO wait(), NO reset_phase()
            # NCO runs freely to preserve phase history
            with for_(sample_counter, 0, sample_counter < number_of_samples, sample_counter + 1):
                measure(
                    "readout",
                    "sensor",
                    None,
                    dual_demod.full("cos", "out1", "sin", "out2", i_result),
                    dual_demod.full("minus_sin", "out1", "cos", "out2", q_result),
                )
                save(i_result, i_stream)
                save(q_result, q_stream)

            with stream_processing():
                i_stream.buffer(chunk_size).save_all("i_raw")
                q_stream.buffer(chunk_size).save_all("q_raw")

        return gapless_program

    def _build_raw_adc_burst_QUA_program(
        self,
        if_frequency_hz: int,
    ):
        with program() as burst_program:
            adc_stream = declare_stream(adc_trace=True)
            update_frequency("sensor", if_frequency_hz)
            measure("burst_readout", "sensor", adc_stream)

            with stream_processing():
                adc_stream.input1().save("adc_input_1")
                adc_stream.input2().save("adc_input_2")

        return burst_program
