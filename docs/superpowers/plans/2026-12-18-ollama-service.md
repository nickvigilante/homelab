# Ollama Service Implementation Plan

> **For agentic workers:**
> REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
Run Ollama as a Flux-managed service on gandalf, serving `qwen4:35b-a3b-q4_K_M` and `qwen3:8b` to cluster pods and tailnet machines.

**Architecture:**
A raw single-Deployment service under `k8s/ollama/`, reconciled by its own Flux Kustomization.
Cluster pods call the ClusterIP Service directly.
Tailnet machines call `https://ollama.vigihome.net`, gated by a Traefik IP allow-list instead of Authentik.

**Tech Stack:**
Kubernetes manifests, kustomize, Flux, Traefik `Middleware` CRD, cert-manager reflected TLS secret, Ollama.

**Spec:**
`docs/superpowers/specs/2026-12-18-ollama-service-design.md`

## Global Constraints

- Namespace `ollama`, directory `k8s/ollama/`, Flux Kustomization `clusters/gandalf/ollama.yaml` (`dependsOn: infrastructure`, `prune: true`).
- Image `ollama/ollama` pinned to an explicit version tag, never `latest`.
- nodeSelector `kubernetes.io/hostname: gandalf`; `strategy: Recreate`.
- Models PV: hostPath `/mnt/storage/ollama`, `persistentVolumeReclaimPolicy: Retain`, `storageClassName: manual`; not added to the restic CronJob.
- Resources: memory request 40Gi, limit 48Gi; CPU request 2, limit 6.
- PriorityClass value negative, `preemptionPolicy: Never`.
- Env: `OLLAMA_NUM_PARALLEL=2`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_CONTEXT_LENGTH=16384`, `OLLAMA_KEEP_ALIVE=30m`.
- Ingress host `ollama.vigihome.net`, entrypoint `websecure`, TLS secret `vigihome-tls`; allow-list `100.64.0.0/10` only.
- Secrets never enter the repo (none are needed here).
- Markdown: one sentence per line, "and" not "+".
- Commits end with the trailer `Assisted-by: AI`.
  PR bodies end with a `---` rule and the line `🤖 Built with AI assistance.`
- Linear history: fetch and rebase on `origin/main` before the PR; never merge main into the branch.
- Work happens in `.worktrees/ollama-service` (branch `ollama-service`).

## Review Focus

- A LAN client (not on the tailnet) reaches `ollama.vigihome.net` and must get 403, not a working API.
- Traefik runs `hostNetwork`, so the allow-list must see real client IPs, not the node IP, or it blocks everyone or allows everyone.
- The NetworkPolicy must not cut off Traefik or cluster pods once default-deny is applied.
- The PV directory is created root-owned if missing, so a uid-1000 pod could not write models.
- A second parallel request while the model is loading must queue, not OOM-kill the pod (limit 48Gi against a ~37Gi model plus KV cache).

______________________________________________________________________

### Task 1: Core workload manifests

**Files:**

- Create: `k8s/ollama/namespace.yaml`, `k8s/ollama/priorityclass.yaml`, `k8s/ollama/pv-pvc.yaml`, `k8s/ollama/deployment.yaml`, `k8s/ollama/netpol-default-deny.yaml`, `k8s/ollama/netpol-allow.yaml`, `k8s/ollama/kustomization.yaml`

**Interfaces:**

- Produces: Service `ollama` in namespace `ollama`, port `11434`, selector label `app: ollama`; PriorityClass `ollama-batch`; PVC `ollama-models`.

- [ ] **Step 1: Confirm the image tag exists**

Use the `curl-runner` agent to list tags for `ollama/ollama` on Docker Hub and confirm `0.40.22` exists.
Expected: tag present.
If absent, use the nearest published tag at or below the host client version and note it in the Deployment comment.

- [ ] **Step 2: Write the failing check**

Run: `kubectl kustomize --load-restrictor LoadRestrictionsNone k8s/ollama` Expected: FAIL, directory has no `kustomization.yaml`.

- [ ] **Step 3: Write the manifests**

Mirror `k8s/syncthing/deployment.yaml` (Recreate, nodeSelector, commented rationale) and `k8s/factordb/priorityclass.yaml`.

- `priorityclass.yaml`: `ollama-batch`, value `-500`, `preemptionPolicy: Never`, `globalDefault: false`.

- `pv-pvc.yaml`: PV `ollama-models`, 100Gi, hostPath `/mnt/storage/ollama` with `type: Directory` (not `DirectoryOrCreate`, so a missing or wrongly-owned dir fails loudly), nodeAffinity gandalf; PVC `ollama-models` in `ollama`.

- `deployment.yaml`: Deployment and ClusterIP Service `ollama` (port name `http`, 11434).
  `securityContext` runAsUser 1000, fsGroup 1000; env `OLLAMA_MODELS=/models` plus the four settings in Global Constraints and `OLLAMA_HOST=0.0.0.0:11434`; volume mount `/models`; `priorityClassName: ollama-batch`; readiness and liveness `httpGet` on `/` port 11434 (liveness `initialDelaySeconds: 60`).

- `netpol-default-deny.yaml`: ingress deny-all for the namespace, as in factordb.

- `netpol-allow.yaml`: allow TCP 11434 from `namespaceSelector: {}` and from `ipBlock` `192.168.50.135/32` and `10.42.0.1/32` (Traefik on the node; Task 4 verifies this empirically).

- `kustomization.yaml`: lists the resources above, with the header comment "Full Flux takeover from day one".

- [ ] **Step 4: Run the check to verify it passes**

Run: `kubectl kustomize --load-restrictor LoadRestrictionsNone k8s/ollama` Expected: renders all objects with no error.
Run: `kubeconform -strict -ignore-missing-schemas` on the rendered output.
Expected: no invalid resources.

- [ ] **Step 5: Format and commit**

Run: `yamlfmt -conf .yamlfmt k8s/ollama/*.yaml`, then `pre-commit run`.
Expected: all hooks pass.
Commit message: `feat(ollama): add core workload manifests`.

### Task 2: Ingress, allow-list and Flux wiring

**Files:**

- Create: `k8s/ollama/middleware-tailnet-only.yaml`, `k8s/ollama/ingress-vigihome.yaml`, `clusters/gandalf/ollama.yaml`
- Modify: `k8s/ollama/kustomization.yaml`, `k8s/cert-manager/certificate.yaml:39` (append `ollama` to `reflection-auto-namespaces`), `.github/workflows/lint.yml` (add `priorityclass.yaml` to the filename filter if it is not already covered)

**Interfaces:**

- Consumes: Service `ollama` port `11434` from Task 1.

- Produces: Middleware `tailnet-only` in namespace `ollama`, referenced as `ollama-tailnet-only@kubernetescrd`; Flux Kustomization `ollama`.

- [ ] **Step 1: Confirm the Traefik allow-list spelling**

Run: `kubectl get crd middlewares.traefik.io -o jsonpath='{.spec.versions[*].schema.openAPIV3Schema.properties.spec.properties}' | rg -o 'ipAllowList|ipWhiteList'` Expected: `ipAllowList` (Traefik v3).
If only `ipWhiteList` appears, use it and note the version in the manifest comment.

- [ ] **Step 2: Write the failing check**

Run: `kubectl kustomize --load-restrictor LoadRestrictionsNone k8s/ollama | rg -c 'kind: (Ingress|Middleware)'` Expected: `0` before the change.

- [ ] **Step 3: Write the manifests**

- `middleware-tailnet-only.yaml`: `traefik.io/v1alpha1` Middleware named `tailnet-only` in namespace `ollama`, `spec.ipAllowList.sourceRange: ["100.64.0.0/10"]`.
  Comment why: no Authentik, and why the tailnet range is the trust boundary.

- `ingress-vigihome.yaml`: copy `k8s/syncthing/ingress-vigihome.yaml`; host `ollama.vigihome.net`; backend service `ollama` port `11434`; add annotation `traefik.ingress.kubernetes.io/router.middlewares: ollama-tailnet-only@kubernetescrd`.
  (The annotation form is `<namespace>-<middleware-name>@kubernetescrd`, as in `k8s/pihole/values.yaml`.)

- `clusters/gandalf/ollama.yaml`: copy `clusters/gandalf/factordb.yaml`; path `./k8s/ollama`, `prune: true`, `wait: false` (the PVC binds only when the pod schedules), `dependsOn: infrastructure`.

- Add both new files to `k8s/ollama/kustomization.yaml`.

- [ ] **Step 4: Run the check to verify it passes**

Run: `kubectl kustomize --load-restrictor LoadRestrictionsNone k8s/ollama | rg -c 'kind: (Ingress|Middleware)'` Expected: `2`.
Run: `rg -n 'ollama' k8s/cert-manager/certificate.yaml` Expected: the namespace appears once in the reflection list.

- [ ] **Step 5: Format and commit**

Run: `yamlfmt -conf .yamlfmt` on the touched files, then `pre-commit run`.
Expected: pass.
Commit message: `feat(ollama): add tailnet-only ingress and Flux Kustomization`.

### Task 3: README and PR

**Files:**

- Create: `k8s/ollama/README.md`

- [ ] **Step 1: Write the README**

Sections, one sentence per line:

- **Pre-flight (gandalf):**
  `mkdir -p /mnt/storage/ollama` as `nickv` (uid 1000), then `ls -ld` to confirm ownership.
  This must happen before the PV is applied.

- **Pull models:**
  `kubectl -n ollama exec deploy/ollama -- ollama pull qwen4:35b-a3b-q4_K_M` and the same for `qwen3:8b`.
  Note the 37 GB download and that the pull is manual and one-time.

- **Calling it:**
  the in-cluster URL, the tailnet URL, and one `curl` example each.
  Note that eval scripts should set a client timeout generous enough for CPU generation.

- **Thinking mode:**
  pass `"think": false` (or `/no_think`) for evals, or answers take minutes.

- **Ops:**
  memory sizing rationale, why the models are not backed up, how to bump the image (via the manifest, never `latest`).

- [ ] **Step 2: Rebase and open the PR**

Run: `git fetch origin`, then `git rebase origin/main`.
Push the branch and open a PR following the `commit-and-pr` skill.
Expected: CI lint passes.

- [ ] **Step 3: Review gate**

Stop here and wait for the user to merge.
Do not apply anything to the cluster by hand: Flux reconciles on merge.

### Task 4: Rollout, verification and benchmark (after merge)

- [ ] **Step 1: Pre-flight on gandalf**

Run the README's `mkdir` step, then `flux reconcile kustomization ollama --with-source`.
Expected: Kustomization Ready; pod `Running` and `Ready` in namespace `ollama`.

- [ ] **Step 2: Pull the models**

Run the README pull commands.
Expected: `ollama list` inside the pod shows both models.

- [ ] **Step 3: In-cluster call**

Run a short-lived pod in another namespace that calls `http://ollama.ollama.svc.cluster.local:11434/api/generate` with `"stream": false` and `"think": false`.
Expected: a JSON response containing a `response` field.
If it times out, the NetworkPolicy is wrong: fix `netpol-allow.yaml` and re-test.

- [ ] **Step 4: Tailnet call and LAN rejection**

Before testing, set the Pi-hole per-host record from the README's "Pre-flight (Pi-hole, once)" and confirm `dig +short ollama.vigihome.net @192.168.50.135` returns only `100.71.63.31`.
Run the tailnet call from a machine that is both at home on the LAN and on Tailscale, since that is the case the record exists for.

From a tailnet machine, call `https://ollama.vigihome.net/api/tags`.
Expected: HTTP 200 and both models listed.
From a LAN-only client, or with a spoofed non-tailnet path if none exists, call the same URL.
Expected: HTTP 403.
If the tailnet call gets 403, Traefik is seeing the node IP: change the Middleware's `ipStrategy` rather than widening the range.

- [ ] **Step 5: Benchmark and headroom**

For each model, send 1, then 2, then 3 simultaneous generations of a fixed 200-token prompt and record `eval_count / eval_duration` per request.
While running, capture `free -h` and `cat /proc/pressure/memory`.
Expected: `memory some avg60` stays under 1.0 and swap stays at 0. Record the results in the README's Ops section and report them to the user.
If memory pressure is sustained, report which services use the most memory and propose moving them before changing limits.
