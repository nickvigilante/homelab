# Ollama

Local LLM inference on gandalf's CPU, for the AI-evals course.
Evals run in parallel against Claude and a local Qwen model.

- In-cluster address: `http://ollama.ollama.svc.cluster.local:11434`
- Tailnet address: `https://ollama.vigihome.net` (tailnet clients only; LAN clients get 403)
- Models: `qwen4:35b-a3b-q4_K_M` (about 37 GB) and `qwen3:8b` (the course baseline)
- Design: `docs/superpowers/specs/2026-12-18-ollama-service-design.md`

Flux reconciles this directory through `clusters/gandalf/ollama.yaml`.
Nothing is applied by hand.

## Pre-flight (gandalf, once)

The models PV is `type: Directory`, so the directory must exist and be writable by uid 1000 before the pod can start.

`/mnt/storage` itself is owned by root, so `nickv` cannot create the directory there without `sudo`.
`install -d` creates it with the right owner in one step.

```sh
# on gandalf
sudo install -d -o nickv -g nickv -m 0755 /mnt/storage/ollama
stat -c '%U:%G %a' /mnt/storage/ollama
```

Expected: `nickv:nickv 755`.

## Pre-flight (Pi-hole, once)

Pi-hole answers every `*.vigihome.net` name with two addresses: gandalf's LAN IP (`192.168.50.135`) first, then its tailnet IP (`100.71.63.31`).
A laptop that is at home and also on Tailscale normally picks the LAN address.
Traefik then sees a `192.168.50.x` source, and the tailnet-only allow-list returns 403.

Give `ollama.vigihome.net` a more specific record that returns only the tailnet IP. dnsmasq prefers the most specific `address=` match.
This is Pi-hole state outside the repo, so set it by hand.
`--config` replaces the whole array, so repeat the two wildcard lines:

```sh
# on gandalf, with KUBECONFIG=~/.kube/config
kubectl -n networking exec deploy/pihole -c pihole -- pihole-FTL --config misc.dnsmasq_lines \
  '["address=/vigihome.net/192.168.50.135","address=/vigihome.net/100.71.63.31","address=/ollama.vigihome.net/100.71.63.31"]'
```

Then check that only the tailnet address comes back:

```sh
dig +short ollama.vigihome.net @192.168.50.135
```

Expected: `100.71.63.31` and nothing else.
The nightly restic backup of the Pi-hole PV captures this setting.
A LAN-only device that resolves the name then reaches a tailnet address it cannot route to and times out, which also denies it.

## Pull the models (once)

The pull is manual: it is a 37 GB download and not worth automating.
The pod reports Ready as soon as the API answers, even with no models.

```sh
# on gandalf, with KUBECONFIG=~/.kube/config
kubectl -n ollama exec deploy/ollama -- ollama pull qwen4:35b-a3b-q4_K_M
kubectl -n ollama exec deploy/ollama -- ollama pull qwen3:8b
kubectl -n ollama exec deploy/ollama -- ollama list
```

## Calling it

From a pod in the cluster:

```sh
curl http://ollama.ollama.svc.cluster.local:11434/api/generate \
  -d '{"model": "qwen3:8b", "prompt": "Say hi.", "stream": false, "think": false}'
```

From a machine on the tailnet:

```sh
curl https://ollama.vigihome.net/api/generate \
  -d '{"model": "qwen3:8b", "prompt": "Say hi.", "stream": false, "think": false}'
```

Pods should use the in-cluster address, not the vigihome host.
The vigihome host goes through Traefik, which only admits tailnet source addresses, so pod traffic would be refused.

Eval scripts should set a generous client timeout.
CPU generation is slow, and the first request after a model has been idle also pays the load time.

## Thinking mode

Qwen3 and Qwen4 think by default.
Pass `"think": false` (or `/no_think` in the prompt for older tags) for evals.
Otherwise each answer can spend thousands of reasoning tokens, which takes minutes on a CPU.

## How it is sized

- Memory request 8Gi and limit 48Gi: the Q4 model is about 37 GB, and gandalf has 60 GiB with about 8 GiB used by everything else.
  The request is small on purpose: `KubeMemoryOvercommit` fires when total requests exceed the memory of every node except gandalf (about 15 GiB), and a 40Gi request tripped it.
  The small request also makes Ollama the first pod evicted under memory pressure.
- CPU request 2 and limit 6 of 8 threads, which leaves two for k3s.
- The `ollama-batch` priority class (-500) puts the pod below every regular service, so under pressure Ollama is evicted before Authentik, Coder, Jellyfin or Pi-hole.
- `OLLAMA_NUM_PARALLEL=2` and `OLLAMA_MAX_LOADED_MODELS=1`: decode is memory-bandwidth bound, so a second stream shares the weight reads, but past about three the pod competes with k3s.
- `OLLAMA_CONTEXT_LENGTH=16384` keeps the KV cache small; the native window is far larger than evals need.

## Access control

There is no authentication on the Ollama API.
The `tailnet-only` Traefik Middleware admits `100.64.0.0/10` and nothing else.
If a tailnet caller gets 403, first check which address the name resolved to.
A `192.168.50.x` source means the client took the LAN address, so the Pi-hole override above is missing.
Only if the client really was on the tailnet and Traefik still saw the node IP, fix the Middleware's `ipStrategy`.
Do not widen the range.
Authentik forward-auth is not used because it is a browser-redirect flow and breaks `curl` and SDKs.

The NetworkPolicy allows port 11434 from any pod in the cluster and from the node addresses Traefik uses (`192.168.50.135` and the CNI gateway `10.42.0.1`).

## Use from Coder

Coder's AI Gateway fronts Ollama, so the AI-evals course and workspace tools can call both models with a Coder token.
The route is `https://coder.vigihome.net/api/v2/ai-gateway/ollama/v1`.
Authenticate with `Authorization: Bearer <coder token>`; the gateway ignores the `Coder-Session-Token` header.
Create a token with `coder tokens create`, and pass the model in the request body: `qwen3:8b` or `qwen4:35b-a3b-q4_K_M`.

```sh
curl -s https://coder.vigihome.net/api/v2/ai-gateway/ollama/v1/chat/completions \
  -H "Authorization: Bearer $CODER_SESSION_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"model":"qwen3:8b","messages":[{"role":"user","content":"Reply with only: pong"}],"max_tokens":50,"reasoning_effort":"none"}'
```

`reasoning_effort: "none"` turns thinking off through the gateway; the reply above came back with zero reasoning tokens.

Keep prompts short.
This CPU reads prompts at about 22 tokens per second for Qwen4 and 14 for `qwen3:8b`, so a 10K-token prompt takes 8 and 12 minutes.
For that reason no Ollama model is registered for Coder Agents, whose system prompt and tool definitions are large.
Registering one under Admin settings > AI > Models would add it to the Agents selector.

The provider lives in Coder's database, not in git.
`scripts/coder-ollama-provider.py` creates or repairs it, using an Owner token:

```sh
# on gandalf, with a port-forward or the public URL as CODER_URL
CODER_URL=https://coder.vigihome.net CODER_SESSION_TOKEN=<owner token> \
  python3 scripts/coder-ollama-provider.py check   # or: apply
```

The provider's base URL is the in-cluster `http://ollama.ollama.svc.cluster.local:11434/v1`.
Never use `ollama.vigihome.net` there: its tailnet-only middleware returns 403 to coderd's pod IP.
Ollama needs no API key, so the script stores the placeholder `ollama`.

## Backups

The models are not in the restic CronJob.
They can be re-downloaded with `ollama pull`.

## Bumping the image

Edit the pinned tag in `deployment.yaml` and open a PR.
Never use `latest`: an unpinned image changes under a re-apply.

## Measured performance

Not yet measured.
After the first rollout, record tokens per second at 1, 2 and 3 parallel requests for each model here, plus the memory pressure observed.
