# DNS outage alerting (#303)

## Why

From 2026-12-09 13:15Z to 2026-12-10 14:15Z, Pi-hole was not ready and cluster DNS was unreachable, and no alert named either.
The only emails were side effects, hours late.

There were two gaps.
No rule watched CoreDNS or Pi-hole directly.
And even a rule that had fired could not have been delivered: Alertmanager looks up `smtp.forwardemail.net` through cluster DNS, the thing that was down.

**Done when:**
losing Pi-hole or cluster DNS sends an email within about 10 minutes.

## Goals

- Alert when CoreDNS has no ready, scraped replica.
- Alert when CoreDNS is up but failing upstream lookups (SERVFAIL).
- Alert when the Pi-hole Deployment has no ready pod.
- Alert on a container that restarts often without ever staying in `CrashLoopBackOff` long enough for the chart's `KubePodCrashLooping` (the coder case from the outage).
- Make Alertmanager's email delivery independent of cluster DNS.

## Non-goals

- A black-box DNS probe (blackbox-exporter or an Uptime Kuma DNS monitor).
  The readiness-based rules cover the failure we saw; a probe can come later if Pi-hole ever fails while still passing its readiness probe.
- A Pi-hole metrics exporter.
- An external dead-man switch for a fully down gandalf.
  Considered and deferred: it needs an outside service.
- Fixing the root causes.
  Those are #302 (CoreDNS replicas) and #304 (reboot safety); PR #297 already took the nodes off Pi-hole.

## Approaches

1. **Alertmanager on public resolvers** (chosen).
   Set `dnsPolicy: None` with public nameservers on the Alertmanager pod, as #297 did for the nodes.
   Small, no new services.
2. Option 1 plus an external dead-man switch pinged by Watchdog.
   Also catches a fully down cluster, but adds an outside service and its account.
   Deferred.

## Design

### Delivery: `k8s/kube-prometheus-stack/values.yaml`

Under `alertmanager.alertmanagerSpec`:

```yaml
dnsPolicy: None
dnsConfig:
  nameservers: ["1.1.1.1", "9.9.9.9"]
```

These are the same resolvers as `system/99-node-upstream-dns.conf`.
This is safe because Alertmanager runs one replica (no peer mesh to resolve) and its only receiver is the external SMTP relay; Prometheus reaches Alertmanager by pod IP from endpoint discovery, not through Alertmanager's resolver.

The chart is still helm-managed, so this ships with `helm upgrade kps ... --version 89.1.0` (pinned, unchanged).
The Alertmanager pod restarts; silences and notification state persist on its PVC.

### Rules: `k8s/homelab-monitoring/prometheusrule.yaml` (Flux-applied)

| Alert                      | Expression (sketch)                                                                          | `for` | Severity |
| -------------------------- | -------------------------------------------------------------------------------------------- | ----- | -------- |
| `CoreDNSDown`              | `absent(up{job="coredns"} == 1)`                                                             | 5m    | critical |
| `CoreDNSServfailHigh`      | SERVFAIL share of `coredns_dns_responses_total` over 5m > 10%                                | 5m    | warning  |
| `PiholeDown`               | `kube_deployment_status_replicas_available{namespace="networking", deployment="pihole"} < 1` | 5m    | critical |
| `ContainerRestartingOften` | `increase(kube_pod_container_status_restarts_total[1h]) > 5`                                 | 15m   | warning  |

`absent(up == 1)` covers both "no CoreDNS pod" and "pod exists but isn't scraped or serving metrics".
Pi-hole's readiness probe checks Pi-hole's own `dns` status flag, so "not ready" means DNS is down, not just that the container exists.
SERVFAIL went from 0 to about 4.8/s when the outage began.

Each alert's description names the first command to run.

### Verification

- `promtool check rules` and `promtool test rules` with a test file covering each alert, if promtool is available in CI or via a container; otherwise kubeconform plus a live check.
- After the `helm upgrade`: the Alertmanager pod's `/etc/resolv.conf` lists only the public resolvers, and a test alert sent through Alertmanager arrives by email.
- After Flux applies the rules: they load in Prometheus with no errors, and `CoreDNSDown` is not firing.

## Left to the builder

- Exact SERVFAIL ratio and restart threshold.
  10% and more than 5 an hour are my calls, chosen to stay quiet in normal operation; check them against the last 7 days of data before merging.
- Whether `promtool` runs in CI or only locally.
