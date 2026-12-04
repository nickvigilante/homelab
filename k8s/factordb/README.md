# factordb

A worker that downloads unfactored composites from [factordb.com](https://factordb.com), factors them, and reports the factors.
Source, Dockerfile and image build live in [nickvigilante/factordb](https://github.com/nickvigilante/factordb); the image is `ghcr.io/nickvigilante/factordb:<sha7>`, built from `main` only.

## Layout

- `namespace.yaml` is the `factordb` namespace.
- `pv-pvc.yaml` is a 1 Gi `local-path` PVC for `/data`, which holds `factordb.sqlite` (WAL mode), `lockout.json` and `primality.jsonl`.
- `external-secret.yaml` syncs the API token from BWS into Secret `factordb-token`.
- `netpol-default-deny.yaml` refuses all ingress, since the worker serves nothing.
- `factordb-cronjob.yaml` runs `factordb forever` on 70-digit composites every 10 minutes, one run at a time, pinned to gandalf.
- `factordb-small-cronjob.yaml` runs the same loop on 29–59 digit composites as CronJob `factordb-small`, at :05, :15 and so on; its comment explains why it is separate and what the CronJobs share.
- `factordb-twenty-cronjob.yaml` runs it on 20–28 digit composites as CronJob `factordb-twenty`, at :02, :12 and so on.
  New composites at those sizes arrive about as fast as they are cleared, so a run that started there never reached the backlog at 29 and up; this one stops at 40% of each quota window (`--max-quota=0.4`) to leave the 29–59 run the rest.
- `deployment.yaml` runs `factordb certify` as Deployment `factordb-certify`, which proves PRPs with CM's `ecpp` and uploads the certificates; see the comment at its top for why it is a Deployment.
  `ecpp` is single-threaded, so it is scaled with `replicas`: three, one core and up to 3 GiB each.
- `deployment-pi.yaml` runs the same `certify` job as Deployment `factordb-certify-pi` on the arm64 Raspberry Pis, five replicas (three on frodo, two on samwise), with an `emptyDir` for `--state-dir`.
  Its comment explains how the resource requests place the replicas and why a 429 lockout there is per pod.

Reconciled by the `factordb` Flux Kustomization (`clusters/gandalf/factordb.yaml`).

## Why a CronJob

`factordb forever` stops by itself: status 3 when a factordb budget reaches `--max-quota` (budgets reset every 30 minutes), and status 0 when a `--digits` range is used up.
A Deployment would restart it straight away and again at every quota window, firing `KubePodCrashLooping`.
The CronJob's schedule sets the retry pace instead, and `concurrencyPolicy: Forbid` keeps it to one pod, so nothing shares the SQLite database or doubles the API traffic.

The wrapper in both CronJobs treats the deliberate stops as success: status 3 (a quota stop), status 4 (an earlier 429's lockout is still active, so nothing was sent) and status 124 (the run cap).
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

Follow the factoring runs, one line per number (`app=factordb` for 70 digits, `app=factordb-small` for 29–59, `app=factordb-twenty` for 20–28):

```bash
kubectl -n factordb logs -f --prefix -l app=factordb
```

Follow the certifiers, one line per number (`certified id … and uploaded`; also watch for `could not certify` and `now P; not uploaded`).
`logs deploy/…` would follow only one pod, so select them all by label:

```bash
kubectl -n factordb logs -f --prefix -l app=factordb-certify
```

Pause a factoring worker by setting `suspend: true` in its CronJob file, and a certifier with `replicas: 0`.
To replace a running factoring Job, suspend its CronJob, delete the Job, then unsuspend and let the next tick start the new one.
Unsuspending starts a tick missed in the last 5 minutes (`startingDeadlineSeconds`) straight away, so don't also start one by hand.
To move to a newer build, change all five image tags to the new `main` commit's short SHA.
The 70-digit worker runs with 8 threads and a 150 s timeout; the comments in `factordb-cronjob.yaml` give the benchmark behind those numbers.
The 20–28 and 29–59 digit workers are bound by the API and factordb's per-account quota, which they share.
The 20–28 digit worker never runs out of numbers, because new composites at those sizes keep arriving; the 29–59 worker cleared its backlog on 2026-12-04, and since then each tick clears what arrived since the last one, in about 10 minutes.
