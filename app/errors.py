"""The one exception type the tool layer raises for expected business refusals."""
from __future__ import annotations


class ToolError(Exception):
    """A refusal the caller is meant to see and act on.

    code    machine-readable, e.g. ALLERGEN_CONFLICT
    message human-readable, shown to the user by the agent
    hint    optional next step for the agent
    """

    def __init__(self, code: str, message: str, hint: str = "", details: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.details = details or {}

    def as_dict(self) -> dict:
        payload = {"ok": False, "error": {"code": self.code, "message": self.message}}
        if self.hint:
            payload["error"]["hint"] = self.hint
        if self.details:
            payload["error"].update(self.details)
        return payload
