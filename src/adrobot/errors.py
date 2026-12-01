"""Errors the creator and the editor raise; `api.py` maps them to HTTP statuses."""


class NotFoundError(Exception):
    """The campaign, stream or offer link is not in the local database (404)."""


class ConflictError(Exception):
    """The operation does not fit the current state (409)."""


class FieldError(Exception):
    """Invalid input, keyed by the request field it belongs to (422)."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{field}: {message}" for field, message in errors.items()))
        self.errors = errors
