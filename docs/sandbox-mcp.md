# sandbox-mcp

My own MCP server (FastMCP, MCP Python SDK) that wraps the hardened Docker sandbox. It shows all
three MCP primitives:

- **Tools**: `create_workspace`, `list_dir`, `read_file`, `search_code`, `find_symbol`,
  `write_file`, `replace_in_file`, `apply_patch`, `run_tests`, `run_command`, `run_static_scan`,
  `git_diff`, `changed_files`, `destroy_workspace`
- **Resources**: `workspace://{ws}/tree`, `workspace://{ws}/test-report`
- **Prompt**: `review_diff`

`create_workspace`, `destroy_workspace`, `run_static_scan`, `remove_new_file` and
`export_changes` are **system tools**. They need the `SANDBOX_MCP_SYSTEM_TOKEN` the server was started with. The agent's orchestrator generates a
fresh token per run, and the token never appears in any prompt.

## Build the sandbox image

```powershell
docker build -t issue-to-pr-sandbox:latest sandbox
```

## Run

```powershell
# stdio (local)
uv run python -m mcp_servers.sandbox_mcp --transport stdio
# streamable HTTP (service), http://127.0.0.1:8765/mcp
uv run python -m mcp_servers.sandbox_mcp --transport streamable-http --port 8765
```

## Inspect with the MCP Inspector

UI mode (opens a browser). Set the token in the Inspector's environment-variables panel:

```powershell
npx @modelcontextprotocol/inspector .venv\Scripts\python.exe -m mcp_servers.sandbox_mcp
```

CLI mode (verified on Windows 11 for M1):

```powershell
$tok = "pick-a-random-string"
$py = "$PWD\.venv\Scripts\python.exe"
npx -y @modelcontextprotocol/inspector@0.17.2 --cli -e SANDBOX_MCP_SYSTEM_TOKEN=$tok $py -m mcp_servers.sandbox_mcp --method tools/call --tool-name create_workspace --tool-arg repo_url=local:toy-calculator --tool-arg commit=fixture --tool-arg 'setup_cmds=["pip install -e ."]' --tool-arg system_token=$tok
npx -y @modelcontextprotocol/inspector@0.17.2 --cli $py -m mcp_servers.sandbox_mcp --method tools/call --tool-name run_tests --tool-arg ws=<workspace_id>
npx -y @modelcontextprotocol/inspector@0.17.2 --cli -e SANDBOX_MCP_SYSTEM_TOKEN=$tok $py -m mcp_servers.sandbox_mcp --method tools/call --tool-name destroy_workspace --tool-arg ws=<workspace_id> --tool-arg system_token=$tok
```

Each CLI call starts a fresh server process. Workspaces are found again by their Docker label,
so this works across calls.

## Connect to Claude Code or Claude Desktop

Claude Code (from the project folder):

```powershell
claude mcp add sandbox -- C:\Projects\issue-to-pr-agent\.venv\Scripts\python.exe -m mcp_servers.sandbox_mcp
```

Claude Desktop, in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "sandbox": {
      "command": "C:\\Projects\\issue-to-pr-agent\\.venv\\Scripts\\python.exe",
      "args": ["-m", "mcp_servers.sandbox_mcp"],
      "cwd": "C:\\Projects\\issue-to-pr-agent"
    }
  }
}
```

Without a token set, the system tools are unusable from these clients (a random token is
generated), which is the safe default. Read, write and test tools work on workspaces the
orchestrator created.

## Server-side policy

`mcp_servers/sandbox_mcp/server_policy.py` reads `configs/policy.yaml` and refuses path
traversal, symlink escapes, protected paths, non-allowlisted commands, shell metacharacters,
destructive git subcommands, the hard diff budget and test tampering. It is a separate
implementation from the client-side guardrails on purpose (defence in depth).
