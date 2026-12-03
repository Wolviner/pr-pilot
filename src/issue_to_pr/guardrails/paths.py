"""Client-side path matching (independent of sandbox-mcp's implementation on purpose)."""

from __future__ import annotations

from fnmatch import fnmatchcase


def _match_segments(pattern: list[str], path: list[str]) -> bool:
    if not pattern:
        return not path
    head, rest = pattern[0], pattern[1:]
    if head == "**":
        # ``**`` matches zero or more whole segments.
        return any(_match_segments(rest, path[i:]) for i in range(len(path) + 1))
    if not path:
        return False
    return fnmatchcase(path[0], head) and _match_segments(rest, path[1:])


def path_matches(pattern: str, path: str) -> bool:
    """Segment-wise glob match with ``**`` support; case-insensitive (Windows-safe)."""
    p = [s for s in pattern.lower().split("/") if s]
    q = [s for s in path.lower().replace("\\", "/").split("/") if s]
    return _match_segments(p, q)


def matches_any(patterns: list[str], path: str) -> bool:
    return any(path_matches(g, path) for g in patterns)
