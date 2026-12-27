"""PhotoMind HTML layers and optional design templates."""

__all__ = ["Design"]


def __getattr__(name):
    if name == "Design":
        from .project import Design

        return Design
    raise AttributeError(name)
