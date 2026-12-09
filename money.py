"""Money is Decimal quantized to cents. Floats are display copies only."""
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal('0.01')
ZERO = Decimal('0.00')


def money(value, default=ZERO):
    """Nearest cent, half up. None and blank become default."""
    if value is None or value == '':
        return default
    if isinstance(value, Decimal):
        amount = value
    elif isinstance(value, bool):
        amount = Decimal(int(value))
    elif isinstance(value, int):
        amount = Decimal(value)
    else:
        amount = Decimal(str(value).strip())
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)
