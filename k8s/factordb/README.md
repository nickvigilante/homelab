# factordb

A worker that downloads unfactored composites from [factordb.com](https://factordb.com), factors them, and reports the factors.
Source, Dockerfile and image build live in [nickvigilante/factordb](https://github.com/nickvigilante/factordb); the image is `ghcr.io/nickvigilante/factordb:<sha7>`, built from `main` only.

## Paused

All factordb work has been paused since 2026-12-05, until the owner says to resume.
The CronJob has `suspend: true`, and both certifier Deployments have `replicas: 0`; each of those lines carries a `PAUSED` comment.
Don't change them in any other PR, image bumps included.
The namespace, PVC, token Secret and PriorityClass stay, so `/data` keeps its database and lockout file.
To resume, set `suspend: false` and the replicas back to 1 (`deployment.yaml`) and 5 (`deployment-pi.yaml`), drop the `PAUSED` comments, and remove this section.

## Layout

- `namespace.yaml` is the `factordb` namespace.
- `priorityclass.yaml` is PriorityClass `factordb-free` (value −1000, never preempts), which every factordb pod uses.
  The scheduler evicts factordb pods first to make room for any other workload, and each pod requests only 100m CPU, so under contention the kernel gives the other services the cores they want and factordb gets what is left.
- `pv-pvc.yaml` is a 1 Gi `local-path` PVC for `/data`, which holds `factordb.sqlite` (WAL mode), `lockout.json` and `primality.jsonl`.
- `external-secret.yaml` syncs the API token from BWS into Secret `factordb-token`.
- `netpol-default-deny.yaml` refuses all ingress, since the worker serves nothing.
- `factordb-cronjob.yaml` runs `factordb forever` every 10 minutes, one run at a time, pinned to gandalf.
  Each run factors 70-digit composites for up to 6 hours, the smallest size where factordb's credit is common, and gandalf never runs more than one factoring pod.
- `deployment.yaml` runs `factordb certify` as Deployment `factordb-certify`, which proves PRPs with CM's `ecpp` and uploads the certificates; see the comment at its top for why it is a Deployment.
  `ecpp` is single-threaded, so it is scaled with `replicas`: one, one core and up to 3 GiB.
- `deployment-pi.yaml` runs the same `certify` job as Deployment `factordb-certify-pi` on the arm64 Raspberry Pis, five replicas (three on frodo, two on samwise), with an `emptyDir` for `--state-dir`.
  Its comment explains how the resource requests place the replicas and why a 429 lockout there is per pod.

Reconciled by the `factordb` Flux Kustomization (`clusters/gandalf/factordb.yaml`).

## Why a CronJob

`factordb forever` stops by itself: status 3 when a factordb budget reaches `--max-quota` (budgets reset every 30 minutes), and status 0 when a `--digits` range is used up.
A Deployment would restart it straight away and again at every quota window, firing `KubePodCrashLooping`.
The CronJob's schedule sets the retry pace instead, and `concurrencyPolicy: Forbid` keeps it to one pod, so nothing shares the SQLite database or doubles the API traffic.

The CronJob's wrapper ends the Job as a success after a deliberate stop: status 0 (the range is done), status 3 (a quota stop), status 4 (an earlier 429's lockout is still active, so nothing was sent) and status 124 (the 6-hour cap).
Status 1 is a real error and fails the Job; `forever` retries timeouts, dropped connections and server errors itself, so a 1 is not transient.
Status 2 means HTTP 429: the worker has written a one-hour lockout to `/data`, later runs exit 4 before sending any request until it expires, and the Job fails so that `KubeJobFailed` fires.
Never add `--force`, which skips that lockout.
Each run is capped at 6 hours with `timeout`, ahead of `KubeJobNotCompleted` at 12 hours.

## Storage

SQLite WAL needs real file locking, so the state must stay on local disk, never NFS or SMB.
`local-path` creates its directories mode 0777, so the image's uid 10001 can write without a root init container.
The volume is not backed up: the database keeps numbers for 24 hours and stays under 256 MB, and factordb.com holds the results that matter.

## One-time setup

1. Put the factordb API token in vault item `Homelab Factordb`, field `token`.

2. Push it to BWS:

   ```bash
   ./scripts/bws-bootstrap-secrets.sh <<'EOF'
   factordb-token|Homelab Factordb|token|
   EOF
   ```

3. Put the BWS secret's UUID in `external-secret.yaml`.

4. Make the `factordb` package public in its GHCR package settings, as for `syncstorage-rs`.

## Day-to-day

Don't start a factoring run by hand with `kubectl create job --from=cronjob/…`.
The CronJob doesn't count a Job made that way as active, so `concurrencyPolicy: Forbid` ignores it and the next tick starts a second run beside it.
Wait for the next tick instead; it is never more than 10 minutes away.

Follow the factoring run, one line per number (`(reported, N credited)` gives the credit for each):

```bash
kubectl -n factordb logs -f --prefix -l app=factordb
```

Follow the certifiers, one line per number (`certified id … and uploaded`; also watch for `could not certify` and `now P; not uploaded`).
`logs deploy/…` would follow only one pod, so select them all by label:

```bash
kubectl -n factordb logs -f --prefix -l app=factordb-certify
```

Pause factoring by setting `suspend: true` in the CronJob file, and a certifier with `replicas: 0`.
To replace a running factoring Job, suspend the CronJob, delete the Job, then unsuspend and let the next tick start the new one.
Unsuspending starts a tick missed in the last 5 minutes (`startingDeadlineSeconds`) straight away, so don't also start one by hand.
To move to a newer build, change all three image tags to the new `main` commit's short SHA.
At 70 digits the run uses 4 threads and a 150 s timeout, and the pod is limited to 4 cores, so gandalf keeps about 3 cores free for its other services; the comments in `factordb-cronjob.yaml` give the benchmark behind those numbers.
With 8 threads and an 8-core limit, as until 2026-12-04, the run kept gandalf's load at 8 and fired `NodeSystemSaturation`.
Since factordb credits a factor only when it and its cofactor both have at least 30 digits, the run sticks to 70 digits, where about a third of the numbers earn credit, and the certifiers to PRPs of 1500 digits and up.
Until 2026-12-04 each size range had its own CronJob, and with three certifiers on gandalf they overcommitted its CPU.
For a few hours after that, each run first cleared 20–28 and 29–59 digits, which earn no credit, before its 70-digit part; in all the worker factored over a million numbers at those sizes, clearing the 29–59 backlog of 410,836.
