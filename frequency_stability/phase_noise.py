from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum

import numpy as np
from scipy.optimize import curve_fit, differential_evolution, minimize
from scipy.signal import welch


# Power-law exponent labels for phase noise L(f) fitting.
# The integer value is the exponent in the denominator: b / f^|value|.
# Pass a set of these to fit_phase_noise_model() to select which terms to fit.
class PhaseNoiseSlope(IntEnum):
    F0 = 0    # b_0:   white phase noise (flat floor)
    F1 = 1    # b_{-1}: flicker phase noise (1/f)
    F2 = 2    # b_{-2}: white frequency noise (1/f^2)
    F3 = 3    # b_{-3}: flicker frequency noise (1/f^3)
    F4 = 4    # b_{-4}: frequency random walk (1/f^4)


# Default: fit all 5 terms
ALL_SLOPES = frozenset(PhaseNoiseSlope)


# Detrend unwrapped phase by removing a polynomial fit.
#
# degree=1 (linear, default): removes mean frequency offset. Use for short
# captures where oscillator drift is negligible.
#
# degree=2 (quadratic): also removes linear frequency drift (frequency
# changing over time). Use for long captures (> 1 second) where the
# oscillator drifts significantly.
#
# degree > 2: NEVER. Higher-order polynomial detrending suppresses real
# low-frequency phase noise. The detrending polynomial "eats" the very
# signal you're trying to measure (Rubiola, Chapter 5).
#
# Takes already-unwrapped phase in radians.
# Use extract_phase_residuals() for the full I/Q → residuals pipeline.
def detrend_phase(
    phase_radians: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> np.ndarray:
    assert detrend_degree in (1, 2), (
        f"detrend_degree={detrend_degree} — must be 1 (linear) or 2 (quadratic). "
        f"Higher orders suppress real low-frequency phase noise."
    )

    time_axis_seconds = np.arange(len(phase_radians)) / sample_rate_hz
    polynomial_coefficients = np.polyfit(time_axis_seconds, phase_radians, detrend_degree)
    polynomial_fit = np.polyval(polynomial_coefficients, time_axis_seconds)
    phase_residuals_radians = phase_radians - polynomial_fit

    return phase_residuals_radians


# Extract detrended phase residuals from raw I/Q data in one call.
#
# Pipeline: arctan2(Q, I) → unwrap → polynomial detrend.
#
# This is the primary entry point for analysis scripts that need phase
# residuals for BOTH PSD and OADEV computation. Call this once, then pass
# the result to compute_phase_noise_psd() or compute_oadev().
def extract_phase_residuals(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> np.ndarray:
    phase_radians = np.unwrap(np.arctan2(q_data, i_data))
    phase_residuals_radians = detrend_phase(phase_radians, sample_rate_hz, detrend_degree)
    return phase_residuals_radians


# Compute single-sideband phase noise L(f) in dBc/Hz from I/Q time series.
#
# Full pipeline: arctan2 → unwrap → detrend → Welch PSD → L(f).
# Calls extract_phase_residuals() internally.
#
# L(f) = 10 * log10( S_phi(f) / 2 )  per IEEE definition, where S_phi is
# the one-sided PSD of phase fluctuations in rad^2/Hz. The factor of 2
# converts from double-sideband to single-sideband.
#
# The DC bin (f=0) is excluded to avoid log10(0).
def compute_phase_noise_psd(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int = 8192,
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    phase_residuals = extract_phase_residuals(
        i_data, q_data, sample_rate_hz, detrend_degree
    )

    # One-sided PSD of phase residuals (rad^2/Hz)
    offset_frequency_hz, psd_phase_rad_squared = welch(
        phase_residuals,
        fs=sample_rate_hz,
        nperseg=welch_nperseg,
        return_onesided=True,
    )

    # Skip DC bin to avoid log10(0)
    valid_bins = offset_frequency_hz > 0
    offset_frequency_hz = offset_frequency_hz[valid_bins]
    psd_phase_rad_squared = psd_phase_rad_squared[valid_bins]

    # Convert to L(f) in dBc/Hz: IEEE definition is S_phi(f) / 2
    phase_noise_dbc_per_hz = 10.0 * np.log10(psd_phase_rad_squared / 2.0)

    return offset_frequency_hz, phase_noise_dbc_per_hz


# Rubiola / IEEE 1139 power-law coefficients for phase noise L(f).
#
# The model is:  L(f) = 10*log10( b_0 + b_{-1}/f + b_{-2}/f^2 + b_{-3}/f^3 + b_{-4}/f^4 )
#
# IMPORTANT: These b values represent L(f) directly, NOT S_phi(f).
# The factor of 2 between L(f) and S_phi is absorbed into the coefficients.
# To recover S_phi coefficients, multiply each b by 2.
@dataclass
class PhaseNoiseModelCoefficients:

    # b_0: white phase noise (flat floor). Units: 1/Hz (linear, not dB)
    white_phase: float

    # b_{-1}: flicker phase noise (-10 dB/dec slope). Units: dimensionless
    flicker_phase: float

    # b_{-2}: white frequency noise (-20 dB/dec slope). Units: Hz
    white_frequency: float

    # b_{-3}: flicker frequency noise (-30 dB/dec slope, Leeson region). Units: Hz^2
    flicker_frequency: float

    # b_{-4}: frequency random walk (-40 dB/dec slope). Units: Hz^3
    frequency_random_walk: float


# Evaluate the 5-term phase noise model at given offset frequencies.
# Returns L(f) in dBc/Hz.
def evaluate_phase_noise_model(
    offset_frequency_hz: np.ndarray,
    coefficients: PhaseNoiseModelCoefficients,
) -> np.ndarray:
    linear_power = (
        coefficients.white_phase
        + coefficients.flicker_phase / offset_frequency_hz
        + coefficients.white_frequency / offset_frequency_hz ** 2
        + coefficients.flicker_frequency / offset_frequency_hz ** 3
        + coefficients.frequency_random_walk / offset_frequency_hz ** 4
    )
    return 10.0 * np.log10(linear_power)


# Evaluate a single component of the phase noise model.
# Returns L(f) in dBc/Hz for just that one term.
def _evaluate_single_component(
    offset_frequency_hz: np.ndarray,
    coefficient_value: float,
    exponent: int,
) -> np.ndarray:
    return 10.0 * np.log10(coefficient_value / offset_frequency_hz ** (-exponent))


# Average linearly-spaced Welch PSD bins into log-spaced groups.
#
# Welch produces linearly-spaced bins, so high-offset decades have orders of
# magnitude more points than close-in decades. Log-binning averages them into
# uniform-density groups (points_per_decade per decade), giving every decade
# equal representation. This is what commercial phase noise analyzers do
# internally, and it's the PSD equivalent of allantools' taus="decade".
#
# Averaging within each bin also reduces variance on the noisy high-frequency
# floor, producing cleaner data for fitting and plotting.
#
# Returns (binned_frequency_hz, binned_phase_noise_dbc_per_hz).
def log_bin_psd(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    points_per_decade: int = 20,
) -> tuple[np.ndarray, np.ndarray]:
    # Build log-spaced bin edges spanning the data range
    log_min = np.log10(offset_frequency_hz[0])
    log_max = np.log10(offset_frequency_hz[-1])
    number_of_decades = log_max - log_min
    number_of_bins = max(1, int(number_of_decades * points_per_decade))
    bin_edges = np.logspace(log_min, log_max, number_of_bins + 1)

    # Average L(f) values within each bin (in LINEAR power, then convert back)
    # Averaging in linear power is correct; averaging in dB would bias the result.
    linear_power = 10.0 ** (phase_noise_dbc_per_hz / 10.0)

    binned_frequency = np.zeros(number_of_bins)
    binned_linear_power = np.zeros(number_of_bins)
    valid_bins = np.zeros(number_of_bins, dtype=bool)

    for bin_index in range(number_of_bins):
        bin_mask = (
            (offset_frequency_hz >= bin_edges[bin_index])
            & (offset_frequency_hz < bin_edges[bin_index + 1])
        )
        if np.any(bin_mask):
            # Geometric mean for frequency, arithmetic mean for linear power
            binned_frequency[bin_index] = np.sqrt(
                bin_edges[bin_index] * bin_edges[bin_index + 1]
            )
            binned_linear_power[bin_index] = np.mean(linear_power[bin_mask])
            valid_bins[bin_index] = True

    binned_frequency = binned_frequency[valid_bins]
    binned_phase_noise = 10.0 * np.log10(binned_linear_power[valid_bins])

    return binned_frequency, binned_phase_noise


# Fit the 5-term power-law model to measured L(f) data.
#
# Log-bins the PSD first (like allantools' taus="decade") so every decade
# has equal weight in the fit. Without this, the millions of high-offset
# Welch bins dominate the cost function and the close-in slopes are ignored.
#
# Fits in LINEAR power space using relative (fractional) residuals so that
# every decade contributes equally regardless of dynamic range. The cost
# function is sum((model/measured - 1)^2), which normalizes a 3 dB error
# at -120 dBc to the same weight as a 3 dB error at -30 dBc.
#
# Parameters are log10(b) internally to keep coefficients positive.
# Uses differential_evolution for global search.
#
# Takes generic (f, L(f)) arrays — works with any single-tier or composite PSD.
def fit_phase_noise_model(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    points_per_decade: int = 20,
    fit_slopes: frozenset[PhaseNoiseSlope] = ALL_SLOPES,
    fit_min_frequency_hz: float = 1e3,
    fit_max_frequency_hz: float = 1e6,
) -> PhaseNoiseModelCoefficients:
    # Log-bin first so all decades are weighted equally
    binned_frequency, binned_lf = log_bin_psd(
        offset_frequency_hz, phase_noise_dbc_per_hz, points_per_decade
    )

    # Exclude drift (low end) and aliasing artifacts (high end) from the fit.
    # The model is still evaluated over the full frequency range for plotting.
    fit_mask = (binned_frequency >= fit_min_frequency_hz) & (binned_frequency <= fit_max_frequency_hz)
    binned_frequency = binned_frequency[fit_mask]
    binned_lf = binned_lf[fit_mask]

    # Convert measured data to linear power for fitting
    measured_linear = 10.0 ** (binned_lf / 10.0)

    # Parameter order: [b_0, b_{-1}, b_{-2}, b_{-3}, b_{-4}]
    # Excluded slopes get pinned to -40 (effectively zero in linear)
    _PINNED = -40.0
    _SLOPE_ORDER = [
        PhaseNoiseSlope.F0,
        PhaseNoiseSlope.F1,
        PhaseNoiseSlope.F2,
        PhaseNoiseSlope.F3,
        PhaseNoiseSlope.F4,
    ]
    _EXPONENTS = [0, 1, 2, 3, 4]

    log_bounds = [
        (-40, 10) if slope in fit_slopes else (_PINNED, _PINNED)
        for slope in _SLOPE_ORDER
    ]

    # Linear model: L_linear(f) = b0 + b1/f + b2/f^2 + b3/f^3 + b4/f^4
    def linear_model(frequency, log_b0, log_b1, log_b2, log_b3, log_b4):
        return (
            10.0 ** log_b0
            + 10.0 ** log_b1 / frequency
            + 10.0 ** log_b2 / frequency ** 2
            + 10.0 ** log_b3 / frequency ** 3
            + 10.0 ** log_b4 / frequency ** 4
        )

    # Cost function: relative (fractional) error in linear power.
    # sum((model/measured - 1)^2) gives equal weight across dynamic range.
    def relative_residual_sum(parameters):
        model = linear_model(binned_frequency, *parameters)
        return np.sum(((model - measured_linear) / measured_linear) ** 2)

    # Per-slope initial guess: estimate each coefficient from the part of the
    # spectrum where that slope dominates. b_n ≈ L(f) * f^n at the right f.
    initial_guess = []
    for i, slope in enumerate(_SLOPE_ORDER):
        if slope not in fit_slopes:
            initial_guess.append(_PINNED)
            continue
        exponent = _EXPONENTS[i]
        if exponent == 0:
            estimate = np.median(measured_linear[-10:])
        else:
            # Steeper slopes dominate at lower frequencies
            fraction = min(1.0, exponent / 4.0)
            index = int((1.0 - fraction) * (len(binned_frequency) - 1))
            index = max(0, min(index, len(binned_frequency) - 1))
            estimate = measured_linear[index] * binned_frequency[index] ** exponent
        initial_guess.append(np.log10(max(estimate, 1e-40)))

    global_result = differential_evolution(
        relative_residual_sum,
        bounds=log_bounds,
        seed=42,
        maxiter=10000,
        tol=1e-14,
        x0=initial_guess,
        popsize=30,
        mutation=(0.5, 1.5),
        recombination=0.9,
        polish=False,
    )

    # Polish with L-BFGS-B — it handles equal bounds (pinned params) gracefully
    polished = minimize(
        relative_residual_sum,
        x0=global_result.x,
        method="L-BFGS-B",
        bounds=log_bounds,
        options={"maxiter": 50000, "ftol": 1e-15},
    )
    optimized_parameters = polished.x if polished.success else global_result.x

    # Convert log-coefficients back to linear
    linear_coefficients = 10.0 ** np.array(optimized_parameters)

    return PhaseNoiseModelCoefficients(
        white_phase=linear_coefficients[0],
        flicker_phase=linear_coefficients[1],
        white_frequency=linear_coefficients[2],
        flicker_frequency=linear_coefficients[3],
        frequency_random_walk=linear_coefficients[4],
    )


# Find the intersection frequencies between adjacent noise regions.
# Returns a dict of corner name → frequency in Hz (or None if not found).
#
# Per Leeson's model:
#   f_L (Leeson freq) = resonator half-bandwidth = where 1/f² meets flat floor
#   f_c (flicker corner) = amplifier 1/f corner = where 1/f³ meets 1/f²
def compute_phase_noise_corner_frequencies(
    coefficients: PhaseNoiseModelCoefficients,
) -> dict[str, float | None]:
    corners = {}

    # Leeson frequency: where white freq noise (1/f²) meets white phase floor (flat)
    # This is the resonator half-bandwidth f_0 / (2*Q_L).
    # b_{-2}/f² = b_0  →  f_L = sqrt(b_{-2} / b_0)
    if coefficients.white_frequency > 0 and coefficients.white_phase > 0:
        corners["leeson_frequency_hz"] = np.sqrt(
            coefficients.white_frequency / coefficients.white_phase
        )
    else:
        corners["leeson_frequency_hz"] = None

    # Flicker corner: where flicker freq noise (1/f³) meets white freq noise (1/f²)
    # This is the amplifier's 1/f flicker corner, as seen through the resonator.
    # b_{-3}/f³ = b_{-2}/f²  →  f_c = b_{-3} / b_{-2}
    if coefficients.flicker_frequency > 0 and coefficients.white_frequency > 0:
        corners["flicker_corner_hz"] = (
            coefficients.flicker_frequency / coefficients.white_frequency
        )
    else:
        corners["flicker_corner_hz"] = None

    # Flicker phase corner: where flicker phase noise (1/f) meets white phase floor
    # b_{-1}/f = b_0  →  f = b_{-1} / b_0
    if coefficients.flicker_phase > 0 and coefficients.white_phase > 0:
        corners["flicker_phase_corner_hz"] = (
            coefficients.flicker_phase / coefficients.white_phase
        )
    else:
        corners["flicker_phase_corner_hz"] = None

    # Random walk corner: where freq random walk (1/f⁴) meets flicker freq (1/f³)
    # b_{-4}/f⁴ = b_{-3}/f³  →  f = b_{-4} / b_{-3}
    if coefficients.frequency_random_walk > 0 and coefficients.flicker_frequency > 0:
        corners["random_walk_corner_hz"] = (
            coefficients.frequency_random_walk / coefficients.flicker_frequency
        )
    else:
        corners["random_walk_corner_hz"] = None

    return corners


# Phase noise model evaluated in dBc/Hz for fitting.
# Parameters are log10 of the linear b coefficients (enforces positivity).
# x-axis is log10(f).
def _log_phase_noise_model(
    log_frequency: np.ndarray,
    log_b0: float,
    log_b_neg1: float,
    log_b_neg2: float,
    log_b_neg3: float,
    log_b_neg4: float,
) -> np.ndarray:
    frequency = 10.0 ** log_frequency
    b0 = 10.0 ** log_b0
    b_neg1 = 10.0 ** log_b_neg1
    b_neg2 = 10.0 ** log_b_neg2
    b_neg3 = 10.0 ** log_b_neg3
    b_neg4 = 10.0 ** log_b_neg4

    linear_power = (
        b0
        + b_neg1 / frequency
        + b_neg2 / frequency ** 2
        + b_neg3 / frequency ** 3
        + b_neg4 / frequency ** 4
    )
    return 10.0 * np.log10(linear_power)


# ═══════════════════════════════════════════════════════════════════════
# Covariance-aware fitting via curve_fit polish on top of DE global search
# ═══════════════════════════════════════════════════════════════════════

# A unified fit result that carries BOTH the DE (global search) point
# estimate and the curve_fit (local polish) point estimate, plus the
# log10-space covariance matrix from curve_fit.
#
# The DE coefficients remain the "source of truth" for the point estimate.
# The curve_fit coefficients are provided for SANITY CHECKING — the user
# can verify that the local polish converged to the same solution as DE
# before trusting curve_fit's covariance matrix for uncertainty propagation.
#
# log10_covariance is the parameter covariance matrix in the fit's
# log10(b) parameterization, indexed in the order given by free_slopes.
# If curve_fit fails or returns non-finite covariance, both
# curve_fit_coefficients and log10_covariance will be None.
@dataclass
class PhaseNoiseFitResult:
    # DE (global) fit — primary point estimate
    de_coefficients: PhaseNoiseModelCoefficients

    # curve_fit (LM polish starting from DE) — for sanity checking DE
    # and for extracting the covariance matrix. None if curve_fit failed.
    curve_fit_coefficients: PhaseNoiseModelCoefficients | None = None

    # log10-space parameter covariance matrix from curve_fit.
    # Shape: (len(free_slopes), len(free_slopes)).
    # None if curve_fit failed or returned non-finite values.
    log10_covariance: np.ndarray | None = None

    # Slopes that were free parameters in the fit, in the order their
    # corresponding rows/cols appear in log10_covariance.
    free_slopes: tuple[PhaseNoiseSlope, ...] = field(default_factory=tuple)

    # Diagnostic message if curve_fit failed, otherwise empty string.
    curve_fit_status: str = "ok"

    # Raw sum of squared relative residuals at the optimum:
    #     Σ ((measured - model) / measured)^2
    # This is the cost function value the optimizer minimized. Combined with
    # n_data_points and n_free_parameters, you can compute reduced chi² to
    # diagnose whether curve_fit's uncertainties reflect measurement noise
    # or model misspecification.
    raw_relative_cost: float = 0.0

    # Number of log-binned data points used in the fit (after frequency masking).
    n_data_points: int = 0

    # Number of free parameters (== len(free_slopes)).
    n_free_parameters: int = 0


# Build a curve_fit-compatible model function that takes only the free
# parameters (log10 of each b coefficient). Pinned slopes are excluded
# from the function signature entirely, so curve_fit's pcov has the
# reduced dimensionality (len(free_slopes) x len(free_slopes)).
def _make_linear_power_model_for_free_slopes(
    free_slopes: tuple[PhaseNoiseSlope, ...],
):
    free_exponents = tuple(int(s) for s in free_slopes)

    def model(frequency: np.ndarray, *log_parameters: float) -> np.ndarray:
        total = np.zeros_like(frequency, dtype=float)
        for exponent, log_b in zip(free_exponents, log_parameters):
            linear_b = 10.0 ** log_b
            if exponent == 0:
                total = total + linear_b
            else:
                total = total + linear_b / frequency ** exponent
        return total

    return model


# Run the DE global search first, then polish with scipy's curve_fit to
# extract a proper Jacobian-based covariance matrix. curve_fit internally
# minimizes  Σ ((measured - model) / sigma)^2  — passing sigma=measured
# gives exactly the relative-residual cost function used by the DE fit,
# so the two optimizers are solving the same problem. The DE result is
# the source of truth; curve_fit is there for covariance and for sanity
# checking that the local quadratic basin agrees with the global result.
def fit_phase_noise_model_with_covariance(
    offset_frequency_hz: np.ndarray,
    phase_noise_dbc_per_hz: np.ndarray,
    points_per_decade: int = 20,
    fit_slopes: frozenset[PhaseNoiseSlope] = ALL_SLOPES,
    fit_min_frequency_hz: float = 1e3,
    fit_max_frequency_hz: float = 1e6,
) -> PhaseNoiseFitResult:
    # Step 1: DE global search — reuse the existing function verbatim.
    de_coefficients = fit_phase_noise_model(
        offset_frequency_hz,
        phase_noise_dbc_per_hz,
        points_per_decade=points_per_decade,
        fit_slopes=fit_slopes,
        fit_min_frequency_hz=fit_min_frequency_hz,
        fit_max_frequency_hz=fit_max_frequency_hz,
    )

    # Step 2: Reconstruct the same log-binned, frequency-masked dataset
    # that DE saw, so curve_fit is solving the exact same optimization.
    binned_frequency, binned_lf = log_bin_psd(
        offset_frequency_hz, phase_noise_dbc_per_hz, points_per_decade,
    )
    fit_mask = (
        (binned_frequency >= fit_min_frequency_hz)
        & (binned_frequency <= fit_max_frequency_hz)
    )
    binned_frequency = binned_frequency[fit_mask]
    binned_lf = binned_lf[fit_mask]
    measured_linear = 10.0 ** (binned_lf / 10.0)

    # Step 3: Build a restricted model over just the free slopes, and
    # extract the matching DE log10(b) values as the initial guess.
    slope_to_coefficient = {
        PhaseNoiseSlope.F0: de_coefficients.white_phase,
        PhaseNoiseSlope.F1: de_coefficients.flicker_phase,
        PhaseNoiseSlope.F2: de_coefficients.white_frequency,
        PhaseNoiseSlope.F3: de_coefficients.flicker_frequency,
        PhaseNoiseSlope.F4: de_coefficients.frequency_random_walk,
    }

    # Order free_slopes deterministically (F0, F1, F2, F3, F4) so the
    # returned covariance matrix has a predictable index layout.
    _SLOPE_ORDER = (
        PhaseNoiseSlope.F0,
        PhaseNoiseSlope.F1,
        PhaseNoiseSlope.F2,
        PhaseNoiseSlope.F3,
        PhaseNoiseSlope.F4,
    )
    free_slopes = tuple(s for s in _SLOPE_ORDER if s in fit_slopes)

    if len(free_slopes) == 0:
        # No free parameters — nothing for curve_fit to do.
        return PhaseNoiseFitResult(
            de_coefficients=de_coefficients,
            free_slopes=(),
            curve_fit_status="no free slopes",
            n_data_points=int(len(binned_frequency)),
            n_free_parameters=0,
        )

    model_function = _make_linear_power_model_for_free_slopes(free_slopes)
    initial_guess = [
        float(np.log10(max(slope_to_coefficient[s], 1e-40)))
        for s in free_slopes
    ]
    lower_bounds = [-40.0] * len(free_slopes)
    upper_bounds = [10.0] * len(free_slopes)

    # Step 4: curve_fit with sigma=measured_linear → relative-residual LS.
    try:
        polished_parameters, log10_covariance = curve_fit(
            model_function,
            binned_frequency,
            measured_linear,
            p0=initial_guess,
            sigma=measured_linear,
            absolute_sigma=False,
            bounds=(lower_bounds, upper_bounds),
            maxfev=50_000,
        )
    except (RuntimeError, ValueError) as exception:
        return PhaseNoiseFitResult(
            de_coefficients=de_coefficients,
            free_slopes=free_slopes,
            curve_fit_status=f"failed: {exception}",
            n_data_points=int(len(binned_frequency)),
            n_free_parameters=len(free_slopes),
        )

    # Step 5: Guard against the "couldn't estimate covariance" situation —
    # curve_fit writes inf/nan into pcov when the Jacobian is rank-deficient
    # (e.g., converged instantly from a perfect initial guess, or a free
    # parameter ran into a bound). In that case we keep the curve_fit point
    # estimate but mark the covariance as unavailable.
    covariance_is_usable = (
        log10_covariance is not None
        and np.all(np.isfinite(log10_covariance))
    )

    # Evaluate the raw cost (unscaled Σ of squared relative residuals) at
    # the curve_fit optimum so callers can compute reduced chi-squared.
    model_at_optimum = model_function(binned_frequency, *polished_parameters)
    raw_residuals = (measured_linear - model_at_optimum) / measured_linear
    raw_relative_cost = float(np.sum(raw_residuals ** 2))

    # Build a PhaseNoiseModelCoefficients reflecting the curve_fit solution.
    curve_fit_linear = {
        PhaseNoiseSlope.F0: de_coefficients.white_phase,
        PhaseNoiseSlope.F1: de_coefficients.flicker_phase,
        PhaseNoiseSlope.F2: de_coefficients.white_frequency,
        PhaseNoiseSlope.F3: de_coefficients.flicker_frequency,
        PhaseNoiseSlope.F4: de_coefficients.frequency_random_walk,
    }
    for slope, log_b in zip(free_slopes, polished_parameters):
        curve_fit_linear[slope] = float(10.0 ** log_b)

    curve_fit_coefficients = PhaseNoiseModelCoefficients(
        white_phase=curve_fit_linear[PhaseNoiseSlope.F0],
        flicker_phase=curve_fit_linear[PhaseNoiseSlope.F1],
        white_frequency=curve_fit_linear[PhaseNoiseSlope.F2],
        flicker_frequency=curve_fit_linear[PhaseNoiseSlope.F3],
        frequency_random_walk=curve_fit_linear[PhaseNoiseSlope.F4],
    )

    return PhaseNoiseFitResult(
        de_coefficients=de_coefficients,
        curve_fit_coefficients=curve_fit_coefficients,
        log10_covariance=log10_covariance if covariance_is_usable else None,
        free_slopes=free_slopes,
        curve_fit_status="ok" if covariance_is_usable else "covariance not finite",
        raw_relative_cost=raw_relative_cost,
        n_data_points=int(len(binned_frequency)),
        n_free_parameters=len(free_slopes),
    )


# Propagate the fit's log10-space covariance to a 1-sigma confidence
# interval on the flicker corner f_c = b_{-3} / b_{-2}.
#
# Working in log10 space:
#   log10(f_c) = log10(b_{-3}) - log10(b_{-2})
#   Var(log10 f_c) = Var(log10 b_{-3}) + Var(log10 b_{-2})
#                    - 2 * Cov(log10 b_{-3}, log10 b_{-2})
#
# The covariance term is critical: b_{-2} and b_{-3} are strongly
# anti-correlated in the fit because they share the Leeson-region decade,
# so treating them as independent dramatically over-estimates the f_c
# uncertainty.
#
# Returns (f_c_hz, sigma_log10_f_c). Either value can be None if:
#   - b_{-2} or b_{-3} is missing from the free slopes, or
#   - the covariance matrix is unavailable (curve_fit failed), or
#   - the fit produced a non-positive b_{-2} or b_{-3}.
#
# To convert sigma_log10_f_c into a multiplicative 1-sigma band:
#   f_c * 10**(+sigma)   and   f_c * 10**(-sigma)
def compute_flicker_corner_with_uncertainty(
    fit_result: PhaseNoiseFitResult,
) -> tuple[float | None, float | None]:
    de_coefficients = fit_result.de_coefficients
    if (
        de_coefficients.flicker_frequency <= 0
        or de_coefficients.white_frequency <= 0
    ):
        return (None, None)

    f_c = de_coefficients.flicker_frequency / de_coefficients.white_frequency

    if fit_result.log10_covariance is None:
        return (f_c, None)

    free_slopes_list = list(fit_result.free_slopes)
    if (
        PhaseNoiseSlope.F2 not in free_slopes_list
        or PhaseNoiseSlope.F3 not in free_slopes_list
    ):
        return (f_c, None)

    index_b_neg_2 = free_slopes_list.index(PhaseNoiseSlope.F2)
    index_b_neg_3 = free_slopes_list.index(PhaseNoiseSlope.F3)

    covariance_matrix = fit_result.log10_covariance
    variance_log10_fc = (
        covariance_matrix[index_b_neg_3, index_b_neg_3]
        + covariance_matrix[index_b_neg_2, index_b_neg_2]
        - 2.0 * covariance_matrix[index_b_neg_2, index_b_neg_3]
    )

    # Floating-point: variance should be non-negative but can tip slightly
    # negative due to numerical noise if the covariance is nearly singular.
    sigma_log10_fc = float(np.sqrt(max(variance_log10_fc, 0.0)))

    return (float(f_c), sigma_log10_fc)
