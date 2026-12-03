"""A minimal expression evaluator for "<number> <op> <number>" strings."""

from toy_calculator.ops import add, divide, multiply, subtract

_OPS = {"+": add, "-": subtract, "*": multiply, "/": divide}


def _parse_number(token: str) -> float:
    return float(token.strip())


def evaluate(expression: str) -> float:
    """Evaluate an expression such as "2 + 3" or "-4 * 2.5"."""
    for symbol, func in _OPS.items():
        if symbol in expression:
            left, right = expression.split(symbol, 1)
            return func(_parse_number(left), _parse_number(right))
    return _parse_number(expression)
