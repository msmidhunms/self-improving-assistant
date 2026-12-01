import json
import subprocess

from llm.base import Reply

SYSTEM_PROMPT = "You are a concise, helpful personal assistant."


class ClaudeCLI:
    """Runs `claude -p` with the user's existing login, with no tools."""

    def __init__(self, model: str = "sonnet", timeout: float = 300):
        self.model = model
        self.timeout = timeout

    def run(self, prompt: str, session_id: str | None = None) -> Reply:
        # --safe-mode and no tools: user plugins, hooks and files stay out of the assistant
        command = ["claude", "-p", "--output-format", "json", "--model", self.model]
        command += ["--safe-mode", "--strict-mcp-config", "--tools", ""]
        command += ["--system-prompt", SYSTEM_PROMPT]
        if session_id:
            command += ["--resume", session_id]
        # the prompt goes through stdin so message text is never parsed as a flag
        result = subprocess.run(
            command, input=prompt, capture_output=True, text=True, timeout=self.timeout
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
