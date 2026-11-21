"""Errores de negocio. Los routers los traducen a HTTP mediante manejadores en main.py."""


class AppError(Exception):
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class BusinessValidationError(AppError):
    status_code = 422


class ServiceUnavailableError(AppError):
    """Una dependencia (p. ej. Redis) no responde."""

    status_code = 503
