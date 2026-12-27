"""Only an explicit Paper render reads the local library. No installation or fetch on open."""

from importlib.resources import files


def library() -> str:
    return (
        files("photomind_design")
        .joinpath("vendor", "paper", "paper.js")
        .read_text(encoding="utf-8")
    )
