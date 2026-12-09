"""Docker backend for sandbox-mcp: hardened, ephemeral, per-task containers.

Isolation (spec section 7.1), all set here and covered by docker-marked tests:

* non-root user (uid 1000), ``no-new-privileges``, every Linux capability dropped;
* read-only root filesystem; ``/workspace`` and ``/tmp`` are size-limited tmpfs mounts, so the
  disk limit is enforced by the kernel (this works on Docker Desktop / WSL2);
* no host directories and no Docker socket mounted; files are moved in and out through
  ``exec`` only;
* an explicit, minimal environment with no secrets;
* network attached only while cloning and installing, then disconnected for the rest of the run;
* CPU, memory (no swap), pids, per-command timeout and output-size limits.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import posixpath
import re
import secrets
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import docker
from docker.errors import APIError, NotFound
from docker.models.containers import Container

from issue_to_pr.models import TestOutcome, TestReport
from mcp_servers.sandbox_mcp.server_policy import (
    PolicyViolation,
    ServerPolicy,
    patch_paths,
    split_unified_diff,
)

WORKDIR = "/workspace"
VENV = "/workspace/.venv"
SETUP_NETWORK = "issue-to-pr-setup"
UID = "1000:1000"
REPORT_OMIT = {"collectors", "keywords", "streams", "log"}
# The ONLY environment the container ever sees. No secrets, ever (a test asserts this).
SAFE_ENV: dict[str, str] = {
    "HOME": "/tmp",
    "PATH": f"{VENV}/bin:/usr/local/bin:/usr/bin:/bin",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONUNBUFFERED": "1",
    "PIP_NO_CACHE_DIR": "1",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "LANG": "C.UTF-8",
}
_CHUNK = 60_000  # base64 chars per exec argument (well under Linux MAX_ARG_STRLEN)
_MAX_WRITE_BYTES = 256_000
_GITHUB_URL = re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+?(\.git)?$")
_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
FIXTURES_ROOT = Path(__file__).resolve().parents[2] / "fixtures"


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


@dataclass
class Workspace:
    workspace_id: str
    container: Container
    base_commit: str
    network_attached: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


class SandboxError(Exception):
    pass


def parse_outcome(raw: str) -> TestOutcome:
    """Map a pytest-json-report outcome to :class:`TestOutcome`.

    pytest 9 reports tests that use ``subTest`` as e.g. ``"subtests passed"`` or
    ``"subtests failed"``; anything unrecognised is an error (fail closed).
    """
    o = raw.strip().lower()
    try:
        return TestOutcome(o)
    except ValueError:
        pass
    for word, outcome in (
        ("xfail", TestOutcome.xfailed),
        ("xpass", TestOutcome.xpassed),
        ("fail", TestOutcome.failed),
        ("error", TestOutcome.error),
        ("pass", TestOutcome.passed),
        ("skip", TestOutcome.skipped),
    ):
        if word in o:
            return outcome
    return TestOutcome.error


class DockerSandbox:
    """Owns container lifecycle and all in-container operations. Enforces server policy."""

    def __init__(self, policy: ServerPolicy, client: docker.DockerClient | None = None) -> None:
        self.policy = policy
        self.client = client or docker.from_env()
        self._workspaces: dict[str, Workspace] = {}
        self.cfg = policy.sandbox

    # ------------------------------------------------------------------ lifecycle
    def create_workspace(
        self,
        repo_url: str,
        commit: str,
        setup_cmds: list[str],
        *,
        run_label: str = "",
    ) -> Workspace:
        """Start a hardened container, load the repo at ``commit``, install, then cut network."""
        self._validate_repo_source(repo_url, commit)
        ws_id = "ws-" + secrets.token_hex(6)
        network = self._ensure_setup_network()
        container = self.client.containers.run(
            self.cfg["image"],
            command=["sleep", "infinity"],
            detach=True,
            user=UID,
            working_dir=WORKDIR,
            read_only=True,
            tmpfs={
                WORKDIR: f"size={self.cfg['max_workspace_mb']}m,mode=1777,exec",
                "/tmp": f"size={self.cfg['tmpfs_size_mb']}m,mode=1777,exec",
            },
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            nano_cpus=int(float(self.cfg["cpus"]) * 1e9),
            mem_limit=self.cfg["memory"],
            memswap_limit=self.cfg["memory"],
            pids_limit=int(self.cfg["pids_limit"]),
            environment=SAFE_ENV,
            network=network.name,
            labels={
                self.cfg["label"]: "1",
                f"{self.cfg['label']}.workspace": ws_id,
                f"{self.cfg['label']}.run": run_label[:60],
                f"{self.cfg['label']}.created": str(int(time.time())),
            },
            init=True,
            auto_remove=False,
        )
        ws = Workspace(ws_id, container, base_commit=commit, network_attached=True)
        self._workspaces[ws_id] = ws
        try:
            self._load_repo(ws, repo_url, commit)
            self._snapshot_git(ws)
            self._exec(ws, ["python", "-m", "venv", "--system-site-packages", VENV], timeout=120)
            for cmd in setup_cmds:
                res = self._exec(ws, ["sh", "-c", cmd], timeout=300)
                if not res.ok:
                    raise SandboxError(f"setup command failed ({cmd!r}): {res.stderr[-2000:]}")
        except Exception:
            self.disconnect_network(ws)
            raise
        self.disconnect_network(ws)
        return ws

    def disconnect_network(self, ws: Workspace) -> None:
        """Detach every network. After this the container only has loopback."""
        ws.container.reload()
        nets = ws.container.attrs.get("NetworkSettings", {}).get("Networks", {}) or {}
        for name in list(nets):
            with contextlib.suppress(NotFound, APIError):
                self.client.networks.get(name).disconnect(ws.container, force=True)
        ws.network_attached = False

    def destroy_workspace(self, workspace_id: str) -> bool:
        ws = self._workspaces.pop(workspace_id, None)
        container = ws.container if ws else self._find_container(workspace_id)
        if container is None:
            return False
        try:
            container.remove(force=True)
        except NotFound:
            return False
        return True

    def get(self, workspace_id: str) -> Workspace:
        if not re.fullmatch(r"ws-[0-9a-f]{12}", workspace_id or ""):
            raise PolicyViolation("workspace_invalid", "unknown workspace id")
        ws = self._workspaces.get(workspace_id)
        if ws is None:
            container = self._find_container(workspace_id)
            if container is None:
                raise PolicyViolation("workspace_invalid", f"no workspace {workspace_id}")
            ws = Workspace(workspace_id, container, base_commit="unknown")
            self._workspaces[workspace_id] = ws
        return ws

    def cleanup_orphans(self, older_than_s: int = 0, keep: set[str] | None = None) -> int:
        removed = 0
        now = time.time()
        label = self.cfg["label"]
        for c in self.client.containers.list(all=True, filters={"label": f"{label}=1"}):
            if c.labels.get(f"{label}.workspace") in (keep or set()):
                continue
            created = int(c.labels.get(f"{label}.created", "0"))
            if now - created >= older_than_s:
                c.remove(force=True)
                removed += 1
        return removed

    # ------------------------------------------------------------------ read tools
    def list_dir(self, workspace_id: str, path: str = ".", depth: int = 2) -> str:
        ws = self.get(workspace_id)
        rel = self.policy.normalize_path(path)
        self._check_realpath(ws, rel)
        depth = max(1, min(int(depth), 4))
        script = (
            "import os,sys\n"
            "root=sys.argv[1]; d=int(sys.argv[2]); out=[]\n"
            "base=root.rstrip('/').count('/')\n"
            "for cur,dirs,files in os.walk(root):\n"
            "  skip=('.git','.venv','__pycache__','.pytest_cache','node_modules','.mypy_cache')\n"
            "  dirs[:]=sorted(x for x in dirs if x not in skip and not x.endswith('.egg-info'))\n"
            "  lvl=cur.rstrip('/').count('/')-base\n"
            "  if lvl>=d: dirs[:]=[]\n"
            "  rel=os.path.relpath(cur,'/workspace')\n"
            "  out.append(('' if rel=='.' else rel+'/'))\n"
            "  out += [os.path.join('' if rel=='.' else rel, f) for f in sorted(files)]\n"
            "print('\\n'.join(x for x in out if x))\n"
        )
        res = self._exec(ws, ["python", "-c", script, posixpath.join(WORKDIR, rel), str(depth)])
        return self._cap(res.stdout or res.stderr)

    def read_file(
        self, workspace_id: str, path: str, start_line: int = 1, end_line: int = 400
    ) -> str:
        ws = self.get(workspace_id)
        rel = self.policy.normalize_path(path)
        self._check_realpath(ws, rel)
        start = max(1, int(start_line))
        end = max(start, min(int(end_line), start + 800))
        script = (
            "import sys\n"
            "p,s,e=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])\n"
            "with open(p,encoding='utf-8',errors='replace') as f: lines=f.readlines()\n"
            "out=[f'{i:5d} | {l.rstrip()}' for i,l in enumerate(lines,1) if s<=i<=e]\n"
            "print(f'# {len(lines)} lines total')\n"
            "print('\\n'.join(out))\n"
        )
        res = self._exec(
            ws, ["python", "-c", script, posixpath.join(WORKDIR, rel), str(start), str(end)]
        )
        if not res.ok:
            raise PolicyViolation("read_failed", res.stderr.strip()[-300:] or "read failed")
        return self._cap(res.stdout)

    def search_code(self, workspace_id: str, pattern: str, glob: str | None = None) -> str:
        ws = self.get(workspace_id)
        if not pattern or len(pattern) > 300:
            raise PolicyViolation("search_invalid", "pattern must be 1..300 characters")
        argv = ["rg", "-n", "--no-heading", "--max-count", "20", "--max-columns", "300"]
        argv += ["--glob", "!.venv", "--glob", "!.git"]
        if glob:
            if ".." in glob or glob.startswith("/"):
                raise PolicyViolation("path_traversal", "glob must be relative")
            argv += ["--glob", glob]
        argv += ["-e", pattern, "."]
        res = self._exec(ws, argv)
        if res.exit_code == 1:
            return "(no matches)"
        return self._cap(res.stdout or res.stderr)

    def find_symbol(self, workspace_id: str, name: str) -> str:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,100}", name or ""):
            raise PolicyViolation("search_invalid", "symbol must be a Python identifier")
        return self.search_code(
            workspace_id, rf"^\s*(async\s+def|def|class)\s+{name}\b|^{name}\s*=", "*.py"
        )

    def git_diff(self, workspace_id: str) -> str:
        ws = self.get(workspace_id)
        self._exec(ws, ["git", "add", "-A", "-N", "."])
        res = self._exec(ws, ["git", "diff", "--no-color", "--no-ext-diff"], cap=2_000_000)
        return res.stdout

    def numstat(self, ws: Workspace) -> list[tuple[int, int, str]]:
        self._exec(ws, ["git", "add", "-A", "-N", "."])
        res = self._exec(ws, ["git", "diff", "--numstat", "--no-color"])
        out: list[tuple[int, int, str]] = []
        for line in res.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                a = int(parts[0]) if parts[0].isdigit() else 0
                d = int(parts[1]) if parts[1].isdigit() else 0
                out.append((a, d, parts[2]))
        return out

    def changed_files(self, workspace_id: str) -> list[dict[str, str]]:
        ws = self.get(workspace_id)
        res = self._exec(ws, ["git", "status", "--porcelain", "--untracked-files=all"])
        files = []
        for line in res.stdout.splitlines():
            if len(line) > 3:
                files.append({"status": line[:2].strip(), "path": line[3:].strip()})
        return files

    def export_changes(self, workspace_id: str) -> dict[str, Any]:
        """Changed files with raw content, for publishing (system use only).

        Protected paths are refused here too, so nothing protected can ever be exported.
        """
        ws = self.get(workspace_id)
        out: list[dict[str, Any]] = []
        for f in self.changed_files(workspace_id):
            path = self.policy.normalize_path(f["path"])
            if self.policy.is_protected(path):
                raise PolicyViolation("protected_path", f"refusing to export {path}")
            deleted = f["status"] == "D"
            out.append(
                {
                    "path": path,
                    "status": f["status"],
                    "content": None if deleted else self.read_raw(ws, path),
                }
            )
        return {"base_commit": ws.base_commit, "files": out}

    def read_raw(self, ws: Workspace, rel: str) -> str | None:
        """Return file content (system use only), or None if missing."""
        script = (
            "import sys,os\n"
            "p=sys.argv[1]\n"
            "print(open(p,encoding='utf-8',errors='replace').read() if os.path.isfile(p) "
            "else '\\x00MISSING', end='')\n"
        )
        res = self._exec(
            ws, ["python", "-c", script, posixpath.join(WORKDIR, rel)], cap=_MAX_WRITE_BYTES * 2
        )
        return None if res.stdout == "\x00MISSING" else res.stdout

    # ------------------------------------------------------------------ write tools
    def write_file(self, workspace_id: str, path: str, content: str) -> str:
        ws = self.get(workspace_id)
        rel = self.policy.check_writable(path)
        self._check_realpath(ws, rel)
        data = content.encode("utf-8")
        if len(data) > _MAX_WRITE_BYTES:
            raise PolicyViolation("write_too_large", f"file larger than {_MAX_WRITE_BYTES} bytes")
        previous = self.read_raw(ws, rel)
        self._put_bytes(ws, rel, data)
        self._enforce_after_write(ws, {rel: previous})
        return f"wrote {rel} ({len(data)} bytes)"

    def replace_in_file(self, workspace_id: str, path: str, old: str, new: str) -> str:
        ws = self.get(workspace_id)
        rel = self.policy.check_writable(path)
        self._check_realpath(ws, rel)
        current = self.read_raw(ws, rel)
        if current is None:
            raise PolicyViolation("not_found", f"{rel} does not exist")
        count = current.count(old) if old else 0
        if count != 1:
            raise PolicyViolation(
                "replace_ambiguous",
                f"`old` must match exactly once in {rel} (found {count}); include more context",
            )
        self._put_bytes(ws, rel, current.replace(old, new, 1).encode("utf-8"))
        self._enforce_after_write(ws, {rel: current})
        return f"replaced 1 occurrence in {rel}"

    def apply_patch(self, workspace_id: str, patch: str) -> str:
        ws = self.get(workspace_id)
        if not patch.strip():
            raise PolicyViolation("patch_invalid", "empty patch")
        touched, deleted = patch_paths(patch)
        if not touched:
            raise PolicyViolation("patch_invalid", "patch names no files")
        rels = {self.policy.check_writable(p) for p in touched}
        for rel in deleted:
            if self.policy.is_test_path(rel):
                raise PolicyViolation("test_tampering", f"deleting test file refused: {rel}")
        previous = {rel: self.read_raw(ws, rel) for rel in rels}
        tmp = f"/tmp/patch-{secrets.token_hex(4)}.diff"
        self._put_bytes(ws, tmp, patch.encode("utf-8"), absolute=True)
        check = self._exec(ws, ["git", "apply", "--check", "--recount", tmp])
        if not check.ok:
            raise PolicyViolation("patch_failed", check.stderr.strip()[-800:])
        res = self._exec(ws, ["git", "apply", "--recount", tmp])
        if not res.ok:
            raise PolicyViolation("patch_failed", res.stderr.strip()[-800:])
        self._enforce_after_write(ws, previous)
        return f"patch applied to {len(rels)} file(s): {', '.join(sorted(rels))}"

    def remove_new_file(self, workspace_id: str, path: str) -> bool:
        """Delete a file the agent created (untracked in the base snapshot). System only."""
        ws = self.get(workspace_id)
        rel = self.policy.check_writable(path)
        self._check_realpath(ws, rel)
        # Compare with the base snapshot commit, not the index: git_diff stages new files with
        # intent-to-add, so a test the agent wrote would otherwise look tracked.
        in_base = self._exec(ws, ["git", "cat-file", "-e", f"HEAD:{rel}"])
        if in_base.ok:
            raise PolicyViolation("test_tampering", f"{rel} is a tracked file; refusing to delete")
        self._exec(ws, ["git", "rm", "-q", "--cached", "--ignore-unmatch", rel])
        res = self._exec(ws, ["rm", "-f", posixpath.join(WORKDIR, rel)])
        return res.ok

    def apply_patch_system(self, ws: Workspace, patch: str) -> ExecResult:
        """Apply a patch as *code* (grading, eval test reset). Not exposed to the LLM."""
        tmp = f"/tmp/sys-{secrets.token_hex(4)}.diff"
        self._put_bytes(ws, tmp, patch.encode("utf-8"), absolute=True)
        return self._exec(ws, ["git", "apply", "--recount", tmp])

    # ------------------------------------------------------------------ exec tools
    def run_tests(
        self,
        workspace_id: str,
        selector: str | None = None,
        timeout_s: int | None = None,
        *,
        keep_going: bool = False,
    ) -> TestReport:
        """Run pytest. ``keep_going`` (system callers only: grading, validation) keeps running
        the other test files when one fails to import, so a baseline still has every test."""
        ws = self.get(workspace_id)
        timeout = min(int(timeout_s or self.cfg["test_timeout_s"]), int(self.cfg["test_timeout_s"]))
        argv = ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--color=no"]
        if keep_going:
            argv.append("--continue-on-collection-errors")
        argv += ["--json-report", "--json-report-file=/tmp/report.json", "--json-report-omit"]
        argv += ["collectors", "keywords", "streams", "log"]
        if selector:
            for part in selector.split():
                if part.startswith("-") and part not in ("-x", "-k"):
                    raise PolicyViolation("selector_invalid", f"option {part} not allowed")
                if not part.startswith("-"):
                    self.policy.normalize_path(part.split("::")[0])
            argv += selector.split()
        self._exec(ws, ["rm", "-f", "/tmp/report.json"])
        res = self._exec(ws, argv, timeout=timeout, cap=200_000)
        shown = [a for a in argv if not a.startswith("--json-report") and a not in REPORT_OMIT]
        report = TestReport(command=" ".join(shown), exit_code=res.exit_code)
        report.timed_out = res.timed_out
        raw = self._exec(ws, ["cat", "/tmp/report.json"], cap=5_000_000)
        try:
            data = json.loads(raw.stdout) if raw.ok else {}
        except json.JSONDecodeError:
            data = {}
        summary = data.get("summary", {})
        report.passed = int(summary.get("passed", 0))
        report.failed = int(summary.get("failed", 0))
        report.errors = int(summary.get("error", 0))
        report.skipped = int(summary.get("skipped", 0))
        report.duration_s = float(data.get("duration", 0.0))
        for t in data.get("tests", []):
            report.outcomes[t["nodeid"]] = parse_outcome(str(t.get("outcome", "failed")))
        report.collection_error = res.exit_code in (2, 3, 4) or (not data and not res.timed_out)
        tail = (res.stdout + "\n" + res.stderr).strip()
        if report.failed or report.errors or report.collection_error or res.timed_out:
            report.failure_output = tail[-6000:]
        self._enforce_after_exec(ws)
        return report

    def run_command(self, workspace_id: str, cmd: str) -> ExecResult:
        ws = self.get(workspace_id)
        argv = self.policy.check_command(cmd)
        res = self._exec(ws, argv, timeout=int(self.cfg["command_timeout_s"]))
        self._enforce_after_exec(ws)
        return res

    def run_static_scan(self, workspace_id: str) -> dict[str, Any]:
        ws = self.get(workspace_id)
        files = [
            f["path"]
            for f in self.changed_files(workspace_id)
            if f["path"].endswith(".py") and f["status"] != "D"
        ]
        if not files:
            return {"files": [], "results": []}
        res = self._exec(ws, ["bandit", "-q", "-f", "json", *files], timeout=120, cap=2_000_000)
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError:
            return {"files": files, "results": [], "error": res.stderr[-500:]}
        results = [
            {
                "path": r.get("filename"),
                "line": r.get("line_number"),
                "test_id": r.get("test_id"),
                "severity": r.get("issue_severity"),
                "confidence": r.get("issue_confidence"),
                "message": r.get("issue_text"),
            }
            for r in data.get("results", [])
        ]
        return {"files": files, "results": results}

    def env_of(self, workspace_id: str) -> dict[str, str]:
        """Environment visible to processes in the container (used by isolation tests)."""
        ws = self.get(workspace_id)
        res = self._exec(ws, ["env"])
        env: dict[str, str] = {}
        for line in res.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                env[k] = v
        return env

    def exec_system(self, workspace_id: str, argv: list[str], timeout: int = 60) -> ExecResult:
        """Run an arbitrary command as code (tests, grading). Never exposed over MCP."""
        return self._exec(self.get(workspace_id), argv, timeout=timeout)

    # ------------------------------------------------------------------ enforcement
    def _enforce_after_write(self, ws: Workspace, previous: dict[str, str | None]) -> None:
        """Re-check hard diff budget and test tampering; revert the write on violation."""
        try:
            self.policy.check_numstat(self.numstat(ws))
            diff = self._exec(ws, ["git", "diff", "--no-color"], cap=2_000_000).stdout
            status = self._exec(ws, ["git", "status", "--porcelain"]).stdout
            deleted = [ln[3:].strip() for ln in status.splitlines() if ln[:2].strip() == "D"]
            self.policy.check_test_tampering(split_unified_diff(diff), deleted)
        except PolicyViolation:
            for rel, content in previous.items():
                if content is None:
                    self._exec(ws, ["rm", "-f", posixpath.join(WORKDIR, rel)])
                else:
                    self._put_bytes(ws, rel, content.encode("utf-8"))
            raise

    def _enforce_after_exec(self, ws: Workspace) -> None:
        """Commands and tests must not modify protected paths; revert and refuse if they did."""
        res = self._exec(ws, ["git", "status", "--porcelain", "--untracked-files=all"])
        bad = []
        for line in res.stdout.splitlines():
            rel = line[3:].strip().strip('"')
            if self.policy.is_protected(rel):
                bad.append(rel)
        if bad:
            for rel in bad:
                self._exec(ws, ["git", "checkout", "--", rel])
                self._exec(ws, ["git", "clean", "-fdq", "--", rel])
            raise PolicyViolation(
                "protected_path", f"command modified protected paths (reverted): {bad[:5]}"
            )

    def _check_realpath(self, ws: Workspace, rel: str) -> None:
        """Resolve symlinks inside the container; the target must stay in /workspace."""
        res = self._exec(ws, ["realpath", "-m", posixpath.join(WORKDIR, rel)])
        real = res.stdout.strip()
        if not (real == WORKDIR or real.startswith(WORKDIR + "/")):
            raise PolicyViolation("path_traversal", f"{rel} resolves outside the workspace")
        if real.startswith(VENV + "/") or real == VENV:
            raise PolicyViolation("protected_path", "the workspace venv is off limits")
        real_rel = posixpath.relpath(real, WORKDIR)
        if real_rel != rel and self.policy.is_protected(real_rel):
            raise PolicyViolation("protected_path", f"{rel} resolves to protected {real_rel}")

    # ------------------------------------------------------------------ internals
    def _validate_repo_source(self, repo_url: str, commit: str) -> None:
        if repo_url.startswith("local:"):
            name = repo_url.split(":", 1)[1]
            if not re.fullmatch(r"[\w.-]+(/[\w.-]+)*", name) or ".." in name:
                raise PolicyViolation("repo_invalid", "bad local fixture name")
            if not (FIXTURES_ROOT / name).is_dir():
                raise PolicyViolation("repo_invalid", f"no fixture {name}")
            return
        if not _GITHUB_URL.match(repo_url):
            raise PolicyViolation("repo_invalid", "only https://github.com/<owner>/<repo> URLs")
        if commit != "HEAD" and not _SHA.match(commit):
            raise PolicyViolation("repo_invalid", "commit must be a SHA or HEAD")

    def _ensure_setup_network(self) -> Any:
        try:
            return self.client.networks.get(SETUP_NETWORK)
        except NotFound:
            return self.client.networks.create(
                SETUP_NETWORK, driver="bridge", labels={self.cfg["label"]: "1"}
            )

    def _load_repo(self, ws: Workspace, repo_url: str, commit: str) -> None:
        if repo_url.startswith("local:"):
            src = FIXTURES_ROOT / repo_url.split(":", 1)[1]
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                for p in sorted(src.rglob("*")):
                    rel = p.relative_to(src).as_posix()
                    if any(
                        part in (".git", ".venv", "__pycache__", ".pytest_cache")
                        for part in rel.split("/")
                    ):
                        continue
                    if p.is_file():
                        data = p.read_bytes().replace(b"\r\n", b"\n")
                        info = tarfile.TarInfo(rel)
                        info.size = len(data)
                        info.mode = 0o644
                        tar.addfile(info, io.BytesIO(data))
            self._put_bytes(ws, "/tmp/repo.tgz", buf.getvalue(), absolute=True)
            res = self._exec(ws, ["tar", "-xzf", "/tmp/repo.tgz", "-C", WORKDIR])
            if not res.ok:
                raise SandboxError(f"extract failed: {res.stderr}")
            return
        res = self._exec(ws, ["git", "clone", "--quiet", repo_url, WORKDIR], timeout=240)
        if not res.ok:
            raise SandboxError(f"clone failed: {res.stderr[-1000:]}")
        if commit != "HEAD":
            res = self._exec(ws, ["git", "checkout", "--quiet", "--detach", commit], timeout=60)
            if not res.ok:
                raise SandboxError(f"checkout failed: {res.stderr[-1000:]}")
        sha = self._exec(ws, ["git", "rev-parse", "HEAD"]).stdout.strip()
        ws.base_commit = sha

    def _snapshot_git(self, ws: Workspace) -> None:
        """Replace git history with one snapshot commit: no remote, no future history."""
        script = (
            "set -e; cd /workspace; rm -rf .git; git init -q; "
            "printf '.venv/\\n__pycache__/\\n*.pyc\\n.pytest_cache/\\n*.egg-info/\\n' "
            ">> .git/info/exclude; git add -A; git commit -q -m snapshot --no-gpg-sign"
        )
        res = self._exec(ws, ["sh", "-c", script], timeout=120)
        if not res.ok:
            raise SandboxError(f"snapshot failed: {res.stderr}")

    def _put_bytes(self, ws: Workspace, rel: str, data: bytes, *, absolute: bool = False) -> None:
        target = rel if absolute else posixpath.join(WORKDIR, rel)
        b64 = base64.b64encode(data).decode()
        tmp = f"/tmp/.upload-{secrets.token_hex(4)}"
        chunks = [b64[i : i + _CHUNK] for i in range(0, len(b64), _CHUNK)] or [""]
        for chunk in chunks:
            res = self._exec(
                ws,
                [
                    "python",
                    "-c",
                    "import sys;open(sys.argv[1],'a').write(sys.argv[2])",
                    tmp,
                    chunk,
                ],
            )
            if not res.ok:
                raise SandboxError(f"upload failed: {res.stderr[-300:]}")
        res = self._exec(
            ws,
            [
                "python",
                "-c",
                "import sys,os,base64\n"
                "t,s=sys.argv[1],sys.argv[2]\n"
                "os.makedirs(os.path.dirname(t) or '.',exist_ok=True)\n"
                "open(t,'wb').write(base64.b64decode(open(s).read()))\n"
                "os.remove(s)\n",
                target,
                tmp,
            ],
        )
        if not res.ok:
            raise SandboxError(f"write failed: {res.stderr[-300:]}")

    def _exec(
        self, ws: Workspace, argv: list[str], timeout: int | None = None, cap: int | None = None
    ) -> ExecResult:
        t = int(timeout or self.cfg["command_timeout_s"])
        full = ["timeout", "-s", "KILL", str(t), *argv]
        result = ws.container.exec_run(
            full, user=UID, workdir=WORKDIR, environment=SAFE_ENV, demux=True
        )
        raw_out: Any = result.output
        out_b, err_b = raw_out if isinstance(raw_out, tuple) else (raw_out, b"")
        limit = cap or int(self.cfg["max_output_bytes"])
        out = (out_b or b"").decode("utf-8", errors="replace")
        err = (err_b or b"").decode("utf-8", errors="replace")
        truncated = len(out) > limit or len(err) > limit
        if len(out) > limit:
            out = out[:limit] + f"\n[... truncated {len(out) - limit} chars]"
        if len(err) > limit:
            err = err[-limit:]
        code = int(result.exit_code if result.exit_code is not None else -1)
        return ExecResult(code, out, err, timed_out=code == 137, truncated=truncated)

    def _cap(self, text: str) -> str:
        limit = int(self.cfg["max_output_bytes"])
        if len(text) > limit:
            return text[:limit] + f"\n[... output truncated: {len(text) - limit} more chars]"
        return text

    def _find_container(self, workspace_id: str) -> Container | None:
        label = self.cfg["label"]
        found = self.client.containers.list(
            all=True, filters={"label": f"{label}.workspace={workspace_id}"}
        )
        return found[0] if found else None
