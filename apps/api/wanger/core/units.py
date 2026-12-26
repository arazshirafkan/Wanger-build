"""Explicit units and controlled conversion. Factors are exact by international definition."""

from dataclasses import dataclass
from decimal import Decimal

from .errors import Invalid

D = Decimal


@dataclass(frozen=True)
class Unit:
    code: str
    name: str
    dimension: str
    system: str
    factor: Decimal  # multiply by this to reach the dimension's reference unit


_FT, _LB = D("0.3048"), D("0.45359237")
UNITS: dict[str, Unit] = {
    u.code: u
    for u in [
        Unit("mm", "millimetre", "length", "metric", D("0.001")),
        Unit("cm", "centimetre", "length", "metric", D("0.01")),
        Unit("m", "metre", "length", "metric", D(1)),
        Unit("km", "kilometre", "length", "metric", D(1000)),
        Unit("in", "inch", "length", "imperial", D("0.0254")),
        Unit("ft", "foot", "length", "imperial", _FT),
        Unit("yd", "yard", "length", "imperial", D("0.9144")),
        Unit("mi", "mile", "length", "imperial", D("1609.344")),
        Unit("m2", "square metre", "area", "metric", D(1)),
        Unit("ft2", "square foot", "area", "imperial", _FT**2),
        Unit("yd2", "square yard", "area", "imperial", D("0.9144") ** 2),
        Unit("m3", "cubic metre", "volume", "metric", D(1)),
        Unit("l", "litre", "volume", "metric", D("0.001")),
        Unit("ft3", "cubic foot", "volume", "imperial", _FT**3),
        Unit("yd3", "cubic yard", "volume", "imperial", D("0.9144") ** 3),
        Unit("mg", "milligram", "mass", "metric", D("0.000001")),
        Unit("g", "gram", "mass", "metric", D("0.001")),
        Unit("kg", "kilogram", "mass", "metric", D(1)),
        Unit("t", "tonne", "mass", "metric", D(1000)),
        Unit("oz", "ounce", "mass", "imperial", _LB / 16),
        Unit("lb", "pound", "mass", "imperial", _LB),
        Unit("ton_us", "US ton", "mass", "imperial", _LB * 2000),
        Unit("h", "hour", "time", "any", D(1)),
        Unit("day", "day", "working time", "any", D(1)),
        Unit("ea", "each", "count", "any", D(1)),
        Unit("set", "set", "set", "any", D(1)),
        Unit("ls", "lump sum", "lump sum", "any", D(1)),
    ]
}
UNIT_CODES = tuple(UNITS)


def convert(value: Decimal, source: str, target: str) -> tuple[Decimal, str]:
    """Return the converted value and a human-readable record of the method.

    Hours and days are separate dimensions on purpose: the length of a working day is a project
    decision, not a constant.
    """
    try:
        a, b = UNITS[source], UNITS[target]
    except KeyError as exc:
        raise Invalid(f"Unknown unit {exc.args[0]!r}") from None
    if a.dimension != b.dimension:
        raise Invalid(f"Cannot convert {a.name} ({a.dimension}) to {b.name} ({b.dimension})")
    if a is b:
        return value, f"{value} {source}: no conversion"
    result = value * a.factor / b.factor
    return result, f"{value} {source} x {a.factor.normalize():f} / {b.factor.normalize():f} = {result} {target}"
