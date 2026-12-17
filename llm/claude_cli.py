import json
import subprocess
import sys
from pathlib import Path

from core import memory_setup, vault
from llm.base import Reply, ToolContext, stamp_time

ROOT = str(Path(__file__).parents[1])

SYSTEM_PROMPT = "You are a concise, helpful personal assistant."


class ClaudeCLI:
    """Runs `claude -p` with the user's existing login. Only the assistant's own tools."""

    def __init__(self, model: str = "sonnet", timeout: float = 300):
        self.model = model
        self.timeout = timeout

    def run(
        self,
        prompt: str,
        session_id: str | None = None,
        tools: ToolContext | None = None,
        system: str | None = None,
    ) -> Reply:
        # --restricted and no built-in tools: user settings, plugins, hooks and files stay out.
        # Not --safe-mode, which also blocks the assistant's own MCP server.
        command = ["claude", "-p", "--output-format", "json", "--model", self.model]
        command += [
            "--restricted",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--tools",
            "",
        ]
        command += ["--system-prompt", system or SYSTEM_PROMPT]
        if tools:
            command += ["--mcp-config", _mcp_config(tools), "--allowedTools", "mcp__assistant"]
            prompt = stamp_time(prompt)
        if session_id:
            command += ["--resume", session_id]
        # the prompt goes through stdin so message text is never parsed as a flag
        result = subprocess.run(
            command,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=self.timeout,
            env=vault.clean_env(),  # no key in the environment of anything the agent can steer
        )
        try:
            data = json.loads(result.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(
                f"claude exited {result.returncode}: {result.stderr or result.stdout}"
            ) from None
        if result.returncode or data.get("is_error"):
            raise RuntimeError(f"claude failed: {data.get('result') or result.stderr}")
        usage = data["usage"]
        return Reply(
            text=data["result"],
            session_id=data["session_id"],
            input_tokens=usage["input_tokens"]
            + usage.get("cache_creation_input_tokens", 0)
            + usage.get("cache_read_input_tokens", 0),
            output_tokens=usage["output_tokens"],
        )


def _mcp_config(tools: ToolContext) -> str:
    server = {
        "command": sys.executable,
        "args": ["-m", "tools.server"],
        "env": {
            "PYTHONPATH": ROOT,
            "ASSISTANT_DB": tools.db_path,
            "ASSISTANT_CHANNEL": tools.channel,
            "ASSISTANT_CHAT_ID": tools.chat_id,
            "ASSISTANT_EVENT_ID": str(tools.event_id),
            "ASSISTANT_AGENT": tools.agent,
        },
    }
    if tools.allowed is not None:
        server["env"]["ASSISTANT_TOOLS"] = ",".join(tools.allowed)
    if tools.memory_dir:
        server["env"]["ASSISTANT_MEMORY_DIR"] = tools.memory_dir
        server["env"][memory_setup.ENV] = json.dumps(memory_setup.settings())
    return json.dumps({"mcpServers": {"assistant": server}})
