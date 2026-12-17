# homelab-monitoring

Homelab-specific Prometheus alert rules and the "Homelab Health" Grafana
dashboard, reconciled by the `homelab-monitoring` Flux Kustomization
(`clusters/gandalf/homelab-monitoring.yaml`).

This is the homelab's own observability layer,
distinct from the bundled kube-prometheus-stack default rules
(which cover disk, node-down, PV pressure, and crashloops)
and from `k8s/flux-monitoring/` (which covers Flux reconciliation).

## Alerts (`prometheusrule.yaml`, group `homelab`)

| Alert                       | Condition                                                                                                                                                               | Triage                                                                                                                                       |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `ResticBackupStale`         | Nightly restic CronJob has not succeeded in >25h (via `kube_cronjob_status_last_successful_time`, which catches both a failed run and a missed run)                     | `kubectl -n backup get jobs` and check the most recent job's logs                                                                            |
| `ContainerOOMKilled`        | Container was OOMKilled and restarted in the last 10m                                                                                                                   | Raise the container's memory limit (see #176 for precedent)                                                                                  |
| `ContainerCreateErrorStuck` | Container has been in `CreateContainerError` for >10m (via `kube_pod_container_status_waiting_reason`); the chart's `KubeContainerWaiting` only fires after 1h          | `kubectl -n <ns> describe pod <pod>`; for "failed to reserve container name", delete the pod (a `k3s-agent` restart alone does not clear it) |
| `CertificateExpiringSoon`   | cert-manager certificate is \<14d from expiry (automatic renewal, which runs at 30d before expiry, has been failing)                                                    | `kubectl -n cert-manager get certificate,order,challenge`                                                                                    |
| `ResticVerifyStale`         | No successful `restic-verify` run in >8d                                                                                                                                | `kubectl -n backup get jobs` and check the most recent `restic-verify-*` job's logs                                                          |
| `CoreDNSDown`               | No CoreDNS replica up for 5m, or no CoreDNS target at all (#303)                                                                                                        | `kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide`                                                                                |
| `PiholeDown`                | Pi-hole Deployment has had no ready pod for 5m, or its metric is gone; the readiness probe checks Pi-hole's own DNS status                                              | `kubectl -n networking describe deploy pihole`                                                                                               |
| `CoreDNSServfailHigh`       | Over 10% of CoreDNS answers have been SERVFAIL for 5m (normal is under 5%)                                                                                              | `kubectl -n kube-system logs -l k8s-app=kube-dns --tail=50`, then the nodes' upstream DNS                                                    |
| `ContainerRestartingOften`  | A container restarted more than 5 times in an hour, for 15m; catches crash loops that never sit in `CrashLoopBackOff` long enough for the chart's `KubePodCrashLooping` | `kubectl -n <ns> logs <pod> -c <container> --previous`                                                                                       |

`CoreDNSDown` and `PiholeDown` are `severity: critical`; the rest are `severity: warning`.
All route to email via the existing Alertmanager receiver, which resolves its SMTP relay through public DNS so these alerts still go out when cluster DNS is down.

`scripts/test-alert-rules.sh` checks the rules and runs the unit tests in `tests/homelab-alerts.test.yaml` with promtool, locally and in CI.
Set `CONTAINER_RUNTIME=podman` to use podman instead of docker.

## Dashboard (`dashboards/homelab-health.yaml`)

A single "Homelab Health" pane: node CPU/memory/disk, PV usage, backup
freshness, certificate expiry, OOM kills, pod restarts, and Flux readiness.
Loaded by the Grafana sidecar via the `grafana_dashboard: "1"` label.

## Adding an alert or panel

Add rules to the `homelab` group in `prometheusrule.yaml`; validate locally
with `promtool check rules`. Add panels to the dashboard JSON; validate the
JSON parses before committing. Flux reconciles both on the next interval (1h)
or on demand: `flux reconcile kustomization homelab-monitoring`.

## Prerequisite

`CertificateExpiringSoon` and the cert-expiry panels need cert-manager's
ServiceMonitor enabled (`prometheus.servicemonitor.enabled: true` in
`k8s/cert-manager/values.yaml`, applied via `helm upgrade`). Without it those
queries return no data; the rest of the dashboard and the other two alerts
work regardless.
