# DNS outage alerting Implementation Plan

> **For agentic workers:**
> REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
Losing Pi-hole or cluster DNS sends an email within about 10 minutes (#303).

**Architecture:**
Four new rules in the Flux-applied `homelab-alerts` PrometheusRule, unit-tested with `promtool test rules` in CI.
Alertmanager's pod switches to public resolvers (`dnsPolicy: None`), so its SMTP lookup no longer depends on CoreDNS; that ships with a pinned manual `helm upgrade`.

**Tech Stack:**
prometheus-operator PrometheusRule, promtool 3.14.0 (container `quay.io/prometheus/prometheus:v3.14.0`), kube-prometheus-stack chart 89.1.0, yq, GitHub Actions.

**Spec:**
`docs/superpowers/specs/2026-12-11-dns-outage-alerting-design.md`

## Global Constraints

- Chart pin stays `--version 89.1.0`; never run an unpinned `helm upgrade`.
- Alertmanager resolvers are exactly `1.1.1.1` and `9.9.9.9` (same as `system/99-node-upstream-dns.conf`).
- promtool image tag matches the live Prometheus: `v3.14.0`.
- Comments follow the repo pattern: each rule gets a `#` comment explaining why it exists and why its threshold, not what the expression does.
- Commits end with `Assisted-by: AI`; no vendor or model names.
  PR body ends with `---` then `🤖 Built with AI assistance.`
- Markdown: one sentence per line; write "and", never `+`.

## Review Focus

1. CoreDNS series disappear entirely (pod deleted, nothing scraped) — `CoreDNSDown` must still fire.
   Test in Task 1.
2. The Pi-hole Deployment metric disappears (Deployment deleted or kube-state-metrics lost it) — `PiholeDown` must still fire.
   Test in Task 1.
3. A freshly started CoreDNS has no `rcode="SERVFAIL"` series at all (true today) — `CoreDNSServfailHigh` must stay silent, not error.
   Test in Task 1.
4. Alertmanager must not need any in-cluster name after the switch.
   Its only receiver is the external SMTP relay and it runs 1 replica; Task 2 asserts both before applying.
5. The test email is real and goes to the admin inbox; the user must be told before it's sent, and the executor confirms delivery with them rather than assuming it.

______________________________________________________________________

### Task 1: DNS and restart alert rules, with promtool tests in CI

**Files:**

- Modify: `k8s/homelab-monitoring/prometheusrule.yaml` (append four rules to group `homelab`)
- Create: `k8s/homelab-monitoring/tests/homelab-alerts.test.yaml`
- Create: `scripts/test-alert-rules.sh`
- Modify: `.github/workflows/lint.yml` (new job `alert-rules`)
- Modify: `k8s/homelab-monitoring/README.md` (alerts table: four new rows)

**Interfaces:**

- Produces: alerts `CoreDNSDown`, `PiholeDown` (severity `critical`), `CoreDNSServfailHigh`, `ContainerRestartingOften` (severity `warning`).

- Produces: `scripts/test-alert-rules.sh` — no arguments; exits non-zero if `promtool check rules` or `promtool test rules` fails.

- [ ] **Step 1: Write the script `scripts/test-alert-rules.sh`**

Bash, `set -euo pipefail`.
Make a temp dir, write `yq '.spec' k8s/homelab-monitoring/prometheusrule.yaml` to `<tmp>/homelab-alerts.rules.yaml`, copy `k8s/homelab-monitoring/tests/homelab-alerts.test.yaml` beside it, then run `docker run --rm -v <tmp>:/w -w /w --entrypoint /bin/promtool quay.io/prometheus/prometheus:v3.14.0` twice: `check rules homelab-alerts.rules.yaml`, then `test rules homelab-alerts.test.yaml`.
Remove the temp dir on exit (`trap`).
Run from the repo root (resolve it with `git rev-parse --show-toplevel` before the docker calls).

- [ ] **Step 2: Write the failing tests in `k8s/homelab-monitoring/tests/homelab-alerts.test.yaml`**

`rule_files: [homelab-alerts.rules.yaml]`, `evaluation_interval: 1m`.
One `tests:` entry per case, `interval: 1m`:

| Case                    | Input series                                                                                                                   | `alert_rule_test`                               | Expected                                                                                                                                                       |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| CoreDNS goes down       | `up{job="coredns"}` = `1 1 0x15`                                                                                               | `CoreDNSDown` at `4m`, then at `9m`             | `[]` at 4m; at 9m one alert, labels `{job: coredns, severity: critical}`                                                                                       |
| CoreDNS series vanish   | `up{job="coredns"}` = `1 1 _x15`                                                                                               | `CoreDNSDown` at `12m`                          | one alert, labels `{job: coredns, severity: critical}` (the last sample stays visible for the 5m lookback, so the alert goes pending at ~6m and fires at ~11m) |
| CoreDNS healthy         | `up{job="coredns"}` = `1x15`                                                                                                   | `CoreDNSDown` at `10m`                          | `[]`                                                                                                                                                           |
| Pi-hole not ready       | `kube_deployment_status_replicas_available{namespace="networking",deployment="pihole"}` = `1 1 0x15`                           | `PiholeDown` at `4m`, then `9m`                 | `[]` at 4m; at 9m one alert with `namespace: networking, deployment: pihole, severity: critical`                                                               |
| Pi-hole metric vanishes | same series = `1 1 _x15`                                                                                                       | `PiholeDown` at `12m`                           | one alert, labels `{namespace: networking, deployment: pihole, severity: critical}` (from the `absent()` branch; same 5m lookback delay as above)              |
| SERVFAIL spike          | `coredns_dns_responses_total{rcode="NOERROR"}` = `0+120x30`, `coredns_dns_responses_total{rcode="SERVFAIL"}` = `0x10 0+120x20` | `CoreDNSServfailHigh` at `10m`, then `25m`      | `[]` at 10m; at 25m one alert, labels `{severity: warning}`                                                                                                    |
| SERVFAIL normal         | NOERROR `0+120x30`, SERVFAIL `0+3x30` (2.5%)                                                                                   | `CoreDNSServfailHigh` at `25m`                  | `[]`                                                                                                                                                           |
| No SERVFAIL series      | NOERROR `0+120x30` only                                                                                                        | `CoreDNSServfailHigh` at `25m`                  | `[]`                                                                                                                                                           |
| Frequent restarts       | `kube_pod_container_status_restarts_total{namespace="coder",pod="coder-x",container="coder"}` = `0+1x60` (1/min)               | `ContainerRestartingOften` at `10m`, then `40m` | `[]` at 10m; at 40m one alert, labels `{namespace: coder, pod: coder-x, container: coder, severity: warning}`                                                  |
| Occasional restarts     | same series = `0+0.05x60` (3/h)                                                                                                | `ContainerRestartingOften` at `40m`             | `[]`                                                                                                                                                           |

Assert `exp_labels` only; don't assert annotations.

- [ ] **Step 3: Run the script; verify the new cases fail**

Run: `scripts/test-alert-rules.sh` Expected: `check rules` passes (existing 5 rules), `test rules` FAILS on each new case with "alertname … not found" style mismatches.

- [ ] **Step 4: Add the four rules to `k8s/homelab-monitoring/prometheusrule.yaml`**

| Alert                      | `expr`                                                                                                                                                                                                                          | `for` | severity |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----- | -------- |
| `CoreDNSDown`              | `absent(up{job="coredns"} == 1)`                                                                                                                                                                                                | `5m`  | critical |
| `PiholeDown`               | `max by (namespace, deployment) (kube_deployment_status_replicas_available{namespace="networking", deployment="pihole"}) < 1 or absent(kube_deployment_status_replicas_available{namespace="networking", deployment="pihole"})` | `5m`  | critical |
| `CoreDNSServfailHigh`      | `sum(rate(coredns_dns_responses_total{rcode="SERVFAIL"}[5m])) / sum(rate(coredns_dns_responses_total[5m])) > 0.10`                                                                                                              | `5m`  | warning  |
| `ContainerRestartingOften` | `max by (namespace, pod, container) (increase(kube_pod_container_status_restarts_total[1h])) > 5`                                                                                                                               | `15m` | warning  |

Each gets `summary` and `description` annotations; the description names the first command to run (`kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide`, `kubectl -n networking describe deploy pihole`, CoreDNS logs, `kubectl -n {{ $labels.namespace }} logs {{ $labels.pod }} -c {{ $labels.container }} --previous`).
Comments carry the why: the Dec 9–10 outage had no direct alert; Pi-hole's readiness probe checks its own `dns` flag; SERVFAIL peaked at 4.6% in the normal week before the outage and 41% during it; the chart's `KubePodCrashLooping` needs 15 unbroken minutes in `CrashLoopBackOff`, which coder's ~14 restarts an hour never gave it.

- [ ] **Step 5: Run the script; verify everything passes**

Run: `scripts/test-alert-rules.sh` Expected: `SUCCESS` from both `check rules` and `test rules`.

- [ ] **Step 6: Add the CI job to `.github/workflows/lint.yml`**

New top-level job `alert-rules` (name `promtool (alert rules)`), `runs-on: ubuntu-latest`, steps: `actions/checkout@v4`, then `run: scripts/test-alert-rules.sh` (the runner image already has docker and yq).

- [ ] **Step 7: Add four rows to the alerts table in `k8s/homelab-monitoring/README.md`**

Same three columns as the existing rows (alert, what it means, first response).
Add one sentence under the table saying `scripts/test-alert-rules.sh` runs the rule tests locally and in CI.

- [ ] **Step 8: Run pre-commit and commit**

Run: `pre-commit run` (staged files).
Expected: all hooks pass (yamlfmt/yamllint may be skipped locally if absent; CI runs them).

```bash
git add k8s/homelab-monitoring scripts/test-alert-rules.sh .github/workflows/lint.yml
git commit -m "feat(monitoring): alert directly on CoreDNS, Pi-hole, and restart loops"
```

### Task 2: Alertmanager resolves through public DNS

**Files:**

- Modify: `k8s/kube-prometheus-stack/values.yaml` (`alertmanager.alertmanagerSpec`, after `nodeSelector`)

**Interfaces:**

- Consumes: nothing from Task 1 (independent; can run in either order).

- Produces: Alertmanager pod with `/etc/resolv.conf` containing only `nameserver 1.1.1.1` and `nameserver 9.9.9.9`.

- [ ] **Step 1: Check the safety preconditions**

Run: `kubectl -n monitoring get alertmanager -o jsonpath='{.items[0].spec.replicas}'` → `1`.
Run: `yq '.alertmanager.config.receivers[].name' k8s/kube-prometheus-stack/values.yaml` → only `null` and `email`, and the `email` smarthost is `smtp.forwardemail.net:587`.
If either differs, stop: a second replica or an in-cluster webhook receiver would need cluster DNS.

- [ ] **Step 2: Render the chart and verify the field is absent today**

Run: `helm template kps prometheus-community/kube-prometheus-stack --version 89.1.0 -n monitoring -f k8s/kube-prometheus-stack/values.yaml --show-only templates/alertmanager/alertmanager.yaml | yq '.spec.dnsPolicy'` Expected: `null`.

- [ ] **Step 3: Add `dnsPolicy: None` and `dnsConfig.nameservers: ["1.1.1.1", "9.9.9.9"]` under `alertmanagerSpec`**

Comment the why: Alertmanager resolved `smtp.forwardemail.net` through CoreDNS, so the Dec 9–10 DNS outage would also have blocked any alert about it (#303); safe because of the 1-replica, external-only-receiver conditions from Step 1, which a future change must recheck.

- [ ] **Step 4: Re-render and verify**

Same command as Step 2, piped to `yq '.spec | {dnsPolicy, dnsConfig}'`.
Expected: `dnsPolicy: None` and the two nameservers.

- [ ] **Step 5: Commit**

```bash
git add k8s/kube-prometheus-stack/values.yaml
git commit -m "fix(alertmanager): resolve the SMTP relay without cluster DNS"
```

- [ ] **Step 6: Apply with a pinned upgrade (after the user approves applying from the branch)**

Run: `helm upgrade kps prometheus-community/kube-prometheus-stack -n monitoring --version 89.1.0 -f k8s/kube-prometheus-stack/values.yaml` Then: `kubectl -n monitoring rollout status statefulset/alertmanager-kps-kube-prometheus-stack-alertmanager --timeout=5m`.
Expected: release status `deployed`, chart still `kube-prometheus-stack-89.1.0`.

- [ ] **Step 7: Verify the resolver in the live pod**

Run: `kubectl -n monitoring exec alertmanager-kps-kube-prometheus-stack-alertmanager-0 -c alertmanager -- cat /etc/resolv.conf` Expected: exactly the two `nameserver` lines, no `search` line, no `10.43.0.10`.

- [ ] **Step 8: Send one test alert (tell the user first; it emails the admin inbox)**

Run: `kubectl -n monitoring exec alertmanager-kps-kube-prometheus-stack-alertmanager-0 -c alertmanager -- amtool --alertmanager.url=http://localhost:9093 alert add DNSBypassTest severity=warning --annotation=summary="Test: Alertmanager email without cluster DNS (#303)"` Then check: `kubectl -n monitoring logs alertmanager-kps-kube-prometheus-stack-alertmanager-0 -c alertmanager --since=5m | rg -i 'notify|error'` shows no SMTP or lookup errors.
Expected: the user confirms the email arrived.
The alert has no `endsAt`, so Alertmanager resolves it after `resolve_timeout` (default 5m) and, because `send_resolved: true`, sends a second "resolved" email; tell the user to expect two.

### Task 3: Ship

- [ ] **Step 1:** Push the branch and open a PR referencing `Closes #303`, noting in the body that Task 2 was applied live from the branch (manual helm release) and Task 1 lands through Flux on merge.
- [ ] **Step 2:** Watch CI (`gh pr checks --watch --interval 60`); the new `alert-rules` job must pass.
- [ ] **Step 3:** After merge, `flux reconcile kustomization homelab-monitoring --with-source`, then confirm the four rules are loaded: `kubectl get --raw /api/v1/namespaces/monitoring/services/kps-kube-prometheus-stack-prometheus:9090/proxy/api/v1/rules | jq -r '.data.groups[].rules[].name' | rg 'CoreDNS|Pihole|RestartingOften'` lists all four, and none is firing.
