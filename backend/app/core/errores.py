"""Errores de la lógica pura. Reemplazan los SystemExit de los scripts originales."""


class ErrorCore(Exception):
    """Base de todos los errores de `app.core`."""


class DatosInsuficientes(ErrorCore, ValueError):
    """Faltan precios, historia o posiciones para calcular."""


class CarteraVacia(DatosInsuficientes):
    """No hay posiciones que se puedan usar."""


class PesosInvalidos(ErrorCore, ValueError):
    """Los cambios de pesos pedidos no se pueden aplicar."""


class TopeSuperado(ErrorCore):
    """Una orden supera el tope por orden."""


class CuentaNoPaper(ErrorCore):
    """La cuenta no es una única cuenta paper."""


class PrecioViejo(ErrorCore):
    """El último precio es más viejo que lo permitido (¿mercado cerrado?)."""
