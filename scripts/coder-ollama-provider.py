#!/usr/bin/env python3
"""Create or repair the `ollama` AI provider in Coder.

Coder keeps providers in its database, so this script is the repeatable record.
It touches only the provider named `ollama` and registers no models, so nothing
appears in the Agents model selector; the provider serves the AI Gateway route
/api/v2/ai-gateway/ollama/v1.

Usage: CODER_URL=... CODER_SESSION_TOKEN=... coder-ollama-provider.py check|apply
"""

import http.client
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

PROVIDERS_PATH = "/api/v2/ai/providers"
PLACEHOLDER_KEY = "ollama"  # Ollama is keyless; this is not a secret.

DESIRED: dict[str, Any] = {
    "type": "openai-compat",
    "name": "ollama",
    "display_name": "Ollama (local)",
    "enabled": True,
    "base_url": "http://ollama.ollama.svc.cluster.local:11434/v1",
}
DRIFT_FIELDS = ("base_url", "display_name", "enabled")


class ApiError(Exception):
    pass


class Client:
    def __init__(self, base_url: str, token: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def request(self, method: str, path: str, body: Any = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Coder-Session-Token": self.token,
                "Accept": "application/json",
                "Content-Type": "application/json",
                "User-Agent": "coder-ollama-provider/1.0",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as err:
            raise ApiError(f"{method} {path}: HTTP {err.code}") from err
        except (OSError, http.client.HTTPException) as err:
            raise ApiError(f"{method} {path}: {err}") from err
        try:
            return json.loads(raw) if raw else None
        except ValueError as err:
            raise ApiError(f"{method} {path}: invalid JSON in response") from err

    def list_providers(self) -> list[dict[str, Any]]:
        result = self.request("GET", PROVIDERS_PATH)
        if not isinstance(result, list):
            raise ApiError(f"GET {PROVIDERS_PATH}: expected a JSON list")
        return result

    def create_provider(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", PROVIDERS_PATH, payload)

    def update_provider(self, provider_id: str, payload: dict[str, Any]) -> None:
        self.request("PATCH", f"{PROVIDERS_PATH}/{provider_id}", payload)


def find_provider(providers: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((p for p in providers if p.get("name") == DESIRED["name"]), None)


def diff(have: dict[str, Any] | None) -> dict[str, Any]:
    if have is None:
        return {**DESIRED, "api_keys": [PLACEHOLDER_KEY]}
    return {f: DESIRED[f] for f in DRIFT_FIELDS if have.get(f) != DESIRED[f]}


def check(client: Client) -> int:
    have = find_provider(client.list_providers())
    changes = diff(have)
    if not changes:
        print("in sync")
        return 0
    if have is None:
        print("drift: provider ollama is missing")
    else:
        print(f"drift: provider ollama differs in {', '.join(sorted(changes))}")
    return 1


def apply(client: Client) -> int:
    have = find_provider(client.list_providers())
    changes = diff(have)
    if not changes:
        print("in sync; nothing to do")
    elif have is None:
        client.create_provider(changes)
        print("created provider ollama")
    else:
        client.update_provider(have["id"], changes)
        print(f"updated provider ollama: {', '.join(sorted(changes))}")
    return 0


def main(argv: list[str] | None = None, env: dict[str, str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    env = dict(os.environ) if env is None else env
    if len(argv) != 1 or argv[0] not in ("check", "apply"):
        print("usage: coder-ollama-provider.py check|apply", file=sys.stderr)
        return 2
    for name in ("CODER_URL", "CODER_SESSION_TOKEN"):
        if not env.get(name):
            print(f"{name} is required", file=sys.stderr)
            return 2
    client = Client(env["CODER_URL"], env["CODER_SESSION_TOKEN"])
    try:
        return {"check": check, "apply": apply}[argv[0]](client)
    except ApiError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
