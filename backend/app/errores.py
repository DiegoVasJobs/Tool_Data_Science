"""Errores que ve la persona usuaria: cada uno dice qué pasó y qué hacer, en una frase."""


class ErrorUsuario(Exception):
    estado = 400

    def __init__(self, detalle: str) -> None:
        super().__init__(detalle)
        self.detalle = detalle


class ParametroInvalido(ErrorUsuario):
    estado = 400


class RutaNoPermitida(ErrorUsuario):
    estado = 403


class ArchivoNoEncontrado(ErrorUsuario):
    estado = 404


class SinDataset(ErrorUsuario):
    estado = 409

    def __init__(
        self, detalle: str = "No hay ningún archivo abierto. Abra uno de la lista."
    ) -> None:
        super().__init__(detalle)


class ArchivoInvalido(ErrorUsuario):
    estado = 422


class ConexionFallida(ErrorUsuario):
    """La base no respondió o rechazó la conexión. El detalle nunca lleva datos de acceso."""

    estado = 502


class Ocupado(ErrorUsuario):
    """Hay demasiadas operaciones iguales en curso; conviene reintentar en un momento."""

    estado = 429


class SinImplementar(ErrorUsuario):
    estado = 501

    def __init__(self, detalle: str = "Esta función todavía no está disponible.") -> None:
        super().__init__(detalle)
