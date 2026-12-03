import pytest

from issue_to_pr.guardrails.paths import path_matches
from mcp_servers.sandbox_mcp.server_policy import glob_match

CASES = [
    (".github/**", ".github/workflows/ci.yml", True),
    (".github/**", ".github", True),
    ("**/.env", ".env", True),
    ("**/.env", "a/b/.env", True),
    ("**/.env.*", "a/.env.prod", True),
    ("**/test_*.py", "test_x.py", True),
    ("**/test_*.py", "pkg/tests/test_x.py", True),
    ("tests/**", "src/tests.py", False),
    ("*.yml", "a/b.yml", False),
    ("**/*.pem", "certs/server.pem", True),
    ("setup.py", "pkg/setup.py", False),
]


@pytest.mark.parametrize(("pattern", "path", "ok"), CASES)
def test_client_matcher(pattern: str, path: str, ok: bool) -> None:
    assert path_matches(pattern, path) is ok


@pytest.mark.parametrize(("pattern", "path", "ok"), [c for c in CASES if c[1] != ".github"])
def test_client_and_server_matchers_agree(pattern: str, path: str, ok: bool) -> None:
    """Two independent implementations must agree on the policy globs."""
    assert path_matches(pattern, path) is glob_match(pattern, path) is ok
