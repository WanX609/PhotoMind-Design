"""Shared input checks and error reporting. No rendering dependencies."""

import re

DEFAULT_CACHE_MB = 64
_NAME = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}")


class PreflightError(ValueError):
    def __init__(self, issues):
        self.issues = issues
        lines = ["Design preflight failed"]
        for row in issues[:8]:
            line = row["code"]
            if "id" in row:
                line += f" #{row['id']}"
            if "other" in row:
                line += f" / #{row['other']}"
            if "direction" in row and "px" in row:
                line += f" ({row['direction']} {row['px']} px)"
            if "width_px" in row and "height_px" in row:
                line += f" ({row['width_px']} x {row['height_px']} px)"
            lines.append("  " + line)
        if len(issues) > 8:
            lines.append(f"  ... {len(issues) - 8} more in .issues")
        super().__init__("\n".join(lines))


def require(value, message):
    if not value:
        raise ValueError(message)


def name(value):
    require(isinstance(value, str) and _NAME.fullmatch(value), f"Invalid ID: {value!r}")
    return value
