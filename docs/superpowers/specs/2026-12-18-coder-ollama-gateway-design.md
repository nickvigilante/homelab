# Ollama behind Coder AI Gateway

Status: awaiting approval, 2026-12-18.

## Intent

Make the local Ollama models reachable through Coder's AI Gateway, so the AI-evals course and tools running in workspaces can use them with a Coder token.
Ollama (see `k8s/ollama/`) already serves `qwen4:35b-a3b-q4_K_M` and `qwen3:8b` inside the cluster.

## What measuring changed

The first ask was Coder Agents, AI Gateway and workspace tools.
Gandalf reads prompts slowly: about 22 tokens per second for Qwen4 and 14 for `qwen3:8b`, so a 10K-token prompt takes 8 and 12 minutes.
Agent chats send large system prompts and tool definitions, so their first turn would take many minutes.
Evals send short prompts and are fine.
The decision was gateway only, with no Agents models.

## Goals

- One provider named `ollama`, type `openai-compat`, base URL `http://ollama.ollama.svc.cluster.local:11434/v1`.
- Gateway route `https://coder.vigihome.net/api/v2/ai-gateway/ollama/v1`, authenticated with a Coder API token.
- Both models callable through it: `qwen4:35b-a3b-q4_K_M` and `qwen3:8b`.
- Repeatable: the provider is created by a small idempotent script, because it lives in Coder's database and not in git.

## Non-goals

- Coder Agents models.
  Providers are shared with Agents, but no model is registered in any organization, so nothing appears in the Agents selector.
- Changing Ollama's settings or hardware.
- Replacing or extending `scripts/requesty-coder-sync.py`.
  It manages only providers named `*-via-requesty` and never touches `ollama`.

## Anti-goals

- Exposing Ollama beyond what exists today.
  Coder reaches it by the in-cluster Service, never through the tailnet-only Ingress, which would return 403 to coderd's pod IP.
- A real secret in the repo.
  Ollama needs no key, so any API key value is a non-secret placeholder.

## Approaches

1. Register everything with Agents and the gateway: rejected, long prompts make Agents chats unusable on this CPU.
2. One provider with Agents scoped to Qwen4 only: rejected for now, pending a measurement of prompt-cache reuse.
3. Gateway only (chosen): the provider with no Agents models.
   It covers the evals and workspace tools, and leaves Agents easy to add later by registering a model.

## Design

- `scripts/coder-ollama-provider.py` with `check` and `apply`, using Python's standard library like the Requesty script.
  It reads `CODER_URL` and an Owner token from `CODER_SESSION_TOKEN`.
  `check` compares the provider through `GET /api/v2/ai/providers`.
  `apply` creates it with `POST /api/v2/ai/providers`, or fixes drift with `PATCH`.
  It touches only the provider named `ollama`.
- `k8s/ollama/README.md` gains a "Use from Coder" section: the route, how to make a token, and an example call from a workspace.
- First step of the build: confirm the gateway routes are on in the running Coder v2.40.1.
  The Helm values set no `CODER_AI_GATEWAY_*` flags.
  If they are off, enabling `CODER_AI_GATEWAY_ENABLED=true` goes in `k8s/coder/helmrelease.yaml` as a separate, reviewed change that restarts Coder.

## Calls left to the builder

- The exact provider JSON field names, taken from `scripts/requesty-coder-sync.py`.
- Whether an empty or placeholder API key is needed for a keyless server.
- Whether Coder Agents treats a provider with no models as a problem.
- How to switch thinking off for gateway clients (for example `reasoning_effort`), tested against Ollama.

## Done when

- `check` reports no drift after `apply`, and a second `apply` changes nothing.
- A call to the gateway route with a Coder token returns an answer from `qwen3:8b`, then one from Qwen4.
- The same call from a workspace pod works.
- No `ollama` model shows in the Agents model selector.
- A call without a token is refused.
