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

```sh
# on gandalf, as nickv
mkdir -p /mnt/storage/ollama
ls -ld /mnt/storage/ollama
```

Expected: owned by `nickv nickv`.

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

- Memory request 40Gi and limit 48Gi: the Q4 model is about 37 GB, and gandalf has 60 GiB with about 8 GiB used by everything else.
- CPU request 2 and limit 6 of 8 threads, which leaves two for k3s.
- The `ollama-batch` priority class (-500) puts the pod below every regular service, so under pressure Ollama is evicted before Authentik, Coder, Jellyfin or Pi-hole.
- `OLLAMA_NUM_PARALLEL=2` and `OLLAMA_MAX_LOADED_MODELS=1`: decode is memory-bandwidth bound, so a second stream shares the weight reads, but past about three the pod competes with k3s.
- `OLLAMA_CONTEXT_LENGTH=16384` keeps the KV cache small; the native window is far larger than evals need.

## Access control

There is no authentication on the Ollama API.
The `tailnet-only` Traefik Middleware admits `100.64.0.0/10` and nothing else.
If tailnet callers get 403, Traefik is seeing the node IP instead of the client: fix the Middleware's `ipStrategy`, do not widen the range.
Authentik forward-auth is not used because it is a browser-redirect flow and breaks `curl` and SDKs.

The NetworkPolicy allows port 11434 from any pod in the cluster and from the node addresses Traefik uses (`192.168.50.135` and the CNI gateway `10.42.0.1`).

## Backups

The models are not in the restic CronJob.
They can be re-downloaded with `ollama pull`.

## Bumping the image

Edit the pinned tag in `deployment.yaml` and open a PR.
Never use `latest`: an unpinned image changes under a re-apply.

## Measured performance

Not yet measured.
After the first rollout, record tokens per second at 1, 2 and 3 parallel requests for each model here, plus the memory pressure observed.
