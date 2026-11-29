"""Non-destructive residual diagnostics for linear-fit observations."""

from math import isfinite
from statistics import median


def analyze_residuals(observations, fit_result):
    """Return residual diagnostics without changing observations or fit data.

    ``observations`` is an iterable of ``(x, y)`` pairs, or ``(x, y, sigma)``
    triples where sigma is a positive measurement uncertainty. The fit mapping
    may provide ``fitted_values`` in observation order, or ``slope`` and
    ``intercept`` from which fitted values can be calculated.

    The returned ``points`` include observed/fitted values, raw residuals, and
    (when a sigma is supplied) residuals standardized by that known sigma.
    Potential outliers are warnings only: triples use ``abs(residual/sigma) >
    3``; pairs use a robust modified-z score threshold of 3.5 where its scale
    is estimable. No observation is removed or modified.
    """
    try:
        copied_observations = [tuple(row) for row in observations]
    except TypeError as error:
        raise ValueError("observations must be an iterable of x/y pairs or triples") from error
    if not copied_observations:
        raise ValueError("diagnostics require at least one observation")

    parsed = []
    for index, row in enumerate(copied_observations, start=1):
        if len(row) not in (2, 3):
            raise ValueError(f"observation {index} must contain x, y, and optional sigma")
        try:
            x, y = float(row[0]), float(row[1])
            sigma = float(row[2]) if len(row) == 3 else None
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(f"observation {index} must contain finite numbers") from error
        if not isfinite(x) or not isfinite(y):
            raise ValueError(f"observation {index} must contain finite numbers")
        if sigma is not None and (not isfinite(sigma) or sigma <= 0):
            raise ValueError(f"observation {index} sigma must be positive and finite")
        parsed.append((x, y, sigma))

    if "fitted_values" in fit_result:
        try:
            fitted = [float(value) for value in fit_result["fitted_values"]]
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("fit fitted_values must be finite numeric values") from error
        if len(fitted) != len(parsed):
            raise ValueError("fit fitted_values must match the observation count")
    else:
        try:
            slope = float(fit_result["slope"])
            intercept = float(fit_result["intercept"])
            fitted = [slope * x + intercept for x, _, _ in parsed]
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise ValueError("fit result needs fitted_values or finite slope/intercept") from error
    if not all(isfinite(value) for value in fitted):
        raise ValueError("fit values must be finite")

    residuals = [y - value for (_, y, _), value in zip(parsed, fitted)]
    if not all(isfinite(value) for value in residuals):
        raise ValueError("diagnostics produced non-finite residuals")

    standardized = []
    for residual, (_, _, sigma) in zip(residuals, parsed):
        standardized.append(residual / sigma if sigma is not None else None)

    # For un-uncertainty-tagged observations, compute modified z scores using
    # the median absolute deviation. A non-central residual is flagged when
    # the MAD is zero, but is not assigned an artificial numerical score.
    unscaled_indices = [i for i, item in enumerate(parsed) if item[2] is None]
    modified_z = [None] * len(parsed)
    zero_mad_outliers = set()
    if unscaled_indices:
        values = [residuals[i] for i in unscaled_indices]
        center = median(values)
        mad = median([abs(value - center) for value in values])
        scale_reference = max((abs(value) for value in values), default=0.0)
        mad_is_resolvable = mad > 1e-12 * scale_reference
        if mad_is_resolvable and isfinite(mad):
            for i in unscaled_indices:
                modified_z[i] = 0.6744897501960817 * (residuals[i] - center) / mad
        else:
            tolerance = 1e-12 * scale_reference
            zero_mad_outliers = {
                i for i in unscaled_indices
                if abs(residuals[i] - center) > tolerance
            }

    points = []
    warnings = []
    for index, ((x, y, sigma), fitted_value, residual) in enumerate(
        zip(parsed, fitted, residuals), start=1
    ):
        score = standardized[index - 1] if sigma is not None else modified_z[index - 1]
        threshold = 3.0 if sigma is not None else 3.5
        potential_outlier = (
            index - 1 in zero_mad_outliers
            or (score is not None and abs(score) > threshold)
        )
        point = {
            "index": index,
            "x": x,
            "observed": y,
            "fitted": fitted_value,
            "residual": residual,
            "standardized_residual": standardized[index - 1],
            "modified_z_score": modified_z[index - 1],
            "potential_outlier": potential_outlier,
        }
        points.append(point)
        if potential_outlier:
            metric = "residual/sigma" if sigma is not None else "modified z-score"
            warnings.append(
                f"Observation {index} has a potentially unusual {metric}; "
                "review it, but no data were excluded."
            )

    return {
        "points": points,
        "residuals": residuals,
        "warnings": warnings,
        "outlier_policy": "warnings only; observations are never excluded or modified",
    }
