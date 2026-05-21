import os
import sys

import matplotlib.pyplot as plt
import numpy as np
import scipy.signal as signal

from frequency_stability import (
    PhaseNoiseSlope,
    compute_flicker_corner_with_uncertainty,
    compute_phase_noise_corner_frequencies,
    evaluate_phase_noise_model,
    fit_phase_noise_model_with_covariance,
)

# ══════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════

# Point this at the data directory produced by collect_all_modes.py
DATA_DIR = sys.argv[1] if len(sys.argv) > 1 else None
if DATA_DIR is None:
    print("Usage: python analyze_all_modes.py <data_directory>")
    print("  e.g.: python analyze_all_modes.py data_20260331_143000")
    sys.exit(1)

FIGURES_DIR = os.path.join(DATA_DIR, "figures")
os.makedirs(FIGURES_DIR, exist_ok=True)

# Phase noise fit configuration
FIT_SLOPES = frozenset({
    # PhaseNoiseSlope.F0,
    # PhaseNoiseSlope.F1,
    PhaseNoiseSlope.F2,
    PhaseNoiseSlope.F3,
    # PhaseNoiseSlope.F4,
})

Y_MIN_DBC = -140.0
TARGET_IF_HZ = 50e6
CROSSOVER_FREQUENCY_HZ = 100_000.0

# Fit frequency range — excludes drift at low end and aliasing at high end
FIT_MIN_FREQUENCY_HZ = 1e3
FIT_MAX_FREQUENCY_HZ = 3e6

# Sensitivity calculation: eta(f) = sqrt(2) * f * SSB_linear(f) / (gamma / 2pi)
# Gyromagnetic ratio for NV center in diamond (Hz/T)
GYROMAGNETIC_RATIO_HZ_PER_T = 28.024e9  # gamma / (2 pi) ≈ 28.024 GHz/T

# Plot style — publication-quality, large text, squashed aspect ratio
TITLE_SIZE = 18
AXIS_LABEL_SIZE = 22
TICK_LABEL_SIZE = 18
LEGEND_SIZE = 16
LINE_WIDTH = 2.5
FIT_LINE_WIDTH = 1.5
COMPONENT_LINE_WIDTH = 1.5

MODE_CONFIGS = [
    ("pink_isolated",  "Pink Isolated",  "tab:red"),
    ("blue_isolated",  "Blue Isolated",  "tab:blue"),
    ("pink_coupled",   "Pink Coupled",   "tab:orange"),
    ("blue_coupled",   "Blue Coupled",   "tab:cyan"),
]


# ══════════════════════════════════════════════════════════════════════
# LOAD DATA
# ══════════════════════════════════════════════════════════════════════

def load_csv(filepath: str) -> np.ndarray:
    return np.loadtxt(filepath, delimiter=",", skiprows=1)


def load_mode(data_directory: str, mode_label: str) -> dict:
    prefix = os.path.join(data_directory, mode_label)

    metadata = load_csv(f"{prefix}_metadata.csv")
    peak_frequency_hz = float(metadata.flat[0])

    stitched = load_csv(f"{prefix}_stitched_pm_psd.csv")
    slow_pm = load_csv(f"{prefix}_slow_pm_psd.csv")
    fast_pm = load_csv(f"{prefix}_fast_pm_psd.csv")
    slow_am = load_csv(f"{prefix}_slow_am_psd.csv")
    coarse = load_csv(f"{prefix}_coarse_sweep.csv")

    data = {
        "peak_frequency_hz": peak_frequency_hz,
        "stitched_pm_frequency_hz": stitched[:, 0],
        "stitched_pm_dbc_per_hz": stitched[:, 1],
        "slow_pm_frequency_hz": slow_pm[:, 0],
        "slow_pm_dbc_per_hz": slow_pm[:, 1],
        "fast_pm_frequency_hz": fast_pm[:, 0],
        "fast_pm_dbc_per_hz": fast_pm[:, 1],
        "slow_am_frequency_hz": slow_am[:, 0],
        "slow_am_dbc_per_hz": slow_am[:, 1],
        "coarse_sweep_frequency_hz": coarse[:, 0],
        "coarse_sweep_power_dbm": coarse[:, 1],
    }

    # Load raw ADC if available
    raw_adc_path = f"{prefix}_raw_adc.npz"
    if os.path.exists(raw_adc_path):
        raw = np.load(raw_adc_path)
        data["raw_adc_1"] = raw["adc_input_1"]
        data["raw_adc_sample_rate_hz"] = float(raw["sample_rate_hz"])

    return data


def save_figure(figure, filename: str) -> None:
    filepath = os.path.join(FIGURES_DIR, filename)
    figure.savefig(filepath, dpi=400, bbox_inches="tight")
    plt.close(figure)
    print(f"    Saved {filename}")


def compute_sensitivity(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
) -> np.ndarray:
    # eta(f) = sqrt(2) * f * SSB_linear(f) / (gamma / 2pi)
    # SSB_linear = 10^(L(f) / 10)
    ssb_linear = 10.0 ** (phase_noise_dbc_per_hz / 10.0)
    sensitivity_t_per_rt_hz = (
        np.sqrt(2) * offset_frequency_hz * np.sqrt(ssb_linear) / GYROMAGNETIC_RATIO_HZ_PER_T
    )
    return sensitivity_t_per_rt_hz


def add_sensitivity_subplot(
    axes,
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    color: str = "blue",
    label: str | None = None,
    linewidth: float = LINE_WIDTH,
    alpha: float = 0.9,
) -> None:
    sensitivity = compute_sensitivity(offset_frequency_hz, phase_noise_dbc_per_hz)
    axes.loglog(
        offset_frequency_hz, sensitivity,
        color=color, linewidth=linewidth, alpha=alpha, label=label,
    )


def format_sensitivity_axes(axes) -> None:
    axes.set_xlabel("Frequency Offset from Carrier (Hz)", fontsize=AXIS_LABEL_SIZE)
    axes.set_ylabel(r"$\eta(f)$ (T/$\sqrt{\mathrm{Hz}}$)", fontsize=AXIS_LABEL_SIZE)
    axes.tick_params(labelsize=TICK_LABEL_SIZE)
    axes.grid(True, which="both", ls="--", alpha=0.4)


# ══════════════════════════════════════════════════════════════════════
# PER-MODE ANALYSIS
# ══════════════════════════════════════════════════════════════════════

def analyze_single_mode(
    mode_label: str,
    display_name: str,
    color: str,
    data: dict,
) -> dict:
    peak_ghz = data["peak_frequency_hz"] / 1e9
    print(f"\n  Fitting {display_name} (carrier: {peak_ghz:.6f} GHz)...")

    fit_result = fit_phase_noise_model_with_covariance(
        data["stitched_pm_frequency_hz"],
        data["stitched_pm_dbc_per_hz"],
        fit_slopes=FIT_SLOPES,
        fit_min_frequency_hz=FIT_MIN_FREQUENCY_HZ,
        fit_max_frequency_hz=FIT_MAX_FREQUENCY_HZ,
    )
    coefficients = fit_result.de_coefficients
    corners = compute_phase_noise_corner_frequencies(coefficients)

    # ─── Side-by-side comparison: DE vs curve_fit ───
    # The DE result is the source of truth. curve_fit is present for two
    # reasons: (1) sanity-check that the local polish agrees with the
    # global search before we trust its covariance matrix, and (2) expose
    # the covariance matrix so we can put an uncertainty on f_c.
    print(f"    ─── DE vs curve_fit comparison ───")
    curve_fit_coefficients = fit_result.curve_fit_coefficients
    if curve_fit_coefficients is None:
        print(f"    curve_fit status: {fit_result.curve_fit_status}")
        print(f"    b_0  (DE) = {coefficients.white_phase:.3e}")
        print(f"    b_-2 (DE) = {coefficients.white_frequency:.3e}")
        print(f"    b_-3 (DE) = {coefficients.flicker_frequency:.3e}")
    else:
        def _percent_diff(value_a: float, value_b: float) -> float:
            if value_a == 0:
                return float("inf")
            return 100.0 * (value_b - value_a) / value_a

        print(
            f"    b_0   DE={coefficients.white_phase:.3e}  "
            f"cf={curve_fit_coefficients.white_phase:.3e}  "
            f"Δ={_percent_diff(coefficients.white_phase, curve_fit_coefficients.white_phase):+.3f}%"
        )
        print(
            f"    b_-2  DE={coefficients.white_frequency:.3e}  "
            f"cf={curve_fit_coefficients.white_frequency:.3e}  "
            f"Δ={_percent_diff(coefficients.white_frequency, curve_fit_coefficients.white_frequency):+.3f}%"
        )
        print(
            f"    b_-3  DE={coefficients.flicker_frequency:.3e}  "
            f"cf={curve_fit_coefficients.flicker_frequency:.3e}  "
            f"Δ={_percent_diff(coefficients.flicker_frequency, curve_fit_coefficients.flicker_frequency):+.3f}%"
        )
        print(f"    curve_fit status: {fit_result.curve_fit_status}")

    # f_c with uncertainty (if available)
    flicker_corner_hz, sigma_log10_fc = compute_flicker_corner_with_uncertainty(fit_result)
    if flicker_corner_hz is not None:
        if sigma_log10_fc is not None and sigma_log10_fc > 0:
            multiplicative_factor = 10.0 ** sigma_log10_fc
            print(
                f"    f_c = {flicker_corner_hz:.0f} Hz  "
                f"(1σ: ×{multiplicative_factor:.3f}, "
                f"[{flicker_corner_hz / multiplicative_factor:.0f}, "
                f"{flicker_corner_hz * multiplicative_factor:.0f}] Hz)"
            )

            # ─── Covariance diagnostic ───
            # Break down sigma_log10_fc into its constituent terms so the
            # user can see WHY the uncertainty is what it is. Specifically:
            #   var(log fc) = var(log b-3) + var(log b-2) - 2*cov(log b-2, log b-3)
            # We print each term and the correlation coefficient so it's
            # obvious whether the uncertainty comes from poorly-determined
            # individual params, or from a degenerate correlation structure.
            covariance_matrix = fit_result.log10_covariance
            free_slopes_list = list(fit_result.free_slopes)
            index_b_neg_2 = free_slopes_list.index(PhaseNoiseSlope.F2)
            index_b_neg_3 = free_slopes_list.index(PhaseNoiseSlope.F3)

            var_log_b_neg_2 = float(covariance_matrix[index_b_neg_2, index_b_neg_2])
            var_log_b_neg_3 = float(covariance_matrix[index_b_neg_3, index_b_neg_3])
            cov_b_neg_2_b_neg_3 = float(covariance_matrix[index_b_neg_2, index_b_neg_3])

            sigma_log_b_neg_2 = np.sqrt(max(var_log_b_neg_2, 0.0))
            sigma_log_b_neg_3 = np.sqrt(max(var_log_b_neg_3, 0.0))

            correlation_coefficient = (
                cov_b_neg_2_b_neg_3 / (sigma_log_b_neg_2 * sigma_log_b_neg_3)
                if (sigma_log_b_neg_2 > 0 and sigma_log_b_neg_3 > 0) else float("nan")
            )

            # What would sigma(log fc) be if b_{-2} and b_{-3} were INDEPENDENT?
            # This is the "naive" uncertainty that ignores the covariance term.
            sigma_log_fc_if_independent = np.sqrt(
                max(var_log_b_neg_2 + var_log_b_neg_3, 0.0)
            )

            # Reduced chi² tells us whether the fit residuals look like
            # measurement noise (χ²_red ≈ 1) or model misspecification
            # (χ²_red >> 1). curve_fit auto-scales pcov by this factor when
            # absolute_sigma=False, so if χ²_red is small, the uncertainty
            # reflects a genuinely well-fit model; if large, curve_fit is
            # (correctly) inflating pcov to account for model mismatch.
            degrees_of_freedom = max(
                fit_result.n_data_points - fit_result.n_free_parameters, 1
            )
            reduced_chi_squared = fit_result.raw_relative_cost / degrees_of_freedom
            print(f"    ─── Covariance breakdown ───")
            print(
                f"    raw Σ(rel_resid²) = {fit_result.raw_relative_cost:.4f}  "
                f"over {fit_result.n_data_points} bins, {fit_result.n_free_parameters} params  →  "
                f"χ²_red = {reduced_chi_squared:.4f}"
            )
            print(
                f"    σ(log₁₀ b₋₂) = {sigma_log_b_neg_2:.4f}  "
                f"(×{10**sigma_log_b_neg_2:.3f} linear)"
            )
            print(
                f"    σ(log₁₀ b₋₃) = {sigma_log_b_neg_3:.4f}  "
                f"(×{10**sigma_log_b_neg_3:.3f} linear)"
            )
            print(
                f"    corr(log b₋₂, log b₋₃) = {correlation_coefficient:+.4f}  "
                f"(cov = {cov_b_neg_2_b_neg_3:+.4e})"
            )
            # Ratio of "with covariance" vs "if independent":
            #   >1 → anti-correlation is INFLATING σ(f_c) (covariance hurts)
            #   <1 → positive correlation is SHRINKING σ(f_c) (covariance helps)
            inflation_factor = (
                sigma_log10_fc / max(sigma_log_fc_if_independent, 1e-20)
            )
            print(
                f"    σ(log₁₀ f_c) with covariance = {sigma_log10_fc:.4f}"
            )
            print(
                f"    σ(log₁₀ f_c) if independent  = {sigma_log_fc_if_independent:.4f}"
            )
            print(
                f"    covariance effect on σ(f_c): ×{inflation_factor:.3f}  "
                f"({'inflating' if inflation_factor > 1 else 'shrinking'})"
            )
        else:
            print(f"    f_c = {flicker_corner_hz:.0f} Hz  (no uncertainty available)")

    # Other corner frequencies (DE-only, no uncertainty yet)
    for corner_name, corner_value in corners.items():
        if corner_name == "flicker_corner_hz":
            continue  # already printed above with uncertainty
        if corner_value is not None:
            print(f"    {corner_name}: {corner_value:.0f} Hz")

    # ── Figure 1: Coarse sweep with peak marker ──
    figure, axes = plt.subplots(figsize=(14, 5))
    axes.plot(
        data["coarse_sweep_frequency_hz"] / 1e9,
        data["coarse_sweep_power_dbm"],
        color="navy", linewidth=LINE_WIDTH,
    )
    axes.axvline(
        data["peak_frequency_hz"] / 1e9,
        color="red", ls="--", lw=2, alpha=0.8,
        label=f"Chosen peak: {peak_ghz:.6f} GHz",
    )
    axes.set_title(f"Coarse Sweep — {display_name}", fontsize=TITLE_SIZE)
    axes.set_xlabel("Frequency (GHz)", fontsize=AXIS_LABEL_SIZE)
    axes.set_ylabel("Power (dBm)", fontsize=AXIS_LABEL_SIZE)
    axes.tick_params(labelsize=TICK_LABEL_SIZE)
    axes.grid(True, which="both", ls="--", alpha=0.4)
    axes.legend(fontsize=LEGEND_SIZE, loc="upper right")
    plt.tight_layout()
    save_figure(figure, f"{mode_label}_coarse_sweep.png")

    # ── Figure 2: Raw ADC spectrum with peak marker ──
    if "raw_adc_1" in data:
        raw_adc = data["raw_adc_1"]
        raw_sample_rate = data["raw_adc_sample_rate_hz"]

        f_raw, psd_raw = signal.welch(
            raw_adc,
            fs=raw_sample_rate,
            nperseg=min(8192, len(raw_adc)),
            return_onesided=True,
        )
        valid = f_raw > 0
        f_raw = f_raw[valid]
        psd_raw_db = 10 * np.log10(psd_raw[valid])

        figure, axes = plt.subplots(figsize=(14, 5))
        axes.plot(f_raw / 1e6, psd_raw_db, color="purple", linewidth=LINE_WIDTH)
        axes.axvline(
            TARGET_IF_HZ / 1e6, color="red", ls="--", lw=2, alpha=0.8,
            label=f"Expected IF: {TARGET_IF_HZ / 1e6:.0f} MHz",
        )
        axes.set_title(f"Raw ADC IF Spectrum — {display_name}", fontsize=TITLE_SIZE)
        axes.set_xlabel("Frequency (MHz)", fontsize=AXIS_LABEL_SIZE)
        axes.set_ylabel("PSD (dB)", fontsize=AXIS_LABEL_SIZE)
        axes.tick_params(labelsize=TICK_LABEL_SIZE)
        axes.grid(True, which="both", ls="--", alpha=0.4)
        axes.legend(fontsize=LEGEND_SIZE, loc="upper right")
        plt.tight_layout()
        save_figure(figure, f"{mode_label}_raw_adc_spectrum.png")

    # ── Figure 3: Fitted phase noise (top) + sensitivity (bottom) ──
    figure, (ax_pn, ax_sens) = plt.subplots(
        2, 1, figsize=(14, 8), sharex=True,
        gridspec_kw={"height_ratios": [3, 2]},
    )

    # Top: phase noise
    ax_pn.semilogx(
        data["stitched_pm_frequency_hz"], data["stitched_pm_dbc_per_hz"],
        color=color, linewidth=LINE_WIDTH, alpha=0.9,
    )

    frequency_fit = np.logspace(
        np.log10(data["stitched_pm_frequency_hz"][0]),
        np.log10(data["stitched_pm_frequency_hz"][-1]),
        500,
    )
    total_model_dbc = evaluate_phase_noise_model(frequency_fit, coefficients)
    ax_pn.semilogx(
        frequency_fit, total_model_dbc,
        color="black", linewidth=FIT_LINE_WIDTH, alpha=0.5,
    )

    _SLOPE_MAP = [
        (PhaseNoiseSlope.F0, r"$b_0$ (flat)", coefficients.white_phase, 0, "#2ca02c"),
        (PhaseNoiseSlope.F1, r"$b_{-1}$ ($f^{-1}$)", coefficients.flicker_phase, -1, "#ff7f0e"),
        (PhaseNoiseSlope.F2, r"$b_{-2}$ ($f^{-2}$)", coefficients.white_frequency, -2, "#9467bd"),
        (PhaseNoiseSlope.F3, r"$b_{-3}$ ($f^{-3}$)", coefficients.flicker_frequency, -3, "#d62728"),
        (PhaseNoiseSlope.F4, r"$b_{-4}$ ($f^{-4}$)", coefficients.frequency_random_walk, -4, "#17becf"),
    ]

    data_min = np.min(data["stitched_pm_dbc_per_hz"])
    for slope_enum, label, coefficient_value, exponent, line_color in _SLOPE_MAP:
        if slope_enum not in FIT_SLOPES:
            continue
        if exponent == 0:
            component_lf = np.full_like(frequency_fit, 10.0 * np.log10(coefficient_value))
        else:
            component_lf = 10.0 * np.log10(coefficient_value / frequency_fit ** (-exponent))
        if np.max(component_lf) > data_min - 20:
            ax_pn.semilogx(
                frequency_fit, component_lf,
                linestyle="--", linewidth=COMPONENT_LINE_WIDTH, color=line_color, alpha=0.7, label=label,
            )

    corner_display = {
        "leeson_frequency_hz": (r"$f_L$", "#9467bd"),
        "flicker_corner_hz": (r"$f_c$", "#d62728"),
    }
    for corner_key, (corner_label, corner_color) in corner_display.items():
        corner_freq = corners.get(corner_key)
        if corner_freq is not None:
            freq_range = data["stitched_pm_frequency_hz"]
            if freq_range[0] <= corner_freq <= freq_range[-1]:
                ax_pn.axvline(corner_freq, color=corner_color, ls=":", lw=1.5, alpha=0.7)
                # Evaluate model at corner to place label at the right height
                corner_lf = float(evaluate_phase_noise_model(
                    np.array([corner_freq]), coefficients
                )[0])
                ax_pn.annotate(
                    f"{corner_label} = {corner_freq:.0f} Hz",
                    xy=(corner_freq, corner_lf),
                    xytext=(15, 15), textcoords="offset points",
                    fontsize=LEGEND_SIZE + 1, fontweight="bold",
                    color=corner_color,
                    arrowprops=dict(arrowstyle="->", color=corner_color, lw=1.5),
                )

    ax_pn.set_title(
        f"Phase Noise + Sensitivity — {display_name} ({peak_ghz:.6f} GHz)",
        fontsize=TITLE_SIZE,
    )
    ax_pn.set_ylabel(r"$\mathcal{L}(f)$ (dBc/Hz)", fontsize=AXIS_LABEL_SIZE)
    ax_pn.tick_params(labelsize=TICK_LABEL_SIZE)
    ax_pn.set_ylim(bottom=Y_MIN_DBC)
    ax_pn.grid(True, which="both", ls="--", alpha=0.4)
    ax_pn.legend(fontsize=LEGEND_SIZE, loc="lower left")

    # Bottom: sensitivity
    add_sensitivity_subplot(
        ax_sens,
        data["stitched_pm_frequency_hz"],
        data["stitched_pm_dbc_per_hz"],
        color=color,
    )
    # Also plot sensitivity from the fit curve
    fit_sensitivity = compute_sensitivity(frequency_fit, total_model_dbc)
    ax_sens.loglog(
        frequency_fit, fit_sensitivity,
        color="black", linewidth=FIT_LINE_WIDTH, alpha=0.5,
    )
    format_sensitivity_axes(ax_sens)

    plt.tight_layout()
    save_figure(figure, f"{mode_label}_phase_noise_fit.png")

    # ── Figure 4: Raw slow/fast PM tiers ──
    figure, axes = plt.subplots(figsize=(14, 5))
    axes.semilogx(
        data["slow_pm_frequency_hz"], data["slow_pm_dbc_per_hz"],
        color="blue", linewidth=LINE_WIDTH, label="Slow tier (FPGA demod)",
    )
    axes.semilogx(
        data["fast_pm_frequency_hz"], data["fast_pm_dbc_per_hz"],
        color="red", linewidth=LINE_WIDTH, label="Fast tier (raw ADC)",
    )
    axes.axvline(
        CROSSOVER_FREQUENCY_HZ, color="gray", ls="--", lw=1, alpha=0.7,
        label=f"Crossover ({CROSSOVER_FREQUENCY_HZ / 1e3:.0f} kHz)",
    )
    axes.set_title(f"PM PSD Tiers — {display_name}", fontsize=TITLE_SIZE)
    axes.set_xlabel("Frequency Offset from Carrier (Hz)", fontsize=AXIS_LABEL_SIZE)
    axes.set_ylabel(r"$\mathcal{L}(f)$ (dBc/Hz)", fontsize=AXIS_LABEL_SIZE)
    axes.tick_params(labelsize=TICK_LABEL_SIZE)
    axes.set_ylim(bottom=Y_MIN_DBC)
    axes.grid(True, which="both", ls="--", alpha=0.4)
    axes.legend(fontsize=LEGEND_SIZE, loc="upper right")
    plt.tight_layout()
    save_figure(figure, f"{mode_label}_pm_psd_tiers.png")

    # ── Figure 5: Slow tier AM PSD ──
    figure, axes = plt.subplots(figsize=(14, 5))
    axes.semilogx(
        data["slow_am_frequency_hz"], data["slow_am_dbc_per_hz"],
        color="darkorange", linewidth=LINE_WIDTH,
    )
    axes.set_title(f"AM Noise — {display_name} (slow tier)", fontsize=TITLE_SIZE)
    axes.set_xlabel("Frequency Offset from Carrier (Hz)", fontsize=AXIS_LABEL_SIZE)
    axes.set_ylabel("AM Noise (dBc/Hz)", fontsize=AXIS_LABEL_SIZE)
    axes.tick_params(labelsize=TICK_LABEL_SIZE)
    axes.grid(True, which="both", ls="--", alpha=0.4)
    plt.tight_layout()
    save_figure(figure, f"{mode_label}_am_psd.png")

    return {
        "coefficients": coefficients,
        "corners": corners,
        "fit_result": fit_result,
        "flicker_corner_hz": flicker_corner_hz,
        "flicker_corner_sigma_log10": sigma_log10_fc,
        "peak_frequency_hz": data["peak_frequency_hz"],
        "stitched_pm_frequency_hz": data["stitched_pm_frequency_hz"],
        "stitched_pm_dbc_per_hz": data["stitched_pm_dbc_per_hz"],
    }


# ══════════════════════════════════════════════════════════════════════
# COMPARISON PLOTS
# ══════════════════════════════════════════════════════════════════════

def _plot_multi_mode_phase_noise_and_sensitivity(
    mode_entries: list[tuple[str, str, str, dict]],
    title: str,
    filename: str,
) -> None:
    # 2-row subplot: phase noise on top, sensitivity on bottom, shared x axis
    figure, (ax_pn, ax_sens) = plt.subplots(
        2, 1, figsize=(14, 8), sharex=True,
        gridspec_kw={"height_ratios": [3, 2]},
    )

    for mode_label, display_name, color, result in mode_entries:
        frequency = result["stitched_pm_frequency_hz"]
        measured = result["stitched_pm_dbc_per_hz"]
        coefficients = result["coefficients"]

        # Phase noise: raw (thin) + fit (thick)
        ax_pn.semilogx(frequency, measured, color=color, linewidth=FIT_LINE_WIDTH, alpha=0.4)

        frequency_fit = np.logspace(
            np.log10(frequency[0]), np.log10(frequency[-1]), 500,
        )
        fit_dbc = evaluate_phase_noise_model(frequency_fit, coefficients)
        ax_pn.semilogx(
            frequency_fit, fit_dbc,
            color=color, linewidth=LINE_WIDTH + 1, alpha=0.9, label=display_name,
        )

        # Sensitivity: raw (thin) + fit (thick)
        add_sensitivity_subplot(
            ax_sens, frequency, measured,
            color=color, linewidth=FIT_LINE_WIDTH, alpha=0.4,
        )
        fit_sensitivity = compute_sensitivity(frequency_fit, fit_dbc)
        ax_sens.loglog(
            frequency_fit, fit_sensitivity,
            color=color, linewidth=LINE_WIDTH + 1, alpha=0.9, label=display_name,
        )

    ax_pn.set_title(title, fontsize=TITLE_SIZE)
    ax_pn.set_ylabel(r"$\mathcal{L}(f)$ (dBc/Hz)", fontsize=AXIS_LABEL_SIZE)
    ax_pn.tick_params(labelsize=TICK_LABEL_SIZE)
    ax_pn.set_ylim(bottom=Y_MIN_DBC)
    ax_pn.grid(True, which="both", ls="--", alpha=0.4)
    ax_pn.legend(fontsize=LEGEND_SIZE + 2, loc="lower left")

    format_sensitivity_axes(ax_sens)
    ax_sens.legend(fontsize=LEGEND_SIZE, loc="upper right")

    plt.tight_layout()
    save_figure(figure, filename)


def plot_comparison(
    results_a: tuple[str, str, str, dict],
    results_b: tuple[str, str, str, dict],
    title: str,
    filename: str,
) -> None:
    _plot_multi_mode_phase_noise_and_sensitivity(
        [results_a, results_b], title, filename,
    )


def plot_all_four_overlay(all_results: list[tuple[str, str, str, dict]]) -> None:
    _plot_multi_mode_phase_noise_and_sensitivity(
        all_results,
        "Phase Noise + Sensitivity — All Modes",
        "all_modes_phase_noise_overlay.png",
    )


def plot_combined_phase_noise_grid(all_results: dict) -> None:
    # 1-row x 4-column strip of phase-noise fits, styled like a paper figure:
    #   a  Blue Isolated   b  Pink Isolated   c  Blue Entrained   d  Pink Entrained
    # Shared x and y axes; bold panel letters above each panel; flicker corner
    # averages in a pillbox off to the right.
    required = ["blue_isolated", "pink_isolated", "blue_coupled", "pink_coupled"]
    missing = [m for m in required if m not in all_results]
    if missing:
        print(f"  SKIPPING combined grid — missing: {', '.join(missing)}")
        return

    panel_sequence = [
        ("a", "blue_isolated", "Blue Isolated"),
        ("b", "pink_isolated", "Pink Isolated"),
        ("c", "blue_coupled",  "Blue Entrained"),
        ("d", "pink_coupled",  "Pink Entrained"),
    ]

    # Larger local font sizes — bumps on top of the module-level constants so
    # the other plots in this script are unaffected.
    combined_title_size      = TITLE_SIZE + 6       # 24
    combined_axis_label_size = AXIS_LABEL_SIZE + 4  # 26
    combined_tick_label_size = TICK_LABEL_SIZE + 4  # 22
    combined_legend_size     = LEGEND_SIZE + 6      # 22
    combined_annotation_size = LEGEND_SIZE + 4      # 20
    combined_pillbox_size    = LEGEND_SIZE + 8      # 24
    panel_letter_size        = 44

    figure, axes_array = plt.subplots(
        1, 4, figsize=(26, 6.5),
        sharex=True, sharey=True,
        gridspec_kw={"wspace": 0.08},
    )

    for col_index, (_, mode_label, panel_title) in enumerate(panel_sequence):
        axes = axes_array[col_index]
        _, _, color, result = all_results[mode_label]

        frequency = result["stitched_pm_frequency_hz"]
        measured = result["stitched_pm_dbc_per_hz"]
        coefficients = result["coefficients"]
        corners = result["corners"]

        # Measured phase noise
        axes.semilogx(
            frequency, measured,
            color=color, linewidth=LINE_WIDTH, alpha=0.9,
        )

        # Individual power-law component lines
        frequency_fit = np.logspace(
            np.log10(frequency[0]), np.log10(frequency[-1]), 500,
        )
        slope_map = [
            (PhaseNoiseSlope.F0, r"$b_0$ (flat)",         coefficients.white_phase,            0, "#2ca02c"),
            (PhaseNoiseSlope.F1, r"$b_{-1}$ ($f^{-1}$)",  coefficients.flicker_phase,         -1, "#ff7f0e"),
            (PhaseNoiseSlope.F2, r"$b_{-2}$ ($f^{-2}$)",  coefficients.white_frequency,       -2, "#9467bd"),
            (PhaseNoiseSlope.F3, r"$b_{-3}$ ($f^{-3}$)",  coefficients.flicker_frequency,     -3, "#d62728"),
            (PhaseNoiseSlope.F4, r"$b_{-4}$ ($f^{-4}$)",  coefficients.frequency_random_walk, -4, "#17becf"),
        ]
        data_min = np.min(measured)
        for slope_enum, slope_label, coefficient_value, exponent, line_color in slope_map:
            if slope_enum not in FIT_SLOPES:
                continue
            if exponent == 0:
                component_lf = np.full_like(
                    frequency_fit, 10.0 * np.log10(coefficient_value),
                )
            else:
                component_lf = 10.0 * np.log10(
                    coefficient_value / frequency_fit ** (-exponent)
                )
            if np.max(component_lf) > data_min - 20:
                axes.semilogx(
                    frequency_fit, component_lf,
                    linestyle="--", linewidth=COMPONENT_LINE_WIDTH + 0.5,
                    color=line_color, alpha=0.85,
                    label=f"{slope_label} DE",
                )

        # ── curve_fit component lines overlaid in a DISTINCT style ──
        # These should sit right on top of the DE component lines if
        # curve_fit converged to the same solution. If they diverge, the
        # mismatch is visually obvious — DO NOT trust the covariance
        # matrix from curve_fit until these overlap cleanly.
        curve_fit_coefficients = result["fit_result"].curve_fit_coefficients
        if curve_fit_coefficients is not None:
            curve_fit_slope_map = [
                (PhaseNoiseSlope.F0, r"$b_0$ cf",                 curve_fit_coefficients.white_phase,            0),
                (PhaseNoiseSlope.F1, r"$b_{-1}$ cf",              curve_fit_coefficients.flicker_phase,         -1),
                (PhaseNoiseSlope.F2, r"$b_{-2}$ ($f^{-2}$) cf",   curve_fit_coefficients.white_frequency,       -2),
                (PhaseNoiseSlope.F3, r"$b_{-3}$ ($f^{-3}$) cf",   curve_fit_coefficients.flicker_frequency,     -3),
                (PhaseNoiseSlope.F4, r"$b_{-4}$ cf",              curve_fit_coefficients.frequency_random_walk, -4),
            ]
            for cf_slope, cf_label, cf_value, cf_exponent in curve_fit_slope_map:
                if cf_slope not in FIT_SLOPES:
                    continue
                if cf_exponent == 0:
                    cf_component_lf = np.full_like(
                        frequency_fit, 10.0 * np.log10(cf_value),
                    )
                else:
                    cf_component_lf = 10.0 * np.log10(
                        cf_value / frequency_fit ** (-cf_exponent)
                    )
                if np.max(cf_component_lf) > data_min - 20:
                    axes.semilogx(
                        frequency_fit, cf_component_lf,
                        linestyle=":", linewidth=COMPONENT_LINE_WIDTH + 0.5,
                        color="black", alpha=0.85,
                        label=cf_label,
                    )

        # f_c annotation directly on the plot
        flicker_corner_hz = corners.get("flicker_corner_hz")
        if (flicker_corner_hz is not None
                and frequency[0] <= flicker_corner_hz <= frequency[-1]):
            axes.axvline(
                flicker_corner_hz, color="#d62728", ls=":", lw=1.5, alpha=0.7,
            )
            corner_lf = float(evaluate_phase_noise_model(
                np.array([flicker_corner_hz]), coefficients,
            )[0])
            axes.annotate(
                rf"$f_c$ = {flicker_corner_hz:.0f} Hz",
                xy=(flicker_corner_hz, corner_lf),
                xytext=(15, 15), textcoords="offset points",
                fontsize=combined_annotation_size, fontweight="bold",
                color="#d62728",
                arrowprops=dict(arrowstyle="->", color="#d62728", lw=1.5),
            )

        axes.set_title(panel_title, fontsize=combined_title_size, pad=10)
        axes.set_xlabel("Offset Frequency [Hz]", fontsize=combined_axis_label_size)
        axes.tick_params(labelsize=combined_tick_label_size)
        axes.grid(True, which="both", ls="--", alpha=0.4)
        axes.set_ylim(bottom=Y_MIN_DBC)

        # Y label + legend only on the leftmost panel
        if col_index == 0:
            axes.set_ylabel(
                r"$\mathcal{L}^{1/2}(f)$ (dBc/Hz)",
                fontsize=combined_axis_label_size,
            )
            axes.legend(fontsize=combined_legend_size, loc="lower left")

    # ── Average flicker corners: isolated vs entrained ──
    isolated_flicker_corners = [
        all_results["blue_isolated"][3]["corners"].get("flicker_corner_hz"),
        all_results["pink_isolated"][3]["corners"].get("flicker_corner_hz"),
    ]
    entrained_flicker_corners = [
        all_results["blue_coupled"][3]["corners"].get("flicker_corner_hz"),
        all_results["pink_coupled"][3]["corners"].get("flicker_corner_hz"),
    ]
    isolated_valid = [c for c in isolated_flicker_corners if c is not None]
    entrained_valid = [c for c in entrained_flicker_corners if c is not None]

    isolated_mean_label = (
        f"{np.mean(isolated_valid):.0f} Hz" if isolated_valid else "N/A"
    )
    entrained_mean_label = (
        f"{np.mean(entrained_valid):.0f} Hz" if entrained_valid else "N/A"
    )

    summary_text = (
        r"$\overline{f_c}$ Isolated:"
        + f"\n   {isolated_mean_label}\n\n"
        + r"$\overline{f_c}$ Entrained:"
        + f"\n   {entrained_mean_label}"
    )

    # Reserve the top ~10% of the figure for bold panel letters and the
    # right ~14% for the averages pillbox.
    figure.tight_layout(rect=[0, 0, 0.86, 0.90])

    # ── Bold panel letters placed in figure coords above each axes ──
    # get_position() must run AFTER tight_layout so the bboxes are final.
    for col_index, (panel_letter, _, _) in enumerate(panel_sequence):
        axes_bbox = axes_array[col_index].get_position()
        figure.text(
            axes_bbox.x0, axes_bbox.y1 + 0.07,
            panel_letter,
            fontsize=panel_letter_size, fontweight="bold",
            ha="left", va="bottom",
        )

    # ── Pillbox with flicker-corner averages, vertically centered on the right ──
    figure.text(
        0.87, 0.5, summary_text,
        fontsize=combined_pillbox_size,
        verticalalignment="center",
        horizontalalignment="left",
        bbox=dict(
            boxstyle="round,pad=0.6",
            facecolor="white",
            edgecolor="gray",
            linewidth=1.5,
        ),
    )

    # Custom save to preserve visible margin around the pillbox
    filepath = os.path.join(FIGURES_DIR, "combined_phase_noise_grid.png")
    figure.savefig(filepath, dpi=400, bbox_inches="tight", pad_inches=0.4)
    plt.close(figure)
    print(f"    Saved combined_phase_noise_grid.png")


# ══════════════════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════════════════

print(f"Loading data from: {DATA_DIR}")
print(f"Saving figures to: {FIGURES_DIR}")

# Analyze each mode that has data
all_results = {}

for mode_label, display_name, color in MODE_CONFIGS:
    prefix_check = os.path.join(DATA_DIR, f"{mode_label}_stitched_pm_psd.csv")
    if not os.path.exists(prefix_check):
        print(f"\n  SKIPPING {display_name} — data not found")
        continue

    print(f"\n{'='*60}")
    print(f"  ANALYZING: {display_name}")
    print(f"{'='*60}")

    data = load_mode(DATA_DIR, mode_label)
    result = analyze_single_mode(mode_label, display_name, color, data)
    all_results[mode_label] = (mode_label, display_name, color, result)

# ── Comparison: Pink isolated vs coupled ──
if "pink_isolated" in all_results and "pink_coupled" in all_results:
    print(f"\n{'='*60}")
    print(f"  COMPARISON: Pink Isolated vs Coupled")
    print(f"{'='*60}")
    plot_comparison(
        all_results["pink_isolated"],
        all_results["pink_coupled"],
        title="Pink Oscillator — Isolated vs Coupled",
        filename="comparison_pink_isolated_vs_coupled.png",
    )

# ── Comparison: Blue isolated vs coupled ──
if "blue_isolated" in all_results and "blue_coupled" in all_results:
    print(f"\n{'='*60}")
    print(f"  COMPARISON: Blue Isolated vs Coupled")
    print(f"{'='*60}")
    plot_comparison(
        all_results["blue_isolated"],
        all_results["blue_coupled"],
        title="Blue Oscillator — Isolated vs Coupled",
        filename="comparison_blue_isolated_vs_coupled.png",
    )

# ── All 4 modes overlay ──
if len(all_results) >= 2:
    print(f"\n{'='*60}")
    print(f"  ALL MODES OVERLAY")
    print(f"{'='*60}")
    results_list = [all_results[mc[0]] for mc in MODE_CONFIGS if mc[0] in all_results]
    plot_all_four_overlay(results_list)

# ── Combined 2x2 phase noise grid (isolated vs entrained, blue vs pink) ──
print(f"\n{'='*60}")
print(f"  COMBINED 2x2 PHASE NOISE GRID")
print(f"{'='*60}")
plot_combined_phase_noise_grid(all_results)

print(f"\nDone. All figures saved to: {FIGURES_DIR}")
