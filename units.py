"""Conversions between commonly used SI and laboratory units.

``convert(value, source_unit, target_unit)`` accepts finite real numbers and
unit symbols (for example ``"cm"`` and ``"mV"``). Temperatures are absolute
temperatures; Celsius conversions include the 273.15 K offset. Conversion
does not impose physical-range constraints such as absolute zero.

``get_dimension`` returns a unit's dimension name, while
``validate_compatible`` raises ``ValueError`` for different dimensions.
"""

import math
import numbers


# Each unit is represented by (dimension, scale, offset), where conversion to
# the dimension's base unit is value * scale + offset.
_UNITS = {
    "m": ("length", 1.0, 0.0),
    "cm": ("length", 1e-2, 0.0),
    "mm": ("length", 1e-3, 0.0),
    "km": ("length", 1e3, 0.0),
    "kg": ("mass", 1.0, 0.0),
    "g": ("mass", 1e-3, 0.0),
    "s": ("time", 1.0, 0.0),
    "min": ("time", 60.0, 0.0),
    "h": ("time", 3600.0, 0.0),
    "A": ("current", 1.0, 0.0),
    "mA": ("current", 1e-3, 0.0),
    "V": ("voltage", 1.0, 0.0),
    "mV": ("voltage", 1e-3, 0.0),
    "ohm": ("resistance", 1.0, 0.0),
    "Ω": ("resistance", 1.0, 0.0),
    "kohm": ("resistance", 1e3, 0.0),
    "kΩ": ("resistance", 1e3, 0.0),
    "Mohm": ("resistance", 1e6, 0.0),
    "MΩ": ("resistance", 1e6, 0.0),
    "K": ("temperature", 1.0, 0.0),
    "C": ("temperature", 1.0, 273.15),
    "°C": ("temperature", 1.0, 273.15),
    "celsius": ("temperature", 1.0, 273.15),
}


def _unit(unit):
    if not isinstance(unit, str) or unit not in _UNITS:
        raise ValueError(f"unsupported unit: {unit!r}")
    return _UNITS[unit]


def _finite_real(value):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError("value must be a finite real number")
    try:
        value = float(value)
    except (OverflowError, ValueError):
        raise ValueError("value must be a finite real number") from None
    if not math.isfinite(value):
        raise ValueError("value must be a finite real number")
    return value


def get_dimension(unit):
    """Return the dimension name for a supported unit, or raise ``ValueError``."""
    return _unit(unit)[0]


def is_compatible(source_unit, target_unit):
    """Return whether two supported units have the same dimension.

    Unsupported units raise ``ValueError`` rather than being treated as
    incompatible, so misspelled symbols cannot pass silently.
    """
    return get_dimension(source_unit) == get_dimension(target_unit)


def validate_compatible(source_unit, target_unit):
    """Validate that two supported units are dimensionally compatible.

    Returns ``True`` when compatible and raises ``ValueError`` otherwise.
    """
    if not is_compatible(source_unit, target_unit):
        raise ValueError(
            f"incompatible dimensions: {source_unit!r} and {target_unit!r}"
        )
    return True


def convert(value, source_unit, target_unit):
    """Convert a finite value between supported units of the same dimension."""
    value = _finite_real(value)
    source_dimension, source_scale, source_offset = _unit(source_unit)
    target_dimension, target_scale, target_offset = _unit(target_unit)
    if source_dimension != target_dimension:
        raise ValueError(
            f"incompatible dimensions: {source_unit!r} and {target_unit!r}"
        )
    base_value = value * source_scale + source_offset
    result = (base_value - target_offset) / target_scale
    if not math.isfinite(result):
        raise ValueError("conversion produced a non-finite value")
    return result
