from toy_calculator import evaluate


def test_evaluate_add() -> None:
    assert evaluate("2 + 3") == 5


def test_evaluate_multiply() -> None:
    assert evaluate("4 * 2.5") == 10


def test_evaluate_number() -> None:
    assert evaluate("7") == 7
