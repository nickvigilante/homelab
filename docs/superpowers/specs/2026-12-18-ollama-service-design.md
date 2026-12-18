# Ollama as a Flux-managed service on gandalf

Status: approved 2026-12-18.

## Intent

Run local LLMs as a permanent homelab service instead of a laptop-style foreground process.
The first use is an AI-evals course.
Evals run in parallel against Claude and against a local Qwen model.
Callers are pods in the cluster (Coder workspaces, eval jobs) and machines on the tailnet.

## Goals

- `qwen4:35b-a3b-q4_K_M` (about 37 GB) served from gandalf's CPU, with `qwen3:8b` alongside as the course baseline.
- In-cluster address `ollama.ollama.svc.cluster.local:11434`.
- Tailnet address `https://ollama.vigihome.net`.
- Fully Flux-managed from day one, mirroring `k8s/factordb/` and `k8s/syncthing/`.
- Ollama must never starve Authentik, Coder, Jellyfin, Pi-hole or k3s itself.

## Non-goals

- A Homepage widget, Uptime Kuma monitor or metrics.
  Ollama exposes no native Prometheus metrics.
- Replacing or configuring the brew-installed host `ollama` binary.
  It is only a client.
- GPU support.
  The GT 1030 has 2 GB of VRAM and is useless here.
- Authentik forward-auth.
  It is a browser-redirect flow and would break `curl` and eval scripts.

## Anti-goals

- Any exposure outside the tailnet and cluster.
  No `*.vigihome.net` service may be publicly reachable.
- An unauthenticated API reachable from the LAN.
  The tailnet allow-list must return 403 to LAN clients.

## Approaches

1. **Raw single Deployment running Ollama (chosen).**
   Matches the chart-vs-raw rule: only community charts exist, and the app is one Deployment.
   Ollama pulls models by tag, which the course also uses.
2. **llama.cpp `llama-server`.**
   Finer CPU control and a metrics endpoint.
   Rejected: no pull-by-tag, so models must be fetched as GGUF files by hand.
3. **Community Helm chart.**
   Rejected: chart abstraction costs more than it saves for one Deployment.

## Design

- Namespace `ollama`, directory `k8s/ollama/`, Flux Kustomization `clusters/gandalf/ollama.yaml` with `dependsOn: infrastructure` and `prune: true`.
- One Deployment, `Recreate` strategy, pinned `ollama/ollama` image, nodeSelector `kubernetes.io/hostname: gandalf`.
- Models on a hostPath PV at `/mnt/storage/ollama` (the 1.8 TB bulk disk), `Retain` reclaim policy.
  Not added to the restic CronJob: models can be re-downloaded.
- ClusterIP Service `ollama` on port 11434.
- NetworkPolicy: default-deny ingress, then allow cluster pods and Traefik.
- Ingress `ollama.vigihome.net` on `websecure` with TLS secret `vigihome-tls`.
  `ollama` is added to the `reflection-auto-namespaces` list in `k8s/cert-manager/certificate.yaml`.
- A Traefik `ipAllowList` Middleware admits only `100.64.0.0/10` (the tailnet).
  The Ingress references it as `ollama-tailnet-only@kubernetescrd`.
- Pi-hole gets a per-host record `address=/ollama.vigihome.net/100.71.63.31`, so a laptop that is both at home and on the tailnet resolves to the tailnet IP.
  Without it the wildcard's LAN address wins and the allow-list returns 403.
  Added after the final review; it is Pi-hole state outside the repo, so the README documents it as a manual pre-flight step.
- Resources: memory request 8 Gi and limit 48 Gi, CPU request 2 and limit 6. The request was 40 Gi at first and was lowered after rollout: it tripped `KubeMemoryOvercommit`, which fires when requests exceed the allocatable memory of all nodes but the largest (about 15 GiB).
  A negative PriorityClass with `preemptionPolicy: Never`, modeled on factordb's.
- Settings: `OLLAMA_NUM_PARALLEL=2`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_CONTEXT_LENGTH=16384`, `OLLAMA_KEEP_ALIVE=30m`.
- Models pulled once by a documented `kubectl exec`, not by automation.

## Calls left to the builder

- Exact image tag: start from the host client version 0.40.22 and confirm the tag exists.
- Whether the container runs as uid 1000 (preferred, with `OLLAMA_MODELS=/models`) or root.
- The exact NetworkPolicy peers for Traefik, since it runs `hostNetwork` and its traffic may arrive from the node IP or the CNI gateway.
- Traefik v2 or v3 spelling of the allow-list (`ipAllowList` vs `ipWhiteList`).

## Done when

- Pod Ready with the Q4 model resident and memory headroom confirmed.
- Calls succeed from a tailnet machine and from another pod.
- A LAN-only client gets 403.
- Tokens per second measured at 1, 2 and 3 parallel requests, for both `qwen4:35b-a3b-q4_K_M` and `qwen3:8b`.
