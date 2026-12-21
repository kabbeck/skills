from __future__ import annotations


class JiraError(Exception):
    """Any failure the CLI reports to the user as `error: …`."""


class ApiError(JiraError):
    """Non-2xx response from Jira."""

    def __init__(self, status: int, detail: str):
        super().__init__(f"Jira responded {status}: {detail}")
        self.status = status
        self.detail = detail
