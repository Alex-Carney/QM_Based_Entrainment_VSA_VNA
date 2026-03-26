from __future__ import annotations

from typing import Protocol


# Hardware backend interface for the spectrum analyzer dashboard.
# All methods are BLOCKING — called via asyncio.run_in_executor().
class IHardwareBackend(Protocol):

    # Initialize hardware. config keys: lo_serial, lo_power_dbm,
    # qm_host, burst_duration_ns (default 10_000_000).
    def connect(self, config: dict) -> None: ...

    def disconnect(self) -> None: ...

    # Returns {"hardware_connected": bool}. Does NOT include "state".
    def get_status(self) -> dict: ...

    # Capture spectrum via raw ADC burst + FFT.
    # settings keys: center_frequency_hz, span_frequency_hz, rbw_hz,
    #   vbw_averages, rbw_shape (default "hann")
    # Returns: {frequency_hz: np.ndarray, power_dbm: np.ndarray,
    #           num_points: int, elapsed_seconds: float}
    def capture_spectrum(self, settings: dict) -> dict: ...
