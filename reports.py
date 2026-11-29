"""Local PDF report generation for laboratory calculation results."""

import math
import os
import tempfile
from collections.abc import Mapping

import matplotlib

import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages, RendererPdf
from matplotlib.font_manager import FontProperties


_PAGE_SIZE = (8.27, 11.69)
_LEFT = 0.075
_RIGHT = 0.925
_TOP = 0.94
_BOTTOM = 0.07
_FONT_SIZE = 9
_LINE_HEIGHT = 0.022


def _safe_value(value, depth=0):
    """Format ordinary report data without evaluating or repr'ing arbitrary objects."""
    if depth > 20:
        return "…"
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return str(value)
        return str(value)
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        return "\n".join(
            f"{_safe_value(key, depth + 1)}: {_safe_value(item, depth + 1)}"
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        return "\n".join(
            f"{index + 1}. {_safe_value(item, depth + 1)}"
            for index, item in enumerate(value)
        )
    return f"<{type(value).__name__}>"


def _normalise_section(section):
    if section is None:
        return []
    if isinstance(section, Mapping):
        lines = []
        for key, value in section.items():
            formatted = _safe_value(value)
            value_lines = formatted.splitlines() or [""]
            lines.append(f"{_safe_value(key)}: {value_lines[0]}")
            lines.extend(f"    {line}" for line in value_lines[1:])
        return lines
    return _safe_value(section).splitlines()


def _data_lines(data_rows):
    if data_rows is None:
        return ["Нет данных."]
    if isinstance(data_rows, Mapping):
        return _normalise_section(data_rows)
    try:
        rows = list(data_rows)
    except TypeError as error:
        raise ValueError("data_rows must be an iterable of rows") from error
    if not rows:
        return ["Нет строк данных."]

    if all(isinstance(row, dict) for row in rows):
        columns = []
        for row in rows:
            for key in row:
                if key not in columns:
                    columns.append(key)
        lines = [" | ".join(_safe_value(key) for key in columns)]
        lines.append("-" * min(110, max(12, len(lines[0]))))
        for index, row in enumerate(rows, start=1):
            values = [f"{_safe_value(key)}={_safe_value(row.get(key))}" for key in columns]
            lines.append(f"{index}. " + " | ".join(values))
        return lines

    lines = []
    for index, row in enumerate(rows, start=1):
        if isinstance(row, (list, tuple)):
            contents = " | ".join(_safe_value(value) for value in row)
        else:
            contents = _safe_value(row)
        lines.append(f"{index}. {contents}")
    return lines


def _wrapped(lines, fontsize=_FONT_SIZE, weight="normal"):
    """Wrap at the available physical page width using the rendered font."""
    renderer = RendererPdf(None, 72, _PAGE_SIZE[1], _PAGE_SIZE[0])
    font = FontProperties(family="sans-serif", size=fontsize, weight=weight)
    max_width = (_RIGHT - _LEFT) * _PAGE_SIZE[0] * 72

    def fits(text):
        return renderer.get_text_width_height_descent(text, font, ismath=False)[0] <= max_width

    result = []
    for line in lines:
        parts = str(line).splitlines() or [""]
        for part in parts:
            if not part:
                result.append("")
                continue
            while part:
                if fits(part):
                    result.append(part)
                    break
                # Binary search a fitting prefix, then prefer a word boundary.
                low, high = 1, len(part)
                while low < high:
                    mid = (low + high + 1) // 2
                    if fits(part[:mid]):
                        low = mid
                    else:
                        high = mid - 1
                end = low
                boundary = part.rfind(" ", 0, end + 1)
                if boundary > 0:
                    end = boundary
                result.append(part[:end].rstrip())
                part = part[end:].lstrip()
    return result


def _draw_text_page(pdf, heading, lines, *, title=None, page_number=None):
    entries = [(line, 15, "bold") for line in _wrapped([heading], 15, "bold")]
    if title and heading != title:
        entries.extend((line, 9, "normal") for line in _wrapped([title], 9))
    entries.append(("", _FONT_SIZE, "normal"))
    entries.extend((line, _FONT_SIZE, "normal") for line in _wrapped(lines or [""]))
    capacity = int((_TOP - _BOTTOM) / _LINE_HEIGHT)
    page_count = 0
    for page_index, start in enumerate(range(0, len(entries), capacity)):
        chunk = entries[start : start + capacity]
        figure = plt.figure(figsize=_PAGE_SIZE)
        y = _TOP
        for line, fontsize, weight in chunk:
            figure.text(
                _LEFT,
                y,
                line,
                fontsize=fontsize,
                weight=weight,
                family="sans-serif",
                va="top",
                parse_math=False,
            )
            y -= _LINE_HEIGHT
        if page_number is not None:
            figure.text(
                _RIGHT,
                0.025,
                f"Страница {page_number + page_index}",
                ha="right",
                fontsize=8,
            )
        pdf.savefig(figure)
        plt.close(figure)
        page_count += 1
    return page_count


def _identity(path):
    try:
        stat = os.stat(path)
    except (OSError, ValueError):
        return None
    return stat.st_dev, stat.st_ino


def _path_aliases_input(output_path, input_path, input_identity):
    output_absolute = os.path.abspath(os.fspath(output_path))
    output_real = os.path.realpath(output_absolute)

    if input_path is not None:
        input_absolute = os.path.abspath(os.fspath(input_path))
        input_real = os.path.realpath(input_absolute)
        if os.path.normcase(output_absolute) == os.path.normcase(input_absolute):
            return True
        if os.path.normcase(output_real) == os.path.normcase(input_real):
            return True
        try:
            if os.path.exists(output_absolute) and os.path.exists(input_absolute):
                if os.path.samefile(output_absolute, input_absolute):
                    return True
        except (OSError, ValueError):
            pass

    if input_identity is not None:
        try:
            expected = tuple(input_identity)
        except TypeError as error:
            raise ValueError("input_identity must contain (st_dev, st_ino)") from error
        if len(expected) != 2:
            raise ValueError("input_identity must contain (st_dev, st_ino)")
        if _identity(output_absolute) == expected:
            return True
    return False


def _validated_xy(x_values, y_values):
    if x_values is None and y_values is None:
        return None
    if x_values is None or y_values is None:
        raise ValueError("x_values and y_values must be supplied together")
    try:
        x = [float(value) for value in x_values]
        y = [float(value) for value in y_values]
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("graph values must be finite numbers") from error
    if not x or len(x) != len(y):
        raise ValueError("graph requires matching, nonempty x and y values")
    if not all(math.isfinite(value) for value in x + y):
        raise ValueError("graph values must be finite numbers")
    return x, y


def _draw_graph(pdf, x, y, fit, title, units, y_errors=None):
    figure, axis = plt.subplots(figsize=_PAGE_SIZE)
    if y_errors is None:
        axis.scatter(x, y, label="Измерения", color="tab:blue")
    else:
        axis.errorbar(x, y, yerr=y_errors, fmt="o", capsize=3,
                      label="Измерения", color="tab:blue")
    if fit is not None:
        if isinstance(fit, dict):
            try:
                slope = float(fit["slope"])
                intercept = float(fit["intercept"])
            except (KeyError, TypeError, ValueError, OverflowError):
                slope = intercept = None
            if slope is not None and intercept is not None:
                if not math.isfinite(slope) or not math.isfinite(intercept):
                    plt.close(figure)
                    raise ValueError("fit slope and intercept must be finite")
                x_ends = [min(x), max(x)]
                axis.plot(
                    x_ends,
                    [slope * value + intercept for value in x_ends],
                    label="Аппроксимация",
                    color="tab:orange",
                )
    title_size = axis.title.get_fontsize()
    title_lines = _wrapped([title], title_size)
    if len(title_lines) > 3:
        title_lines = title_lines[:2] + ["…"]
    axis.set_title("\n".join(title_lines), parse_math=False)
    axis.set_xlabel(f"x ({units['x']})" if units and "x" in units else "x")
    axis.set_ylabel(f"y ({units['y']})" if units and "y" in units else "y")
    axis.grid(True, alpha=0.25)
    axis.legend()
    figure.tight_layout()
    pdf.savefig(figure)
    plt.close(figure)


def create_pdf_report(
    output_path,
    *,
    title,
    data_rows,
    methods,
    results,
    units=None,
    uncertainties=None,
    diagnostics=None,
    x_values=None,
    y_values=None,
    fit=None,
    input_path=None,
    input_identity=None,
    y_errors=None,
):
    """Create a multipage PDF containing supplied data, method, and results.

    Output is assembled in a temporary file beside the requested destination
    and installed with an atomic no-clobber hard link. Existing outputs are
    rejected, including on repeated exports.
    """
    try:
        output = os.fspath(output_path)
    except TypeError as error:
        raise ValueError("output_path must be a filesystem path") from error
    if not isinstance(output, str) or not output:
        raise ValueError("output_path must be a nonempty filesystem path")
    if _path_aliases_input(output, input_path, input_identity):
        raise ValueError("output path aliases the input file")
    if os.path.lexists(output):
        raise FileExistsError(f"PDF output already exists: {output}")

    graph_data = _validated_xy(x_values, y_values)
    if y_errors is not None:
        if graph_data is None:
            raise ValueError("y_errors requires graph values")
        try:
            if isinstance(y_errors, (int, float)):
                y_errors = [float(y_errors)] * len(graph_data[1])
            else:
                y_errors = [float(value) for value in y_errors]
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError("y_errors must contain finite non-negative numbers") from error
        if (len(y_errors) != len(graph_data[1]) or
                any(not math.isfinite(value) or value < 0 for value in y_errors)):
            raise ValueError("y_errors must match graph values and be finite and non-negative")
    report_title = _safe_value(title)
    sections = [
        ("Исходные данные", _data_lines(data_rows)),
        ("Методы и допущения", _normalise_section(methods)),
        ("Результаты", _normalise_section(results)),
        ("Единицы измерения", _normalise_section(units)),
        ("Неопределённости", _normalise_section(uncertainties)),
        ("Диагностика", _normalise_section(diagnostics)),
    ]

    absolute_output = os.path.abspath(output)
    parent = os.path.dirname(absolute_output) or os.curdir
    if not os.path.isdir(parent):
        raise FileNotFoundError(f"output directory does not exist: {parent}")
    file_descriptor, temporary_path = tempfile.mkstemp(
        prefix=".lab-calc-report-", suffix=".pdf", dir=parent
    )
    os.close(file_descriptor)
    try:
        with matplotlib.rc_context(
            {
                "font.family": "sans-serif",
                "font.sans-serif": [
                    "DejaVu Sans",
                    "Arial",
                    "Liberation Sans",
                    "sans-serif",
                ],
                "pdf.fonttype": 42,
                "axes.unicode_minus": False,
            }
        ):
            with PdfPages(temporary_path) as pdf:
                page_number = 1
                page_number += _draw_text_page(
                    pdf,
                    report_title or "Отчёт",
                    ["Отчёт сформирован локально."]
                    + [f"{name}: {len(lines)} строк(и)" for name, lines in sections],
                    title=report_title,
                    page_number=page_number,
                )
                for heading, lines in sections:
                    page_count = _draw_text_page(
                        pdf,
                        heading,
                        lines or ["Не указано."],
                        title=report_title,
                        page_number=page_number,
                    )
                    page_number += page_count
                if graph_data is not None:
                    graph_args = (pdf, graph_data[0], graph_data[1], fit,
                                  report_title or "График данных",
                                  units if isinstance(units, Mapping) else None)
                    if y_errors is None:
                        _draw_graph(*graph_args)
                    else:
                        _draw_graph(*graph_args, y_errors=y_errors)

        if _path_aliases_input(output, input_path, input_identity):
            raise ValueError("output path aliases the input file")
        try:
            os.link(temporary_path, absolute_output)
        except FileExistsError as error:
            raise FileExistsError(f"PDF output already exists: {output}") from error
    finally:
        try:
            os.unlink(temporary_path)
        except OSError:
            pass
