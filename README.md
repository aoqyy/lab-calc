# lab-calc

![Laboratory calculations: measurements, fitting, and analysis](assets/banner.svg)

A local application for laboratory measurement calculations: series statistics, linear regression, formula evaluation with uncertainty estimation, conversion between supported units, and four fixed calculation templates. A Tkinter graphical interface and a CLI are available. No network services are used.

## Installation and launch

Python is required. Install the project dependencies for the CLI and GUI:

```shell
python -m pip install -r requirements.txt
```

`requirements.txt` contains SciPy and Matplotlib; the GUI also requires the Tkinter module to be available in your Python installation. Run from the project directory:

```shell
python app.py       # graphical interface
python main.py --help
```

On Windows, you can use `py` instead of `python`. The project does not specify a Python version separately.

## Features

### Measurement series

At least two finite measurements are required. The output includes the count, mean, sample standard deviation, standard deviation of the mean, and Student-t confidence error. The confidence level must be strictly between 0 and 1; the default is `0.95`.

### Linear fit

Ordinary unweighted regression `y = a*x + b` requires at least two points and two distinct `x` values. The output includes the slope, intercept, and `R²` (undefined for constant `y`). In the CLI and GUI, you can specify a common non-negative Y error to display error bars; it does not affect the unweighted fit.

Weighted regression uses each known positive uncertainty `σᵢ` and weights `1/σᵢ²`. Standard errors and two-sided parameter intervals using a normal quantile are shown. The covariance is calculated from the specified absolute uncertainties without residual-variance scaling. The confidence level must also be strictly between 0 and 1; the default is `0.95`.

Both regressions include residuals and diagnostics for potentially unusual points. For weighted data, `|residual/σ| > 3` is checked; for unweighted data, a MAD-based modified z-score is used with a threshold of `3.5` (when MAD is zero, a separate check against the median is used). These are warnings only: the program does not automatically remove or modify observations.

### Formulas and uncertainties

Expression grammar: finite numeric literals, variable names, parentheses, unary `+`/`-`, binary `+`, `-`, `*`, `/`, `**`, and the one-argument functions `sqrt`, `sin`, `cos`, `tan`, `exp`, `log` (natural logarithm), and `abs`. Trigonometric functions use radians. Arbitrary Python code and unlisted functions are not supported; there is no implicit multiplication or built-in constants.

Input standard uncertainties are propagated using first-order analytic partial derivatives and the root sum of squares of the contributions. Inputs are assumed to be independent, and a valid local linear approximation is assumed; this is not a confidence interval. Variables without a specified uncertainty are treated as exact. Uncertainties must be non-negative. Singular or non-differentiable intermediate expressions involving an uncertain variable may be rejected even if subsequent algebraic cancellation would eliminate them. Expressions are limited to 2048 characters, 256 nodes, and a depth of 32; no more than 128 variables are allowed.

### Units and dimensional validation

Supported units are length `m`, `cm`, `mm`, `km`; mass `kg`, `g`; time `s`, `min`, `h`; current `A`, `mA`; voltage `V`, `mV`; resistance `ohm`, `Ω`, `kohm`, `kΩ`, `Mohm`, `MΩ`; and temperature `K`, `C`, `°C`, `celsius`. Conversion is available only between units of the same dimension. Celsius conversion applies an offset of `273.15`; physical-range constraints, such as absolute zero, are not checked.

### Fixed templates

Templates accept only their listed inputs and do not execute user-provided formulas:

- `ohms_law` — Ohm's law `V = I * R`, using exactly any two quantities; passive sign convention. A denominator must be nonzero when calculating by division.
- `resistance_measurement` — `R = V / I`; voltage and current refer to the same component, and current must be nonzero.
- `basic_mechanics` — average speed `distance / time`; instantaneous speed need not be constant, distance must be non-negative, and time must be positive.
- `basic_optics` — thin lens `f = u*v / (u+v)`; lens in air, with positive distances to a real object and image.

Inputs must use the units listed for each template; automatic unit conversion is not performed.

## CSV and exact data schemas

All CSV files must be headerless and contain only finite numbers. Blank lines are ignored. UTF-8 encoding with an optional BOM is supported. The delimiter is selected from `;`, tab, and `,`; rows must have a consistent width. A decimal comma is recognized in a field that contains no dot. Therefore, when decimal commas are used, use `;` as the column delimiter or quote values containing a decimal comma when using a comma delimiter.

| Scenario | Exact schema for each non-empty row |
|---|---|
| Series (`series`, GUI series) | `value` — exactly 1 column |
| Ordinary regression (`fit`, GUI without weighting) | `x,y` — exactly 2 columns |
| Weighted regression (`fit --weighted`, GUI with weighting enabled) | `x,y,sigma` — exactly 3 columns; `sigma > 0` |

For example, pairs using `;` as the delimiter:

```csv
0;1
1;2
2;4
```

The CLI validates the number of columns in each row. In the GUI, **Импорт CSV…** (“Import CSV…”) loads a headerless file; for a fit, the number of columns must match the selected mode. Blank lines in manually entered data are skipped. Manual input uses one number per line for a series, `x; y` for ordinary pairs, and `x; y; σ` for weighted triples. Entered numbers may use either a dot or a decimal comma.

## Command line

Run commands from the project directory. `csv_file` is a positional path to a headerless CSV file.

### Series

```shell
python main.py series measurements.csv
python main.py series measurements.csv --confidence 0.90 --report series.txt --pdf-report series.pdf
```

Arguments: `--confidence` (strictly `0 < p < 1`, default `0.95`), `--report PATH` (text report, also printed to the terminal), `--pdf-report PATH` (complete local PDF).

### Regression

```shell
python main.py fit pairs.csv
python main.py fit pairs.csv --y-error 0.2 --plot fit.png --report fit.txt
python main.py fit weighted.csv --weighted --confidence 0.90 --pdf-report weighted.pdf
```

Without a flag, `fit` uses exactly two columns. `--weighted` (also `--weighted-fit`) enables weighting and requires three columns, with an individual positive `sigma` for each point. `--confidence` is accepted by `fit`, but is used for intervals only in weighted mode. `--y-error N` specifies a finite, common, non-negative error for plotting only; it cannot be combined with `--weighted`. A PNG plot is always created: `--plot PATH` (alias `--output PATH`), defaulting to `fit.png`. `--report PATH` saves a text report and does not suppress terminal output; `--pdf-report PATH` creates a complete PDF.

### Formula, unit conversion, and template

```shell
python main.py formula "sqrt(x**2 + y**2)" --value x=3 --value y=4 --uncertainty x=0.1 --uncertainty y=0.2
python main.py convert 100 cm m
python main.py template ohms_law --value I=2 --value R=10
```

For `formula`, repeat `--value NAME=NUMBER` and, optionally, `--uncertainty NAME=NUMBER`; CLI uncertainty values must be finite and non-negative. The `convert` subcommand takes `value source_unit target_unit`. The only valid names for `template` are `ohms_law`, `resistance_measurement`, `basic_mechanics`, and `basic_optics`; pass inputs with repeated `--value NAME=NUMBER` arguments. The required variables and units are listed above.

### Backward-compatible launch

Launching without arguments remains supported for the previous interactive, single-column CSV workflow:

```shell
python main.py
```

The program prompts `Write path to CSV file:` and prints the mean, sample standard deviation, standard deviation of the mean, and confidence error at a confidence level of `0.95`. This mode uses the first CSV column; for new workflows, use `series`, which validates the exact single-column schema.

## Graphical interface

```shell
python app.py
```

The GUI is currently in Russian; labels below are shown as they appear, followed by English translations.

Tabs: **Серия измерений** (“Measurement Series”), **Линейная аппроксимация** (“Linear Fit”), **Формула** (“Formula”), **Перевод единиц** (“Unit Conversion”), and **Шаблоны** (“Templates”). The series tab has a confidence-level setting. In the fit tab, you can enable weighted mode (enter/import `x; y; σ` and set a separate confidence level) or specify a common Y error for error bars on an unweighted plot. The series and fit tabs have **Импорт CSV…** (“Import CSV…”), **Рассчитать** (“Calculate”), **Сохранить отчёт…** (“Save Report…”), and **Экспорт PDF…** (“Export PDF…”) buttons; the fit tab also saves a plot with **Сохранить график PNG…** (“Save Plot PNG…”). Formula and template inputs take one `NAME=number` assignment per line; the formula tab also has a field for standard uncertainties. The unit-conversion tab lets you select source and target units.

## Reports and path safety

The text report contains the result of the corresponding calculation. A complete PDF is generated locally and includes pages for source data, methods and assumptions, results, units, uncertainties, and diagnostics; a plot is also included for a series or regression. Sections that do not apply to a calculation may be empty. A PDF does not overwrite an existing file: it is first assembled in a temporary file next to the destination and then installed without overwriting.

In the CLI and GUI, the program checks that an output path will not overwrite the input CSV, including path aliases and detectable hard links; it also checks during reading that the source identity has not changed. Report, plot, and PDF output paths must be different where they are specified together or sequentially in the GUI. Cancelling a GUI save dialog writes nothing. These checks do not replace backups and do not guarantee protection against changes made by other processes on every filesystem.

## Tests

From the project directory:

```shell
python test_calc.py
python test_app.py
python test_features.py
```

GUI integration tests require an available graphical environment; they are skipped if Tkinter cannot open a window.

## Current limitations

- Only the described formulas, units, CSV schemas, and four templates are supported; CSV headers and missing values are not supported.
- Regression is linear only; in unweighted mode, a common Y error is for display and not parameter estimation.
- Weighted regression intervals use the specified absolute `σ` values and a normal approximation; no other error models or regression methods are available.
- Formula uncertainty estimation is first-order; input correlations and higher-order nonlinear effects are not accounted for.
- Outlier checks are diagnostic and do not automatically clean the data.
- Templates do not replace checking whether the physical models apply to a particular experiment.
