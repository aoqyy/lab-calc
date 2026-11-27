from calc import *

import contextlib
import io
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parent


class CalculatorTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.temp = Path(self.directory.name)

    def csv(self, content):
        path = self.temp / "input.csv"
        path.write_text(content, encoding="utf-8")
        return path

    def cli(self, *args, stdin=None):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [sys.executable, str(ROOT / "main.py"), *map(str, args)],
            input=stdin, capture_output=True, text=True, encoding="utf-8",
            env=env, cwd=self.temp, timeout=60,
        )

    def assert_rejected(self, result):
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertTrue(result.stderr.strip(), "expected an error message")
        self.assertNotIn("Traceback", result.stderr)

    def test_existing_std(self):
        assert abs(std([1,2,3,4,5]) - 1.5811) < 0.001

    def test_std_adjacent_large_floats(self):
        upper = math.nextafter(1e308, math.inf)
        expected = (upper - 1e308) / math.sqrt(2)
        actual = std([1e308, upper])
        self.assertTrue(math.isclose(actual, expected, rel_tol=1e-14),
                        f"expected {expected!r}, got {actual!r}")

    def test_mean_retains_small_term_during_cancellation(self):
        self.assertEqual(mean([1e16, 1, -1e16]), 1 / 3)
        path = self.csv("1e16\n1\n-1e16\n")
        result = self.cli("series", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Mean: 0.333333\n", result.stdout)

    def test_extreme_mean_results_are_finite(self):
        cases = (
            ([1e200, -1e200], 0.0),
            ([1e308, 1e308], 1e308),
            ([-1e308, -1e308], -1e308),
            ([1e308, 1e308, -1e308], 1e308 / 3),
        )
        for values, expected in cases:
            with self.subTest(values=values):
                actual = mean(values)
                self.assertTrue(math.isfinite(actual), f"mean({values!r}) = {actual!r}")
                self.assertTrue(math.isclose(actual, expected, rel_tol=1e-14),
                                f"mean({values!r}): expected {expected!r}, got {actual!r}")

    def test_extreme_sample_std_results_are_finite(self):
        cases = (
            ([1e154, -1e154], math.sqrt(2) * 1e154),
            ([1e200, -1e200], math.sqrt(2) * 1e200),
            ([1e308, -1e308], math.sqrt(2) * 1e308),
            ([1e308, 1e308], 0.0),
            ([1e308, 1e308, -1e308], 1.1547005383792515e308),
        )
        for values, expected in cases:
            with self.subTest(values=values):
                actual = std(values)
                self.assertTrue(math.isfinite(actual), f"std({values!r}) = {actual!r}")
                self.assertTrue(math.isclose(actual, expected, rel_tol=1e-14),
                                f"std({values!r}): expected {expected!r}, got {actual!r}")

    def test_confidence_error_at_largest_float_below_one(self):
        values = [1, 3]
        p = 0.9999999999999999
        # With one degree of freedom Student's t is Cauchy; SEM is 1.
        expected = 1 / math.tan(math.pi * (1 - p) / 2)
        actual = confidence_error(values, p)
        self.assertTrue(math.isfinite(actual))
        self.assertTrue(math.isclose(actual, expected, rel_tol=1e-12),
                        f"expected {expected!r}, got {actual!r}")

    def test_series_extreme_finite_statistics(self):
        for content, expected in (
            ("1e200\n-1e200\n", ("Mean: 0", "Std: 1.41421e+200")),
            ("1e308\n1e308\n", ("Mean: 1e+308", "Std: 0")),
        ):
            with self.subTest(input=content):
                result = self.cli("series", self.csv(content))
                self.assertEqual(result.returncode, 0, result.stderr)
                for line in expected:
                    self.assertIn(line, result.stdout)

    def test_interactive_one_column_legacy(self):
        path = self.csv("1\n2\n3\n4\n5\n")
        result = self.cli(stdin=str(path) + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Write path to CSV file:", result.stdout)
        self.assertIn("Mean: 3.0000", result.stdout)
        self.assertIn("Std: 1.5811", result.stdout)
        self.assertIn("Std of means: 0.7071", result.stdout)
        self.assertIn("Confidence error: 1.9632", result.stdout)

    def test_series_quoted_decimal_blank_lines_and_student_t_report(self):
        path = self.csv('"1,0"\n\n"2,0"\n  \n"3,0"\n')
        report = self.temp / "series.txt"
        result = self.cli("series", path, "--confidence", "0.95", "--report", report)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(report.read_text(encoding="utf-8"), result.stdout)
        self.assertIn("Count: 3", result.stdout)
        self.assertIn("Mean: 2", result.stdout)
        self.assertIn("Std: 1", result.stdout)
        self.assertIn("Std of means: 0.57735", result.stdout)
        self.assertIn("Confidence (0.95) error: 2.48414", result.stdout)

    def test_series_many_measurements(self):
        path = self.csv("1\n" * 10000)
        result = self.cli("series", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Count: 10000", result.stdout)
        self.assertIn("Mean: 1", result.stdout)
        self.assertIn("Std: 0", result.stdout)

    def test_series_rejects_bad_csv(self):
        cases = {
            "empty": "",
            "one measurement": "1\n",
            "two columns": "1,2\n3,4\n",
            "inconsistent widths": "1,2\n3,4,5\n",
            "missing value": "1\n,\n2\n",
            "text": "1\nabc\n",
            "nan": "1\nnan\n",
            "infinity": "1\ninf\n",
            "huge overflow": "1e308\n-1e308\n",
        }
        for label, content in cases.items():
            with self.subTest(case=label, input=content):
                result = self.cli("series", self.csv(content))
                self.assert_rejected(result)

    def test_confidence_must_be_finite_and_strictly_between_zero_and_one(self):
        path = self.csv("1\n2\n")
        for value in ("0", "1", "-0.1", "1.1", "nan", "inf", "abc", ""):
            with self.subTest(confidence=value):
                self.assert_rejected(self.cli("series", path, "--confidence", value))

    def test_fit_ols_png_and_unweighted_error_bars(self):
        import matplotlib.image as mpimg
        import matplotlib.axes
        import main
        from argparse import Namespace

        path = self.csv('"0,0","1,0"\n\n"1,0","2,0"\n"2,0","4,0"\n')
        plain_plot = self.temp / "plain.png"
        report = self.temp / "fit.txt"
        plain = self.cli("fit", path, "--plot", plain_plot, "--report", report)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertEqual(report.read_text(encoding="utf-8"), plain.stdout)
        self.assertIn("Points: 3", plain.stdout)
        self.assertIn("Slope (a): 1.5", plain.stdout)
        self.assertIn("Intercept (b): 0.833333", plain.stdout)
        self.assertIn("R²: 0.964286", plain.stdout)
        self.assertEqual(plain_plot.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertGreater(mpimg.imread(plain_plot).size, 0)

        error_plot = self.temp / "error.png"
        error_report = self.temp / "error.txt"
        with_error = self.cli("fit", path, "--plot", error_plot, "--report",
                              error_report, "--y-error", "0.25")
        self.assertEqual(with_error.returncode, 0, with_error.stderr)
        self.assertEqual(error_report.read_text(encoding="utf-8"), with_error.stdout)
        for line in ("Slope (a): 1.5", "Intercept (b): 0.833333", "R²: 0.964286"):
            self.assertIn(line, with_error.stdout)
        self.assertIn("Y-error: 0.25", with_error.stdout)
        self.assertEqual(error_plot.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertGreater(mpimg.imread(error_plot).size, 0)

        args = Namespace(csv_file=str(path), plot=str(error_plot),
                         report=str(error_report), y_error=0.25)
        original_errorbar = matplotlib.axes.Axes.errorbar
        calls = []

        def capture_errorbar(axis, *positional, **kwargs):
            calls.append((positional, kwargs.copy()))
            return original_errorbar(axis, *positional, **kwargs)

        with mock.patch.object(matplotlib.axes.Axes, "errorbar", capture_errorbar):
            with contextlib.redirect_stdout(io.StringIO()):
                main._fit(args)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][:2], ([0.0, 1.0, 2.0], [1.0, 2.0, 4.0]))
        self.assertEqual(calls[0][1]["yerr"], [0.25, 0.25, 0.25])
        error_text = error_report.read_text(encoding="utf-8")
        for line in ("Slope (a): 1.5", "Intercept (b): 0.833333", "R²: 0.964286"):
            self.assertIn(line, error_text)
        self.assertIn("Y-error: 0.25", error_text)
        self.assertEqual(error_plot.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertGreater(mpimg.imread(error_plot).size, 0)

    def test_fit_constant_y_r_squared_undefined(self):
        import matplotlib.image as mpimg

        path = self.csv("1;5\n2;5\n3;5\n")
        plot = self.temp / "constant.png"
        result = self.cli("fit", path, "--plot", plot, "--y-error", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Slope (a): 0", result.stdout)
        self.assertIn("Intercept (b): 5", result.stdout)
        self.assertIn("R²: undefined", result.stdout)
        self.assertEqual(plot.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertGreater(mpimg.imread(plot).size, 0)

    def test_fit_rejects_bad_csv(self):
        cases = {
            "empty": "",
            "one point": "1,2\n",
            "one column": "1\n2\n",
            "three columns": "1,2,3\n4,5,6\n",
            "inconsistent widths": "1,2\n3,4,5\n",
            "missing value": "1,2\n3,\n",
            "same x": "1,2\n1,3\n",
            "nonfinite": "1,2\n2,inf\n",
            "wrong type": "1,2\n2,no\n",
        }
        for label, content in cases.items():
            with self.subTest(case=label, input=content):
                self.assert_rejected(self.cli("fit", self.csv(content), "--plot",
                                              self.temp / "bad.png"))

    def test_invalid_y_error(self):
        path = self.csv("1,2\n2,3\n")
        for value in ("-1", "nan", "inf", "abc", "1,2", ""):
            with self.subTest(y_error=value):
                self.assert_rejected(self.cli("fit", path, "--y-error", value,
                                              "--plot", self.temp / "bad.png"))

    def test_input_path_cannot_be_overwritten(self):
        for command, content, option in (
            ("series", "1\n2\n", "--report"),
            ("fit", "1,2\n2,3\n", "--report"),
            ("fit", "1,2\n2,3\n", "--plot"),
        ):
            with self.subTest(command=command, option=option):
                path = self.csv(content)
                args = [command, path, option, path]
                if command == "fit" and option == "--report":
                    args += ["--plot", self.temp / "safe.png"]
                result = self.cli(*args)
                self.assert_rejected(result)
                self.assertEqual(path.read_text(encoding="utf-8"), content)

    def test_hard_link_to_input_cannot_be_overwritten(self):
        content = "1\n2\n"
        path = self.csv(content)
        alias = self.temp / "alias.txt"
        try:
            os.link(path, alias)
        except OSError as error:
            self.skipTest(f"hard links unavailable: {error}")
        result = self.cli("series", path, "--report", alias)
        self.assertEqual(path.read_text(encoding="utf-8"), content)
        self.assert_rejected(result)

    def test_plot_hard_link_to_input_cannot_be_overwritten(self):
        content = "1,2\n2,3\n"
        path = self.csv(content)
        plot = self.temp / "alias.png"
        try:
            os.link(path, plot)
        except OSError as error:
            self.skipTest(f"hard links unavailable: {error}")
        result = self.cli("fit", path, "--plot", plot)
        self.assertEqual(path.read_text(encoding="utf-8"), content)
        self.assert_rejected(result)

    def test_plot_and_report_hard_links_cannot_collide(self):
        path = self.csv("1,2\n2,3\n")
        report = self.temp / "report.txt"
        report.write_text("original", encoding="utf-8")
        plot = self.temp / "alias.png"
        try:
            os.link(report, plot)
        except OSError as error:
            self.skipTest(f"hard links unavailable: {error}")
        result = self.cli("fit", path, "--plot", plot, "--report", report)
        self.assertEqual(report.read_text(encoding="utf-8"), "original")
        self.assert_rejected(result)

    def test_missing_input_and_unwritable_report_fail_cleanly(self):
        self.assert_rejected(self.cli("series", self.temp / "missing.csv"))
        path = self.csv("1\n2\n")
        self.assert_rejected(self.cli("series", path, "--report", self.temp / "missing" / "report.txt"))


if __name__ == "__main__":
    unittest.main()