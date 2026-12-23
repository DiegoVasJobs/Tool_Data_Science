"""Números en los textos que ve la persona usuaria, con el mismo formato que la interfaz."""


def miles(n: int) -> str:
    """Entero con punto de miles, como `Intl.NumberFormat('es')`: 2500, 10.000, 1.000.000.

    La norma del español no separa los números de cuatro cifras.
    """
    return f"{n:,}".replace(",", ".") if abs(n) >= 10_000 else str(n)
