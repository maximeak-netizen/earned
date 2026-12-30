"""Use a signed-in Claude Code CLI as the model. No API key needed.

The CLI is run with every built-in tool switched off, so the only things the
model can do are the harness's own tools, expressed as structured output.
"""

from __future__ import annotations

import json
import secrets
import shutil
import subprocess
import tempfile

from .base import ModelTurn, ProviderError


def _schema(tools: list[dict]) -> dict:
    properties = {"tool": {"type": "string", "enum": [t["name"] for t in tools]}}
    for tool in tools:
        for key in tool["input_schema"]["properties"]:
            properties[key] = {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "say": {"type": "string"},
            "actions": {"type": "array", "items": {"type": "object", "properties": properties,
                                                   "required": ["tool"]}},
        },
        "required": ["say", "actions"],
    }


def _protocol(tools: list[dict]) -> str:
    lines = [
        "",
        "Reply as JSON with two fields. `say` is the text the person reads (markdown; may be empty while "
        "you are still using tools). `actions` is a list of tool calls; each names a `tool` and gives its "
        "arguments as fields. Results come back to you and you continue. When finished, send an empty list.",
        "Tools:",
    ]
    for tool in tools:
        args = ", ".join(tool["input_schema"]["properties"]) or "no arguments"
        lines.append(f"- {tool['name']}({args}): {tool['description']}")
    return "\n".join(lines)


def _transcript(messages: list[dict]) -> str:
    out = []
    for message in messages:
        if message["role"] == "user":
            if message.get("note"):
                out.append(message["note"])
            if message.get("text"):
                out.append(f"<user>\n{message['text']}\n</user>")
        elif message["role"] == "assistant":
            body = message.get("text", "")
            for call in message.get("tool_calls", []):
                body += f"\n<tool_call name=\"{call['name']}\">{json.dumps(call['input'])}</tool_call>"
            out.append(f"<you>\n{body.strip()}\n</you>")
        else:
            for result in message["results"]:
                flag = " error=\"true\"" if result["is_error"] else ""
                out.append(f"<tool_result name=\"{result['name']}\"{flag}>\n{result['content'][:6000]}\n</tool_result>")
    return "\n\n".join(out) + "\n\nWrite your next turn."


class ClaudeCLI:
    def __init__(self, model: str, *, effort: str = "low", binary: str = "claude", timeout: float = 240):
        self.model, self.effort, self.timeout = model, effort, timeout
        self.binary = shutil.which(binary)
        if not self.binary:
            raise ProviderError("the `claude` command was not found; install Claude Code or pick another --provider")
        self.label = f"claude-cli:{model}"

    def raw_call(self, system: str, prompt: str, schema: dict | None = None) -> dict:
        command = [
            self.binary, "-p", "--model", self.model, "--effort", self.effort,
            "--system-prompt", system, "--tools", "", "--strict-mcp-config",
            "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
            "--output-format", "json",
        ]
        if schema:
            command += ["--json-schema", json.dumps(schema)]
        with tempfile.TemporaryDirectory(prefix="earned-model-") as cwd:
            try:
                done = subprocess.run(command, input=prompt, capture_output=True, text=True,
                                      encoding="utf-8", cwd=cwd, timeout=self.timeout)
            except subprocess.TimeoutExpired as error:
                raise ProviderError("the model took too long to answer") from error
        try:
            payload = json.loads(done.stdout)
        except json.JSONDecodeError as error:
            raise ProviderError(f"claude CLI failed: {(done.stderr or done.stdout)[:300]}") from error
        if payload.get("is_error"):
            raise ProviderError(f"model error: {str(payload.get('result'))[:300]}")
        return payload

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        payload = self.raw_call(system + "\n" + _protocol(tools), _transcript(messages), _schema(tools))
        data = payload.get("structured_output")
        if not isinstance(data, dict):
            return ModelTurn(str(payload.get("result", "")).strip())
        calls = []
        names = {t["name"]: list(t["input_schema"]["properties"]) for t in tools}
        for action in data.get("actions") or []:
            name = action.get("tool")
            if name in names:
                calls.append({"id": "call_" + secrets.token_hex(6), "name": name,
                              "input": {k: action[k] for k in names[name] if k in action}})
        return ModelTurn(str(data.get("say", "")), calls)
