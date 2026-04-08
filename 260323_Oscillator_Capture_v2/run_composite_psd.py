from frequency_stability import PhaseNoiseSlope
from hardware import (
    BlueHardwareSetpoints,
    HardwareController,
    MeasurementMode,
    PinkHardwareSetpoints,
)

from composite_phase_noise import run_composite_phase_noise

# ══════════════════════════════════════════════════════════════════════
# PICK YOUR MODE HERE — uncomment one line
# ══════════════════════════════════════════════════════════════════════
MODE = MeasurementMode.DRIVE_PINK
# MODE = MeasurementMode.DRIVE_BLUE
# MODE = MeasurementMode.BOTH_FREE_RUNNING

# ══════════════════════════════════════════════════════════════════════
# Per-oscillator nominal center frequencies (Hz)
# Update these to match your oscillators' actual emission frequencies.
# ══════════════════════════════════════════════════════════════════════
PINK_CENTER_HZ = 6.704985e9
BLUE_CENTER_HZ = 6.710585e9  # TODO: update after first measurement

# When MODE == BOTH_FREE_RUNNING, pick which carrier to center the
# measurement on (the combined output has both carriers visible).
BOTH_MODE_CENTER_HZ = PINK_CENTER_HZ

# ══════════════════════════════════════════════════════════════════════
# Hardware setpoints — applied separately from configure()
# (phase shifter + current source only; LDAs are owned by MeasurementMode)
# ══════════════════════════════════════════════════════════════════════
PINK_SETPOINTS = PinkHardwareSetpoints(
    phase_shifter_degrees=310.0,
    magnetic_field_current_amps=-17e-3,
)

BLUE_SETPOINTS = BlueHardwareSetpoints(
    phase_shifter_degrees=221.0,
)

# ══════════════════════════════════════════════════════════════════════
# Phase noise fit slopes — which power-law terms to include
# ══════════════════════════════════════════════════════════════════════
FIT_SLOPES = frozenset({
    PhaseNoiseSlope.F0,   # b_0:   white phase (flat floor)
    # PhaseNoiseSlope.F1, # b_{-1}: flicker phase (1/f)
    PhaseNoiseSlope.F2,   # b_{-2}: white frequency (1/f^2)
    PhaseNoiseSlope.F3,   # b_{-3}: flicker frequency (1/f^3)
    # PhaseNoiseSlope.F4, # b_{-4}: frequency random walk (1/f^4)
})

# ══════════════════════════════════════════════════════════════════════
# Derive center frequency from mode (no more mode.readout_target)
# ══════════════════════════════════════════════════════════════════════
MODE_CENTER_FREQUENCIES = {
    MeasurementMode.DRIVE_PINK: PINK_CENTER_HZ,
    MeasurementMode.DRIVE_BLUE: BLUE_CENTER_HZ,
    MeasurementMode.BOTH_FREE_RUNNING: BOTH_MODE_CENTER_HZ,
}
NOMINAL_CENTER_HZ = MODE_CENTER_FREQUENCIES[MODE]

MODE_LABELS = {
    MeasurementMode.DRIVE_PINK: "Drive Pink",
    MeasurementMode.DRIVE_BLUE: "Drive Blue",
    MeasurementMode.BOTH_FREE_RUNNING: "Both Free-Running",
}

# ══════════════════════════════════════════════════════════════════════
# Configure hardware, then run the analysis
# ══════════════════════════════════════════════════════════════════════
print(f"=== {MODE_LABELS[MODE]} Phase Noise Measurement ===")
print(f"    Center: {NOMINAL_CENTER_HZ / 1e9:.6f} GHz")

controller = HardwareController()
try:
    controller.configure(MODE)
    # Program phase shifter + current source (configure() doesn't touch these)
    controller.apply_pink_setpoints(PINK_SETPOINTS)
    controller.apply_blue_setpoints(BLUE_SETPOINTS)

    run_composite_phase_noise(
        nominal_center_hz=NOMINAL_CENTER_HZ,
        mode_label=MODE_LABELS[MODE],
        fit_slopes=FIT_SLOPES,
    )
finally:
    controller.close()
