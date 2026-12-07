"""Errors raised by the Pixelorama bridge client."""

from typing import Any


class BridgeError(Exception):
    """A failure talking to Pixelorama, carrying a stable error code.

    Codes come from the extension (``BAD_PARAMS``, ``OUT_OF_RANGE``, ...) or are
    raised on the Python side: ``NOT_RUNNING``, ``NOT_INSTALLED``, ``VERSION_MISMATCH``,
    ``TIMEOUT`` (no answer in time; the command may or may not have been applied) and
    ``NO_BRIDGE`` (a Pixelorama process runs but has no bridge Claude can use).
    """

    def __init__(self, code: str, message: str, data: dict[str, Any] | None = None) -> None:
        """Create the error.

        Args:
            code: Stable upper-case error code.
            message: Plain-words explanation for the user.
            data: Extra structured details (possibly empty).
        """
        super().__init__(message)
        self.code = code
        self.message = message
        self.data: dict[str, Any] = dict(data) if data else {}

    def __str__(self) -> str:
        """Return ``CODE: message``."""
        return f"{self.code}: {self.message}"

    def __repr__(self) -> str:
        """Return a debugging representation."""
        return f"BridgeError({self.code!r}, {self.message!r}, {self.data!r})"
