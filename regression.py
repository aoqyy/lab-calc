"""Linear regression helpers for ordinary and known-uncertainty fits.

The weighted fit treats each supplied uncertainty as a known absolute
standard deviation. Its covariance is therefore ``(X.T W X)^-1`` without
residual-variance scaling, and its two-sided parameter intervals use normal
quantiles (not Student-t quantiles).
"""

from math import hypot, isfinite

import numpy as np
from scipy import stats

from calc import fit_linear as _fit_ordinary_linear


def fit_linear(x_values, y_values):
    """Return the existing ordinary least-squares fit result.

    This wrapper deliberately preserves the public result shape and validation
    behavior of :func:`calc.fit_linear`.
    """
    return _fit_ordinary_linear(x_values, y_values)


def _finite_values(values, label):
    try:
        converted = [float(value) for value in values]
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{label} must contain finite numeric values") from error
    if not all(isfinite(value) for value in converted):
        raise ValueError(f"{label} must contain finite numeric values")
    return converted


def fit_weighted_linear(x_values, y_values, y_uncertainties, confidence=0.95):
    """Fit ``y = slope*x + intercept`` by weighted least squares.

    ``x_values``, ``y_values`` and ``y_uncertainties`` must be equal-length
    sequences containing at least two observations and at least two distinct
    x values. Every uncertainty must be positive and finite. The exact
    observation weight is ``1 / sigma_i**2``.

    The covariance uses the stated absolute uncertainties and is not
    multiplied by a residual variance estimate. ``confidence`` must be
    strictly between zero and one; confidence intervals are two-sided Wald
    intervals using the standard-normal quantile. The returned mapping
    contains estimates, covariance, standard errors, intervals, fitted values,
    residuals, weighted R-squared, and method metadata.
    """
    x = _finite_values(x_values, "x_values")
    y = _finite_values(y_values, "y_values")
    sigma = _finite_values(y_uncertainties, "y_uncertainties")

    if len(x) != len(y) or len(x) != len(sigma):
        raise ValueError("fit requires matching x, y, and uncertainty values")
    if len(x) < 2:
        raise ValueError("fit requires at least two data points")
    if len(set(x)) < 2:
        raise ValueError("fit requires at least two distinct x values")
    if any(value <= 0 for value in sigma):
        raise ValueError("every y uncertainty must be positive and finite")
    try:
        confidence = float(confidence)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("confidence must be strictly between 0 and 1") from error
    if not isfinite(confidence) or not 0 < confidence < 1:
        raise ValueError("confidence must be strictly between 0 and 1")

    # A common uncertainty scale keeps the individual relative weights in
    # [0, 1], without changing the weighted solution. The original scale is
    # restored in the covariance below.
    sigma_scale = min(sigma)
    factors = np.asarray([sigma_scale / value for value in sigma], dtype=float)
    x_scale = max(abs(value) for value in x) or 1.0
    x_normalized = np.asarray([value / x_scale for value in x], dtype=float)
    y_array = np.asarray(y, dtype=float)
    factor_array = np.asarray(factors, dtype=float)
    weight_sum = float(np.dot(factor_array, factor_array))
    center = float(np.dot(factor_array * factor_array, x_normalized) / weight_sum)
    spread = float(np.max(np.abs(x_normalized - center)))
    if not isfinite(spread) or spread == 0:
        raise ValueError("fit requires numerically distinct x values")

    q = (x_normalized - center) / spread
    design = np.column_stack((q, np.ones(len(x), dtype=float)))
    whitened_design = design * factor_array[:, None]
    whitened_y = y_array * factor_array
    try:
        parameters, _, rank, _ = np.linalg.lstsq(
            whitened_design, whitened_y, rcond=None
        )
    except (np.linalg.LinAlgError, ValueError, FloatingPointError) as error:
        raise ValueError("weighted fit could not be calculated") from error
    if rank != 2:
        raise ValueError("fit requires a full-rank design matrix")

    gamma, centered_intercept = (float(value) for value in parameters)
    slope = (gamma / spread) / x_scale
    intercept = centered_intercept - (gamma * center) / spread
    if not isfinite(slope) or not isfinite(intercept):
        raise ValueError("weighted fit produced a non-finite result")

    try:
        information_inverse = np.linalg.inv(whitened_design.T @ whitened_design)
        slope_factor = 1.0 / (spread * x_scale)
        intercept_slope_factor = -center / spread
        transform = np.asarray(
            [[slope_factor, 0.0], [intercept_slope_factor, 1.0]], dtype=float
        )
        # Scale the covariance square root before forming its products: sigma
        # squared alone can underflow even when the final covariance does not.
        with np.errstate(over="ignore", under="ignore", invalid="ignore"):
            root = transform @ np.linalg.cholesky(information_inverse)
            scaled_root = root * sigma_scale
    except (np.linalg.LinAlgError, ValueError, FloatingPointError, OverflowError) as error:
        raise ValueError("weighted fit covariance could not be calculated") from error
    if (not np.all(np.isfinite(scaled_root)) or
            np.any((root != 0) & (scaled_root == 0))):
        raise ValueError("weighted fit covariance is not representable")
    slope_error = hypot(*scaled_root[0])
    intercept_error = hypot(*scaled_root[1])
    if not all(isfinite(value) and value > 0
               for value in (slope_error, intercept_error)):
        raise ValueError("weighted fit standard errors are not representable")
    with np.errstate(over="ignore", under="ignore", invalid="ignore"):
        covariance_array = scaled_root @ scaled_root.T
    covariance = tuple(tuple(float(value) for value in row) for row in covariance_array)
    if not all(isfinite(value) for row in covariance for value in row):
        raise ValueError("weighted fit produced a non-finite covariance")
    if covariance[0][0] <= 0 or covariance[1][1] <= 0:
        raise ValueError("weighted fit covariance is not representable")
    # A nonzero correlation may also disappear when the covariance underflows.
    correlation = sum((float(a) / slope_error) * (float(b) / intercept_error)
                      for a, b in zip(scaled_root[0], scaled_root[1]))
    if correlation != 0 and covariance[0][1] == 0:
        raise ValueError("weighted fit covariance is not representable")

    standard_errors = {
        "slope": slope_error,
        "intercept": intercept_error,
    }
    quantile = float(stats.norm.isf((1.0 - confidence) / 2.0))
    if not isfinite(quantile):
        raise ValueError("confidence quantile is not finite")
    confidence_intervals = {
        "slope": (
            slope - quantile * standard_errors["slope"],
            slope + quantile * standard_errors["slope"],
        ),
        "intercept": (
            intercept - quantile * standard_errors["intercept"],
            intercept + quantile * standard_errors["intercept"],
        ),
    }
    if any(low == high for low, high in confidence_intervals.values()):
        raise ValueError("weighted fit confidence intervals are not representable")

    fitted_values = [slope * value + intercept for value in x]
    residuals = [observed - fitted for observed, fitted in zip(y, fitted_values)]
    if not all(isfinite(value) for value in fitted_values + residuals):
        raise ValueError("weighted fit produced non-finite fitted values or residuals")

    # Weighted R-squared uses the weighted mean and sums of squares; as with
    # ordinary R-squared it is undefined for a constant response.
    if all(value == y[0] for value in y):
        r_squared = None
    else:
        y_scale = max(abs(value) for value in y) or 1.0
        scaled_y = np.asarray([value / y_scale for value in y], dtype=float)
        weighted_mean = float(
            np.dot(factor_array * factor_array, scaled_y) / weight_sum
        )
        centered_weighted_y = factor_array * (scaled_y - weighted_mean)
        total = float(np.dot(centered_weighted_y, centered_weighted_y))
        scaled_residuals = np.asarray(
            [value / y_scale for value in residuals], dtype=float
        )
        residual_sum = float(np.dot(factor_array * scaled_residuals,
                                    factor_array * scaled_residuals))
        r_squared = 1.0 - residual_sum / total if total > 0 else None
        if r_squared is not None and not isfinite(r_squared):
            raise ValueError("weighted fit produced a non-finite R-squared value")

    if not all(isfinite(value) for value in standard_errors.values()):
        raise ValueError("weighted fit produced a non-finite standard error")
    if not all(isfinite(value) for interval in confidence_intervals.values()
               for value in interval):
        raise ValueError("weighted fit produced non-finite confidence intervals")

    return {
        "slope": slope,
        "intercept": intercept,
        "covariance": covariance,
        "standard_errors": standard_errors,
        "confidence": confidence,
        "confidence_intervals": confidence_intervals,
        "fitted_values": fitted_values,
        "residuals": residuals,
        "r_squared": r_squared,
        "method": {
            "name": "weighted_least_squares",
            "weights": "1 / y_uncertainties[i]**2",
            "covariance": "(X^T W X)^-1; no residual-variance rescaling",
            "confidence_interval": "two-sided normal quantile",
        },
    }
