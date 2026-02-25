from __future__ import annotations

from typing import Protocol, runtime_checkable


# Interface for any local oscillator source.
# Any object implementing these three methods can be used as the LO
# for the VectorNetworkAnalyzer. The VNA will never call close() or
# manage the lifecycle of the LO.
@runtime_checkable
class ILocalOscillator(Protocol):
    def set_frequency(self, frequency_hz: float) -> None: ...
    def set_power(self, power_dbm: float) -> None: ...
    def set_output(self, enabled: bool) -> None: ...
