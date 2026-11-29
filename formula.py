"""Bounded real-valued formula evaluation and uncertainty propagation.

Expressions support numeric literals, variable names, parentheses, unary +/-
and binary +, -, *, /, **.  The one-argument functions are sqrt, sin, cos,
tan, exp, log (natural logarithm), and abs; angles are in radians.  There are
no implicit constants or other Python syntax.

``evaluate_formula(expression, values, uncertainties=None)`` takes mappings
of names to finite real numbers.  An uncertainty mapping contains
nonnegative standard uncertainties; omitted names are treated as exact, and
unknown names are rejected.  If the mapping itself is omitted, the returned
uncertainty is None.  Otherwise it is the root-sum-square of analytic partial
derivatives times the input uncertainties.  This assumes independent inputs
and a valid local linear approximation, not a confidence interval.  A
non-differentiable or singular intermediate involving an uncertain variable
is rejected, even if a surrounding expression might cancel it. A power with
an uncertain exponent requires a positive base for its real derivative.

The expression is limited to 2048 characters, 256 expression nodes, 32 levels and
128 supplied variables. Invalid inputs, domain errors, and non-finite
intermediate or final values raise ValueError.
"""

import ast
import math
import numbers
from collections.abc import Mapping


_FUNCTIONS = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "exp": math.exp,
    "log": math.log,
    "abs": abs,
}
_BINARY_OPERATORS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
_UNARY_OPERATORS = (ast.UAdd, ast.USub)
_MAX_LENGTH = 2048
_MAX_NODES = 256
_MAX_DEPTH = 32
_MAX_VARIABLES = 128


def _number(value, description):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{description} must be a finite real number")
    try:
        result = float(value)
    except (OverflowError, ValueError):
        raise ValueError(f"{description} must be a finite real number") from None
    if not math.isfinite(result):
        raise ValueError(f"{description} must be a finite real number")
    return result


def _parse(expression, names):
    if not isinstance(expression, str) or not expression or len(expression) > _MAX_LENGTH:
        raise ValueError("expression must be a nonempty string of at most 2048 characters")
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        raise ValueError("invalid expression") from None

    count = 0

    def check(node, depth):
        nonlocal count
        count += 1
        if count > _MAX_NODES or depth > _MAX_DEPTH:
            raise ValueError("expression is too complex")
        if isinstance(node, ast.Constant):
            _number(node.value, "numeric literal")
        elif isinstance(node, ast.Name):
            if node.id not in names:
                raise ValueError(f"unknown variable: {node.id}")
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, _UNARY_OPERATORS):
            check(node.operand, depth + 1)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, _BINARY_OPERATORS):
            check(node.left, depth + 1)
            check(node.right, depth + 1)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id not in _FUNCTIONS:
                raise ValueError(f"unknown function: {node.func.id}")
            if len(node.args) != 1 or node.keywords:
                raise ValueError("functions require exactly one positional argument")
            check(node.args[0], depth + 1)
        else:
            raise ValueError("unsupported expression syntax")

    check(tree.body, 1)
    return tree.body


def _evaluate(node, values, variable=None):
    """Return value, partial derivative, and structural dependence."""
    if isinstance(node, ast.Constant):
        return float(node.value), 0.0, False
    if isinstance(node, ast.Name):
        depends = node.id == variable
        return values[node.id], float(depends), depends
    if isinstance(node, ast.UnaryOp):
        value, derivative, depends = _evaluate(node.operand, values, variable)
        if isinstance(node.op, ast.USub):
            value, derivative = -value, -derivative
        return value, derivative, depends
    if isinstance(node, ast.Call):
        x, dx, depends = _evaluate(node.args[0], values, variable)
        name = node.func.id
        value = _FUNCTIONS[name](x)
        derivative = 0.0
        if depends:
            if name == "sqrt":
                if x == 0:
                    raise ValueError("sqrt derivative is singular at zero")
                derivative = dx / (2 * value)
            elif name == "sin":
                derivative = math.cos(x) * dx
            elif name == "cos":
                derivative = -math.sin(x) * dx
            elif name == "tan":
                derivative = dx / math.cos(x) ** 2
            elif name == "exp":
                derivative = value * dx
            elif name == "log":
                derivative = dx / x
            elif name == "abs":
                if x == 0:
                    raise ValueError("abs is not differentiable at zero")
                derivative = dx if x > 0 else -dx
        return _finite(value, derivative, depends)

    left, dl, left_depends = _evaluate(node.left, values, variable)
    right, dr, right_depends = _evaluate(node.right, values, variable)
    depends = left_depends or right_depends
    derivative = 0.0
    if isinstance(node.op, ast.Add):
        value = left + right
        derivative = dl + dr
    elif isinstance(node.op, ast.Sub):
        value = left - right
        derivative = dl - dr
    elif isinstance(node.op, ast.Mult):
        value = left * right
        derivative = dl * right + left * dr
    elif isinstance(node.op, ast.Div):
        value = left / right
        if depends:
            derivative = (dl - value * dr) / right
    else:
        value = math.pow(left, right)
        if right_depends:
            if left <= 0:
                raise ValueError("variable exponent requires a positive base")
            derivative = value * math.log(left) * dr
        if left_depends:
            if right == 0:
                base_derivative = 0.0
            elif left == 0:
                if right < 1:
                    raise ValueError("power derivative is singular at zero")
                base_derivative = 1.0 if right == 1 else 0.0
            else:
                base_derivative = right * math.pow(left, right - 1)
            derivative += base_derivative * dl
    return _finite(value, derivative, depends)


def _finite(value, derivative, depends):
    if not math.isfinite(value) or not math.isfinite(derivative):
        raise ValueError("formula produced a non-finite value or derivative")
    return value, derivative, depends


def evaluate_formula(expression, values, uncertainties=None):
    """Evaluate a formula and, optionally, propagate standard uncertainties.

    Returns a dict with ``value``, ``uncertainty``, ``method``, and
    ``assumptions``. See the module docstring for syntax and conventions.
    """
    if not isinstance(values, Mapping) or len(values) > _MAX_VARIABLES:
        raise ValueError("values must be a mapping of at most 128 variables")
    converted = {}
    for name, value in values.items():
        if not isinstance(name, str) or not name.isidentifier():
            raise ValueError("variable names must be identifiers")
        converted[name] = _number(value, f"value for {name}")

    standard_uncertainties = None
    if uncertainties is not None:
        if not isinstance(uncertainties, Mapping) or len(uncertainties) > _MAX_VARIABLES:
            raise ValueError("uncertainties must be a mapping of variable names")
        standard_uncertainties = {}
        for name, uncertainty in uncertainties.items():
            if not isinstance(name, str) or name not in converted:
                raise ValueError(f"unknown uncertainty variable: {name!r}")
            uncertainty = _number(uncertainty, f"uncertainty for {name}")
            if uncertainty < 0:
                raise ValueError(f"uncertainty for {name} must be nonnegative")
            standard_uncertainties[name] = uncertainty

    tree = _parse(expression, converted)
    try:
        value, _, _ = _evaluate(tree, converted)
        propagated = None
        if standard_uncertainties is not None:
            contributions = []
            for name, uncertainty in standard_uncertainties.items():
                if uncertainty:
                    _, derivative, _ = _evaluate(tree, converted, name)
                    contributions.append(derivative * uncertainty)
            propagated = math.hypot(*contributions)
            if not math.isfinite(propagated):
                raise ValueError("propagated uncertainty is non-finite")
    except (ArithmeticError, ValueError) as error:
        raise ValueError(f"formula evaluation failed: {error}") from error

    return {
        "value": value,
        "uncertainty": propagated,
        "method": None if standard_uncertainties is None else "analytic first-order",
        "assumptions": [
            "Input standard uncertainties are independent.",
            "Propagation uses a local linear approximation.",
            "Variables without supplied uncertainties are exact.",
        ],
    }
