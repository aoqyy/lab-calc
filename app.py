import math
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from calc import analyze_series, fit_linear, read_numeric_csv
from main import _same_file_path


_NUMBER = re.compile(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?\Z")
_CSV_ROW_ERROR = re.compile(r"invalid value on CSV row (\d+): (.*)\Z")


def _localized_error(error):
    message = str(error)
    known = {
        "series analysis requires at least two measurements":
            "Для расчёта серии нужно не менее двух измерений.",
        "fit requires at least two data points":
            "Для аппроксимации нужно не менее двух точек.",
        "fit requires at least two distinct x values":
            "Значения x должны различаться хотя бы у двух точек.",
        "series statistics produced a non-finite result":
            "Расчёт дал не конечное число. Проверьте диапазон введённых значений.",
        "fit produced a non-finite result":
            "Расчёт аппроксимации дал не конечное число.",
        "fit produced a non-finite R² value":
            "Расчёт R² дал не конечное число.",
        "fit line produced non-finite values":
            "Значения линии аппроксимации не являются конечными.",
        "CSV rows must have a consistent number of columns":
            "В CSV должны быть строки с одинаковым числом столбцов.",
    }
    if message in known:
        return known[message]
    row_error = _CSV_ROW_ERROR.fullmatch(message)
    if row_error:
        reason = row_error.group(2)
        if reason == "empty numeric value":
            detail = "пустое числовое значение"
        elif reason.startswith("number must be finite"):
            detail = "число должно быть конечным"
        else:
            detail = "некорректное числовое значение"
        return f"В строке CSV {row_error.group(1)}: {detail}."
    if message.startswith("invalid CSV:"):
        return "Не удалось разобрать CSV. Проверьте разделители и формат файла."
    return "Не удалось выполнить расчёт. Проверьте данные и ограничения формата."


def _manual_number(text, line_number):
    value = text.strip()
    if not _NUMBER.fullmatch(value):
        raise ValueError(f"строка {line_number}: «{text.strip()}» — неверное число.")
    if "," in value:
        value = value.replace(",", ".")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"строка {line_number}: число должно быть конечным.")
    return number


def _manual_series(text):
    values = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        values.append(_manual_number(line, line_number))
    return values


def _manual_pairs(text):
    x_values = []
    y_values = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if line.count(";") != 1:
            raise ValueError(
                f"строка {line_number}: укажите ровно одну пару x; y, "
                "разделив значения точкой с запятой."
            )
        x_text, y_text = line.split(";")
        x_values.append(_manual_number(x_text, line_number))
        y_values.append(_manual_number(y_text, line_number))
    return x_values, y_values


class LabCalcApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Анализ измерений")
        self.root.minsize(850, 620)
        self.root.geometry("1080x780")
        self._loading_text = False
        self._imported_paths = {"series": None, "fit": None}
        self._report = None
        self._saved_report_path = None
        self._saved_plot_path = None
        self._figure = None
        self._canvas = None
        self._axis = None

        self.confidence = tk.StringVar(value="0.95")
        self.y_error = tk.StringVar(value="")
        self.confidence.trace_add("write", self._options_changed)
        self.y_error.trace_add("write", self._options_changed)

        notebook = ttk.Notebook(root)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)

        self.series_tab = ttk.Frame(notebook, padding=12)
        self.fit_tab = ttk.Frame(notebook, padding=12)
        notebook.add(self.series_tab, text="Серия измерений")
        notebook.add(self.fit_tab, text="Линейная аппроксимация")

        self._build_series_tab()
        self._build_fit_tab()

    def _build_input(self, parent, title, instruction, height):
        frame = ttk.LabelFrame(parent, text=title, padding=8)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        ttk.Label(frame, text=instruction, wraplength=600).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6)
        )
        text = tk.Text(frame, height=height, wrap="word", undo=True)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        text.grid(row=1, column=0, sticky="nsew")
        scrollbar.grid(row=1, column=1, sticky="ns")
        text.bind("<<Modified>>", lambda event, widget=text: self._text_changed(widget))
        return frame, text

    def _build_series_tab(self):
        parent = self.series_tab
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=3)
        parent.rowconfigure(2, weight=0)
        frame, self.series_input = self._build_input(
            parent,
            "Данные",
            "Введите одно измерение на строке. Десятичный разделитель — точка "
            "или запятая. Пустые строки пропускаются.",
            16,
        )
        frame.grid(row=0, column=0, sticky="nsew")

        controls = ttk.Frame(parent)
        controls.grid(row=1, column=0, sticky="ew", pady=8)
        ttk.Label(controls, text="Уровень доверия (0–1):").pack(side="left")
        confidence_entry = ttk.Entry(controls, textvariable=self.confidence, width=9)
        confidence_entry.pack(side="left", padx=(6, 12))
        ttk.Button(controls, text="Импорт CSV…", command=self._import_series).pack(
            side="left", padx=3
        )
        ttk.Button(controls, text="Рассчитать", command=self._calculate_series).pack(
            side="left", padx=3
        )
        ttk.Button(controls, text="Сохранить отчёт…", command=self._save_report).pack(
            side="left", padx=3
        )
        ttk.Label(
            parent,
            text="Расчёт: среднее, выборочное стандартное отклонение, "
            "ошибка среднего и доверительная погрешность Стьюдента.",
            wraplength=850,
        ).grid(row=2, column=0, sticky="nw", pady=(0, 5))
        self.series_output = self._build_output(parent, row=3)
        parent.rowconfigure(3, weight=1)

    def _build_fit_tab(self):
        parent = self.fit_tab
        parent.columnconfigure(0, weight=1)
        parent.rowconfigure(0, weight=1)
        parent.rowconfigure(3, weight=1)
        frame, self.fit_input = self._build_input(
            parent,
            "Данные",
            "Введите пары x; y — одна пара на строке. Между x и y ровно одна "
            "точка с запятой; десятичный разделитель внутри числа — точка или "
            "запятая. Например: 1,5; 2,7",
            10,
        )
        frame.grid(row=0, column=0, sticky="nsew")

        controls = ttk.Frame(parent)
        controls.grid(row=1, column=0, sticky="ew", pady=8)
        ttk.Label(controls, text="Одинаковая погрешность Y (необязательно):").pack(
            anchor="w"
        )
        ttk.Entry(controls, textvariable=self.y_error, width=10).pack(
            anchor="w", pady=(2, 6)
        )
        buttons = ttk.Frame(controls)
        buttons.pack(anchor="w")
        ttk.Button(buttons, text="Импорт CSV…", command=self._import_fit).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(buttons, text="Рассчитать", command=self._calculate_fit).pack(
            side="left", padx=6
        )
        ttk.Button(buttons, text="Сохранить отчёт…", command=self._save_report).pack(
            side="left", padx=6
        )
        ttk.Button(buttons, text="Сохранить график PNG…", command=self._save_plot).pack(
            side="left", padx=6
        )
        ttk.Label(
            parent,
            text="Строится обычная линейная аппроксимация методом наименьших "
            "квадратов. Погрешность Y отображается как error bars и не "
            "учитывается при подгонке.",
            wraplength=900,
        ).grid(row=2, column=0, sticky="w", pady=(0, 6))

        display = ttk.Panedwindow(parent, orient="vertical")
        display.grid(row=3, column=0, sticky="nsew")
        graph_frame = ttk.LabelFrame(display, text="График", padding=4)
        output_frame = ttk.LabelFrame(display, text="Результат", padding=4)
        display.add(graph_frame, weight=3)
        display.add(output_frame, weight=1)
        output_frame.columnconfigure(0, weight=1)
        output_frame.rowconfigure(0, weight=1)
        self._build_fit_graph(graph_frame)
        self.fit_output = self._build_output(output_frame, row=0)

    def _build_output(self, parent, row):
        frame = ttk.LabelFrame(parent, text="Результат", padding=6)
        frame.grid(row=row, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        output = tk.Text(frame, height=7, wrap="word", state="disabled")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=output.yview)
        output.configure(yscrollcommand=scrollbar.set)
        output.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        return output

    def _build_fit_graph(self, parent):
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure

        self._figure = Figure(figsize=(6, 3.2), dpi=100)
        self._axis = self._figure.add_subplot(111)
        self._axis.set_xlabel("x")
        self._axis.set_ylabel("y")
        self._axis.grid(True, alpha=0.25)
        self._canvas = FigureCanvasTkAgg(self._figure, master=parent)
        self._canvas.get_tk_widget().pack(fill="both", expand=True)
        self._canvas.draw()

    def _text_changed(self, widget):
        if not widget.edit_modified():
            return
        widget.edit_modified(False)
        if self._loading_text:
            return
        if widget is self.series_input or widget is self.fit_input:
            self._clear_results()

    def _options_changed(self, *_):
        if hasattr(self, "series_output"):
            self._clear_results()

    def _set_output(self, widget, text):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def _clear_results(self):
        self._report = None
        self._saved_report_path = None
        self._saved_plot_path = None
        if hasattr(self, "series_output"):
            self._set_output(self.series_output, "")
        if hasattr(self, "fit_output"):
            self._set_output(self.fit_output, "")
        if self._axis is not None:
            self._axis.clear()
            self._axis.set_xlabel("x")
            self._axis.set_ylabel("y")
            self._axis.grid(True, alpha=0.25)
            self._canvas.draw_idle()

    def _import_csv(self, expected_columns, input_widget):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Выберите CSV-файл без заголовка",
            filetypes=(("CSV-файлы", "*.csv"), ("Все файлы", "*.*")),
        )
        if not path:
            return
        self._clear_results()
        try:
            identity_before = self._file_identity(os.stat(path))
            rows = read_numeric_csv(path)
            for row_number, row in enumerate(rows, start=1):
                if len(row) != expected_columns:
                    raise ValueError(
                        f"строка {row_number}: ожидалось столбцов "
                        f"{expected_columns}, найдено {len(row)}."
                    )
            identity_after = self._file_identity(os.stat(path))
            if identity_before != identity_after:
                raise ValueError(
                    "CSV-файл изменился во время импорта. Повторите импорт."
                )
            if expected_columns == 1:
                content = "\n".join(repr(row[0]) for row in rows)
            else:
                content = "\n".join(f"{row[0]!r}; {row[1]!r}" for row in rows)
            self._loading_text = True
            input_widget.delete("1.0", "end")
            input_widget.insert("1.0", content)
            input_widget.edit_modified(False)
            self._loading_text = False
            source_key = "series" if input_widget is self.series_input else "fit"
            self._imported_paths[source_key] = (
                os.path.abspath(path),
                identity_after,
            )
        except (OSError, ValueError) as error:
            self._loading_text = False
            message = (
                "Не удалось открыть CSV-файл. Проверьте путь и права доступа."
                if isinstance(error, OSError)
                else _localized_error(error)
            )
            messagebox.showerror("Ошибка импорта", message, parent=self.root)

    @staticmethod
    def _file_identity(stat_result):
        return stat_result.st_dev, stat_result.st_ino

    def _import_series(self):
        self._import_csv(1, self.series_input)

    def _import_fit(self):
        self._import_csv(2, self.fit_input)

    def _confidence_value(self):
        text = self.confidence.get().strip()
        if not _NUMBER.fullmatch(text):
            raise ValueError("Уровень доверия должен быть числом от 0 до 1.")
        value = float(text.replace(",", "."))
        if not math.isfinite(value) or not 0 < value < 1:
            raise ValueError("Уровень доверия должен быть строго между 0 и 1.")
        return value

    def _y_error_value(self):
        text = self.y_error.get().strip()
        if not text:
            return None
        if not _NUMBER.fullmatch(text):
            raise ValueError("Погрешность Y должна быть конечным числом не меньше нуля.")
        value = float(text.replace(",", "."))
        if not math.isfinite(value) or value < 0:
            raise ValueError("Погрешность Y должна быть конечным числом не меньше нуля.")
        return value

    def _calculate_series(self):
        self._clear_results()
        try:
            values = _manual_series(self.series_input.get("1.0", "end-1c"))
            confidence = self._confidence_value()
            result = analyze_series(values, confidence)
            report = "\n".join(
                (
                    f"Количество измерений: {result['count']}",
                    f"Среднее: {result['mean']:.6g}",
                    f"Стандартное отклонение (выборочное): {result['std']:.6g}",
                    f"Стандартное отклонение среднего: {result['std_of_means']:.6g}",
                    f"Доверительная погрешность ({confidence:g}): "
                    f"{result['confidence_error']:.6g}",
                )
            )
            self._report = report
            self._set_output(self.series_output, report)
        except (ValueError, OverflowError) as error:
            messagebox.showerror(
                "Не удалось рассчитать", _localized_error(error), parent=self.root
            )

    def _calculate_fit(self):
        self._clear_results()
        try:
            x_values, y_values = _manual_pairs(self.fit_input.get("1.0", "end-1c"))
            y_error = self._y_error_value()
            result = fit_linear(x_values, y_values)
            slope = result["slope"]
            intercept = result["intercept"]
            r_squared = result["r_squared"]
            report_lines = [
                f"Количество точек: {len(x_values)}",
                f"Наклон (a): {slope:.6g}",
                f"Пересечение с осью Y (b): {intercept:.6g}",
                f"Аппроксимация: y = {slope:.6g}·x + {intercept:.6g}",
                "R²: не определён (все значения Y одинаковы)"
                if r_squared is None
                else f"R²: {r_squared:.6g}",
            ]
            if y_error is not None:
                report_lines.append(
                    f"Погрешность Y: {y_error:.6g} "
                    "(только для графика; аппроксимация невзвешенная)"
                )
            self._report = "\n".join(report_lines)
            self._set_output(self.fit_output, self._report)
            self._draw_fit(x_values, y_values, result["fitted_ends"], y_error)
        except (ValueError, OverflowError) as error:
            messagebox.showerror(
                "Не удалось рассчитать", _localized_error(error), parent=self.root
            )

    def _draw_fit(self, x_values, y_values, fitted_ends, y_error):
        self._axis.clear()
        if y_error is None:
            self._axis.scatter(x_values, y_values, label="Измерения")
        else:
            self._axis.errorbar(
                x_values,
                y_values,
                yerr=[y_error] * len(y_values),
                fmt="o",
                capsize=3,
                label="Измерения",
            )
        self._axis.plot(
            [min(x_values), max(x_values)],
            fitted_ends,
            label="Линейная аппроксимация",
        )
        self._axis.set_xlabel("x")
        self._axis.set_ylabel("y")
        self._axis.grid(True, alpha=0.25)
        self._axis.legend()
        self._figure.tight_layout()
        self._canvas.draw_idle()

    def _check_export_path(self, path, other_path=None):
        try:
            target_identity = self._file_identity(os.stat(path))
        except FileNotFoundError:
            target_identity = None
        except OSError as error:
            raise ValueError(
                f"Не удалось проверить файл для сохранения: {error}"
            ) from error

        for source in self._imported_paths.values():
            if not source:
                continue
            source_path, source_identity = source
            try:
                same_path = _same_file_path(source_path, path)
            except ValueError as error:
                raise ValueError(
                    f"Не удалось проверить исходный CSV: {error}"
                ) from error
            if same_path or target_identity == source_identity:
                raise ValueError("Нельзя сохранять поверх импортированного CSV-файла.")

        if other_path:
            try:
                if _same_file_path(other_path, path):
                    raise ValueError("Файл отчёта и PNG-график должны иметь разные пути.")
            except ValueError as error:
                if str(error).startswith("Файл отчёта"):
                    raise
                raise ValueError(
                    f"Не удалось проверить пути сохранения: {error}"
                ) from error

    def _save_report(self):
        if self._report is None:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Сохранить отчёт",
            defaultextension=".txt",
            filetypes=(("Текстовые файлы", "*.txt"), ("Все файлы", "*.*")),
        )
        if not path:
            return
        try:
            self._check_export_path(path, self._saved_plot_path)
            with open(path, "w", encoding="utf-8", newline="") as file:
                file.write(self._report + "\n")
        except (OSError, ValueError) as error:
            message = (
                "Не удалось сохранить отчёт. Проверьте путь и права доступа."
                if isinstance(error, OSError)
                else str(error)
            )
            messagebox.showerror("Не удалось сохранить отчёт", message, parent=self.root)
            return
        self._saved_report_path = path
        messagebox.showinfo("Отчёт сохранён", "Отчёт успешно сохранён.", parent=self.root)

    def _save_plot(self):
        if self._report is None or self._axis is None or not self._axis.has_data():
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Сохранить график",
            defaultextension=".png",
            filetypes=(("Изображение PNG", "*.png"), ("Все файлы", "*.*")),
        )
        if not path:
            return
        try:
            self._check_export_path(path, self._saved_report_path)
            self._figure.savefig(path, format="png")
        except (OSError, ValueError) as error:
            message = (
                "Не удалось сохранить график. Проверьте путь и права доступа."
                if isinstance(error, OSError)
                else str(error)
            )
            messagebox.showerror("Не удалось сохранить график", message, parent=self.root)
            return
        self._saved_plot_path = path
        messagebox.showinfo("График сохранён", "График успешно сохранён в PNG.", parent=self.root)


def main():
    root = tk.Tk()
    LabCalcApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
