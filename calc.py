import csv
from math import fsum, isfinite, sqrt

from scipy import stats


def _parse_number(value):
    value = value.strip()
    if not value:
        raise ValueError("empty numeric value")
    # A comma is treated as a decimal mark only when no dot is present.
    if "," in value and "." not in value:
        value = value.replace(",", ".")
    number = float(value)
    if not isfinite(number):
        raise ValueError(f"number must be finite: {value!r}")
    return number


def _read_csv_rows(path):
    """Read headerless numeric CSV rows, choosing a consistent delimiter."""
    parsed_candidates = []
    for delimiter in (";", "\t", ","):
        try:
            with open(path, newline="", encoding="utf-8-sig") as file:
                rows = [
                    row
                    for row in csv.reader(
                        (line for line in file if line.strip()),
                        delimiter=delimiter,
                    )
                    if row
                ]
        except csv.Error as error:
            raise ValueError(f"invalid CSV: {error}") from error
        if not rows:
            continue
        widths = {len(row) for row in rows}
        if len(widths) == 1:
            is_numeric = True
            for row in rows:
                try:
                    for field in row:
                        _parse_number(field)
                except ValueError:
                    is_numeric = False
                    break
            parsed_candidates.append((len(rows[0]), delimiter, rows, is_numeric))

    if not parsed_candidates:
        raise ValueError("CSV rows must have a consistent number of columns")

    # Prefer the delimiter yielding the most columns. Ties favor semicolons,
    # which keeps decimal commas intact in common European-style CSV files.
    valid_candidates = [candidate for candidate in parsed_candidates if candidate[3]]
    candidates = valid_candidates or parsed_candidates
    _, _, rows, _ = max(
        candidates,
        key=lambda candidate: (
            candidate[0],
            candidate[1] == ";",
            candidate[1] == "\t",
        ),
    )
    return rows


def read_numeric_csv(path):
    """Return all numeric CSV rows as lists, without a header row."""
    rows = _read_csv_rows(path)
    numeric_rows = []
    for row_number, row in enumerate(rows, start=1):
        try:
            numeric_rows.append([_parse_number(value) for value in row])
        except ValueError as error:
            raise ValueError(f"invalid value on CSV row {row_number}: {error}") from error
    return numeric_rows


def read_data(path):
    csv_values = []
    for row_number, row in enumerate(_read_csv_rows(path), start=1):
        try:
            csv_values.append(_parse_number(row[0]))
        except ValueError as error:
            raise ValueError(f"invalid value on CSV row {row_number}: {error}") from error
    return csv_values


def mean(xs):
    count = len(xs)
    if not all(isfinite(value) for value in xs):
        return sum(xs) / count
    try:
        return fsum(xs) / count
    except OverflowError:
        pass

    scale = max(abs(value) for value in xs)
    if scale == 0:
        return 0.0
    return scale * (fsum(value / scale for value in xs) / count)


def std(xs):
    avg = mean(xs)
    count = len(xs)
    deviations = [value - avg for value in xs]
    if all(isfinite(value) for value in deviations):
        scale = max(abs(value) for value in deviations)
        if scale == 0:
            return sqrt(0 / (count - 1))

        scaled_deviations = [value / scale for value in deviations]
        correction = fsum(scaled_deviations) / count
        scaled_square_sum = fsum(value ** 2 for value in scaled_deviations)

        # Preserve the original calculation for ordinary data when rounding
        # in the computed mean has no material effect on the variance.
        scaled_std = sqrt(scaled_square_sum / (count - 1))
        if abs(correction) <= 1e-15 * scaled_std:
            try:
                res = sum(value ** 2 for value in deviations)
                if isfinite(res):
                    return sqrt(res / (count - 1))
            except OverflowError:
                pass

        centered_square_sum = fsum(
            (value - correction) ** 2 for value in scaled_deviations
        )
        return scale * sqrt(centered_square_sum / (count - 1))

    # Keep finite differences intact; only use half-scale subtraction where
    # the full difference overflowed.
    half_deviations = [
        deviation / 2 if isfinite(deviation) else value / 2 - avg / 2
        for value, deviation in zip(xs, deviations)
    ]
    scale = max(abs(value) for value in half_deviations)
    if scale == 0:
        return sqrt(0 / (count - 1))
    scaled_deviations = [value / scale for value in half_deviations]
    correction = fsum(scaled_deviations) / count
    centered_square_sum = fsum(
        (value - correction) ** 2 for value in scaled_deviations
    )
    return scale * (2 * sqrt(centered_square_sum / (count - 1)))


def std_of_means(xs):
    return std(xs) / sqrt(len(xs))


def confidence_error(xs, p=0.95):
    df = len(xs) - 1
    return stats.t.isf((1 - p) / 2, df) * std_of_means(xs)


def analyze_series(values, confidence=0.95):
    """Calculate the statistics shared by the command-line and desktop apps."""
    if len(values) < 2:
        raise ValueError("series analysis requires at least two measurements")
    if not isfinite(confidence) or not 0 < confidence < 1:
        raise ValueError("confidence must be strictly between 0 and 1")

    statistics = (
        mean(values),
        std(values),
        std_of_means(values),
        confidence_error(values, confidence),
    )
    if not all(isfinite(value) for value in statistics):
        raise ValueError("series statistics produced a non-finite result")
    return {
        "count": len(values),
        "mean": statistics[0],
        "std": statistics[1],
        "std_of_means": statistics[2],
        "confidence_error": statistics[3],
    }


def fit_linear(x_values, y_values):
    """Calculate an ordinary least-squares line and its fit statistics."""
    if len(x_values) != len(y_values):
        raise ValueError("fit requires matching x and y values")
    if len(x_values) < 2:
        raise ValueError("fit requires at least two data points")
    if len(set(x_values)) < 2:
        raise ValueError("fit requires at least two distinct x values")

    result = stats.linregress(x_values, y_values)
    slope = result.slope
    intercept = result.intercept
    if not isfinite(slope) or not isfinite(intercept):
        raise ValueError("fit produced a non-finite result")
    constant_y = all(value == y_values[0] for value in y_values)
    r_squared = None if constant_y else result.rvalue ** 2
    if r_squared is not None and not isfinite(r_squared):
        raise ValueError("fit produced a non-finite R² value")
    fitted_ends = (
        slope * min(x_values) + intercept,
        slope * max(x_values) + intercept,
    )
    if not all(isfinite(value) for value in fitted_ends):
        raise ValueError("fit line produced non-finite values")

    return {
        "slope": slope,
        "intercept": intercept,
        "r_squared": r_squared,
        "fitted_ends": fitted_ends,
    }
