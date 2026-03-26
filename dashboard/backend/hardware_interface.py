from __future__ import annotations

from typing import Protocol


# Hardware backend interface. The WebSocket server talks to this,
# not directly to QM or any specific hardware. Swap implementations
# to change hardware (QM OPX+ today, AMD RFSoC4x2 tomorrow).
#
# All methods are BLOCKING (hardware I/O). The server calls them
# via asyncio.run_in_executor().
class IHardwareBackend(Protocol):

    # Initialize hardware: create LO, open QM connection, build config.
    # config keys: lo_serial, lo_power_dbm, qm_host, readout_length_ns,
    # window_type.
    def connect(self, config: dict) -> None: ...

    # Turn off LO, close QM connection, release resources.
    def disconnect(self) -> None: ...

    # Run a single emission sweep. settings keys: center_frequency_hz,
    # span_frequency_hz, frequency_step_hz, number_of_averages.
    # Returns dict with: frequency_hz (numpy), power_dbm (numpy),
    # phase_radians (numpy), elapsed_seconds (float).
    # Numpy arrays are fine — orjson serializes them natively with
    # OPT_SERIALIZE_NUMPY.
    def run_emission_sweep(self, settings: dict) -> dict: ...

    # Returns current hardware status.
    # Must include: {"hardware_connected": bool}
    # May include backend-specific fields (lo_locked, qm_health, etc.)
    # Does NOT include "state" — that's the server's responsibility.
    def get_status(self) -> dict: ...
