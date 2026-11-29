import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from statistics import NormalDist
from unittest import mock

from diagnostics import analyze_residuals
from formula import evaluate_formula
from regression import fit_weighted_linear
from reports import create_pdf_report
from templates import calculate_template, get_template, list_templates
from units import convert, get_dimension, is_compatible, validate_compatible


ROOT = Path(__file__).resolve().parent


class FormulaTests(unittest.TestCase):
    def test_arithmetic_functions_and_variables(self):
        result = evaluate_formula(
            "sqrt(x**2) + sin(y) + cos(y) + tan(0) + exp(log(z)) + abs(-w)",
            {"x": -3, "y": 0, "z": 2, "w": -4},
        )
        self.assertAlmostEqual(result["value"], 10)
        self.assertIsNone(result["uncertainty"])
        self.assertIsNone(result["method"])

    def test_uncertainty_propagation_known_result(self):
        result = evaluate_formula(
            "x**2 + 3*z", {"x": 2, "z": 4}, {"x": 0.1, "z": 0.2}
        )
        self.assertEqual(result["value"], 16)
        self.assertAlmostEqual(result["uncertainty"], math.sqrt(0.52))
        self.assertEqual(result["method"], "analytic first-order")
        self.assertTrue(result["assumptions"])

    def test_exact_and_zero_uncertainties(self):
        result = evaluate_formula("x+y", {"x": 2, "y": 3}, {"x": 0})
        self.assertEqual(result["value"], 5)
        self.assertEqual(result["uncertainty"], 0)
        self.assertEqual(evaluate_formula("x", {"x": 2})["uncertainty"], None)

    def test_unsafe_unknown_domain_and_complex_expressions_rejected(self):
        cases = (
            ("__import__('os').system('echo unsafe')", {}),
            ("unknown + 1", {}),
            ("sqrt(-1)", {}),
            ("log(0)", {}),
            ("1/0", {}),
            ("(-1)**0.5", {}),
            ("exp(1000)", {}),
            ("abs(x)", {"x": 0}, {"x": 1}),
            ("sqrt(x)", {"x": 0}, {"x": 1}),
            ("x**y", {"x": -2, "y": 2}, {"y": 0.1}),
        )
        for case in cases:
            expression, values, *uncertainty = case
            with self.subTest(expression=expression):
                with self.assertRaises(ValueError):
                    evaluate_formula(expression, values, *uncertainty)

    def test_invalid_types_values_and_uncertainties_rejected(self):
        for expression, values, uncertainty in (
            (None, {}, None),
            ("", {}, None),
            (["1"], {}, None),
            ("x", {"x": True}, None),
            ("x", {"x": float("nan")}, None),
            ("x", {"x": float("inf")}, None),
            ("x", {"x": 1}, {"z": 1}),
            ("x", {"x": 1}, {"x": -1}),
            ("x", {"x": 1}, {"x": float("nan")}),
            ("x", {"x": 1}, {"x": True}),
            ("x", {"x": 1}, []),
            ("x", {"x": 1}, {"x": "wrong"}),
        ):
            with self.subTest(expression=expression, values=values, uncertainty=uncertainty):
                with self.assertRaises(ValueError):
                    evaluate_formula(expression, values, uncertainty)

    def test_formula_complexity_limits(self):
        too_long = "1" * 2049
        too_many_nodes = "+".join(["1"] * 130)
        too_deep = "-" * 40 + "1"
        for expression in (too_long, too_many_nodes, too_deep):
            with self.subTest(length=len(expression), expression=expression[:60]):
                with self.assertRaises(ValueError):
                    evaluate_formula(expression, {})
        with self.assertRaises(ValueError):
            evaluate_formula("x", {f"v{i}": i for i in range(129)})


class WeightedRegressionTests(unittest.TestCase):
    def test_exact_coefficients_weights_covariance_intervals_and_residuals(self):
        x = [0, 1, 2]
        y = [1, 3, 5]
        sigma = [1, 2, 1]
        result = fit_weighted_linear(x, y, sigma, confidence=0.95)
        self.assertAlmostEqual(result["slope"], 2)
        self.assertAlmostEqual(result["intercept"], 1)
        for actual, expected in zip(result["fitted_values"], [1, 3, 5]):
            self.assertAlmostEqual(actual, expected)
        for residual in result["residuals"]:
            self.assertLessEqual(abs(residual), 1e-12)
        covariance = result["covariance"]
        self.assertAlmostEqual(covariance[0][0], 0.5)
        self.assertAlmostEqual(covariance[0][1], -0.5)
        self.assertAlmostEqual(covariance[1][0], -0.5)
        self.assertAlmostEqual(covariance[1][1], 17 / 18)
        self.assertAlmostEqual(result["standard_errors"]["slope"], math.sqrt(0.5))
        self.assertAlmostEqual(
            result["standard_errors"]["intercept"], math.sqrt(17 / 18)
        )
        z = NormalDist().inv_cdf(0.975)
        self.assertAlmostEqual(
            result["confidence_intervals"]["slope"][0], 2 - z * math.sqrt(0.5)
        )
        self.assertAlmostEqual(
            result["confidence_intervals"]["slope"][1], 2 + z * math.sqrt(0.5)
        )
        self.assertAlmostEqual(
            result["confidence_intervals"]["intercept"][0],
            1 - z * math.sqrt(17 / 18),
        )
        self.assertAlmostEqual(
            result["confidence_intervals"]["intercept"][1],
            1 + z * math.sqrt(17 / 18),
        )
        self.assertAlmostEqual(result["r_squared"], 1)
        self.assertEqual(result["method"]["weights"], "1 / y_uncertainties[i]**2")

    def test_weight_changes_solution_and_constant_response(self):
        result = fit_weighted_linear([0, 1, 2], [0, 0, 10], [0.1, 0.1, 10])
        self.assertGreater(result["slope"], 0)
        self.assertLess(result["slope"], 0.01)
        self.assertIsNone(
            fit_weighted_linear([0, 1], [4, 4], [1, 1])["r_squared"]
        )

    def test_tiny_sigma_never_silently_returns_zero_uncertainties(self):
        # The parameter standard errors are representable at this scale, but
        # forming their squared covariance entries directly can underflow.
        try:
            result = fit_weighted_linear(
                [0, 1, 2], [1, 3, 5], [1e-200, 1e-200, 1e-200]
            )
        except ValueError as error:
            # A clear representability error is preferable to a false zero.
            self.assertIn("representable", str(error))
            return
        for parameter in ("slope", "intercept"):
            with self.subTest(parameter=parameter):
                self.assertGreater(result["standard_errors"][parameter], 0)
                low, high = result["confidence_intervals"][parameter]
                self.assertLess(low, high)

    def test_invalid_uncertainties_and_fit_inputs_rejected(self):
        cases = (
            ([0, 0], [1, 2], [1, 1], "repeated x"),
            ([0, 1], [1, 3], [1], "wrong length"),
            ([0, 1], [1, 3], [0, 1], "zero"),
            ([0, 1], [1, 3], [-1, 1], "negative"),
            ([0, 1], [1, 3], [float("nan"), 1], "nan"),
            ([0, 1], [1, 3], [float("inf"), 1], "infinite"),
            ([0, 1], [1, 3], ["bad", 1], "wrong type"),
        )
        for x, y, sigma, label in cases:
            with self.subTest(uncertainties=sigma, case=label):
                with self.assertRaises(ValueError):
                    fit_weighted_linear(x, y, sigma)
        for x, y, sigma, confidence in (
            ([], [], [], 0.95),
            ([0, 1], [1], [1, 1], 0.95),
            ([0, 0], [1, 2], [1, 1], 0.95),
            ([0, 1], [1, 2], [1, 1], 1),
            ([0, 1], [1, 2], [1, 1], float("nan")),
        ):
            with self.subTest(x=x, y=y, sigma=sigma, confidence=confidence):
                with self.assertRaises(ValueError):
                    fit_weighted_linear(x, y, sigma, confidence)


class DiagnosticTests(unittest.TestCase):
    def test_outliers_are_warnings_and_inputs_are_not_mutated(self):
        observations = [[0, 0, 0.1], [1, 1, 0.1], [2, 10, 0.1]]
        before = [row[:] for row in observations]
        fit = {"slope": 1, "intercept": 0, "fitted_values": [0, 1, 2]}
        fit_before = {key: value[:] if isinstance(value, list) else value
                      for key, value in fit.items()}
        result = analyze_residuals(observations, fit)
        self.assertEqual(observations, before)
        self.assertEqual(fit, fit_before)
        self.assertEqual(result["residuals"], [0, 0, 8])
        self.assertEqual([p["potential_outlier"] for p in result["points"]],
                         [False, False, True])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("no data were excluded", result["warnings"][0])
        self.assertIn("never excluded or modified", result["outlier_policy"])

    def test_no_outlier_and_malformed_diagnostics(self):
        observations = [(0, 1), (1, 3), (2, 5)]
        result = analyze_residuals(observations, {"slope": 2, "intercept": 1})
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["residuals"], [0, 0, 0])
        for rows, fit in (
            ([], {"slope": 1, "intercept": 0}),
            ([(0, 1, 0)], {"slope": 1, "intercept": 0}),
            ([(0, float("nan"))], {"slope": 1, "intercept": 0}),
            ([(0, 1)], {"fitted_values": [1, 2]}),
            ([(0, 1)], {"slope": float("inf"), "intercept": 0}),
        ):
            with self.subTest(rows=rows, fit=fit):
                with self.assertRaises(ValueError):
                    analyze_residuals(rows, fit)


class UnitTests(unittest.TestCase):
    def test_compatible_incompatible_and_celsius_conversions(self):
        self.assertTrue(is_compatible("cm", "m"))
        self.assertTrue(validate_compatible("mA", "A"))
        self.assertEqual(get_dimension("Ω"), "resistance")
        self.assertAlmostEqual(convert(125, "cm", "m"), 1.25)
        self.assertAlmostEqual(convert(0, "C", "K"), 273.15)
        self.assertAlmostEqual(convert(273.15, "K", "°C"), 0)
        self.assertAlmostEqual(convert(32, "celsius", "C"), 32)
        self.assertFalse(is_compatible("kg", "m"))
        with self.assertRaises(ValueError):
            validate_compatible("kg", "m")
        for args in ((1, "m", "s"), (1, "bogus", "m"),
                     (True, "m", "cm"), (float("inf"), "m", "cm"),
                     ("1", "m", "cm")):
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    convert(*args)


class TemplateTests(unittest.TestCase):
    def test_all_templates_have_known_value_results(self):
        cases = (
            ("ohms_law", {"I": 2, "R": 5}, "V", 10, "V"),
            ("resistance_measurement", {"V": 12, "I": 3}, "R", 4, "ohm"),
            ("basic_mechanics", {"distance": 100, "time": 20}, "speed", 5, "m/s"),
            ("basic_optics", {"object_distance": 0.3, "image_distance": 0.6},
             "focal_length", 0.2, "m"),
        )
        for name, inputs, output, value, unit in cases:
            with self.subTest(template=name):
                result = calculate_template(name, inputs)
                self.assertEqual(result["template"], name)
                self.assertEqual(result["output"], output)
                self.assertAlmostEqual(result["value"], value)
                self.assertEqual(result["unit"], unit)
                self.assertTrue(result["equation"])
                self.assertTrue(result["assumptions"])
        self.assertEqual(len(list_templates()), 4)
        self.assertEqual(get_template("mechanics")["name"], "basic_mechanics")

    def test_invalid_template_inputs_rejected(self):
        cases = (
            ("ohms_law", {"I": 2}),
            ("ohms_law", {"I": 2, "R": 0, "V": 1}),
            ("ohms_law", {"V": 1, "I": 0}),
            ("resistance_measurement", {"V": 1, "I": 0}),
            ("resistance_measurement", {"V": 1}),
            ("basic_mechanics", {"distance": -1, "time": 1}),
            ("basic_mechanics", {"distance": 1, "time": 0}),
            ("basic_optics", {"object_distance": 1, "image_distance": -1}),
            ("basic_optics", {"object_distance": 1}),
            ("basic_mechanics", {"distance": True, "time": 1}),
            ("basic_mechanics", {"distance": float("nan"), "time": 1}),
            ("basic_mechanics", {"distance": "1", "time": 1}),
            ("unknown", {}),
        )
        for name, values in cases:
            with self.subTest(template=name, values=values):
                with self.assertRaises(ValueError):
                    calculate_template(name, values)


class PdfReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def test_pdf_includes_supplied_sections_and_graph(self):
        import reports

        output = self.directory / "report.pdf"
        headings = []
        seen_lines = []
        graph_calls = []
        real_text_page = reports._draw_text_page
        real_graph = reports._draw_graph

        def capture_text(pdf, heading, lines, **kwargs):
            headings.append(heading)
            seen_lines.extend(str(line) for line in lines)
            return real_text_page(pdf, heading, lines, **kwargs)

        def capture_graph(pdf, x, y, fit, title, units):
            graph_calls.append((list(x), list(y), fit, title, units))
            return real_graph(pdf, x, y, fit, title, units)

        with mock.patch.object(reports, "_draw_text_page", side_effect=capture_text), \
                mock.patch.object(reports, "_draw_graph", side_effect=capture_graph):
            create_pdf_report(
                output, title="Unique report title",
                data_rows=[{"measurement": "unique-data-value"}],
                methods={"method": "unique-method-value"},
                results={"result": "unique-result-value"},
                units={"x": "unique-unit-x"},
                uncertainties={"sigma": "unique-sigma-value"},
                diagnostics={"warning": "unique-diagnostic-value"},
                x_values=[0, 1, 2], y_values=[1, 3, 5],
                fit={"slope": 2, "intercept": 1},
            )
        self.assertTrue(output.read_bytes().startswith(b"%PDF-"))
        for expected_heading in (
            "Исходные данные", "Методы и допущения", "Результаты",
            "Единицы измерения", "Неопределённости", "Диагностика",
        ):
            self.assertIn(expected_heading, headings)
        for expected_value in (
            "unique-data-value", "unique-method-value", "unique-result-value",
            "unique-unit-x", "unique-sigma-value", "unique-diagnostic-value",
        ):
            self.assertTrue(any(expected_value in line for line in seen_lines),
                            expected_value)
        self.assertEqual(len(graph_calls), 1)
        self.assertEqual(graph_calls[0][0:2], ([0.0, 1.0, 2.0], [1.0, 3.0, 5.0]))
        self.assertEqual(graph_calls[0][2], {"slope": 2, "intercept": 1})

    def test_pdf_rejects_hardlink_and_identity_alias_after_source_gone(self):
        content = b"original imported input"
        for action in ("rename", "delete"):
            with self.subTest(action=action):
                source = self.directory / f"{action}-source.csv"
                alias = self.directory / f"{action}-alias.csv"
                source.write_bytes(content)
                try:
                    os.link(source, alias)
                except (OSError, NotImplementedError) as error:
                    self.skipTest(f"hard links unavailable: {error}")
                stat = source.stat()
                identity = (stat.st_dev, stat.st_ino)
                if action == "rename":
                    source.rename(self.directory / f"{action}-renamed.csv")
                else:
                    source.unlink()
                before = alias.read_bytes()
                with self.assertRaises(ValueError):
                    create_pdf_report(
                        alias, title="protected", data_rows=[], methods={},
                        results={}, input_identity=identity,
                    )
                self.assertEqual(alias.read_bytes(), before)
                self.assertEqual(alias.read_bytes(), content)

    def test_pdf_destination_is_no_clobber(self):
        output = self.directory / "existing.pdf"
        original = b"do not replace this destination"
        output.write_bytes(original)
        with self.assertRaises(FileExistsError):
            create_pdf_report(
                output, title="protected", data_rows=[], methods={}, results={}
            )
        self.assertEqual(output.read_bytes(), original)

    def test_invalid_pdf_inputs_fail_without_creating_output(self):
        output = self.directory / "invalid.pdf"
        for kwargs in (
            {"x_values": [1], "y_values": None},
            {"x_values": [], "y_values": []},
            {"x_values": [1, float("nan")], "y_values": [1, 2]},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    create_pdf_report(
                        output, title="invalid", data_rows=[], methods={}, results={},
                        **kwargs,
                    )
                self.assertFalse(output.exists())

    def test_pdf_graph_reports_ordinary_and_weighted_error_bars(self):
        import contextlib
        import io
        import main
        import reports
        from argparse import Namespace

        cases = (
            ("ordinary", "0;1\n1;2\n2;4\n", False, 0.25, [0.25] * 3),
            ("weighted", "0;1;0.1\n1;2;0.2\n2;4;0.3\n",
             True, None, [0.1, 0.2, 0.3]),
        )
        original_graph = reports._draw_graph
        for label, content, weighted, y_error, expected_errors in cases:
            with self.subTest(fit=label):
                source = self.directory / f"{label}-fit.csv"
                source.write_text(content, encoding="utf-8")
                output = self.directory / f"{label}-fit.pdf"
                plot = self.directory / f"{label}-fit.png"
                seen = []

                def capture_graph(*args, **kwargs):
                    seen.append((args, kwargs.copy()))
                    return original_graph(*args, **kwargs)

                args = Namespace(
                    csv_file=str(source), plot=str(plot), report=None,
                    y_error=y_error, weighted=weighted, pdf_report=str(output),
                    confidence=0.95,
                )
                with mock.patch.object(
                    reports, "_draw_graph", side_effect=capture_graph
                ), contextlib.redirect_stdout(io.StringIO()):
                    main._fit(args)

                self.assertTrue(output.read_bytes().startswith(b"%PDF-"))
                self.assertEqual(len(seen), 1)
                graph_args, graph_kwargs = seen[0]
                self.assertEqual(graph_args[1:3], ([0.0, 1.0, 2.0], [1.0, 2.0, 4.0]))
                self.assertEqual(graph_kwargs.get("y_errors"), expected_errors)

    def test_wrapped_pdf_text_fits_physical_text_width(self):
        import reports
        from matplotlib.backends.backend_pdf import RendererPdf
        from matplotlib.font_manager import FontProperties

        text = ("широкий текст без разрывов " * 120) + "W" * 800
        lines = reports._wrapped([text])
        renderer = RendererPdf(None, 72, reports._PAGE_SIZE[1], reports._PAGE_SIZE[0])
        font = FontProperties(family="sans-serif", size=reports._FONT_SIZE)
        max_width = (reports._RIGHT - reports._LEFT) * reports._PAGE_SIZE[0] * 72
        self.assertGreater(len(lines), 1)
        for line in lines:
            with self.subTest(line=line[:40]):
                width = renderer.get_text_width_height_descent(
                    line, font, ismath=False
                )[0]
                self.assertLessEqual(width, max_width)


class CommandLineFeatureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def cli(self, *args):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run(
            [sys.executable, str(ROOT / "main.py"), *map(str, args)],
            cwd=self.directory, env=env, capture_output=True, text=True,
            encoding="utf-8", timeout=60,
        )

    def test_formula_convert_and_template_commands(self):
        formula = self.cli("formula", "x**2+1", "--value", "x=3",
                           "--uncertainty", "x=0.1")
        self.assertEqual(formula.returncode, 0, formula.stderr)
        self.assertIn("'value': 10.0", formula.stdout)
        self.assertIn("'uncertainty': 0.6000000000000001", formula.stdout)
        conversion = self.cli("convert", "0", "C", "K")
        self.assertEqual(conversion.returncode, 0, conversion.stderr)
        self.assertIn("'value': 273.15", conversion.stdout)
        template = self.cli("template", "basic_mechanics", "--value", "distance=20",
                            "--value", "time=4")
        self.assertEqual(template.returncode, 0, template.stderr)
        self.assertIn("'value': 5.0", template.stdout)
        for args in (
            ("formula", "x+", "--value", "x=2"),
            ("formula", "unknown",),
            ("convert", "1", "m", "s"),
            ("template", "basic_mechanics", "--value", "distance=-1",
             "--value", "time=1"),
        ):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Error:", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_series_and_weighted_fit_pdf_cli(self):
        series = self.directory / "series.csv"
        series.write_text("1\n2\n3\n", encoding="utf-8")
        series_pdf = self.directory / "series.pdf"
        old_series = self.cli("series", series, "--pdf-report", series_pdf)
        self.assertEqual(old_series.returncode, 0, old_series.stderr)
        self.assertIn("Mean: 2", old_series.stdout)
        self.assertTrue(series_pdf.read_bytes().startswith(b"%PDF-"))

        ordinary = self.directory / "ordinary.csv"
        ordinary.write_text("0;1\n1;2\n2;10\n", encoding="utf-8")
        ordinary_pdf = self.directory / "ordinary.pdf"
        plain_fit = self.cli(
            "fit", ordinary, "--plot", self.directory / "ordinary.png",
            "--pdf-report", ordinary_pdf,
        )
        self.assertEqual(plain_fit.returncode, 0, plain_fit.stderr)
        self.assertIn("Diagnostics:", plain_fit.stdout)
        self.assertIn("Outlier policy:", plain_fit.stdout)
        self.assertTrue(ordinary_pdf.read_bytes().startswith(b"%PDF-"))

        fit = self.directory / "weighted.csv"
        fit.write_text("0;1;1\n1;3;2\n2;5;1\n", encoding="utf-8")
        plot = self.directory / "fit.png"
        report = self.directory / "fit.txt"
        pdf = self.directory / "fit.pdf"
        weighted = self.cli(
            "fit", fit, "--weighted", "--plot", plot, "--report", report,
            "--pdf-report", pdf, "--confidence", "0.95",
        )
        self.assertEqual(weighted.returncode, 0, weighted.stderr)
        self.assertIn("Slope (a): 2", weighted.stdout)
        self.assertIn("Intercept (b): 1", weighted.stdout)
        self.assertIn("Weighted fit confidence: 0.95", weighted.stdout)
        self.assertIn("Slope confidence interval:", weighted.stdout)
        self.assertIn("Residual 3:", weighted.stdout)
        self.assertEqual(report.read_text(encoding="utf-8"), weighted.stdout)
        self.assertEqual(plot.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF-"))
        invalid = self.directory / "invalid.csv"
        invalid.write_text("0;1;0\n1;3;1\n", encoding="utf-8")
        rejected = self.cli("fit", invalid, "--weighted", "--plot",
                            self.directory / "invalid.png")
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("Error:", rejected.stderr)
        self.assertNotIn("Traceback", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
