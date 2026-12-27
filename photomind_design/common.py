"""Shared input checks and error reporting. No rendering dependencies."""

import re

DEFAULT_CACHE_MB = 64
_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}")


class PreflightError(ValueError):
    def __init__(self, issues):
        super().__init__("Design preflight failed")
        self.issues = issues


def require(value, message):
    if not value:
        raise ValueError(message)


def name(value):
    require(isinstance(value, str) and _NAME.fullmatch(value), f"Invalid ID: {value!r}")
    return value
