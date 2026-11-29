import math
import os
import re
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from calc import analyze_series, fit_linear, read_numeric_csv
from main import _same_file_path
from diagnostics import analyze_residuals
from formula import evaluate_formula
from regression import fit_weighted_linear
from reports import create_pdf_report
from templates import calculate_template, get_template, list_templates
from units import convert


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
        "weighted fit covariance is not representable":
            "Ковариацию взвешенной аппроксимации нельзя представить с доступной точностью.",
        "weighted fit standard errors are not representable":
            "Стандартные ошибки взвешенной аппроксимации нельзя представить с доступной точностью.",
        "weighted fit confidence intervals are not representable":
            "Доверительные интервалы нельзя представить с доступной точностью.",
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


def _manual_triplets(text):
    x_values, y_values, sigmas = [], [], []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if line.count(";") != 2:
            raise ValueError(
                f"строка {line_number}: взвешенный формат — x; y; σ, "
                "ровно три числа через точку с запятой."
            )
        x_text, y_text, sigma_text = line.split(";")
        x_values.append(_manual_number(x_text, line_number))
        y_values.append(_manual_number(y_text, line_number))
        sigma = _manual_number(sigma_text, line_number)
        if sigma <= 0:
            raise ValueError(f"строка {line_number}: σ должна быть положительным числом.")
        sigmas.append(sigma)
    return x_values, y_values, sigmas


def _manual_assignments(text, description):
    values = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        if line.count("=") != 1:
            raise ValueError(f"строка {line_number}: формат NAME=число.")
        name, raw = line.split("=", 1)
        name = name.strip()
        if not name.isidentifier() or name in values:
            raise ValueError(f"строка {line_number}: имя переменной неверно или повторяется.")
        values[name] = _manual_number(raw, line_number)
    return values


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
        self._saved_pdf_path = None
        self._series_data = None
        self._fit_data = None
        self._fit_result = None
        self._fit_diagnostics = None
        self._figure = None
        self._canvas = None
        self._axis = None

        self.confidence = tk.StringVar(value="0.95")
        self.y_error = tk.StringVar(value="")
        self.weighted_fit = tk.BooleanVar(value=False)
        self.weighted_confidence = tk.StringVar(value="0.95")
        self.confidence.trace_add("write", self._options_changed)
        self.y_error.trace_add("write", self._options_changed)
        self.weighted_confidence.trace_add("write", self._options_changed)

        notebook = ttk.Notebook(root)
        self.notebook = notebook
        notebook.pack(fill="both", expand=True, padx=10, pady=10)

        self.series_tab = ttk.Frame(notebook, padding=12)
        self.fit_tab = ttk.Frame(notebook, padding=12)
        self.formula_tab = ttk.Frame(notebook, padding=12)
        self.units_tab = ttk.Frame(notebook, padding=12)
        self.template_tab = ttk.Frame(notebook, padding=12)
        notebook.add(self.series_tab, text="Серия измерений")
        notebook.add(self.fit_tab, text="Линейная аппроксимация")
        notebook.add(self.formula_tab, text="Формула")
        notebook.add(self.units_tab, text="Перевод единиц")
        notebook.add(self.template_tab, text="Шаблоны")

        self._build_series_tab()
        self._build_fit_tab()
        self._build_formula_tab()
        self._build_units_tab()
        self._build_template_tab()
        style = ttk.Style(root)
        style.configure("TLabelframe", padding=2)
        style.configure("TButton", padding=(7, 3))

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
        ttk.Button(controls, text="Экспорт PDF…", command=self._save_pdf).pack(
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
        ttk.Checkbutton(
            controls, text="Взвешенная аппроксимация (в каждой строке x; y; σ, σ > 0)",
            variable=self.weighted_fit, command=self._fit_mode_changed,
        ).pack(anchor="w", pady=(0, 5))
        confidence_row = ttk.Frame(controls)
        confidence_row.pack(anchor="w", pady=(0, 5))
        ttk.Label(confidence_row, text="Уровень доверия взвешенного расчёта (0–1):").pack(side="left")
        ttk.Entry(confidence_row, textvariable=self.weighted_confidence, width=9).pack(
            side="left", padx=5)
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
        ttk.Button(buttons, text="Экспорт PDF…", command=self._save_pdf).pack(
            side="left", padx=6
        )
        self.fit_help = ttk.Label(
            parent,
            text="Строится обычная линейная аппроксимация методом наименьших "
            "квадратов. Общая погрешность Y отображается на графике и не "
            "учитывается при подгонке.",
            wraplength=900,
        )
        self.fit_help.grid(row=2, column=0, sticky="w", pady=(0, 6))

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

    def _build_formula_tab(self):
        parent = self.formula_tab
        parent.columnconfigure(0, weight=1)
        ttk.Label(parent, text="Безопасное выражение: числа, переменные, + − × ÷, **; "
                               "функции sqrt, sin, cos, tan, exp, log, abs.",
                  wraplength=850).grid(row=0, column=0, sticky="w")
        self.formula_expression = tk.StringVar()
        ttk.Entry(parent, textvariable=self.formula_expression).grid(
            row=1, column=0, sticky="ew", pady=5)
        ttk.Label(parent, text="Значения переменных (по одному NAME=число на строке):").grid(
            row=2, column=0, sticky="w")
        self.formula_values = tk.Text(parent, height=5, wrap="word")
        self.formula_values.grid(row=3, column=0, sticky="ew", pady=4)
        ttk.Label(parent, text="Стандартные неопределённости (необязательно, NAME=число):").grid(
            row=4, column=0, sticky="w")
        self.formula_uncertainties = tk.Text(parent, height=4, wrap="word")
        self.formula_uncertainties.grid(row=5, column=0, sticky="ew", pady=4)
        ttk.Button(parent, text="Рассчитать формулу", command=self._calculate_formula).grid(
            row=6, column=0, sticky="w", pady=5)
        self.formula_output = self._build_output(parent, row=7)
        self.formula_expression.trace_add(
            "write", lambda *_: self._set_output(self.formula_output, ""))
        for widget in (self.formula_values, self.formula_uncertainties):
            widget.bind("<<Modified>>", self._service_text_changed)

    def _build_units_tab(self):
        parent = self.units_tab
        units = ("m", "cm", "mm", "km", "kg", "g", "s", "min", "h", "A",
                 "mA", "V", "mV", "ohm", "Ω", "kohm", "kΩ", "Mohm",
                 "MΩ", "K", "C", "°C", "celsius")
        self.conversion_value = tk.StringVar()
        self.source_unit = tk.StringVar(value="m")
        self.target_unit = tk.StringVar(value="cm")
        ttk.Label(parent, text="Значение:").grid(row=0, column=0, sticky="w", padx=4, pady=5)
        ttk.Entry(parent, textvariable=self.conversion_value, width=18).grid(row=0, column=1, sticky="w")
        ttk.Label(parent, text="Из единицы:").grid(row=1, column=0, sticky="w", padx=4, pady=5)
        ttk.Combobox(parent, textvariable=self.source_unit, values=units, state="readonly").grid(
            row=1, column=1, sticky="w")
        ttk.Label(parent, text="В единицу:").grid(row=2, column=0, sticky="w", padx=4, pady=5)
        ttk.Combobox(parent, textvariable=self.target_unit, values=units, state="readonly").grid(
            row=2, column=1, sticky="w")
        ttk.Button(parent, text="Преобразовать", command=self._convert_units).grid(
            row=3, column=0, sticky="w", padx=4, pady=8)
        self.units_output = self._build_output(parent, row=4)
        for variable in (self.conversion_value, self.source_unit, self.target_unit):
            variable.trace_add("write", lambda *_: self._set_output(self.units_output, ""))

    def _build_template_tab(self):
        parent = self.template_tab
        parent.columnconfigure(0, weight=1)
        self.template_name = tk.StringVar(value=list_templates()[0]["name"])
        choices = [item["name"] for item in list_templates()]
        ttk.Label(parent, text="Фиксированный расчёт:").grid(row=0, column=0, sticky="w")
        selector = ttk.Combobox(parent, textvariable=self.template_name, values=choices,
                                state="readonly")
        selector.grid(row=1, column=0, sticky="ew", pady=4)
        self.template_inputs = tk.Text(parent, height=7, wrap="word")
        self.template_inputs.grid(row=2, column=0, sticky="nsew", pady=4)
        self.template_help = ttk.Label(
            parent, text="Введите нужные переменные как NAME=число, по одной на строке.",
            wraplength=850)
        self.template_help.grid(row=3, column=0, sticky="w")
        ttk.Button(parent, text="Рассчитать шаблон", command=self._calculate_template).grid(
            row=4, column=0, sticky="w", pady=6)
        self.template_output = self._build_output(parent, row=5)
        self.template_name.trace_add("write", self._template_changed)
        self.template_inputs.bind("<<Modified>>", self._service_text_changed)
        self._show_template_inputs()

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

    def _service_text_changed(self, event):
        widget = event.widget
        if not widget.edit_modified():
            return
        widget.edit_modified(False)
        output = (self.template_output if widget is self.template_inputs
                  else self.formula_output)
        self._set_output(output, "")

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
        self._saved_pdf_path = None
        self._series_data = None
        self._fit_data = None
        self._fit_result = None
        self._fit_diagnostics = None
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
            elif expected_columns == 3:
                content = "\n".join("; ".join(repr(value) for value in row) for row in rows)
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
        self._import_csv(3 if self.weighted_fit.get() else 2, self.fit_input)

    def _fit_mode_changed(self):
        self._clear_results()
        if self.weighted_fit.get():
            self.fit_help.configure(
                text="Взвешенный метод использует известные положительные σ "
                     "из каждой строки x; y; σ; интервалы параметров рассчитаны "
                     "с указанным уровнем доверия.")
        else:
            self.fit_help.configure(
                text="Строится обычная линейная аппроксимация методом наименьших "
                     "квадратов. Общая погрешность Y отображается на графике и "
                     "не учитывается при подгонке.")

    def _confidence_value(self):
        text = self.confidence.get().strip()
        if not _NUMBER.fullmatch(text):
            raise ValueError("Уровень доверия должен быть числом от 0 до 1.")
        value = float(text.replace(",", "."))
        if not math.isfinite(value) or not 0 < value < 1:
            raise ValueError("Уровень доверия должен быть строго между 0 и 1.")
        return value

    def _fit_confidence_value(self):
        text = self.weighted_confidence.get().strip()
        if not _NUMBER.fullmatch(text):
            raise ValueError("Уровень доверия взвешенного расчёта должен быть числом от 0 до 1.")
        value = float(text.replace(",", "."))
        if not math.isfinite(value) or not 0 < value < 1:
            raise ValueError("Уровень доверия взвешенного расчёта должен быть строго между 0 и 1.")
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
            self._series_data = {
                "values": list(values), "statistics": result,
                "identity": None,
            }
            imported = self._imported_paths.get("series")
            if imported:
                self._series_data["identity"] = imported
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

    def _calculate_formula(self):
        self._set_output(self.formula_output, "")
        try:
            values = _manual_assignments(self.formula_values.get("1.0", "end-1c"), "значения")
            uncertainty_text = self.formula_uncertainties.get("1.0", "end-1c")
            uncertainties = _manual_assignments(uncertainty_text, "неопределённости")
            result = evaluate_formula(
                self.formula_expression.get(), values,
                uncertainties if uncertainty_text.strip() else None,
            )
            text = (f"Результат: {result['value']:.8g}\n"
                    f"Неопределённость: {result['uncertainty'] if result['uncertainty'] is not None else 'не задана'}\n"
                    f"Метод: {'аналитическое распространение первого порядка' if result['method'] else 'без распространения неопределённости'}\n"
                    "Допущения: входные стандартные неопределённости независимы; "
                    "используется локальное линейное приближение; переменные без "
                    "заданной неопределённости считаются точными.")
            self._set_output(self.formula_output, text)
        except (ValueError, OverflowError) as error:
            messagebox.showerror("Ошибка формулы", _localized_error(error), parent=self.root)

    def _convert_units(self):
        self._set_output(self.units_output, "")
        try:
            value = _manual_number(self.conversion_value.get(), 1)
            result = convert(value, self.source_unit.get(), self.target_unit.get())
            self._set_output(self.units_output,
                             f"{value:.8g} {self.source_unit.get()} = "
                             f"{result:.8g} {self.target_unit.get()}")
        except (ValueError, OverflowError) as error:
            messagebox.showerror("Ошибка преобразования", _localized_error(error), parent=self.root)

    def _template_changed(self, *_):
        self._show_template_inputs()
        self._set_output(self.template_output, "")

    def _show_template_inputs(self):
        if not hasattr(self, "template_inputs"):
            return
        metadata = get_template(self.template_name.get())
        variables = metadata["variables"]
        required = metadata["required_variables"]
        if metadata["name"] == "ohms_law":
            instruction = "Укажите ровно любые две переменные из V, I, R."
            names = ", ".join(f"{name} ({spec['unit']})" for name, spec in variables.items())
        else:
            input_names = (required if required and isinstance(required[0], list)
                           else [required] if required and isinstance(required[0], str)
                           else [])
            names = ", ".join(
                f"{name} ({variables[name]['unit']})"
                for name in input_names[0] if name in variables
            ) if input_names else ", ".join(variables)
            instruction = "Необходимые входы: " + names
        self.template_help.configure(
            text=instruction + "\nВведите как NAME=число, по одной на строке.")

    def _calculate_template(self):
        self._set_output(self.template_output, "")
        try:
            values = _manual_assignments(self.template_inputs.get("1.0", "end-1c"), "значения")
            result = calculate_template(self.template_name.get(), values)
            translations = {
                "Passive-sign convention: V = I * R.": "Пассивное соглашение о знаках: V = I * R.",
                "Inputs are in the units listed in variables.": "Входные значения заданы в перечисленных единицах.",
                "Voltage and current are measured across and through the same component.": "Напряжение и ток измерены на одном и том же компоненте.",
                "Current must be nonzero; inputs use the units listed in variables.": "Ток должен быть ненулевым; входные значения заданы в перечисленных единицах.",
                "Calculates average speed; motion need not be instantaneously uniform.": "Рассчитывается средняя скорость; мгновенная скорость не обязана быть постоянной.",
                "Distance is nonnegative and elapsed time is positive.": "Расстояние неотрицательно, время положительно.",
                "Thin lens in air, using positive distances for a real object and image.": "Тонкая линза в воздухе; положительные расстояния до действительных объекта и изображения.",
                "Both distances must be positive and use the units listed in variables.": "Оба расстояния должны быть положительными и заданы в перечисленных единицах.",
            }
            assumptions = "; ".join(translations.get(item, item) for item in result["assumptions"])
            text = (f"{result['output']} = {result['value']:.8g} {result['unit']}\n"
                    f"Уравнение: {result['equation']}\nДопущения: {assumptions}")
            self._set_output(self.template_output, text)
        except (ValueError, OverflowError) as error:
            messagebox.showerror("Ошибка шаблона", _localized_error(error), parent=self.root)

    def _calculate_fit(self):
        self._clear_results()
        try:
            if self.weighted_fit.get():
                x_values, y_values, sigmas = _manual_triplets(
                    self.fit_input.get("1.0", "end-1c"))
                y_error = None
                result = fit_weighted_linear(
                    x_values, y_values, sigmas, self._fit_confidence_value())
                observations = list(zip(x_values, y_values, sigmas))
                diagnostics = analyze_residuals(observations, result)
            else:
                x_values, y_values = _manual_pairs(self.fit_input.get("1.0", "end-1c"))
                sigmas = None
                y_error = self._y_error_value()
                result = fit_linear(x_values, y_values)
                diagnostics = analyze_residuals(list(zip(x_values, y_values)), result)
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
            if sigmas is not None:
                report_lines.extend([
                    f"Взвешенная аппроксимация; σ известны; уровень доверия: {result['confidence']:g}",
                    f"Стандартная ошибка наклона: {result['standard_errors']['slope']:.6g}",
                    f"ДИ наклона: {result['confidence_intervals']['slope']}",
                    f"Стандартная ошибка пересечения: {result['standard_errors']['intercept']:.6g}",
                    f"ДИ пересечения: {result['confidence_intervals']['intercept']}",
                ])
            report_lines.extend([
                f"Предупреждений диагностики: {len(diagnostics['warnings'])}",
                f"Правило выбросов: {diagnostics['outlier_policy']}",
            ])
            if sigmas is not None:
                report_lines.extend(
                    f"Остаток {point['index']}: {point['residual']:.6g}; "
                    f"остаток/σ={point['standardized_residual']:.6g}"
                    for point in diagnostics["points"]
                )
            else:
                report_lines.extend(
                    f"Остаток {point['index']}: {point['residual']:.6g}"
                    for point in diagnostics["points"]
                )
            report_lines.extend(
                f"Точка {point['index']}: возможный выброс; проверьте данные, "
                "наблюдение не исключено."
                for point in diagnostics["points"] if point["potential_outlier"]
            )
            self._report = "\n".join(report_lines)
            self._set_output(self.fit_output, self._report)
            self._fit_data = {
                "x": x_values, "y": y_values, "sigmas": sigmas, "y_error": y_error,
                "identity": self._imported_paths.get("fit"),
            }
            self._fit_result = result
            self._fit_diagnostics = diagnostics
            fitted_ends = (result["fitted_ends"] if "fitted_ends" in result else
                           [result["slope"] * min(x_values) + result["intercept"],
                            result["slope"] * max(x_values) + result["intercept"]])
            self._draw_fit(x_values, y_values, fitted_ends, y_error, sigmas)
        except (ValueError, OverflowError) as error:
            messagebox.showerror(
                "Не удалось рассчитать", _localized_error(error), parent=self.root
            )

    def _draw_fit(self, x_values, y_values, fitted_ends, y_error, sigmas=None):
        self._axis.clear()
        if sigmas is not None:
            self._axis.errorbar(x_values, y_values, yerr=sigmas, fmt="o",
                                capsize=3, label="Измерения")
        elif y_error is None:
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

        other_paths = other_path if isinstance(other_path, (list, tuple, set)) else (other_path,)
        for other in other_paths:
            if not other:
                continue
            try:
                if _same_file_path(other, path):
                    raise ValueError("Файлы отчёта, графика и PDF должны иметь разные пути.")
            except ValueError as error:
                if str(error).startswith("Файлы отчёта"):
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
            self._check_export_path(path, (self._saved_plot_path, self._saved_pdf_path))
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
            self._check_export_path(path, (self._saved_report_path, self._saved_pdf_path))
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

    def _save_pdf(self):
        y_errors = None
        selected = self.notebook.select()
        if selected == str(self.series_tab):
            if not self._series_data:
                return
            data = self._series_data
            title = "Серия измерений"
            rows = [(index, value) for index, value in enumerate(data["values"], 1)]
            methods = {
                "method": "Выборочные статистики и доверительный интервал Стьюдента",
                "confidence": self._confidence_value(),
            }
            results = data["statistics"]
            x_values = list(range(1, len(data["values"]) + 1))
            y_values = data["values"]
            uncertainty = {"стандартное отклонение": results["std"]}
            diagnostics = None
            imported = data.get("identity")
        elif selected == str(self.fit_tab):
            if not self._fit_data or not self._fit_result:
                return
            data = self._fit_data
            title = "Линейная аппроксимация"
            sigmas = data["sigmas"]
            rows = [
                (x, y, sigmas[index]) if sigmas is not None else (x, y)
                for index, (x, y) in enumerate(zip(data["x"], data["y"]))
            ]
            methods = self._fit_result.get("method", "Обычный метод наименьших квадратов")
            results = self._fit_result
            x_values, y_values = data["x"], data["y"]
            y_errors = sigmas if sigmas is not None else data.get("y_error")
            uncertainty = ({"sigma": sigmas} if sigmas is not None else
                           {"общая погрешность Y": y_errors,
                            "применение": "только для графика; аппроксимация невзвешенная"}
                           if y_errors is not None else None)
            diagnostics = self._fit_diagnostics
            imported = data.get("identity")
        else:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Экспортировать полный PDF-отчёт",
            defaultextension=".pdf",
            filetypes=(("PDF", "*.pdf"), ("Все файлы", "*.*")),
        )
        if not path:
            return
        try:
            self._check_export_path(
                path, (self._saved_report_path, self._saved_plot_path))
            source_path, source_identity = imported if imported else (None, None)
            create_pdf_report(
                path, title=title, data_rows=rows, methods=methods, results=results,
                units={"x": "index", "y": "measurement"}
                if selected == str(self.series_tab) else
                {"x": "x units", "y": "y units",
                 "sigma": "y units"} if data["sigmas"] is not None else
                {"x": "x units", "y": "y units"},
                uncertainties=uncertainty, diagnostics=diagnostics,
                x_values=x_values, y_values=y_values,
                fit=self._fit_result if selected == str(self.fit_tab) else None,
                input_path=source_path, input_identity=source_identity,
                y_errors=y_errors,
            )
        except (OSError, ValueError) as error:
            message = ("PDF-файл уже существует. Выберите другой путь."
                       if isinstance(error, FileExistsError) else
                       "Не удалось создать PDF-отчёт. Проверьте путь и права доступа."
                       if isinstance(error, OSError) else str(error))
            messagebox.showerror("Не удалось сохранить PDF", message, parent=self.root)
            return
        self._saved_pdf_path = path
        messagebox.showinfo("PDF сохранён", "Полный PDF-отчёт сохранён локально.", parent=self.root)


def main():
    root = tk.Tk()
    LabCalcApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
