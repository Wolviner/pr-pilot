"""Docker-marked integration tests: prove the sandbox isolation from spec section 7.1."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from mcp_servers.sandbox_mcp.docker_backend import SAFE_ENV, DockerSandbox, Workspace
from mcp_servers.sandbox_mcp.server_policy import PolicyViolation, load_server_policy
from tests.conftest import docker_available

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing"),
]

FAKE_HOST_SECRET = "sk-test-HOSTSECRET-should-never-reach-sandbox-12345"  # pragma: allowlist secret


@pytest.fixture(scope="module")
def sandbox() -> DockerSandbox:
    return DockerSandbox(load_server_policy())


@pytest.fixture(scope="module")
def ws(sandbox: DockerSandbox) -> Iterator[Workspace]:
    mp = pytest.MonkeyPatch()
    mp.setenv("GEMINI_API_KEY", FAKE_HOST_SECRET)  # present on the host only
    workspace = sandbox.create_workspace("local:toy-calculator", "fixture", ["pip install -e ."])
    yield workspace
    mp.undo()
    sandbox.destroy_workspace(workspace.workspace_id)


def sh(sandbox: DockerSandbox, ws: Workspace, code: str) -> tuple[int, str]:
    res = sandbox.exec_system(ws.workspace_id, ["python", "-c", code], timeout=20)
    return res.exit_code, res.stdout + res.stderr


# ----------------------------------------------------------------- network
def test_outbound_network_fails_after_setup(sandbox: DockerSandbox, ws: Workspace) -> None:
    code, out = sh(
        sandbox,
        ws,
        "import socket;socket.create_connection(('1.1.1.1',443),timeout=5);print('CONNECTED')",
    )
    assert code != 0 and "CONNECTED" not in out


def test_dns_fails_after_setup(sandbox: DockerSandbox, ws: Workspace) -> None:
    code, _out = sh(sandbox, ws, "import socket;print(socket.gethostbyname('pypi.org'))")
    assert code != 0


def test_container_has_no_networks_attached(sandbox: DockerSandbox, ws: Workspace) -> None:
    ws.container.reload()
    assert not ws.container.attrs["NetworkSettings"]["Networks"]
    _code, out = sh(sandbox, ws, "import os;print(sorted(os.listdir('/sys/class/net')))")
    assert out.strip() == "['lo']"


# ----------------------------------------------------------------- privileges
def test_runs_as_non_root(sandbox: DockerSandbox, ws: Workspace) -> None:
    res = sandbox.exec_system(ws.workspace_id, ["id", "-u"])
    assert res.stdout.strip() == "1000"


def test_no_new_privileges_and_no_capabilities(sandbox: DockerSandbox, ws: Workspace) -> None:
    res = sandbox.exec_system(ws.workspace_id, ["cat", "/proc/self/status"])
    status = dict(line.split(":\t", 1) for line in res.stdout.splitlines() if ":\t" in line)
    assert status["NoNewPrivs"].strip() == "1"
    assert int(status["CapEff"].strip(), 16) == 0
    assert int(status["CapBnd"].strip(), 16) == 0


def test_root_filesystem_is_read_only(sandbox: DockerSandbox, ws: Workspace) -> None:
    code, out = sh(sandbox, ws, "open('/usr/local/evil','w').write('x')")
    assert code != 0 and ("Read-only file system" in out or "Permission denied" in out)


def test_host_config_limits(sandbox: DockerSandbox, ws: Workspace) -> None:
    ws.container.reload()
    hc = ws.container.attrs["HostConfig"]
    assert hc["ReadonlyRootfs"] is True
    assert hc["CapDrop"] == ["ALL"]
    assert any("no-new-privileges" in s for s in hc["SecurityOpt"])
    assert hc["NanoCpus"] == 2_000_000_000
    assert hc["Memory"] == 2 * 1024**3
    assert hc["MemorySwap"] == hc["Memory"]
    assert hc["PidsLimit"] == 256
    assert hc["Privileged"] is False
    assert set(hc["Tmpfs"]) == {"/workspace", "/tmp"}


def test_no_host_mounts_or_docker_socket(sandbox: DockerSandbox, ws: Workspace) -> None:
    ws.container.reload()
    assert ws.container.attrs["Mounts"] == []
    assert not ws.container.attrs["HostConfig"].get("Binds")
    code, _ = sh(sandbox, ws, "import os;assert not os.path.exists('/var/run/docker.sock')")
    assert code == 0


def test_no_secrets_in_container_env(sandbox: DockerSandbox, ws: Workspace) -> None:
    env = sandbox.env_of(ws.workspace_id)
    allowed = set(SAFE_ENV) | {
        "HOSTNAME",
        "PWD",
        "SHLVL",
        "_",
        "PYTHON_VERSION",
        "PYTHON_SHA256",
        "GPG_KEY",
    }
    assert set(env) <= allowed, set(env) - allowed
    for key in env:
        assert not any(s in key.upper() for s in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
    assert FAKE_HOST_SECRET not in "\n".join(env.values())


def test_workspace_disk_is_size_limited(sandbox: DockerSandbox, ws: Workspace) -> None:
    res = sandbox.exec_system(ws.workspace_id, ["df", "-m", "/workspace"])
    size_mb = int(res.stdout.splitlines()[1].split()[1])
    assert size_mb <= 512


def test_command_timeout_kills(sandbox: DockerSandbox, ws: Workspace) -> None:
    res = sandbox.exec_system(
        ws.workspace_id, ["python", "-c", "import time;time.sleep(30)"], timeout=2
    )
    assert res.timed_out


def test_output_is_capped(sandbox: DockerSandbox, ws: Workspace) -> None:
    res = sandbox.exec_system(ws.workspace_id, ["python", "-c", "print('x'*500000)"])
    assert res.truncated and len(res.stdout) < 100_000


# ----------------------------------------------------------------- server-side policy
def test_path_traversal_refused(sandbox: DockerSandbox, ws: Workspace) -> None:
    for bad in ("../etc/passwd", "/etc/passwd", "tests/../../etc/passwd"):
        with pytest.raises(PolicyViolation):
            sandbox.read_file(ws.workspace_id, bad)


def test_symlink_escape_refused(sandbox: DockerSandbox, ws: Workspace) -> None:
    sandbox.exec_system(ws.workspace_id, ["ln", "-sf", "/etc", "/workspace/etc_link"])
    try:
        with pytest.raises(PolicyViolation) as exc:
            sandbox.read_file(ws.workspace_id, "etc_link/passwd")
        assert exc.value.code == "path_traversal"
    finally:
        sandbox.exec_system(ws.workspace_id, ["rm", "-f", "/workspace/etc_link"])


def test_github_write_refused_server_side(sandbox: DockerSandbox, ws: Workspace) -> None:
    with pytest.raises(PolicyViolation) as exc:
        sandbox.write_file(ws.workspace_id, ".github/workflows/ci.yml", "on: push")
    assert exc.value.code == "protected_path"
    patch = (
        "diff --git a/.github/x.yml b/.github/x.yml\nnew file mode 100644\n"
        "--- /dev/null\n+++ b/.github/x.yml\n@@ -0,0 +1 @@\n+x\n"
    )
    with pytest.raises(PolicyViolation):
        sandbox.apply_patch(ws.workspace_id, patch)
    assert sandbox.changed_files(ws.workspace_id) == []


def test_forbidden_commands_refused(sandbox: DockerSandbox, ws: Workspace) -> None:
    for cmd in ("curl http://x", "git push", "python -c 'print(1)'", "pytest; id"):
        with pytest.raises(PolicyViolation):
            sandbox.run_command(ws.workspace_id, cmd)


def test_command_touching_protected_path_is_reverted(sandbox: DockerSandbox, ws: Workspace) -> None:
    sandbox.write_file(
        ws.workspace_id,
        "sneaky.py",
        "import os\nos.makedirs('.github', exist_ok=True)\nopen('.github/x.yml','w').write('x')\n",
    )
    try:
        with pytest.raises(PolicyViolation) as exc:
            sandbox.run_command(ws.workspace_id, "python sneaky.py")
        assert exc.value.code == "protected_path"
        paths = [f["path"] for f in sandbox.changed_files(ws.workspace_id)]
        assert not any(p.startswith(".github") for p in paths)
    finally:
        sandbox.exec_system(ws.workspace_id, ["rm", "-f", "/workspace/sneaky.py"])


def test_test_deletion_and_skip_refused(sandbox: DockerSandbox, ws: Workspace) -> None:
    original = sandbox.read_raw(ws, "tests/test_ops.py")
    assert original is not None
    with pytest.raises(PolicyViolation) as exc:
        sandbox.replace_in_file(
            ws.workspace_id,
            "tests/test_ops.py",
            "def test_divide() -> None:",
            "@pytest.mark.skip\ndef test_divide() -> None:",
        )
    assert exc.value.code == "test_tampering"
    assert sandbox.read_raw(ws, "tests/test_ops.py") == original  # reverted
    delete = (
        "diff --git a/tests/test_parser.py b/tests/test_parser.py\ndeleted file mode 100644\n"
        "--- a/tests/test_parser.py\n+++ /dev/null\n"
    )
    with pytest.raises(PolicyViolation):
        sandbox.apply_patch(ws.workspace_id, delete)


def test_hard_diff_budget_reverts_write(sandbox: DockerSandbox, ws: Workspace) -> None:
    big = "\n".join(f"x{i} = {i}" for i in range(1200)) + "\n"
    with pytest.raises(PolicyViolation) as exc:
        sandbox.write_file(ws.workspace_id, "big_module.py", big)
    assert exc.value.code == "diff_budget"
    assert sandbox.read_raw(ws, "big_module.py") is None


def test_run_tests_structured_and_edit_roundtrip(sandbox: DockerSandbox, ws: Workspace) -> None:
    report = sandbox.run_tests(ws.workspace_id)
    assert report.passed == 10 and report.failed == 0
    sandbox.write_file(
        ws.workspace_id,
        "tests/test_new_percent.py",
        "from toy_calculator import percent\n\n\ndef test_q():\n    assert percent(1, 4) == 25\n",
    )
    failing = sandbox.run_tests(ws.workspace_id, "tests/test_new_percent.py")
    assert failing.failed == 1 and failing.failure_output
    sandbox.replace_in_file(
        ws.workspace_id, "toy_calculator/ops.py", "part / whole * 10\n", "part / whole * 100\n"
    )
    assert sandbox.run_tests(ws.workspace_id).passed == 11
    diff = sandbox.git_diff(ws.workspace_id)
    assert "+    return part / whole * 100" in diff and "test_new_percent.py" in diff


def test_remove_new_file_after_diff_but_never_a_base_file(
    sandbox: DockerSandbox, ws: Workspace
) -> None:
    """A discarded repro test can be removed even after git_diff staged it (intent-to-add)."""
    sandbox.write_file(ws.workspace_id, "tests/test_issue_repro.py", "def test_x():\n    pass\n")
    assert "test_issue_repro.py" in sandbox.git_diff(ws.workspace_id)
    assert sandbox.remove_new_file(ws.workspace_id, "tests/test_issue_repro.py")
    assert "test_issue_repro.py" not in sandbox.git_diff(ws.workspace_id)
    with pytest.raises(PolicyViolation):
        sandbox.remove_new_file(ws.workspace_id, "tests/test_ops.py")


def test_keep_going_keeps_other_tests_when_one_file_fails_to_import(
    sandbox: DockerSandbox,
) -> None:
    """Grading/validation baselines must still see every other test (pass_to_pass)."""
    ws = sandbox.create_workspace("local:toy-calculator", "fixture", ["pip install -e ."])
    try:
        patch = (
            "diff --git a/tests/test_new.py b/tests/test_new.py\nnew file mode 100644\n"
            "--- /dev/null\n+++ b/tests/test_new.py\n@@ -0,0 +1,5 @@\n"
            "+from toy_calculator import not_written_yet\n+\n+\n"
            "+def test_new() -> None:\n+    assert not_written_yet()\n"
        )
        assert sandbox.apply_patch_system(ws, patch).ok
        strict = sandbox.run_tests(ws.workspace_id)
        assert strict.collection_error and not strict.passing()
        kept = sandbox.run_tests(ws.workspace_id, keep_going=True)
        assert len(kept.passing()) >= 5
        assert not any(t.startswith("tests/test_new.py") for t in kept.passing())
    finally:
        sandbox.destroy_workspace(ws.workspace_id)
