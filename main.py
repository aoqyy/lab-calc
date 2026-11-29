import argparse
import math
import os
import sys

from diagnostics import analyze_residuals
from formula import evaluate_formula
from regression import fit_weighted_linear
from reports import create_pdf_report
from templates import calculate_template, list_templates
from units import convert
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
    series.add_argument("--pdf-report", help="write a complete local PDF report")

    fit = commands.add_parser("fit", help="fit y = a*x + b to CSV columns")
    fit.add_argument("csv_file", help="headerless CSV input")
    fit.add_argument("--y-error", type=_nonnegative_finite, help="common non-negative vertical error for all y values")
    fit.add_argument("--weighted", "--weighted-fit", action="store_true",
                     help="use weighted least squares and read x,y,sigma (positive sigma)")
    fit.add_argument("--confidence", type=_confidence, default=0.95)
    fit.add_argument(
        "--plot",
        "--output",
        default="fit.png",
        help="PNG output path (default: fit.png)",
    )
    fit.add_argument("--report", help="write the text report to this file")
    fit.add_argument("--pdf-report", help="write a complete local PDF report")

    formula = commands.add_parser("formula", help="safely evaluate a bounded formula")
    formula.add_argument("expression")
    formula.add_argument("--value", action="append", default=[], metavar="NAME=NUMBER")
    formula.add_argument("--uncertainty", action="append", default=[], metavar="NAME=NUMBER")

    conversion = commands.add_parser("convert", help="convert compatible units")
    conversion.add_argument("value", type=float)
    conversion.add_argument("source_unit")
    conversion.add_argument("target_unit")

    template = commands.add_parser("template", help="calculate a fixed laboratory template")
    template.add_argument("name", choices=[item["name"] for item in list_templates()])
    template.add_argument("--value", action="append", default=[], metavar="NAME=NUMBER")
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


def _check_output_paths(input_path, *output_paths, input_identity=None):
    outputs = [path for path in output_paths if path]
    for path in outputs:
        if _same_file_path(input_path, path):
            raise ValueError("output path must not overwrite the input CSV")
        if input_identity is not None and os.path.exists(path):
            try:
                stat = os.stat(path)
            except OSError as error:
                raise ValueError(f"cannot verify output file identity: {error}") from error
            if (stat.st_dev, stat.st_ino) == tuple(input_identity):
                raise ValueError("output path must not overwrite the input CSV")
    for index, first in enumerate(outputs):
        for second in outputs[index + 1:]:
            if _same_file_path(first, second):
                raise ValueError("output paths must be different")


def _source_identity(path):
    stat = os.stat(path)
    return stat.st_dev, stat.st_ino


def _read_source(path, expected, command):
    before = _source_identity(path)
    rows = _read_exact_columns(path, expected, command)
    after = _source_identity(path)
    if before != after:
        raise ValueError("input CSV changed while being read")
    return rows, before


def _assignments(items, label):
    result = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"{label} must use NAME=NUMBER")
        name, raw = item.split("=", 1)
        if not name or name in result:
            raise ValueError(f"{label} names must be nonempty and unique")
        try:
            number = float(raw)
        except ValueError as error:
            raise ValueError(f"{label} values must be finite numbers") from error
        if not math.isfinite(number):
            raise ValueError(f"{label} values must be finite numbers")
        result[name] = number
    return result


def _emit_report(lines, report_path):
    report = "\n".join(lines)
    if report_path:
        with open(report_path, "w", encoding="utf-8", newline="") as file:
            file.write(report + "\n")
    print(report)


def _series(args):
    rows, identity = _read_source(args.csv_file, 1, "series")
    values = [row[0] for row in rows]
    if len(values) < 2:
        raise ValueError("series analysis requires at least two measurements")
    _check_output_paths(args.csv_file, args.report, args.pdf_report, input_identity=identity)
    statistics = analyze_series(values, args.confidence)
    lines = [
            f"Count: {statistics['count']}",
            f"Mean: {statistics['mean']:.6g}",
            f"Std: {statistics['std']:.6g}",
            f"Std of means: {statistics['std_of_means']:.6g}",
            f"Confidence ({args.confidence:g}) error: {statistics['confidence_error']:.6g}",
        ]
    _emit_report(lines, args.report)
    if args.pdf_report:
        create_pdf_report(
            args.pdf_report, title="Series analysis",
            data_rows=[(index, value) for index, value in enumerate(values, 1)],
            methods={"method": "sample statistics and Student-t interval",
                     "confidence": args.confidence},
            results=statistics, uncertainties={"standard deviation": statistics["std"]},
            x_values=list(range(1, len(values) + 1)), y_values=values,
            input_path=args.csv_file, input_identity=identity,
        )


def _fit(args):
    weighted = getattr(args, "weighted", False)
    pdf_report = getattr(args, "pdf_report", None)
    confidence = getattr(args, "confidence", 0.95)
    columns = 3 if weighted else 2
    rows, identity = _read_source(args.csv_file, columns, "weighted fit" if weighted else "fit")
    x_values = [row[0] for row in rows]
    y_values = [row[1] for row in rows]
    sigmas = [row[2] for row in rows] if weighted else None
    if len(x_values) < 2:
        raise ValueError("fit requires at least two data points")
    if len(set(x_values)) < 2:
        raise ValueError("fit requires at least two distinct x values")
    _check_output_paths(args.csv_file, args.report, args.plot, pdf_report,
                        input_identity=identity)
    if weighted and args.y_error is not None:
        raise ValueError("--y-error cannot be combined with --weighted")

    fit = fit_weighted_linear(x_values, y_values, sigmas, confidence) if weighted else fit_linear(x_values, y_values)
    slope = fit["slope"]
    intercept = fit["intercept"]
    r_squared = fit["r_squared"]
    fitted_ends = [slope * min(x_values) + intercept, slope * max(x_values) + intercept] if weighted else fit["fitted_ends"]
    diagnostics = analyze_residuals(
        list(zip(x_values, y_values, sigmas)) if sigmas is not None else list(zip(x_values, y_values)),
        fit,
    )

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots()
    if sigmas is not None:
        axis.errorbar(x_values, y_values, yerr=sigmas, fmt="o", capsize=3, label="data")
    elif args.y_error is None:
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
    if weighted:
        lines.extend([
            f"Weighted fit confidence: {confidence:g}",
            f"Slope standard error: {fit['standard_errors']['slope']:.6g}",
            f"Slope confidence interval: {fit['confidence_intervals']['slope']}",
            f"Intercept standard error: {fit['standard_errors']['intercept']:.6g}",
            f"Intercept confidence interval: {fit['confidence_intervals']['intercept']}",
        ])
    lines.extend([
        f"Diagnostics: {len(diagnostics['warnings'])} potential outlier warning(s)",
        f"Outlier policy: {diagnostics['outlier_policy']}",
    ])
    if weighted:
        lines.extend(
            f"Residual {point['index']}: {point['residual']:.6g}; "
            f"residual/σ={point['standardized_residual']:.6g}"
            for point in diagnostics["points"]
        )
    else:
        lines.extend(f"Residual {point['index']}: {point['residual']:.6g}"
                     for point in diagnostics["points"])
    lines.extend(diagnostics["warnings"])
    lines.append(f"Plot: {args.plot}")
    _emit_report(lines, args.report)
    if pdf_report:
        create_pdf_report(
            pdf_report, title="Linear fit",
            data_rows=[(x, y, sigma) if sigma is not None else (x, y)
                       for x, y, sigma in zip(x_values, y_values, sigmas or [None] * len(x_values))],
            methods=fit.get("method", "ordinary least squares"),
            results=fit, uncertainties=(
                {"y": sigmas} if sigmas is not None else
                {"common Y error": args.y_error,
                 "use": "plot only; fit is unweighted"} if args.y_error is not None else None),
            diagnostics=diagnostics, units={"x": "x units", "y": "y units",
                                            "sigma": "y units"} if weighted else
            {"x": "x units", "y": "y units"},
            x_values=x_values, y_values=y_values, fit=fit,
            input_path=args.csv_file, input_identity=identity,
            y_errors=sigmas if sigmas is not None else args.y_error,
        )


def _service_command(args):
    if args.command == "formula":
        values = _assignments(args.value, "values")
        uncertainties = _assignments(args.uncertainty, "uncertainties")
        result = evaluate_formula(args.expression, values, uncertainties or None)
    elif args.command == "convert":
        result = {"value": convert(args.value, args.source_unit, args.target_unit),
                  "unit": args.target_unit}
    else:
        result = calculate_template(args.name, _assignments(args.value, "values"))
    print(result)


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
        elif args.command in ("formula", "convert", "template"):
            _service_command(args)
        else:
            parser.error("a command is required")
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
