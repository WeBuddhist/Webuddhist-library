"""Domain exceptions raised by OpenPecha operations."""


class OpenPechaError(Exception):
    status_code = 500

    def __init__(self, message: str, errors: list[dict[str, str]] | None = None) -> None:
        """`errors` lists each problem as {"detail": ..., "pointer": ...}, as in an RFC 9457 problem document."""
        super().__init__(message)
        self.message = message
        self.errors = errors


class DataNotFoundError(OpenPechaError):
    status_code = 404


class InvalidRequestError(OpenPechaError):
    status_code = 400


class DataConflictError(OpenPechaError):
    status_code = 409


class DataValidationError(OpenPechaError):
    status_code = 422


class ServiceUnavailableError(OpenPechaError):
    status_code = 503


class UnauthorizedError(OpenPechaError):
    status_code = 401


class ForbiddenError(OpenPechaError):
    status_code = 403
