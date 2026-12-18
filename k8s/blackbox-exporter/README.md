# blackbox-exporter

Probes gandalf's LAN-facing services (Pi-hole DNS, ports 80/443, HTTPS through Traefik) from a Pi, and alerts when a probe fails.

## Why this exists

On 2026-12-17 evening a phone on the LAN could not open `pi-hole.vigihome.net` or any other homelab site, while non-homelab sites worked.
By morning it worked again, and nothing recorded what had failed.
Prometheus scrapes from inside the cluster, so it saw every target up all night.
Traefik kept no access log, so there was no way to tell whether the phone's requests ever arrived.

Two changes close those gaps:

- **Traefik access logs** (`system/traefik-helmchartconfig.yaml`), shipped to Loki by Alloy.
  They answer "did the request reach Traefik, and what did it return?"
- **LAN probes** (this directory).
  They answer "was gandalf reachable from another machine on the LAN, and at which layer did it break?"

## Why the exporter runs off gandalf

A probe on gandalf talking to gandalf's own IP never leaves the host, so it cannot see a fault in the network path.
`helmrelease.yaml` keeps the pod off gandalf with a `NotIn` node affinity, so each probe crosses a real LAN hop from a Pi.

This covers the wired path from the Pis to gandalf.
It does not cover the Wi-Fi hop to a phone, and it does not exercise the DHCP-assigned DNS servers a client ends up using.

## Probes

| Probe              | Module         | Target                               | What a failure means                                                                       |
| ------------------ | -------------- | ------------------------------------ | ------------------------------------------------------------------------------------------ |
| `lan-pihole-dns`   | `dns_vigihome` | `192.168.50.135:53`                  | Pi-hole is not answering, or no longer returns gandalf's LAN IP for a `vigihome.net` name. |
| `lan-gandalf-tcp`  | `tcp_connect`  | `192.168.50.135:80`, `:443`          | Nothing is accepting connections on that port.                                             |
| `lan-pihole-https` | `https_pihole` | `https://192.168.50.135/admin/login` | Traefik, the route, or the certificate is broken. Sent with the right Host header and SNI. |

Reading a failure: if all three fail, suspect the network path or gandalf itself.
If only `lan-pihole-https` fails, suspect Traefik or the cert.
If only `lan-pihole-dns` fails, suspect Pi-hole.

`LanProbeFailing` fires after 3 minutes of failures and goes through Alertmanager like the other `warning` alerts.

## Querying

Probe results, in Prometheus or Grafana Explore:

```promql
probe_success{job=~"probe/monitoring/lan-.*"}
probe_duration_seconds{job=~"probe/monitoring/lan-.*"}
```

Traefik access logs, in Loki.
Each line is JSON, with fields such as `ClientHost`, `RequestHost`, `RequestPath`, `DownstreamStatus`, and `Duration`:

```logql
{namespace="kube-system", pod=~"traefik-.*"} | json | ClientHost="192.168.50.67"
```

Request headers are dropped, so `Cookie` and `Authorization` never reach the logs.
Only `User-Agent` is kept.
Loki retention is 30 days (see `k8s/loki/README.md`).

## Rolling out

The probes roll out through Flux (`clusters/gandalf/blackbox-exporter.yaml`).

The access log is a Traefik change, and Traefik stays Ansible-owned (see "Things deliberately not done" in `CLAUDE.md`).
It takes effect only after the playbook installs the updated HelmChartConfig, which makes k3s re-render the chart and restart Traefik.
Expect a few seconds of ingress downtime while the single hostNetwork pod restarts.
The 2026-12-05 chart bump took ingress down, so run it at a quiet time and watch the pod come back:

```sh
# On gandalf:
cd ~/git/nickvigilante/homelab
git checkout main && git pull
cd ansible
ansible-playbook provision-gandalf.yml -e ansible_connection=local -K
kubectl -n kube-system rollout status deploy/traefik
kubectl -n kube-system logs deploy/traefik --tail=5
```

The last command should show JSON access-log lines once any request arrives.
