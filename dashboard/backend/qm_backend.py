from __future__ import annotations

import time

import numpy as np
from qm import QuantumMachinesManager
from scipy.signal import welch

from vna.signalcore import SignalCoreLO
from vsa import VectorSignalAnalyzer, build_vsa_config


# ENBW lookup for supported window functions
_ENBW = {
    "hann": 1.50,
    "blackman": 1.73,
    "flattop": 3.77,
}

# OPX IF range limits
_IF_MIN_HZ = 20e6
_IF_MAX_HZ = 100e6
_IF_CENTER_HZ = 50e6
_USABLE_IF_BANDWIDTH_HZ = _IF_MAX_HZ - _IF_MIN_HZ  # 80 MHz
_ADC_SAMPLE_RATE_HZ = 1e9


# QM OPX+ implementation of IHardwareBackend.
# Captures raw ADC bursts at 1 GSPS, computes Welch PSD, converts to dBm.
# Supports multi-chunk LO stepping for spans > IF bandwidth.
# All methods are blocking — called via run_in_executor().
class QMBackend:

    def __init__(self):
        self._local_oscillator = None
        self._quantum_machines_manager = None
        self._quantum_machine = None
        self._vector_signal_analyzer = None
        self._config = None
        self._connected = False
        self._burst_duration_ns = 10_000_000  # default 10 ms

    def connect(self, config: dict) -> None:
        lo_serial = config.get("lo_serial", "10002F1B")
        lo_power_dbm = config.get("lo_power_dbm", 21.0)
        qm_host = config.get("qm_host", "192.168.88.10")
        self._burst_duration_ns = config.get("burst_duration_ns", 10_000_000)

        # Initialize LO
        self._local_oscillator = SignalCoreLO(lo_serial)
        self._local_oscillator.set_power(lo_power_dbm)
        self._local_oscillator.set_output(True)

        # Build VSA config with burst readout length
        self._config = build_vsa_config(
            burst_readout_length_ns=self._burst_duration_ns,
        )
        self._quantum_machines_manager = QuantumMachinesManager(host=qm_host)
        self._quantum_machine = self._quantum_machines_manager.open_qm(
            self._config
        )
        self._vector_signal_analyzer = VectorSignalAnalyzer(
            self._quantum_machine, self._local_oscillator, self._config
        )
        self._connected = True
        print(f"QMBackend connected: LO={lo_serial}, QM={qm_host}, "
              f"burst={self._burst_duration_ns / 1e6:.0f} ms")

    def disconnect(self) -> None:
        if self._local_oscillator:
            self._local_oscillator.set_output(False)
            self._local_oscillator.close()
            self._local_oscillator = None
        self._quantum_machines_manager = None
        self._quantum_machine = None
        self._vector_signal_analyzer = None
        self._config = None
        self._connected = False
        print("QMBackend disconnected")

    def get_status(self) -> dict:
        return {"hardware_connected": self._connected}

    def capture_spectrum(self, settings: dict) -> dict:
        if not self._connected:
            raise RuntimeError("Not connected")

        center_frequency_hz = settings["center_frequency_hz"]
        span_frequency_hz = settings["span_frequency_hz"]
        rbw_hz = settings.get("rbw_hz", 1000)
        vbw_averages = settings.get("vbw_averages", 1)
        rbw_shape = settings.get("rbw_shape", "hann")

        nperseg = int(_ADC_SAMPLE_RATE_HZ / rbw_hz)
        max_samples = int(self._burst_duration_ns)  # 1 GSPS = 1 sample/ns
        if nperseg > max_samples:
            raise ValueError(
                f"RBW {rbw_hz} Hz requires nperseg={nperseg} but burst is "
                f"only {max_samples} samples. Increase burst_duration_ns in "
                f"connect config or use a larger RBW."
            )
        enbw = _ENBW.get(rbw_shape, 1.50)
        rbw_noise_hz = (_ADC_SAMPLE_RATE_HZ / nperseg) * enbw

        start_time = time.time()

        # Compute chunk plan
        chunks = self._compute_chunk_plan(center_frequency_hz, span_frequency_hz)

        all_frequencies = []
        all_power_dbm = []

        for chunk_lo_hz, chunk_if_center_hz in chunks:
            # Set LO for this chunk
            self._local_oscillator.set_frequency(chunk_lo_hz)
            time.sleep(0.001)  # LO settling

            # Accumulate VBW averages
            psd_accumulator = None
            for _ in range(vbw_averages):
                raw_result = self._vector_signal_analyzer.capture_raw_adc_burst(
                    if_frequency_hz=_IF_CENTER_HZ
                )
                raw_adc = raw_result.adc_input_1

                frequency_axis, psd_v2_per_hz = welch(
                    raw_adc,
                    fs=_ADC_SAMPLE_RATE_HZ,
                    nperseg=nperseg,
                    window=rbw_shape,
                    detrend="constant",
                    return_onesided=True,
                )

                if psd_accumulator is None:
                    psd_accumulator = psd_v2_per_hz
                else:
                    psd_accumulator += psd_v2_per_hz

            psd_averaged = psd_accumulator / vbw_averages

            # Convert to dBm: V^2/Hz -> watts in noise BW -> dBm
            # Floor at 1e-30 to prevent log10(0) -> -inf
            psd_floored = np.maximum(psd_averaged, 1e-30)
            power_dbm = 10.0 * np.log10(
                psd_floored * rbw_noise_hz / 50.0
            ) + 30.0

            # Convert IF frequencies to absolute RF
            absolute_frequency_hz = frequency_axis + chunk_lo_hz

            # Crop chunk to center 80% to avoid edge roll-off (multi-chunk only)
            if len(chunks) > 1:
                chunk_center = chunk_lo_hz + chunk_if_center_hz
                chunk_half_width = (_USABLE_IF_BANDWIDTH_HZ * 0.4)
                crop_mask = (
                    (absolute_frequency_hz >= chunk_center - chunk_half_width)
                    & (absolute_frequency_hz <= chunk_center + chunk_half_width)
                )
                absolute_frequency_hz = absolute_frequency_hz[crop_mask]
                power_dbm = power_dbm[crop_mask]

            all_frequencies.append(absolute_frequency_hz)
            all_power_dbm.append(power_dbm)

        # Concatenate chunks
        frequency_hz = np.concatenate(all_frequencies)
        power_dbm = np.concatenate(all_power_dbm)

        # Final crop to requested span
        span_start = center_frequency_hz - span_frequency_hz / 2
        span_stop = center_frequency_hz + span_frequency_hz / 2
        span_mask = (frequency_hz >= span_start) & (frequency_hz <= span_stop)
        frequency_hz = frequency_hz[span_mask]
        power_dbm = power_dbm[span_mask]

        elapsed_seconds = time.time() - start_time

        return {
            "frequency_hz": frequency_hz,
            "power_dbm": power_dbm,
            "num_points": len(frequency_hz),
            "elapsed_seconds": elapsed_seconds,
        }

    def _compute_chunk_plan(
        self, center_frequency_hz: float, span_frequency_hz: float
    ) -> list[tuple[float, float]]:
        # Returns list of (lo_frequency_hz, if_center_hz) for each chunk.
        # Single chunk if span fits within usable IF bandwidth.
        if span_frequency_hz <= _USABLE_IF_BANDWIDTH_HZ:
            lo_hz = center_frequency_hz - _IF_CENTER_HZ
            return [(lo_hz, _IF_CENTER_HZ)]

        # Multi-chunk: step through span with 20% overlap
        chunk_step = _USABLE_IF_BANDWIDTH_HZ * 0.8
        span_start = center_frequency_hz - span_frequency_hz / 2
        span_stop = center_frequency_hz + span_frequency_hz / 2

        chunks = []
        current_center = span_start + _USABLE_IF_BANDWIDTH_HZ / 2
        while current_center < span_stop:
            lo_hz = current_center - _IF_CENTER_HZ
            chunks.append((lo_hz, _IF_CENTER_HZ))
            current_center += chunk_step

        # Guard: ensure at least one chunk
        if not chunks:
            lo_hz = center_frequency_hz - _IF_CENTER_HZ
            chunks = [(lo_hz, _IF_CENTER_HZ)]

        return chunks
