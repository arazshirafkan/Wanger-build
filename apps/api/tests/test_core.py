from decimal import Decimal as D

import pytest

from wanger.core import expr
from wanger.core.config import Settings
from wanger.core.errors import Invalid
from wanger.core.money import round_money
from wanger.core.storage import safe_name
from wanger.core.units import convert


@pytest.mark.parametrize("formula,values,result", [
    ("L * W * H", {"L": "10", "W": "0.3", "H": "2.5"}, "7.5"),
    ("0.1 + 0.2", {}, "0.3"),
    ("(a + b) / 2 * h", {"a": "2", "b": "4", "h": "3"}, "9"),
    ("2^3 - -1", {}, "9"),
    ("max(a, 5) + ceil(1.2) + round(2.345, 2)", {"a": "3"}, "9.35"),
    ("sqrt(16) * min(1, 2)", {}, "4"),
])
def test_formula(formula, values, result):
    assert expr.evaluate(formula, {k: D(v) for k, v in values.items()}) == D(result)


@pytest.mark.parametrize("formula", [
    "__import__('os')", "a.b", "a[0]", "lambda: 1", "2 ** 9999", "2 ** a", "'x' * 3", "True", "1 if 1 else 2",
    "eval(1)", "max(a, key=b)", "", "1 +", "(" * 300, "1" * 501, "1j",
])
def test_formula_rejects_everything_else(formula):
    with pytest.raises(Invalid):
        expr.evaluate(formula, {"a": D(1)})


def test_formula_errors_are_explained():
    with pytest.raises(Invalid, match="'W'"):
        expr.evaluate("L * W", {"L": D(1)})
    with pytest.raises(Invalid, match="division by zero"):
        expr.evaluate("1 / L", {"L": D(0)})
    assert expr.variables("L * max(W, pi)") == ["L", "W"]


@pytest.mark.parametrize("value,a,b,result", [
    ("1", "ft", "m", "0.3048"), ("1", "yd3", "m3", "0.764554857984"), ("2000", "lb", "ton_us", "1"),
    ("1", "mi", "km", "1.609344"), ("2.5", "t", "kg", "2500"), ("1000", "l", "m3", "1"),
])
def test_unit_conversion_is_exact(value, a, b, result):
    got, method = convert(D(value), a, b)
    assert got == D(result)
    assert a in method and b in method


@pytest.mark.parametrize("a,b", [("m", "m2"), ("kg", "l"), ("h", "day"), ("m", "furlong")])
def test_unit_conversion_refuses_changes_of_meaning(a, b):
    with pytest.raises(Invalid):
        convert(D(1), a, b)


def test_money_rounding_follows_currency_and_policy():
    assert round_money(D("10.005"), "EUR") == D("10.01")
    assert round_money(D("10.005"), "EUR", "half_even") == D("10.00")
    assert round_money(D("10.5"), "JPY") == D("11")
    assert round_money(D("1.23456"), "KWD") == D("1.235")


def test_production_refuses_unsafe_settings():
    good = {"environment": "production", "secret_key": "x" * 40, "public_url": "https://build.example.com"}
    Settings(**good)
    for bad in ({"secret_key": "development-only-secret-change-me-please"}, {"public_url": "http://x"},
                {"webhook_allow_private_networks": True}):
        with pytest.raises(ValueError):
            Settings(**good | bad)


def test_file_names_are_neutralised():
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name("C:\\plans\\A-101.pdf") == "A-101.pdf"
    assert safe_name("\u202egnp.exe") == "gnp.exe"
