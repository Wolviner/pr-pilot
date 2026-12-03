import pytest
from toy_calculator import add, divide, mean, multiply, percent, subtract


def test_add() -> None:
    assert add(2, 3) == 5


def test_subtract() -> None:
    assert subtract(5, 3) == 2


def test_multiply() -> None:
    assert multiply(4, 2.5) == 10


def test_divide() -> None:
    assert divide(9, 3) == 3


def test_mean_small() -> None:
    assert mean([2, 4]) == 3


def test_mean_empty() -> None:
    with pytest.raises(ValueError):
        mean([])


def test_percent_zero_whole() -> None:
    with pytest.raises(ZeroDivisionError):
        percent(1, 0)
