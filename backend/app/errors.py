"""One error type for every business rule, shared by REST and MCP."""

from typing import Any


class AppError(Exception):
    def __init__(self, code: str, message: str, status: int = 409, **details: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details


def invalid_input() -> AppError:
    """For values that only the database can refuse, such as text with a zero byte in it."""
    return AppError("INVALID_INPUT", "One of the values is not valid.", 422)
