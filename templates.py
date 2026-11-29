"""Validated, fixed-formula laboratory calculation templates.

Template equations are implemented explicitly below; user-provided strings
are never interpreted as Python or as formulas. Inputs are finite numbers in
the units declared by each template. ``calculate_template`` returns the
calculated quantity, its unit, equation, and assumptions.

Assumptions:
* Ohm's law uses the passive-sign convention, V = I R. Supply any two of V,
  I, and R; the third is calculated.
* Resistance measurement uses R = V / I and requires nonzero measured current.
* Basic mechanics calculates average speed for uniform motion, v = d / t.
* Basic optics uses the thin-lens equation 1/f = 1/u + 1/v for a thin lens
  and positive real-object and real-image distances.
"""

import math
import numbers
from copy import deepcopy
from collections.abc import Mapping


_TEMPLATES = {
    "ohms_law": {
        "name": "ohms_law",
        "title": "Ohm's law",
        "equation": "V = I * R",
        "variables": {
            "V": {"unit": "V", "description": "voltage"},
            "I": {"unit": "A", "description": "current"},
            "R": {"unit": "ohm", "description": "resistance"},
        },
        "required_variables": [["V", "I"], ["V", "R"], ["I", "R"]],
        "possible_outputs": ["V", "I", "R"],
        "assumptions": [
            "Passive-sign convention: V = I * R.",
            "Inputs are in the units listed in variables.",
        ],
    },
    "resistance_measurement": {
        "name": "resistance_measurement",
        "title": "Resistance measurement",
        "equation": "R = V / I",
        "variables": {
            "V": {"unit": "V", "description": "measured voltage"},
            "I": {"unit": "A", "description": "measured current"},
            "R": {"unit": "ohm", "description": "calculated resistance"},
        },
        "required_variables": ["V", "I"],
        "possible_outputs": ["R"],
        "assumptions": [
            "Voltage and current are measured across and through the same component.",
            "Current must be nonzero; inputs use the units listed in variables.",
        ],
    },
    "basic_mechanics": {
        "name": "basic_mechanics",
        "title": "Basic mechanics: average speed",
        "equation": "speed = distance / time",
        "variables": {
            "distance": {"unit": "m", "description": "travelled distance"},
            "time": {"unit": "s", "description": "elapsed time"},
            "speed": {"unit": "m/s", "description": "average speed"},
        },
        "required_variables": ["distance", "time"],
        "possible_outputs": ["speed"],
        "assumptions": [
            "Calculates average speed; motion need not be instantaneously uniform.",
            "Distance is nonnegative and elapsed time is positive.",
        ],
    },
    "basic_optics": {
        "name": "basic_optics",
        "title": "Basic optics: thin-lens focal length",
        "equation": "1/f = 1/u + 1/v  (f = u*v / (u+v))",
        "variables": {
            "object_distance": {"unit": "m", "description": "object distance u"},
            "image_distance": {"unit": "m", "description": "image distance v"},
            "focal_length": {"unit": "m", "description": "focal length f"},
        },
        "required_variables": ["object_distance", "image_distance"],
        "possible_outputs": ["focal_length"],
        "assumptions": [
            "Thin lens in air, using positive distances for a real object and image.",
            "Both distances must be positive and use the units listed in variables.",
        ],
    },
}

_ALIASES = {
    "ohm_law": "ohms_law",
    "ohm's_law": "ohms_law",
    "ohm's law": "ohms_law",
    "resistance": "resistance_measurement",
    "mechanics": "basic_mechanics",
    "optics": "basic_optics",
}


def _canonical_name(name):
    if not isinstance(name, str):
        raise ValueError("template name must be a string")
    key = name.strip().lower()
    key = _ALIASES.get(key, key)
    if key not in _TEMPLATES:
        raise ValueError(f"unknown template: {name!r}")
    return key


def list_templates():
    """Return metadata for all templates, in a stable order."""
    return [deepcopy(template) for template in _TEMPLATES.values()]


def get_template(name):
    """Return metadata for one template; edits to it do not alter the registry."""
    return deepcopy(_TEMPLATES[_canonical_name(name)])


def _finite_number(value, name):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a finite real number")
    try:
        result = float(value)
    except (OverflowError, ValueError):
        raise ValueError(f"{name} must be a finite real number") from None
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite real number")
    return result


def _result(template, output, value):
    if not math.isfinite(value):
        raise ValueError("calculation produced a non-finite result")
    return {
        "template": template["name"],
        "output": output,
        "value": value,
        "unit": template["variables"][output]["unit"],
        "equation": template["equation"],
        "assumptions": list(template["assumptions"]),
    }


def calculate_template(name, values):
    """Calculate a template result from a mapping of variable names to numbers.

    Values must be expressed in the corresponding units returned by
    ``get_template(name)["variables"]``. Ohm's law accepts exactly two of
    ``V``, ``I``, and ``R``; all other templates require their declared inputs.
    """
    template_name = _canonical_name(name)
    if not isinstance(values, Mapping):
        raise ValueError("values must be a mapping")
    template = _TEMPLATES[template_name]
    parsed = {}
    for key, value in values.items():
        if not isinstance(key, str) or key not in template["variables"]:
            raise ValueError(f"unknown variable for {template_name}: {key!r}")
        parsed[key] = _finite_number(value, key)

    if template_name == "ohms_law":
        if len(parsed) != 2:
            raise ValueError("Ohm's law requires exactly two of V, I, and R")
        if "V" not in parsed:
            value = parsed["I"] * parsed["R"]
            output = "V"
        elif "I" not in parsed:
            value = parsed["V"] / parsed["R"] if parsed["R"] != 0 else None
            output = "I"
        else:
            value = parsed["V"] / parsed["I"] if parsed["I"] != 0 else None
            output = "R"
        if value is None:
            raise ValueError("division by zero in Ohm's law")
        return _result(template, output, value)

    if template_name == "resistance_measurement":
        if set(parsed) != {"V", "I"}:
            raise ValueError("resistance measurement requires V and I")
        if parsed["I"] == 0:
            raise ValueError("measured current must be nonzero")
        return _result(template, "R", parsed["V"] / parsed["I"])

    if template_name == "basic_mechanics":
        if set(parsed) != {"distance", "time"}:
            raise ValueError("basic mechanics requires distance and time")
        if parsed["distance"] < 0:
            raise ValueError("distance must be nonnegative")
        if parsed["time"] <= 0:
            raise ValueError("time must be positive")
        return _result(template, "speed", parsed["distance"] / parsed["time"])

    if set(parsed) != {"object_distance", "image_distance"}:
        raise ValueError("basic optics requires object_distance and image_distance")
    object_distance = parsed["object_distance"]
    image_distance = parsed["image_distance"]
    if object_distance <= 0 or image_distance <= 0:
        raise ValueError("object and image distances must be positive")
    focal_length = object_distance * image_distance / (object_distance + image_distance)
    return _result(template, "focal_length", focal_length)
