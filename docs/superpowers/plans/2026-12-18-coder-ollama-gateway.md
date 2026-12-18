# Ollama behind Coder AI Gateway Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Register an `ollama` provider in Coder so both local models are callable through the AI Gateway route, with no Agents models.

**Architecture:** A small standard-library script, `scripts/coder-ollama-provider.py`, compares Coder's provider list with one desired provider and creates or patches it.
The provider lives in Coder's database, so the script is the repeatable record.
Docs live in the existing Ollama README.

**Tech Stack:** Python 3.12 standard library, pytest, Coder v2.40.1 REST API.

**Spec:** `docs/superpowers/specs/2026-12-18-coder-ollama-gateway-design.md`

## Global Constraints

- Provider name `ollama`, type `openai-compat`, base URL `http://ollama.ollama.svc.cluster.local:11434/v1`.
- Gateway route `https://coder.vigihome.net/api/v2/ai-gateway/ollama/v1`.
- Touch only the provider named `ollama`; never `*-via-requesty` providers.
- No model is registered in any organization.
- Never use the in-cluster Ingress host `ollama.vigihome.net` as the base URL (403 to coderd).
- No secret in the repo or in output.
  The Owner token comes from `CODER_SESSION_TOKEN`; the Ollama API key is a non-secret placeholder.
- No `Co-Authored-By` trailer anywhere.
  Commits end with `Assisted-by: AI`; the PR body ends with a `---` rule and `🤖 Built with AI assistance.`
  Name no model, vendor or product.
- Markdown: one sentence per line, "and" not "+".
- Python style: ruff, line length 100 (see `pyproject.toml`).
- Work in `.worktrees/coder-ollama-gateway`.

## Review Focus

- Coder is unreachable or the token is rejected (401/403): exit non-zero with a one-line message, never a traceback, and never print the token.
- Two providers already exist, `ollama` and another name: only `ollama` is read or changed.
- A provider named `ollama` exists but is disabled or has a different base URL: `check` reports drift and `apply` repairs it.
- `apply` run twice: the second run makes no write call.
- `CODER_URL` or `CODER_SESSION_TOKEN` missing: exit non-zero naming the variable.

## File Structure

- Create `scripts/coder-ollama-provider.py`: client, desired state, `check`, `apply`, CLI.
- Create `tests/coder_ollama/conftest.py`: loads the script by path (hyphenated name) and starts a stub Coder.
- Create `tests/coder_ollama/test_provider.py`: all tests for the script.
- Modify `k8s/ollama/README.md`: "Use from Coder" section.
- Modify `k8s/coder/helmrelease.yaml` only if Task 2 finds the gateway off.

### Task 1: Provider script

**Files:**
- Create: `scripts/coder-ollama-provider.py`
- Create: `tests/coder_ollama/conftest.py`, `tests/coder_ollama/test_provider.py`

**Interfaces:**
- Produces, all in the script module:
  - `DESIRED: dict` with keys `type`, `name`, `display_name`, `enabled`, `base_url`.
  - `class ApiError(Exception)`.
  - `class Client` with `__init__(self, base_url: str, token: str, timeout: float = 30.0)`, `list_providers(self) -> list[dict]`, `create_provider(self, payload: dict) -> dict`, `update_provider(self, provider_id: str, payload: dict) -> None`.
    It sends the header `Coder-Session-Token`, JSON bodies, and hits `/api/v2/ai/providers` (PATCH adds `/{id}`).
  - `find_provider(providers: list[dict]) -> dict | None`: the entry whose `name == "ollama"`.
  - `diff(have: dict | None) -> dict`: `{}` when in sync; a PATCH payload of the drifted fields among `base_url`, `display_name`, `enabled`; or `DESIRED` plus `"api_keys": [PLACEHOLDER_KEY]` when `have` is None.
  - `PLACEHOLDER_KEY = "ollama"`.
  - `check(client: Client) -> int`: prints `in sync` or the drift, returns 0 or 1.
  - `apply(client: Client) -> int`: performs the one create or patch `diff` asks for, prints what it did, returns 0.
  - `main(argv: list[str] | None = None, env: dict | None = None) -> int`: subcommands `check` and `apply`; reads `CODER_URL` and `CODER_SESSION_TOKEN`.

- [ ] **Step 1: Write `conftest.py`**

A session fixture `mod` loads the script with `importlib.util.spec_from_file_location("coder_ollama_provider", ...)`, mirroring `tests/requesty_sync/conftest.py`.
A `stub` fixture starts a `ThreadingHTTPServer` on port 0 holding a provider list and a record of write calls `(method, path, body)`; it can be told to answer a status code instead.

- [ ] **Step 2: Write the failing tests in `test_provider.py`**

- `test_diff_creates_when_missing`: `diff(None)` equals `{**DESIRED, "api_keys": ["ollama"]}`.
- `test_diff_empty_when_in_sync`: `diff(dict(DESIRED, id="p1"))` is `{}`.
- `test_diff_reports_base_url_enabled_and_display_name_drift`: a have with another `base_url` and `enabled=False` gives exactly those two keys.
- `test_find_provider_ignores_other_names`: with `[{"name": "gpt-via-requesty"}, {"name": "ollama", "id": "p1"}]` returns the second; with only the first returns `None`.
- `test_apply_creates_once_then_noops`: against the stub, first `apply` makes one POST to `/api/v2/ai/providers`; after the stub stores it, second `apply` makes no write.
- `test_apply_patches_drift_only_ollama`: stub holds a drifted `ollama` and an unrelated provider; `apply` makes one PATCH to `/api/v2/ai/providers/<ollama id>` and nothing for the other.
- `test_check_exit_codes`: `check` returns 1 when missing, 0 after `apply`.
- `test_main_requires_env`: `main(["check"], env={})` returns non-zero and stderr names `CODER_URL`; with `CODER_URL` set but no token, names `CODER_SESSION_TOKEN`.
- `test_unauthorized_is_one_line`: stub answers 401; `main(["check"], env=...)` returns non-zero, stderr is one line containing `401`, and does not contain the token string.
- `test_unreachable_is_one_line`: pointing at a closed port returns non-zero with a single-line message.

- [ ] **Step 3: Run to verify failure**

Run: `uv run --no-project --with pytest pytest tests/coder_ollama -q`
Expected: collection or import error, because the script does not exist yet.

- [ ] **Step 4: Implement the script**

Follow the interfaces above.
`Client.request` follows `CoderClient.request` in `scripts/requesty-coder-sync.py`, but is standalone so the two tools stay independent.
Wrap `urllib.error.HTTPError` and `OSError` in `ApiError("METHOD path: status")`; `main` catches `ApiError`, prints one line to stderr and returns 1.
Never include headers in a message.
`DESIRED["display_name"]` is `"Ollama (local)"`.
The builder confirms the create body against the live API in Task 2; `icon` is optional and omitted.

- [ ] **Step 5: Run to verify pass**

Run: `uv run --no-project --with pytest pytest tests/coder_ollama -q`
Expected: all tests in the new directory pass.

- [ ] **Step 6: Run the whole suite and the linters**

Run: `uv run --no-project --with pytest pytest -q` then `pre-commit run`
Expected: 314 plus the new tests pass; pre-commit passes except the known `scripts/bws-verify-keys.sh` SC2337 failure in a file this branch does not touch.

- [ ] **Step 7: Commit**

`git add scripts/coder-ollama-provider.py tests/coder_ollama docs/superpowers` then commit with subject `Add Coder provider script for Ollama` and the trailer `Assisted-by: AI`.

### Task 2: Enable and register against live Coder

This task changes live state, so it needs the user's Owner token.
The builder stops and asks for it before the first live call, and never writes it anywhere.

**Files:**
- Modify (only if needed): `k8s/coder/helmrelease.yaml`

**Interfaces:**
- Consumes: `check(client)` and `apply(client)` from Task 1, run as `python3 scripts/coder-ollama-provider.py check|apply`.

- [ ] **Step 1: Ask the user for the token**

Ask them to run on gandalf: `export CODER_URL=https://coder.vigihome.net CODER_SESSION_TOKEN="$(coder tokens create --name ollama-provider --lifetime 1h)"` in the same shell the script will run from, or to run the script themselves with `!`.
Label the machine (gandalf) and include `git checkout coder-ollama-gateway` and `git pull`.

- [ ] **Step 2: Probe whether the gateway is on**

Run `check` (read-only), then call `GET /api/v2/ai-gateway/ollama/v1/models` through the `curl-runner` agent with the token.
Expected: either the model list, or a 404 or "not enabled" error.
If the gateway is off, add `CODER_AI_GATEWAY_ENABLED` as `"true"` to the Coder env in `k8s/coder/helmrelease.yaml`, open it as its own PR, and stop to tell the user that merging restarts Coder.
Do not continue until it is live.

- [ ] **Step 3: Apply**

Run `apply`, then `check`, then `apply` again.
Expected: created, then `in sync`, then no write call.
If Coder rejects the create body (for example it requires a real-looking key, or names a different field), fix `DESIRED` or `diff` with a failing test first, and record what the API wanted.

- [ ] **Step 4: Verify the gateway**

Through `curl-runner`, with the token, send a one-line chat request to `https://coder.vigihome.net/api/v2/ai-gateway/ollama/v1/chat/completions` for `qwen3:8b`, then for `qwen4:35b-a3b-q4_K_M` (allow several minutes; the first Qwen4 call loads the model).
Request thinking off the way Ollama accepts it (try `reasoning_effort: "none"`; if ignored, record that clients must send it another way).
Also send the same request with no token.
Expected: an answer from each model, and a 401 for the tokenless call.

- [ ] **Step 5: Verify Agents is untouched and workspaces reach it**

Confirm in Admin settings that no Ollama model exists under AI > Models, and that the Agents model selector shows none.
From a workspace, run the same `qwen3:8b` request using that workspace's own Coder token.
Expected: an answer.

### Task 3: Document and ship

**Files:**
- Modify: `k8s/ollama/README.md`

**Interfaces:**
- Consumes: the findings recorded in Task 2 (gateway flag state, key handling, thinking-off request field).

- [ ] **Step 1: Add a "Use from Coder" section**

State: the route, that a Coder token authenticates (`coder tokens create`), the two model names, a `curl` example with `$CODER_SESSION_TOKEN` as the variable and the thinking-off field Task 2 found, the prompt-speed warning (about 22 tok/s for Qwen4 and 14 for `qwen3:8b`, so keep prompts short), that no Agents model is registered and how to add one later, and how to re-create the provider with `scripts/coder-ollama-provider.py apply`.
One sentence per line.

- [ ] **Step 2: Run the linters**

Run: `pre-commit run`
Expected: mdformat and sember pass; only the known shellcheck failure remains.

- [ ] **Step 3: Commit, push, open the PR**

Commit with `Assisted-by: AI`.
Fetch and rebase on `origin/main` first (linear history).
Open the PR with the footer from Global Constraints and, in the body, list the measurements that led to gateway-only.
Do not merge without the user saying so.
