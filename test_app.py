import importlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest import mock

from calc import analyze_series, fit_linear


ROOT = Path(__file__).resolve().parent


class ImportAndCliTests(unittest.TestCase):
    def test_import_app_without_opening_a_window(self):
        with mock.patch("tkinter.Tk") as constructor:
            module = importlib.import_module("app")
        constructor.assert_not_called()
        self.assertTrue(callable(module.LabCalcApp))
        self.assertTrue(callable(module.main))

    def test_cli_agrees_with_public_calculation_api(self):
        with tempfile.TemporaryDirectory() as directory:
            temp = Path(directory)
            series = temp / "series.csv"
            series.write_text('"1,0"\n"2,0"\n"3,0"\n', encoding="utf-8")
            fit = temp / "fit.csv"
            fit.write_text("0;1\n1;2\n2;4\n", encoding="utf-8")
            env = dict(os.environ, PYTHONIOENCODING="utf-8",
                       PYTHONDONTWRITEBYTECODE="1")

            def cli(*args):
                result = subprocess.run(
                    [sys.executable, str(ROOT / "main.py"), *map(str, args)],
                    cwd=temp, env=env, capture_output=True, text=True,
                    encoding="utf-8", timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            stats = analyze_series([1., 2., 3.], 0.95)
            output = cli("series", series)
            for label, key in (("Mean", "mean"), ("Std", "std"),
                               ("Std of means", "std_of_means"),
                               ("Confidence (0.95) error", "confidence_error")):
                self.assertIn(f"{label}: {stats[key]:.6g}\n", output)
            result = fit_linear([0., 1., 2.], [1., 2., 4.])
            output = cli("fit", fit, "--plot", temp / "fit.png")
            for label, key in (("Slope (a)", "slope"),
                               ("Intercept (b)", "intercept"), ("R²", "r_squared")):
                self.assertIn(f"{label}: {result[key]:.6g}\n", output)


class TkIntegrationTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk display unavailable: {error}")
        self.addCleanup(self.root.destroy)
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.temp = Path(self.tempdir.name)
        import app
        self.app = app.LabCalcApp(self.root)
        self.dialog_open = self.enterContext(mock.patch("app.filedialog.askopenfilename"))
        self.dialog_save = self.enterContext(mock.patch("app.filedialog.asksaveasfilename"))
        self.errors = self.enterContext(mock.patch("app.messagebox.showerror"))
        self.infos = self.enterContext(mock.patch("app.messagebox.showinfo"))
        self.root.update()
        self.assertTrue(self.root.winfo_ismapped(), "real Tk window must be displayed")

    def select(self, tab):
        notebook = next(w for w in self.root.winfo_children() if isinstance(w, ttk.Notebook))
        notebook.select(tab)
        self.root.update()

    def button(self, parent, text):
        def walk(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button) and child.cget("text") == text:
                    return child
                found = walk(child)
                if found is not None:
                    return found
        result = walk(parent)
        self.assertIsNotNone(result, text)
        result.invoke()
        self.root.update()

    def control(self, parent, widget_type, text):
        def walk(widget):
            for child in widget.winfo_children():
                if isinstance(child, widget_type) and child.cget("text") == text:
                    return child
                found = walk(child)
                if found is not None:
                    return found
        result = walk(parent)
        self.assertIsNotNone(result, text)
        result.invoke()
        self.root.update()

    def input(self, widget, text):
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        self.root.update()

    def output(self, widget):
        return widget.get("1.0", "end-1c")

    def import_csv(self, tab, path):
        self.dialog_open.return_value = str(path)
        self.button(tab, "Импорт CSV…")

    def save(self, tab, button, path):
        self.dialog_save.return_value = str(path)
        self.button(tab, button)

    def test_series_manual_results_report_and_option_invalidation(self):
        a = self.app
        self.input(a.series_input, " 1,0\n\n2\n3,0 ")
        a.confidence.set("0,95")
        self.root.update()
        self.button(a.series_tab, "Рассчитать")
        values = analyze_series([1., 2., 3.], 0.95)
        report = self.output(a.series_output)
        for line in (f"Количество измерений: {values['count']}",
                     f"Среднее: {values['mean']:.6g}",
                     f"Стандартное отклонение (выборочное): {values['std']:.6g}",
                     f"Стандартное отклонение среднего: {values['std_of_means']:.6g}",
                     f"Доверительная погрешность (0.95): {values['confidence_error']:.6g}"):
            self.assertIn(line, report)
        path = self.temp / "report.txt"
        self.save(a.series_tab, "Сохранить отчёт…", path)
        self.assertEqual(path.read_text(encoding="utf-8"), report + "\n")
        a.confidence.set("0,9")
        self.root.update()
        self.assertEqual(self.output(a.series_output), "")
        self.dialog_save.reset_mock()
        self.button(a.series_tab, "Сохранить отчёт…")
        self.dialog_save.assert_not_called()

    def test_fit_plot_errorbars_png_report_and_edit_invalidation(self):
        from matplotlib.container import ErrorbarContainer
        a = self.app
        self.select(a.fit_tab)
        self.assertTrue(a._canvas.get_tk_widget().winfo_ismapped())
        self.input(a.fit_input, "0;1\n1,0;2\n2;4,0")
        a.y_error.set("0,25")
        self.root.update()
        self.button(a.fit_tab, "Рассчитать")
        result = fit_linear([0., 1., 2.], [1., 2., 4.])
        report = self.output(a.fit_output)
        for line in (f"Наклон (a): {result['slope']:.6g}",
                     f"Пересечение с осью Y (b): {result['intercept']:.6g}",
                     f"R²: {result['r_squared']:.6g}", "Погрешность Y: 0.25"):
            self.assertIn(line, report)
        self.assertIn("Предупреждений диагностики:", report)
        self.assertIn("Правило выбросов:", report)
        self.assertIn("Остаток 3:", report)
        bars = [c for c in a._axis.containers if isinstance(c, ErrorbarContainer)]
        self.assertEqual(len(bars), 1)
        segments = bars[0].lines[2][0].get_segments()
        self.assertEqual(len(segments), 3)
        for segment, x, y in zip(segments, [0, 1, 2], [1, 2, 4]):
            self.assertEqual(segment.tolist(), [[x, y - .25], [x, y + .25]])
        line = next(line for line in a._axis.lines
                    if line.get_label() == "Линейная аппроксимация")
        self.assertEqual(list(line.get_xdata()), [0., 2.])
        self.assertEqual(list(line.get_ydata()), list(result["fitted_ends"]))
        png = self.temp / "fit.png"
        report_path = self.temp / "fit.txt"
        self.save(a.fit_tab, "Сохранить график PNG…", png)
        self.save(a.fit_tab, "Сохранить отчёт…", report_path)
        self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(report_path.read_text(encoding="utf-8"), report + "\n")
        self.input(a.fit_input, "1;2")
        self.assertEqual(self.output(a.fit_output), "")
        self.assertFalse(a._axis.has_data())
        self.dialog_save.reset_mock()
        self.button(a.fit_tab, "Сохранить график PNG…")
        self.dialog_save.assert_not_called()

    def test_large_series_and_constant_y_fit(self):
        a = self.app
        self.input(a.series_input, "1\n" * 10000)
        self.button(a.series_tab, "Рассчитать")
        self.assertIn("Количество измерений: 10000", self.output(a.series_output))
        self.assertIn("Среднее: 1", self.output(a.series_output))
        self.assertIn("Стандартное отклонение (выборочное): 0",
                      self.output(a.series_output))
        self.select(a.fit_tab)
        self.input(a.fit_input, "1;5\n2;5\n3;5")
        self.button(a.fit_tab, "Рассчитать")
        self.assertIn("R²: не определён", self.output(a.fit_output))
        self.assertTrue(a._axis.has_data())
        self.assertEqual(len(a._axis.containers), 0)

    def test_validation_clears_previous_result(self):
        a = self.app
        cases = [
            ("", "0.95"), ("1", "0.95"), ("1\nabc", "0.95"),
            ("1\nnan", "0.95"), ("1\ninf", "0.95"),
            ("1\n1e999", "0.95"), ("1e308\n-1e308", "0.95"),
            ("1\n2", "0"), ("1\n2", "1"), ("1\n2", "nan"),
            ("1\n2", "1e999"), ("1\n2", "wrong"),
        ]
        for text, confidence in cases:
            with self.subTest(text=text, confidence=confidence):
                a.confidence.set("0.95")
                self.input(a.series_input, "1\n2")
                self.button(a.series_tab, "Рассчитать")
                self.assertTrue(self.output(a.series_output))
                self.input(a.series_input, text)
                a.confidence.set(confidence)
                self.root.update()
                self.errors.reset_mock()
                self.button(a.series_tab, "Рассчитать")
                self.errors.assert_called_once()
                self.assertEqual(self.output(a.series_output), "")
        self.select(a.fit_tab)
        for text, error in [("", ""), ("1;2", ""), ("1;2\n1;3", ""),
                            ("1;2\n2", ""), ("1;2;3\n2;4", ""),
                            ("1;2\n2;nan", ""), ("1;2\n2;1e999", ""),
                            ("1;2\n2;3", "-1"), ("1;2\n2;3", "inf"),
                            ("1;2\n2;3", "wrong"), ("1;2\n2;3", "1e999")]:
            with self.subTest(text=text, y_error=error):
                self.input(a.fit_input, text)
                a.y_error.set(error)
                self.root.update()
                self.errors.reset_mock()
                self.button(a.fit_tab, "Рассчитать")
                self.errors.assert_called_once()
                self.assertEqual(self.output(a.fit_output), "")
                self.assertFalse(a._axis.has_data())

    def test_csv_import_cancel_and_errors(self):
        a = self.app
        series = self.temp / "series.csv"
        series.write_text('"1,5"\n"2,5"\n', encoding="utf-8")
        self.import_csv(a.series_tab, series)
        self.assertEqual(self.output(a.series_input), "1.5\n2.5")
        self.button(a.series_tab, "Рассчитать")
        self.assertIn("Среднее: 2", self.output(a.series_output))
        self.dialog_open.return_value = ""
        self.button(a.series_tab, "Импорт CSV…")
        self.assertIn("Среднее: 2", self.output(a.series_output))
        bad = self.temp / "bad.csv"
        for content in ("", "1;2\n3;4\n", "1\nnan\n", "1\nabc\n"):
            with self.subTest(content=content):
                bad.write_text(content, encoding="utf-8")
                self.errors.reset_mock()
                self.import_csv(a.series_tab, bad)
                self.errors.assert_called_once()
                self.assertEqual(self.output(a.series_output), "")
        self.errors.reset_mock()
        self.import_csv(a.series_tab, self.temp / "missing.csv")
        self.errors.assert_called_once()
        fit = self.temp / "fit.csv"
        fit.write_text("0,5;2,5\n1,5;4,5\n", encoding="utf-8")
        self.select(a.fit_tab)
        self.import_csv(a.fit_tab, fit)
        self.assertEqual(self.output(a.fit_input), "0.5; 2.5\n1.5; 4.5")
        self.button(a.fit_tab, "Рассчитать")
        self.assertIn("Наклон (a): 2", self.output(a.fit_output))

    def test_export_cancellation_errors_and_alias_protection(self):
        a = self.app
        self.select(a.fit_tab)
        source = self.temp / "source.csv"
        content = b"0;1\n1;2\n2;4\n"
        source.write_bytes(content)
        link = self.temp / "source-hardlink.csv"
        os.link(source, link)
        self.import_csv(a.fit_tab, source)
        self.button(a.fit_tab, "Рассчитать")
        for button in ("Сохранить отчёт…", "Сохранить график PNG…"):
            for target in (source, link):
                with self.subTest(button=button, target=target.name):
                    self.errors.reset_mock()
                    self.save(a.fit_tab, button, target)
                    self.errors.assert_called_once()
                    self.assertEqual(source.read_bytes(), content)
            self.errors.reset_mock()
            self.save(a.fit_tab, button, "")
            self.errors.assert_not_called()
            self.save(a.fit_tab, button, self.temp / "missing" / "output")
            self.errors.assert_called_once()
        report = self.temp / "report.txt"
        self.save(a.fit_tab, "Сохранить отчёт…", report)
        before = report.read_bytes()
        self.errors.reset_mock()
        self.save(a.fit_tab, "Сохранить график PNG…", report)
        self.errors.assert_called_once()
        self.assertEqual(report.read_bytes(), before)

    def test_hardlink_protected_after_imported_path_deleted_or_renamed(self):
        a = self.app
        self.select(a.fit_tab)
        self.assertTrue(a._canvas.get_tk_widget().winfo_ismapped())
        content = b"0;1\n1;2\n2;4\n"
        for action in ("delete", "rename"):
            with self.subTest(action=action):
                source = self.temp / (action + "-source.csv")
                alias = self.temp / (action + "-hardlink.csv")
                source.write_bytes(content)
                os.link(source, alias)
                self.errors.reset_mock()
                self.import_csv(a.fit_tab, source)
                self.errors.assert_not_called()
                self.assertEqual(self.output(a.fit_input), "0.0; 1.0\n1.0; 2.0\n2.0; 4.0")
                if action == "delete":
                    source.unlink()
                else:
                    source.rename(self.temp / "renamed.csv")
                self.assertFalse(source.exists())
                self.assertEqual(alias.read_bytes(), content)
                self.button(a.fit_tab, "Рассчитать")
                self.assertIn("Наклон (a): 1.5", self.output(a.fit_output))
                for button in ("Сохранить отчёт…", "Сохранить график PNG…"):
                    with self.subTest(action=action, button=button):
                        self.errors.reset_mock()
                        self.infos.reset_mock()
                        self.save(a.fit_tab, button, alias)
                        self.errors.assert_called_once()
                        self.assertIn("Нельзя сохранять поверх импортированного CSV",
                                      self.errors.call_args.args[1])
                        self.infos.assert_not_called()
                        self.assertEqual(alias.read_bytes(), content)
                report = self.temp / (action + "-report.txt")
                png = self.temp / (action + "-plot.png")
                self.errors.reset_mock()
                self.save(a.fit_tab, "Сохранить отчёт…", report)
                self.save(a.fit_tab, "Сохранить график PNG…", png)
                self.errors.assert_not_called()
                self.assertEqual(report.read_text(encoding="utf-8"),
                                 self.output(a.fit_output) + "\n")
                self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_other_tab_edit_does_not_unprotect_imported_csv(self):
        a = self.app
        source = self.temp / "source.csv"
        original = b"1\n2\n"
        source.write_bytes(original)
        self.import_csv(a.series_tab, source)
        self.select(a.fit_tab)
        self.input(a.fit_input, "0;1\n1;2")
        self.select(a.series_tab)
        self.button(a.series_tab, "Рассчитать")
        self.errors.reset_mock()
        self.save(a.series_tab, "Сохранить отчёт…", source)
        self.assertEqual(source.read_text(encoding="utf-8"), original.decode(),
                         "editing the other tab must not permit overwriting imported CSV")
        self.errors.assert_called_once()

    def test_failed_import_does_not_unprotect_existing_csv(self):
        a = self.app
        source = self.temp / "source.csv"
        original = "1\n2\n"
        source.write_text(original, encoding="utf-8", newline="")
        self.import_csv(a.series_tab, source)
        self.import_csv(a.series_tab, self.temp / "missing.csv")
        self.errors.assert_called_once()
        self.assertEqual(self.output(a.series_input), "1.0\n2.0")
        self.button(a.series_tab, "Рассчитать")
        self.errors.reset_mock()
        self.save(a.series_tab, "Сохранить отчёт…", source)
        self.assertEqual(source.read_text(encoding="utf-8"), original,
                         "failed import must not unprotect the still-loaded CSV")
        self.errors.assert_called_once()

    def test_both_sources_remain_protected_after_edits_failures_and_cancellation(self):
        a = self.app
        series = self.temp / "series.csv"
        fit = self.temp / "fit.csv"
        originals = {series: b"1\n2\n", fit: b"0;1\n1;2\n"}
        aliases = []
        for source, content in originals.items():
            source.write_bytes(content)
            alias = self.temp / (source.stem + "-hardlink.csv")
            os.link(source, alias)
            aliases.append(alias)

        self.import_csv(a.series_tab, series)
        self.select(a.fit_tab)
        self.import_csv(a.fit_tab, fit)
        self.input(a.series_input, "2\n3")
        self.input(a.fit_input, "0;2\n1;4")

        for tab in (a.series_tab, a.fit_tab):
            with self.subTest(tab=str(tab), action="failed and cancelled import"):
                self.select(tab)
                self.errors.reset_mock()
                self.import_csv(tab, self.temp / "missing.csv")
                self.errors.assert_called_once()
                self.errors.reset_mock()
                self.import_csv(tab, "")
                self.errors.assert_not_called()

        for tab, output, buttons in (
            (a.series_tab, a.series_output, ("Сохранить отчёт…",)),
            (a.fit_tab, a.fit_output,
             ("Сохранить отчёт…", "Сохранить график PNG…")),
        ):
            self.select(tab)
            self.button(tab, "Рассчитать")
            report = self.output(output)
            self.assertTrue(report)
            self.errors.reset_mock()
            self.import_csv(tab, "")
            self.errors.assert_not_called()
            self.assertEqual(self.output(output), report)
            for button in buttons:
                self.errors.reset_mock()
                self.infos.reset_mock()
                self.save(tab, button, "")
                self.errors.assert_not_called()
                self.infos.assert_not_called()
                self.assertEqual(self.output(output), report)
                for target in (*originals, *aliases):
                    with self.subTest(tab=str(tab), button=button, target=target.name):
                        self.errors.reset_mock()
                        self.infos.reset_mock()
                        self.save(tab, button, target)
                        self.errors.assert_called_once()
                        self.infos.assert_not_called()
                        for source, content in originals.items():
                            self.assertEqual(source.read_bytes(), content)

    def test_formula_units_template_and_weighted_fit_controls(self):
        a = self.app
        self.select(a.formula_tab)
        a.formula_expression.set("x**2")
        self.input(a.formula_values, "x=3")
        self.input(a.formula_uncertainties, "x=0.1")
        self.button(a.formula_tab, "Рассчитать формулу")
        self.assertIn("Результат: 9", self.output(a.formula_output))
        self.assertIn("Неопределённость: 0.6000000000000001",
                      self.output(a.formula_output))
        a.formula_expression.set("__import__('os')")
        self.errors.reset_mock()
        self.button(a.formula_tab, "Рассчитать формулу")
        self.errors.assert_called_once()

        self.select(a.units_tab)
        a.conversion_value.set("0")
        a.source_unit.set("°C")
        a.target_unit.set("K")
        self.button(a.units_tab, "Преобразовать")
        self.assertIn("0 °C = 273.15 K", self.output(a.units_output))
        a.target_unit.set("kg")
        self.errors.reset_mock()
        self.button(a.units_tab, "Преобразовать")
        self.errors.assert_called_once()

        self.select(a.template_tab)
        selector = next(
            widget for widget in a.template_tab.winfo_children()
            if isinstance(widget, ttk.Combobox)
        )
        selector.set("basic_mechanics")
        selector.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.input(a.template_inputs, "distance=20\ntime=4")
        self.button(a.template_tab, "Рассчитать шаблон")
        self.assertIn("speed = 5 m/s", self.output(a.template_output))

        self.select(a.fit_tab)
        self.control(
            a.fit_tab, ttk.Checkbutton,
            "Взвешенная аппроксимация (в каждой строке x; y; σ, σ > 0)",
        )
        self.input(a.fit_input, "0; 1; 1\n1; 3; 2\n2; 5; 1")
        self.button(a.fit_tab, "Рассчитать")
        output = self.output(a.fit_output)
        self.assertIn("Наклон (a): 2", output)
        self.assertIn("Пересечение с осью Y (b): 1", output)
        self.assertIn("Взвешенная аппроксимация", output)
        self.assertIn("Стандартная ошибка наклона:", output)
        self.assertEqual(len(a._axis.containers), 1)

    def test_formula_conversion_and_template_results_clear_on_edits_and_failures(self):
        a = self.app
        self.select(a.formula_tab)
        a.formula_expression.set("x+1")
        self.input(a.formula_values, "x=2")
        self.button(a.formula_tab, "Рассчитать формулу")
        self.assertIn("Результат: 3", self.output(a.formula_output))
        a.formula_expression.set("x+2")
        self.assertEqual(self.output(a.formula_output), "")
        self.input(a.formula_values, "x=bad")
        self.button(a.formula_tab, "Рассчитать формулу")
        self.errors.assert_called_once()
        self.assertEqual(self.output(a.formula_output), "")

        self.select(a.units_tab)
        a.conversion_value.set("1")
        a.source_unit.set("m")
        a.target_unit.set("cm")
        self.button(a.units_tab, "Преобразовать")
        self.assertIn("1 m = 100 cm", self.output(a.units_output))
        a.conversion_value.set("not-a-number")
        self.assertEqual(self.output(a.units_output), "")
        self.errors.reset_mock()
        self.button(a.units_tab, "Преобразовать")
        self.errors.assert_called_once()
        self.assertEqual(self.output(a.units_output), "")

        self.select(a.template_tab)
        a.template_name.set("basic_mechanics")
        self.input(a.template_inputs, "distance=20\ntime=4")
        self.button(a.template_tab, "Рассчитать шаблон")
        self.assertIn("speed = 5 m/s", self.output(a.template_output))
        self.input(a.template_inputs, "distance=-1\ntime=4")
        self.assertEqual(self.output(a.template_output), "")
        self.errors.reset_mock()
        self.button(a.template_tab, "Рассчитать шаблон")
        self.errors.assert_called_once()
        self.assertEqual(self.output(a.template_output), "")

    def test_pdf_export_error_bars_and_repeated_destination_is_no_clobber(self):
        from matplotlib.container import ErrorbarContainer

        a = self.app
        self.select(a.fit_tab)
        self.input(a.fit_input, "0;1\n1;2\n2;4")
        a.y_error.set("0.25")
        self.button(a.fit_tab, "Рассчитать")
        self.assertEqual(
            len([item for item in a._axis.containers
                 if isinstance(item, ErrorbarContainer)]), 1
        )
        ordinary_pdf = self.temp / "ordinary-gui.pdf"
        self.save(a.fit_tab, "Экспорт PDF…", ordinary_pdf)
        self.assertTrue(ordinary_pdf.read_bytes().startswith(b"%PDF-"))
        original = ordinary_pdf.read_bytes()

        # A second export to exactly the same destination must fail without
        # replacing the first complete PDF.
        self.errors.reset_mock()
        self.save(a.fit_tab, "Экспорт PDF…", ordinary_pdf)
        self.errors.assert_called_once()
        self.assertEqual(ordinary_pdf.read_bytes(), original)

        self.control(
            a.fit_tab, ttk.Checkbutton,
            "Взвешенная аппроксимация (в каждой строке x; y; σ, σ > 0)",
        )
        self.input(a.fit_input, "0;1;0.1\n1;2;0.2\n2;4;0.3")
        self.button(a.fit_tab, "Рассчитать")
        self.assertEqual(
            len([item for item in a._axis.containers
                 if isinstance(item, ErrorbarContainer)]), 1
        )
        weighted_pdf = self.temp / "weighted-gui.pdf"
        self.save(a.fit_tab, "Экспорт PDF…", weighted_pdf)
        self.assertTrue(weighted_pdf.read_bytes().startswith(b"%PDF-"))


if __name__ == "__main__":
    unittest.main()
