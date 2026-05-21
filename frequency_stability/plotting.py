from __future__ import annotations

import matplotlib.pyplot as plt
import numpy as np

from frequency_stability.noise_model import (
    NoiseModelCoefficients,
    evaluate_allan_deviation_model,
)
from frequency_stability.phase_noise import (
    ALL_SLOPES,
    PhaseNoiseModelCoefficients,
    PhaseNoiseSlope,
    compute_phase_noise_corner_frequencies,
    evaluate_phase_noise_model,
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


# Plot phase noise L(f) with power-law component lines overlaid.
# Shows measured data prominently, with individual noise component asymptotes
# as thin dashed lines and vertical markers at corner frequencies.
# No "total fit" curve — just the data and the component lines.
def plot_phase_noise_with_fit(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    coefficients: PhaseNoiseModelCoefficients,
    title: str | None = None,
    y_min_dbc: float | None = None,
    fit_slopes: frozenset[PhaseNoiseSlope] = ALL_SLOPES,
) -> None:
    figure, axes = plt.subplots(figsize=(11, 7))

    # Measured data — thick and prominent (no legend entry)
    axes.semilogx(
        offset_frequency_hz, phase_noise_dbc_per_hz,
        color="blue", linewidth=2, alpha=0.9,
    )

    # Smooth frequency axis for component lines
    frequency_fit = np.logspace(
        np.log10(offset_frequency_hz[0]),
        np.log10(offset_frequency_hz[-1]),
        500,
    )

    # Individual component asymptotes — thin dashed lines
    # Labels use PHASE NOISE slope notation (what you see on the L(f) plot)
    # Each entry: (label, coefficient_value, exponent, color, PhaseNoiseSlope)
    component_definitions = [
        (r"$b_0$: White PM (flat)", coefficients.white_phase, 0, "#2ca02c", PhaseNoiseSlope.F0),
        (r"$b_{-1}$: Flicker PM ($f^{-1}$)", coefficients.flicker_phase, -1, "#ff7f0e", PhaseNoiseSlope.F1),
        (r"$b_{-2}$: $f^{-2}$ PM", coefficients.white_frequency, -2, "#9467bd", PhaseNoiseSlope.F2),
        (r"$b_{-3}$: $f^{-3}$ PM", coefficients.flicker_frequency, -3, "#d62728", PhaseNoiseSlope.F3),
        (r"$b_{-4}$: $f^{-4}$ PM (RW FM)", coefficients.frequency_random_walk, -4, "#17becf", PhaseNoiseSlope.F4),
    ]

    data_min = np.min(phase_noise_dbc_per_hz)
    data_max = np.max(phase_noise_dbc_per_hz)
    plot_range = data_max - data_min

    for label, coefficient_value, exponent, color, slope in component_definitions:
        # Was this slope excluded from the fit entirely?
        if slope not in fit_slopes:
            axes.plot([], [], linestyle="--", linewidth=1, color=color,
                      alpha=0.4, label=label + "  [EXCLUDED]")
            continue

        if exponent == 0:
            component_lf = np.full_like(frequency_fit, 10.0 * np.log10(coefficient_value))
        else:
            component_lf = 10.0 * np.log10(coefficient_value / frequency_fit ** (-exponent))

        # Included in fit but value too small to show — solver couldn't find it
        if np.max(component_lf) > data_min - 20:
            axes.semilogx(
                frequency_fit, component_lf,
                linestyle="--", linewidth=1, color=color,
                alpha=0.7, label=label,
            )
        else:
            axes.plot([], [], linestyle="--", linewidth=1, color=color,
                      alpha=0.4, label=label + "  [NOT FIT]")

    # Total model curve — thin so it doesn't overpower the measured data (no legend entry)
    total_model_dbc = evaluate_phase_noise_model(frequency_fit, coefficients)
    axes.semilogx(
        frequency_fit, total_model_dbc,
        color="black", linewidth=1.2, alpha=0.5,
    )

    # Corner frequencies — vertical dashed lines with labels
    corners = compute_phase_noise_corner_frequencies(coefficients)

    corner_labels = {
        "leeson_frequency_hz": (r"$f_L$ (Leeson)", "#9467bd"),
        "flicker_corner_hz": (r"$f_c$ (flicker)", "#d62728"),
        "flicker_phase_corner_hz": (r"$f_{1/f}$ (flicker phase)", "#ff7f0e"),
        "random_walk_corner_hz": (r"$f_{RW}$ (random walk)", "#17becf"),
    }

    for corner_key, (corner_label, corner_color) in corner_labels.items():
        corner_freq = corners.get(corner_key)
        if corner_freq is not None:
            if offset_frequency_hz[0] <= corner_freq <= offset_frequency_hz[-1]:
                axes.axvline(
                    corner_freq, color=corner_color,
                    linestyle=":", linewidth=1.5, alpha=0.7,
                )
                axes.annotate(
                    f"{corner_label}\n{corner_freq:.0f} Hz",
                    xy=(corner_freq, data_max - plot_range * 0.05),
                    fontsize=7, ha="center", color=corner_color,
                )

    # Coefficients text box — phase noise b-coefficients
    coeff_text = (
        f"$b_0$ (flat)      = {coefficients.white_phase:.2e}\n"
        f"$b_{{-1}}$ ($f^{{-1}}$)  = {coefficients.flicker_phase:.2e}\n"
        f"$b_{{-2}}$ ($f^{{-2}}$)  = {coefficients.white_frequency:.2e}\n"
        f"$b_{{-3}}$ ($f^{{-3}}$)  = {coefficients.flicker_frequency:.2e}\n"
        f"$b_{{-4}}$ ($f^{{-4}}$)  = {coefficients.frequency_random_walk:.2e}"
    )
    axes.text(
        0.02, 0.02, coeff_text, transform=axes.transAxes,
        fontsize=8, verticalalignment="bottom", fontfamily="monospace",
        bbox=dict(boxstyle="round,pad=0.3", facecolor="white", alpha=0.8),
    )

    axes.set_title(title or r"Phase Noise $\mathcal{L}(f)$ — Power-Law Fit", fontsize=16)
    axes.set_xlabel("Frequency Offset from Carrier (Hz)", fontsize=14)
    axes.set_ylabel(r"$\mathcal{L}(f)$ (dBc/Hz)", fontsize=14)
    axes.tick_params(labelsize=12)
    if y_min_dbc is not None:
        axes.set_ylim(bottom=y_min_dbc)
    axes.grid(True, which="both", ls="--", alpha=0.4)
    axes.legend(fontsize=9, loc="center left")

    plt.tight_layout()
    plt.show(block=False)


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


# Publication-quality 2x2 panel showing PM and AM noise side by side.
# Each subplot overlays both tiers: solid blue (slow), dashed red (fast).
# Y-axes are independent (PM and AM live on different absolute scales).
# X-axes are shared within columns via sharex="col".
def plot_pm_am_panel(
    # PM PSD — per-tier arrays
    pm_slow_frequency_hz: np.ndarray,
    pm_slow_dbc_per_hz: np.ndarray,
    pm_fast_frequency_hz: np.ndarray,
    pm_fast_dbc_per_hz: np.ndarray,
    # AM PSD — per-tier arrays
    am_slow_frequency_hz: np.ndarray,
    am_slow_dbc_per_hz: np.ndarray,
    am_fast_frequency_hz: np.ndarray,
    am_fast_dbc_per_hz: np.ndarray,
    # PM Allan — per-tier deviation arrays
    pm_slow_taus: np.ndarray,
    pm_slow_adev: np.ndarray,
    pm_fast_taus: np.ndarray,
    pm_fast_adev: np.ndarray,
    # AM Allan — per-tier deviation arrays
    am_slow_taus: np.ndarray,
    am_slow_adev: np.ndarray,
    am_fast_taus: np.ndarray,
    am_fast_adev: np.ndarray,
    title: str | None = None,
) -> None:
    figure, axes = plt.subplots(2, 2, figsize=(16, 10), sharex="col")
    figure.suptitle(title or "PM / AM Noise Analysis", fontsize=12)

    # Top Left: PM Allan Deviation (points, not lines)
    axes[0, 0].loglog(pm_slow_taus, pm_slow_adev, color="blue",
                       marker="o", markersize=5, linestyle="none", label="Slow tier")
    axes[0, 0].loglog(pm_fast_taus, pm_fast_adev, color="red",
                       marker="s", markersize=4, linestyle="none", label="Fast tier")
    axes[0, 0].set_title(r"PM Allan Deviation $\sigma_y(\tau)$", fontsize=14)
    axes[0, 0].set_ylabel("Allan Deviation", fontsize=14)
    axes[0, 0].legend(fontsize=10)
    axes[0, 0].grid(True, which="both", ls="--", alpha=0.4)
    axes[0, 0].tick_params(labelsize=12)

    # Top Right: PM PSD L(f)
    axes[0, 1].semilogx(pm_slow_frequency_hz, pm_slow_dbc_per_hz,
                         color="blue", linewidth=1.5, label="Slow tier")
    axes[0, 1].semilogx(pm_fast_frequency_hz, pm_fast_dbc_per_hz,
                         color="red", linewidth=1.5, linestyle="--", label="Fast tier")
    axes[0, 1].set_title(r"Phase Noise $\mathcal{L}(f)$", fontsize=14)
    axes[0, 1].set_ylabel("dBc/Hz", fontsize=14)
    axes[0, 1].legend(fontsize=10)
    axes[0, 1].grid(True, which="both", ls="--", alpha=0.4)
    axes[0, 1].tick_params(labelsize=12)

    # Bottom Left: AM Allan Deviation (points, not lines)
    axes[1, 0].loglog(am_slow_taus, am_slow_adev, color="blue",
                       marker="o", markersize=5, linestyle="none", label="Slow tier")
    axes[1, 0].loglog(am_fast_taus, am_fast_adev, color="red",
                       marker="s", markersize=4, linestyle="none", label="Fast tier")
    axes[1, 0].set_title(r"AM Allan Deviation $\sigma_\alpha(\tau)$", fontsize=14)
    axes[1, 0].set_xlabel(r"Observation Time $\tau$ (s)", fontsize=14)
    axes[1, 0].set_ylabel("Allan Deviation", fontsize=14)
    axes[1, 0].legend(fontsize=10)
    axes[1, 0].grid(True, which="both", ls="--", alpha=0.4)
    axes[1, 0].tick_params(labelsize=12)

    # Bottom Right: AM PSD M(f)
    axes[1, 1].semilogx(am_slow_frequency_hz, am_slow_dbc_per_hz,
                         color="blue", linewidth=1.5, label="Slow tier")
    axes[1, 1].semilogx(am_fast_frequency_hz, am_fast_dbc_per_hz,
                         color="red", linewidth=1.5, linestyle="--", label="Fast tier")
    axes[1, 1].set_title(r"AM Noise $\mathscr{M}(f)$", fontsize=14)
    axes[1, 1].set_xlabel("Frequency Offset (Hz)", fontsize=14)
    axes[1, 1].set_ylabel("dBc/Hz", fontsize=14)
    axes[1, 1].legend(fontsize=10)
    axes[1, 1].grid(True, which="both", ls="--", alpha=0.4)
    axes[1, 1].tick_params(labelsize=12)

    plt.tight_layout()
    plt.subplots_adjust(top=0.93)
    plt.show()
