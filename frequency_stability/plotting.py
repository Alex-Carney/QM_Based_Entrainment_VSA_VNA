from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np

from frequency_stability.noise_model import (
    NoiseModelCoefficients,
    evaluate_allan_deviation_model,
)


# Plot single-sideband phase noise L(f) vs offset frequency.
# Standard semilog-x plot with dBc/Hz on the y-axis.
def plot_phase_noise(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    title: str | None = None,
) -> None:
    figure, axes = plt.subplots(figsize=(9, 6))

    axes.semilogx(offset_frequency_hz, phase_noise_dbc_per_hz, color="blue", linewidth=1.5)

    axes.set_title(title or r"Single-Sideband Phase Noise $\mathcal{L}(f)$")
    axes.set_xlabel("Frequency Offset from Carrier (Hz)")
    axes.set_ylabel(r"Phase Noise $\mathcal{L}(f)$ (dBc/Hz)")
    axes.grid(True, which="both", ls="--", alpha=0.5)

    plt.tight_layout()
    plt.show()


# Plot Overlapping Allan Deviation with optional noise model overlay
# and chi-squared confidence band.
#
# If coefficients is provided, overlays the fitted model curve and
# individual noise components (WPM, WFM, FFM, RWFM, Drift).
# If ci_lower/ci_upper are provided, draws a filled confidence band.
def plot_oadev(
    taus: np.ndarray,
    allan_deviation: np.ndarray,
    ci_lower: np.ndarray | None = None,
    ci_upper: np.ndarray | None = None,
    coefficients: NoiseModelCoefficients | None = None,
    carrier_frequency_hz: float | None = None,
    title: str | None = None,
) -> None:
    figure, axes = plt.subplots(figsize=(11, 7))

    # Confidence band
    if ci_lower is not None and ci_upper is not None:
        axes.fill_between(
            taus, ci_lower, ci_upper,
            color="steelblue", alpha=0.25,
            label=r"68% $\chi^2$ Confidence Interval",
            zorder=1,
        )

    # OADEV data points
    axes.loglog(
        taus, allan_deviation,
        marker="o", color="blue", linestyle="none",
        label="OADEV Data", zorder=3, markersize=6,
    )

    # Noise model fit overlay
    if coefficients is not None:
        tau_fit = np.logspace(np.log10(taus[0]), np.log10(taus[-1]), 200)
        allan_deviation_fit = evaluate_allan_deviation_model(tau_fit, coefficients)

        axes.loglog(
            tau_fit, allan_deviation_fit,
            color="red", linestyle="-", linewidth=2,
            label="Power-Law Fit", zorder=4,
        )

        # Individual noise components
        component_definitions = [
            (r"WPM ($\tau^{-1}$)", coefficients.white_phase, -2),
            (r"WFM ($\tau^{-1/2}$)", coefficients.white_frequency, -1),
            (r"FFM ($\tau^{0}$)", coefficients.flicker_frequency, 0),
            (r"RWFM ($\tau^{+1/2}$)", coefficients.frequency_random_walk, 1),
            (r"Drift ($\tau^{+1}$)", coefficients.frequency_drift, 2),
        ]
        component_colors = ["#ff7f0e", "#2ca02c", "#9467bd", "#d62728", "#8c564b"]

        minimum_allan_deviation = np.min(allan_deviation)
        for (label, coefficient_value, exponent), color in zip(
            component_definitions, component_colors
        ):
            component_deviation = np.sqrt(coefficient_value * tau_fit ** exponent)
            # Only plot if significant (above 1% of minimum OADEV)
            if np.max(component_deviation) > 0.01 * minimum_allan_deviation:
                axes.loglog(
                    tau_fit, component_deviation,
                    linestyle=":", linewidth=1.2, color=color,
                    alpha=0.7, label=label,
                )

    # Formatting
    if title is not None:
        axes.set_title(title)
    elif carrier_frequency_hz is not None:
        axes.set_title(
            f"Overlapping Allan Deviation (Carrier: {carrier_frequency_hz / 1e9:.3f} GHz)"
        )
    else:
        axes.set_title("Overlapping Allan Deviation")

    axes.set_xlabel(r"Observation Time $\tau$ (s)")
    axes.set_ylabel(r"Fractional Frequency Stability $\sigma_y(\tau)$")
    axes.grid(True, which="both", ls="--", alpha=0.4)
    axes.legend(fontsize=8, loc="upper right")

    plt.tight_layout()
    plt.show()


# Plot AM noise M(f) vs offset frequency.
def plot_amplitude_noise(
    offset_frequency_hz: np.ndarray,
    am_noise_dbc_per_hz: np.ndarray,
    title: str | None = None,
) -> None:
    figure, axes = plt.subplots(figsize=(9, 6))

    axes.semilogx(offset_frequency_hz, am_noise_dbc_per_hz, color="darkorange", linewidth=1.5)

    axes.set_title(title or r"AM Noise $\mathscr{M}(f)$")
    axes.set_xlabel("Frequency Offset from Carrier (Hz)")
    axes.set_ylabel("AM Noise (dBc/Hz)")
    axes.grid(True, which="both", ls="--", alpha=0.5)

    plt.tight_layout()
    plt.show()


# Plot composite (stitched) phase noise with the two tiers in different
# colors and a vertical line at the crossover frequency.
# This is for visual verification that the stitching is correct.
def plot_composite_phase_noise(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    crossover_frequency_hz: float,
    title: str | None = None,
) -> None:
    figure, axes = plt.subplots(figsize=(10, 6))

    # Split into slow tier (below crossover) and fast tier (at/above crossover)
    slow_mask = offset_frequency_hz < crossover_frequency_hz
    fast_mask = offset_frequency_hz >= crossover_frequency_hz

    axes.semilogx(
        offset_frequency_hz[slow_mask], phase_noise_dbc_per_hz[slow_mask],
        color="blue", linewidth=1.5, label="Slow tier (FPGA demod)",
    )
    axes.semilogx(
        offset_frequency_hz[fast_mask], phase_noise_dbc_per_hz[fast_mask],
        color="red", linewidth=1.5, label="Fast tier (raw ADC)",
    )

    # Vertical line at crossover
    axes.axvline(
        crossover_frequency_hz, color="gray", linestyle="--", linewidth=1,
        alpha=0.7, label=f"Crossover ({crossover_frequency_hz:.0f} Hz)",
    )

    axes.set_title(title or r"Composite Phase Noise $\mathcal{L}(f)$")
    axes.set_xlabel("Frequency Offset from Carrier (Hz)")
    axes.set_ylabel(r"Phase Noise $\mathcal{L}(f)$ (dBc/Hz)")
    axes.grid(True, which="both", ls="--", alpha=0.5)
    axes.legend(fontsize=9)

    plt.tight_layout()
    plt.show()
