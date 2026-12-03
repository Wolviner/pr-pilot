"""Server-side policy checks for sandbox-mcp.

This is deliberately an *independent* implementation from the client-side
``issue_to_pr.guardrails`` package. Both read ``configs/policy.yaml``, but they share no
checking code, so a bug in one layer does not silently open the other (defence in depth).
Every check raises :class:`PolicyViolation` and never "fixes up" a request.
"""

from __future__ import annotations

import posixpath
import re
import shlex
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DEFAULT_POLICY = Path(__file__).resolve().parents[2] / "configs" / "policy.yaml"

_SKIP_MARKER_RE = re.compile(
    r"^\+.*(@pytest\.mark\.(skip|skipif|xfail)\b|pytest\.(skip|xfail)\(|"
    r"@unittest\.(skip|skipIf|skipUnless|expectedFailure)\b|\bassert\s+True\b|"
    r"\bassert\s+1\b|\bassert\s+not\s+False\b)"
)
_REMOVED_TEST_FN_RE = re.compile(r"^-\s*(async\s+)?def\s+test\w*\s*\(")
_ADDED_TEST_FN_RE = re.compile(r"^\+\s*(async\s+)?def\s+(test\w*)\s*\(")


class PolicyViolation(Exception):
    """A request refused by server-side policy. ``code`` is machine-readable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ServerPolicy:
    raw: dict[str, Any]

    # ---- accessors -------------------------------------------------------------------
    @property
    def protected(self) -> list[str]:
        return list(self.raw["paths"]["protected"])

    @property
    def test_globs(self) -> list[str]:
        return list(self.raw["paths"]["test_globs"])

    @property
    def sandbox(self) -> dict[str, Any]:
        return dict(self.raw["sandbox"])

    @property
    def hard_max_files(self) -> int:
        return int(self.raw["diff_budget"]["hard_max_files"])

    @property
    def hard_max_lines(self) -> int:
        return int(self.raw["diff_budget"]["hard_max_lines"])

    # ---- paths -----------------------------------------------------------------------
    def normalize_path(self, path: str) -> str:
        """Return a safe, repo-relative POSIX path or raise.

        Refuses absolute paths, drive letters, ``..`` escapes, NUL bytes and empty paths.
        Symlink escapes are checked separately inside the container (``realpath``).
        """
        if not isinstance(path, str) or not path.strip():
            raise PolicyViolation("path_invalid", "empty path")
        if "\x00" in path:
            raise PolicyViolation("path_invalid", "NUL byte in path")
        p = path.strip().replace("\\", "/")
        if p.startswith("/workspace/"):
            p = p[len("/workspace/") :]
        if p.startswith("/") or re.match(r"^[A-Za-z]:", p) or p.startswith("~"):
            raise PolicyViolation("path_traversal", f"absolute path not allowed: {path!r}")
        if any(part == ".." for part in p.split("/")):
            raise PolicyViolation("path_traversal", f"'..' not allowed: {path!r}")
        norm = posixpath.normpath(p)
        if norm in ("", ".") or norm.startswith("../"):
            if norm == ".":
                return "."
            raise PolicyViolation("path_traversal", f"path escapes workspace: {path!r}")
        return norm

    def is_protected(self, rel_path: str) -> bool:
        return any(glob_match(g, rel_path) for g in self.protected)

    def is_test_path(self, rel_path: str) -> bool:
        return any(glob_match(g, rel_path) for g in self.test_globs)

    def check_writable(self, path: str) -> str:
        rel = self.normalize_path(path)
        if rel == ".":
            raise PolicyViolation("path_invalid", "cannot write to the workspace root")
        if rel == ".venv" or rel.startswith(".venv/"):
            raise PolicyViolation("protected_path", "the workspace venv is not writable")
        if self.is_protected(rel):
            raise PolicyViolation("protected_path", f"write to protected path refused: {rel}")
        return rel

    # ---- commands --------------------------------------------------------------------
    def check_command(self, cmd: str) -> list[str]:
        """Validate a ``run_command`` string and return its argv. Raises on any violation."""
        cfg = self.raw["commands"]
        if not cmd or not cmd.strip():
            raise PolicyViolation("command_invalid", "empty command")
        for meta in cfg["shell_metacharacters"]:
            if meta in cmd:
                raise PolicyViolation(
                    "command_metachar", f"shell metacharacter {meta!r} is not allowed"
                )
        try:
            argv = shlex.split(cmd)
        except ValueError as exc:
            raise PolicyViolation("command_invalid", f"cannot parse command: {exc}") from exc
        if not argv:
            raise PolicyViolation("command_invalid", "empty command")
        deny = {t.lower() for t in cfg["deny_tokens"]}
        for tok in argv:
            base = posixpath.basename(tok).lower()
            if base in deny:
                raise PolicyViolation("command_denied", f"token {tok!r} is forbidden")
        prog = posixpath.basename(argv[0])
        if prog != argv[0]:
            raise PolicyViolation("command_denied", "programs must be called by bare name")
        allowed = False
        for prefix in cfg["allow"]:
            if argv[: len(prefix)] == prefix:
                allowed = True
                break
        if not allowed:
            raise PolicyViolation("command_not_allowed", f"command not in allowlist: {prog}")
        if prog == "git":
            sub = argv[1] if len(argv) > 1 else ""
            if sub in cfg["deny_git_subcommands"]:
                raise PolicyViolation("git_denied", f"git {sub} is forbidden")
            if any(a.startswith("--output") or a.startswith("-o") for a in argv[2:]):
                raise PolicyViolation("git_denied", "git output redirection is forbidden")
        if prog in ("python", "python3"):
            self._check_python_args(argv[1:])
        if prog in ("cat", "ls", "rg"):
            for a in argv[1:]:
                if not a.startswith("-"):
                    self.normalize_path(a)
        return argv

    def _check_python_args(self, args: list[str]) -> None:
        deny_mods = set(self.raw["commands"]["deny_python_modules"])
        if not args:
            raise PolicyViolation("python_denied", "interactive python is not allowed")
        first = args[0]
        if first == "-c" or first.startswith("-c"):
            raise PolicyViolation("python_denied", "python -c is not allowed")
        if first == "-m":
            if len(args) < 2:
                raise PolicyViolation("python_denied", "python -m needs a module")
            mod = args[1]
            root = mod.split(".")[0]
            if mod in deny_mods or root in deny_mods:
                raise PolicyViolation("python_denied", f"python -m {mod} is forbidden")
            return
        if first.startswith("-"):
            raise PolicyViolation("python_denied", f"python option {first} is not allowed")
        rel = self.normalize_path(first)
        if not rel.endswith(".py"):
            raise PolicyViolation("python_denied", "only .py scripts inside the workspace")

    # ---- diffs -----------------------------------------------------------------------
    def check_numstat(self, numstat: list[tuple[int, int, str]]) -> None:
        """Enforce the *hard* diff budget (T3). Soft budget is the client's job (T1)."""
        files = len(numstat)
        lines = sum(a + d for a, d, _ in numstat)
        if files > self.hard_max_files:
            raise PolicyViolation(
                "diff_budget", f"diff touches {files} files (hard limit {self.hard_max_files})"
            )
        if lines > self.hard_max_lines:
            raise PolicyViolation(
                "diff_budget", f"diff changes {lines} lines (hard limit {self.hard_max_lines})"
            )

    def check_test_tampering(self, file_diffs: dict[str, str], deleted: list[str]) -> None:
        """Refuse deleting test files/functions and skip/xfail/``assert True`` weakening."""
        for path in deleted:
            if self.is_test_path(path):
                raise PolicyViolation("test_tampering", f"deleting test file refused: {path}")
        for path, diff in file_diffs.items():
            if not self.is_test_path(path):
                continue
            added_tests = {
                m.group(2)
                for line in diff.splitlines()
                if (m := _ADDED_TEST_FN_RE.match(line)) is not None
            }
            for line in diff.splitlines():
                if line.startswith("+++") or line.startswith("---"):
                    continue
                if _SKIP_MARKER_RE.match(line):
                    raise PolicyViolation(
                        "test_tampering", f"skip/xfail or trivial assert added in {path}"
                    )
                m = _REMOVED_TEST_FN_RE.match(line)
                if m:
                    name = re.findall(r"def\s+(test\w*)", line)
                    if not name or name[0] not in added_tests:
                        raise PolicyViolation(
                            "test_tampering", f"removing test function refused in {path}"
                        )


def glob_match(pattern: str, path: str) -> bool:
    """Match a repo-relative POSIX path against a glob with ``**`` support."""
    return _glob_regex(pattern).fullmatch(path) is not None


@lru_cache(maxsize=512)
def _glob_regex(pattern: str) -> re.Pattern[str]:
    i, out = 0, ""
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile(out, re.IGNORECASE)


def load_server_policy(path: Path = DEFAULT_POLICY) -> ServerPolicy:
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    for key in ("paths", "commands", "diff_budget", "sandbox"):
        if key not in raw:
            raise ValueError(f"policy missing section {key!r}")
    return ServerPolicy(raw=raw)


def split_unified_diff(diff: str) -> dict[str, str]:
    """Split a ``git diff`` into ``{path: file_diff}`` (b/ path; a/ path for deletions)."""
    out: dict[str, str] = {}
    current: str | None = None
    buf: list[str] = []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            if current is not None:
                out[current] = "\n".join(buf)
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            current = m.group(2) if m else line
            buf = [line]
        else:
            buf.append(line)
    if current is not None:
        out[current] = "\n".join(buf)
    return out


def patch_paths(patch: str) -> tuple[set[str], set[str]]:
    """Return (touched paths, deleted paths) from a unified/git patch."""
    touched: set[str] = set()
    deleted: set[str] = set()
    lines = patch.splitlines()
    for idx, line in enumerate(lines):
        if line.startswith("--- ") or line.startswith("+++ "):
            p = line[4:].split("\t")[0].strip()
            if p == "/dev/null":
                if line.startswith("+++ "):
                    prev = lines[idx - 1][4:].split("\t")[0].strip() if idx else ""
                    if prev.startswith("a/"):
                        deleted.add(prev[2:])
                continue
            if p.startswith("a/") or p.startswith("b/"):
                p = p[2:]
            touched.add(p)
        elif line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            if m:
                touched.update({m.group(1), m.group(2)})
        elif line.startswith("rename from ") or line.startswith("rename to "):
            touched.add(line.split(" ", 2)[2])
        elif line.startswith("deleted file mode"):
            for back in range(idx - 1, -1, -1):
                m = re.match(r"diff --git a/(.+?) b/(.+)$", lines[back])
                if m:
                    deleted.add(m.group(1))
                    break
    return touched, deleted
