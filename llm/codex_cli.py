"""Runs OpenAI's `codex exec` with the user's existing login, offering only the assistant's tools.

Like the Claude backend, Codex is started so that it can do nothing but answer and call the
assistant's own MCP tools: your Codex config, rules, hooks and plugins are not loaded, its
shell, browser, apps and image tools are switched off, the sandbox is read-only and it works
in an empty folder. Sessions are kept by Codex, so a chat resumes the same thread.

Written against codex-cli 0.178. The MCP server is passed with `-c`, which Codex marks as
deprecated but still honours; a later release may need a config file instead.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from core import memory_setup, vault
from llm.base import Reply, ToolContext, stamp_time
from llm.claude_cli import ROOT, SYSTEM_PROMPT

# switched off for every run, so the model cannot reach past the assistant's own tools
DISABLED = (
    "shell_tool",
    "unified_exec",
    "apps",
    "plugins",
    "hooks",
    "browser_use",
    "browser_use_external",
    "in_app_browser",
    "computer_use",
    "image_generation",
    "view_image",
    "tool_suggest",
)
WORKDIR = Path(tempfile.gettempdir()) / "assistant-codex-empty"


def _toml(value) -> str:
    """A value as TOML for `-c`: strings, lists of strings, and string tables."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{key} = {_toml(item)}" for key, item in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(_toml(item) for item in value) + "]"
    return json.dumps(str(value))  # a JSON string is a valid TOML basic string


def _mcp_overrides(tools: ToolContext) -> list[str]:
    env = {
        "PYTHONPATH": ROOT,
        "ASSISTANT_DB": tools.db_path,
        "ASSISTANT_CHANNEL": tools.channel,
        "ASSISTANT_CHAT_ID": tools.chat_id,
        "ASSISTANT_EVENT_ID": str(tools.event_id),
        "ASSISTANT_AGENT": tools.agent,
    }
    if tools.allowed is not None:
        env["ASSISTANT_TOOLS"] = ",".join(tools.allowed)
    if tools.memory_dir:
        env["ASSISTANT_MEMORY_DIR"] = tools.memory_dir
        env[memory_setup.ENV] = json.dumps(memory_setup.settings())
    prefix = "mcp_servers.assistant"
    return [
        "-c",
        f"{prefix}.command={_toml(sys.executable)}",
        "-c",
        f"{prefix}.args={_toml(['-m', 'tools.server'])}",
        "-c",
        f"{prefix}.env={_toml(env)}",
    ]


def parse(stdout: str) -> tuple[str, str | None, int, int]:
    """The reply, thread id and token counts from `codex exec --json` output."""
    text, thread, tokens_in, tokens_out, failure = "", None, 0, 0, None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue  # Codex may print a warning line before the events
        kind = event.get("type")
        if kind == "thread.started":
            thread = event.get("thread_id")
        elif kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                text = item.get("text", "")  # the last message is the answer
        elif kind == "turn.completed":
            usage = event.get("usage") or {}
            tokens_in += usage.get("input_tokens", 0)
            tokens_out += usage.get("output_tokens", 0)
        elif kind == "turn.failed":
            failure = (event.get("error") or {}).get("message", "turn failed")
        elif kind == "error":
            failure = event.get("message", "error")
    if failure and not text:
        raise RuntimeError(f"codex failed: {failure}")
    return text, thread, tokens_in, tokens_out


class CodexCLI:
    """The Codex counterpart of ClaudeCLI. `model` None uses your Codex default."""

    def __init__(self, model: str | None = None, timeout: float = 300):
        self.model = model
        self.timeout = timeout

    def run(
        self,
        prompt: str,
        session_id: str | None = None,
        tools: ToolContext | None = None,
        system: str | None = None,
    ) -> Reply:
        common = ["--json", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules"]
        for feature in DISABLED:
            common += ["--disable", feature]
        common += ["-c", 'web_search="disabled"']
        if self.model:
            common += ["--model", self.model]
        if tools:
            common += _mcp_overrides(tools)
            prompt = stamp_time(prompt)
        if session_id:
            command = ["codex", "exec", "resume", session_id, *common, "-"]
        else:
            # Codex has no system prompt flag, so a new thread starts with the instructions,
            # which it keeps when resumed.
            prompt = f"{system or SYSTEM_PROMPT}\n\n---\n\n{prompt}"
            WORKDIR.mkdir(exist_ok=True)
            command = ["codex", "exec", *common, "--sandbox", "read-only", "-C", str(WORKDIR), "-"]
        # the prompt goes through stdin so message text is never parsed as a flag
        result = subprocess.run(
            command,
            input=prompt,
            capture_output=True,
            text=True,
            timeout=self.timeout,
            env=vault.clean_env(),  # no key in the environment of anything the agent can steer
        )
        text, thread, tokens_in, tokens_out = parse(result.stdout)
        if result.returncode and not text:
            detail = vault.redact((result.stderr or result.stdout).strip()[-500:])
            raise RuntimeError(f"codex exited {result.returncode}: {detail}")
        return Reply(text, thread or session_id or "", tokens_in, tokens_out)
