from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import curve_fit, differential_evolution
from scipy.stats import chi2


# Rubiola's power-law noise coefficients for fractional frequency stability.
# Values represent the amplitude of each noise type IN VARIANCE (sigma^2).
#
# These are effective/empirical coefficients fitted to OADEV data using the
# standard ADEV variance functional form. The exact OADEV transfer function
# has different numerical prefactors (see spec for details). Do NOT directly
# compare these to S_y(f) power-law coefficients without applying the correct
# OADEV transfer function per IEEE 1139.
#
# The h_{-2} term conflates white phase noise (WPM) and flicker phase noise
# because they produce the same tau^{-1} slope in standard ADEV. Distinguishing
# them requires modified Allan deviation (MDEV), which is not implemented.
@dataclass
class NoiseModelCoefficients:

    # h_{-2}: white phase / flicker phase noise, tau^-2 in variance
    white_phase: float

    # h_{-1}: white frequency noise, tau^-1 in variance
    white_frequency: float

    # h_0: flicker frequency noise, tau^0 in variance
    flicker_frequency: float

    # h_{+1}: frequency random walk, tau^+1 in variance
    frequency_random_walk: float

    # h_{+2}: frequency drift, tau^+2 in variance
    frequency_drift: float


# Evaluate the 5-term Allan deviation model at the given tau values.
#
# sigma_y(tau) = sqrt( h_{-2}*tau^{-2} + h_{-1}*tau^{-1} + h_0 + h_{+1}*tau + h_{+2}*tau^{+2} )
#
# Returns Allan deviation (not variance — takes the square root).
def evaluate_allan_deviation_model(
    taus: np.ndarray,
    coefficients: NoiseModelCoefficients,
) -> np.ndarray:
    variance = (
        coefficients.white_phase * taus ** -2
        + coefficients.white_frequency * taus ** -1
        + coefficients.flicker_frequency
        + coefficients.frequency_random_walk * taus
        + coefficients.frequency_drift * taus ** 2
    )
    return np.sqrt(variance)


# Fit the 5-term power-law model to OADEV data in log-log space.
#
# By fitting log10(sigma) vs log10(tau), every decade of the ADEV curve
# contributes equally to the cost function. This prevents the huge
# short-tau values from dominating the fit.
#
# Uses differential_evolution for global search (avoids local minima
# in the 5-parameter space), polished with curve_fit. Coefficients are
# parameterized as 10^x to enforce positivity.
def fit_noise_model(
    taus: np.ndarray,
    allan_deviation: np.ndarray,
) -> NoiseModelCoefficients:
    log_taus = np.log10(taus)
    log_allan_deviation = np.log10(allan_deviation)

    # Initial guess: median variance, same for all 5 components (no bias)
    median_variance = np.median(allan_deviation) ** 2
    log_median = np.log10(median_variance) if median_variance > 0 else -20.0
    initial_guess = [log_median] * 5

    # Bounds in log-space: coefficients between 10^-50 and 10^+5
    log_bounds = [(-50, 5)] * 5
    curve_fit_bounds = ([-50] * 5, [5] * 5)

    # Global search with differential_evolution
    def log_residual_sum(parameters):
        model = _log_allan_deviation_model(log_taus, *parameters)
        return np.sum((log_allan_deviation - model) ** 2)

    global_result = differential_evolution(
        log_residual_sum,
        bounds=log_bounds,
        seed=42,
        maxiter=5000,
        tol=1e-12,
    )
    refined_guess = global_result.x

    # Polish with curve_fit starting from the global optimum
    try:
        optimized_parameters, _ = curve_fit(
            _log_allan_deviation_model,
            log_taus,
            log_allan_deviation,
            p0=refined_guess,
            bounds=curve_fit_bounds,
            maxfev=50000,
        )
    except RuntimeError:
        print("WARNING: curve_fit polish failed, using differential_evolution result")
        optimized_parameters = refined_guess

    # Convert log-coefficients back to linear variance coefficients
    linear_coefficients = 10.0 ** np.array(optimized_parameters)

    return NoiseModelCoefficients(
        white_phase=linear_coefficients[0],
        white_frequency=linear_coefficients[1],
        flicker_frequency=linear_coefficients[2],
        frequency_random_walk=linear_coefficients[3],
        frequency_drift=linear_coefficients[4],
    )


# Compute chi-squared confidence intervals using Equivalent Degrees of
# Freedom (simplified Greenhall method).
#
# For each tau point, the EDF determines the chi-squared CI width.
# This is a conservative approximation — exact EDF requires knowing the
# dominant noise type at each tau (Greenhall table lookup, not implemented).
#
# sample_counts corresponds to the 4th return value (ns) from
# allantools.oadev() — the number of overlapping pairs at each tau.
def compute_confidence_intervals(
    allan_deviation: np.ndarray,
    sample_counts: np.ndarray,
    taus: np.ndarray,
    confidence: float = 0.68,
) -> tuple[np.ndarray, np.ndarray]:
    alpha_low = (1 - confidence) / 2
    alpha_high = 1 - alpha_low

    ci_lower = np.zeros_like(allan_deviation)
    ci_upper = np.zeros_like(allan_deviation)

    for index in range(len(allan_deviation)):
        count = sample_counts[index]
        averaging_factor = int(round(taus[index] / taus[0]))

        if count < 3:
            # Not enough data for meaningful CI
            ci_lower[index] = allan_deviation[index] * 0.1
            ci_upper[index] = allan_deviation[index] * 10.0
            continue

        # Simplified EDF estimate for OADEV (conservative)
        if averaging_factor == 1:
            equivalent_degrees_of_freedom = count - 1
        else:
            equivalent_degrees_of_freedom = max(
                1,
                (3 * (count - 1) / (2 * averaging_factor))
                * (1 - averaging_factor / (3 * count)),
            )

        # Chi-squared confidence interval on the variance, converted to deviation
        chi2_low = chi2.ppf(alpha_low, equivalent_degrees_of_freedom)
        chi2_high = chi2.ppf(alpha_high, equivalent_degrees_of_freedom)

        ci_lower[index] = allan_deviation[index] * np.sqrt(
            equivalent_degrees_of_freedom / chi2_high
        )
        ci_upper[index] = allan_deviation[index] * np.sqrt(
            equivalent_degrees_of_freedom / chi2_low
        )

    return ci_lower, ci_upper


# Allan deviation model evaluated in log10 space for fitting.
# Internal function used by fit_noise_model().
def _log_allan_deviation_model(
    log_tau: np.ndarray,
    log_white_phase: float,
    log_white_frequency: float,
    log_flicker_frequency: float,
    log_frequency_random_walk: float,
    log_frequency_drift: float,
) -> np.ndarray:
    tau = 10.0 ** log_tau
    white_phase = 10.0 ** log_white_phase
    white_frequency = 10.0 ** log_white_frequency
    flicker_frequency = 10.0 ** log_flicker_frequency
    frequency_random_walk = 10.0 ** log_frequency_random_walk
    frequency_drift = 10.0 ** log_frequency_drift

    variance = (
        white_phase * tau ** -2
        + white_frequency * tau ** -1
        + flicker_frequency
        + frequency_random_walk * tau
        + frequency_drift * tau ** 2
    )
    # log10(sqrt(x)) = 0.5 * log10(x)
    return 0.5 * np.log10(variance)
