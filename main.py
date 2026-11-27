import argparse
import math
import os
import sys

from calc import (
    analyze_series,
    confidence_error,
    fit_linear,
    mean,
    read_data,
    read_numeric_csv,
    std,
    std_of_means,
)


def _confidence(value):
    try:
        confidence = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("confidence must be a number between 0 and 1") from error
    if not math.isfinite(confidence) or not 0 < confidence < 1:
        raise argparse.ArgumentTypeError("confidence must be strictly between 0 and 1")
    return confidence


def _nonnegative_finite(value):
    try:
        number = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("y-error must be a finite non-negative number") from error
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("y-error must be a finite non-negative number")
    return number


def _parser():
    parser = argparse.ArgumentParser(description="Analyze laboratory measurement CSV files.")
    commands = parser.add_subparsers(dest="command")

    series = commands.add_parser("series", help="summarize one measurement column")
    series.add_argument("csv_file", help="headerless CSV input")
    series.add_argument(
        "--confidence",
        type=_confidence,
        default=0.95,
        help="confidence level, strictly between 0 and 1 (default: 0.95)",
    )
    series.add_argument("--report", help="write the text report to this file")

    fit = commands.add_parser("fit", help="fit y = a*x + b to two CSV columns")
    fit.add_argument("csv_file", help="headerless CSV input")
    fit.add_argument("--y-error", type=_nonnegative_finite, help="common non-negative vertical error for all y values")
    fit.add_argument(
        "--plot",
        "--output",
        default="fit.png",
        help="PNG output path (default: fit.png)",
    )
    fit.add_argument("--report", help="write the text report to this file")
    return parser


def _read_exact_columns(path, expected, command):
    rows = read_numeric_csv(path)
    for row_number, row in enumerate(rows, start=1):
        if len(row) != expected:
            raise ValueError(
                f"{command} requires exactly {expected} column(s); "
                f"CSV row {row_number} has {len(row)}"
            )
    return rows


def _same_file_path(first, second):
    first_absolute = os.path.normcase(os.path.abspath(first))
    second_absolute = os.path.normcase(os.path.abspath(second))
    if first_absolute == second_absolute:
        return True

    first_real = os.path.normcase(os.path.realpath(first))
    second_real = os.path.normcase(os.path.realpath(second))
    if first_real == second_real:
        return True

    if os.path.exists(first) and os.path.exists(second):
        try:
            return os.path.samefile(first, second)
        except OSError as error:
            raise ValueError(f"cannot verify whether output path aliases another file: {error}") from error
    return False


def _check_output_paths(input_path, report_path, plot_path=None):
    if report_path and _same_file_path(input_path, report_path):
        raise ValueError("report path must not overwrite the input CSV")
    if plot_path and _same_file_path(input_path, plot_path):
        raise ValueError("plot path must not overwrite the input CSV")
    if report_path and plot_path and _same_file_path(report_path, plot_path):
        raise ValueError("report and plot paths must be different")


def _emit_report(lines, report_path):
    report = "\n".join(lines)
    if report_path:
        with open(report_path, "w", encoding="utf-8", newline="") as file:
            file.write(report + "\n")
    print(report)


def _series(args):
    rows = _read_exact_columns(args.csv_file, 1, "series")
    values = [row[0] for row in rows]
    if len(values) < 2:
        raise ValueError("series analysis requires at least two measurements")
    _check_output_paths(args.csv_file, args.report)
    statistics = analyze_series(values, args.confidence)
    _emit_report(
        [
            f"Count: {statistics['count']}",
            f"Mean: {statistics['mean']:.6g}",
            f"Std: {statistics['std']:.6g}",
            f"Std of means: {statistics['std_of_means']:.6g}",
            f"Confidence ({args.confidence:g}) error: {statistics['confidence_error']:.6g}",
        ],
        args.report,
    )


def _fit(args):
    rows = _read_exact_columns(args.csv_file, 2, "fit")
    x_values = [row[0] for row in rows]
    y_values = [row[1] for row in rows]
    if len(x_values) < 2:
        raise ValueError("fit requires at least two data points")
    if len(set(x_values)) < 2:
        raise ValueError("fit requires at least two distinct x values")
    _check_output_paths(args.csv_file, args.report, args.plot)

    fit = fit_linear(x_values, y_values)
    slope = fit["slope"]
    intercept = fit["intercept"]
    r_squared = fit["r_squared"]
    fitted_ends = fit["fitted_ends"]

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots()
    if args.y_error is None:
        axis.scatter(x_values, y_values, label="data")
    else:
        axis.errorbar(
            x_values,
            y_values,
            yerr=[args.y_error] * len(y_values),
            fmt="o",
            capsize=3,
            label="data",
        )
    axis.plot(
        [min(x_values), max(x_values)],
        fitted_ends,
        label="least-squares fit",
    )
    axis.set_xlabel("x")
    axis.set_ylabel("y")
    axis.legend()
    figure.tight_layout()
    try:
        figure.savefig(args.plot, format="png")
    finally:
        plt.close(figure)

    lines = [
        f"Points: {len(x_values)}",
        f"Slope (a): {slope:.6g}",
        f"Intercept (b): {intercept:.6g}",
        f"Fit: y = {slope:.6g}*x + {intercept:.6g}",
    ]
    if r_squared is None:
        lines.append("R²: undefined (constant y)")
    else:
        lines.append(f"R²: {r_squared:.6g}")
    if args.y_error is not None:
        lines.append(f"Y-error: {args.y_error:.6g} (plot only; fit is unweighted)")
    lines.append(f"Plot: {args.plot}")
    _emit_report(lines, args.report)


def main():
    parser = _parser()
    if len(sys.argv) == 1:
        try:
            path = input("Write path to CSV file: ")
            values = read_data(path)
            print(
                f"Mean: {mean(values):.4f}\n"
                f"Std: {std(values):.4f}\n"
                f"Std of means: {std_of_means(values):.4f}\n"
                f"Confidence error: {confidence_error(values):.4f}"
            )
        except Exception as error:
            print(f"Error: {error}", file=sys.stderr)
            return 2
        return 0

    args = parser.parse_args()
    try:
        if args.command == "series":
            _series(args)
        elif args.command == "fit":
            _fit(args)
        else:
            parser.error("a command is required")
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
