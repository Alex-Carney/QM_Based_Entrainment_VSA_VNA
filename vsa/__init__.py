# VSA module — OPX+-based Vector Signal Analyzer for passive RF sensing.
#
# Listen-only architecture: no DAC output, only ADC capture and demodulation.
# Used for sensing self-emitting sources like YIG oscillators.
#
# SignalCoreLO is NOT exported here because it requires the sc5511a
# hardware driver. Import it directly: from vna.signalcore import SignalCoreLO

from vsa.config import build_vsa_config
from vsa.results import (
    CompositePhaseNoiseResult,
    EmissionSweepResult,
    GaplessTrackingResult,
    RawADCBurstResult,
    WindowType,
)
from vsa.vsa import EmissionSweepSettings, VectorSignalAnalyzer

__all__ = [
    "VectorSignalAnalyzer",
    "EmissionSweepSettings",
    "EmissionSweepResult",
    "GaplessTrackingResult",
    "RawADCBurstResult",
    "CompositePhaseNoiseResult",
    "WindowType",
    "build_vsa_config",
]
