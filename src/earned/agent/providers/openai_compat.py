"""Any OpenAI-compatible server, so a university can run open-weight models on
its own hardware and no student data leaves campus."""

from __future__ import annotations

import json
import os
import secrets
import urllib.error
import urllib.request

from .base import ModelTurn, ProviderError


class OpenAICompatible:
    def __init__(self, model: str, base_url: str, *, timeout: float = 240):
        self.model, self.base_url, self.timeout = model, base_url.rstrip("/"), timeout
        self.label = f"openai:{model}"

    @staticmethod
    def to_api(system: str, messages: list[dict]) -> list[dict]:
        out = [{"role": "system", "content": system}]
        for message in messages:
            if message["role"] == "user":
                text = "\n\n".join(t for t in (message.get("note"), message.get("text")) if t)
                out.append({"role": "user", "content": text})
            elif message["role"] == "assistant":
                entry = {"role": "assistant", "content": message.get("text") or ""}
                if message.get("tool_calls"):
                    entry["tool_calls"] = [
                        {"id": c["id"], "type": "function",
                         "function": {"name": c["name"], "arguments": json.dumps(c["input"])}}
                        for c in message["tool_calls"]
                    ]
                out.append(entry)
            else:
                out.extend({"role": "tool", "tool_call_id": r["id"], "content": r["content"]}
                           for r in message["results"])
        return out

    def complete(self, system: str, messages: list[dict], tools: list[dict]) -> ModelTurn:
        body = {
            "model": self.model,
            "messages": self.to_api(system, messages),
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
                for t in tools],
        }
        headers = {"Content-Type": "application/json"}
        if os.environ.get("EARNED_API_KEY"):
            headers["Authorization"] = f"Bearer {os.environ['EARNED_API_KEY']}"
        request = urllib.request.Request(f"{self.base_url}/chat/completions", json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                reply = json.load(response)["choices"][0]["message"]
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as error:
            raise ProviderError(f"model server at {self.base_url} failed: {error}"[:300]) from error
        calls = []
        for call in reply.get("tool_calls") or []:
            try:
                arguments = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            calls.append({"id": call.get("id") or "call_" + secrets.token_hex(6),
                          "name": call["function"]["name"], "input": arguments})
        return ModelTurn(reply.get("content") or "", calls)
