"""Business errors. Routers translate them to HTTP through handlers in main.py."""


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
    """A dependency (e.g. Redis) is not responding."""

    status_code = 503
