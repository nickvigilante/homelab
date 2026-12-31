# Mealie

[Mealie](https://mealie.io/) at `https://mealie.vigihome.net`: recipes, meal plan and shopping lists in a single container.
It is on trial side by side with [Tandoor](../tandoor/README.md), and one of the two will be removed.

It is reachable on the LAN and the tailnet only, like every `*.vigihome.net` host.
It has its own local accounts and is not behind Authentik, so an Authentik outage does not affect it.

## Files

| File                    | Purpose                                                                                 |
| ----------------------- | --------------------------------------------------------------------------------------- |
| `namespace.yaml`        | Namespace `mealie`                                                                      |
| `pv-pvc.yaml`           | PV and PVC for `/opt/mealie/data` on gandalf (SQLite database, photos, signing secrets) |
| `deployment.yaml`       | Mealie `Deployment` and `Service` (raw, because upstream ships no chart)                |
| `ingress-vigihome.yaml` | Ingress for `mealie.vigihome.net`                                                       |
| `netpol-mealie.yaml`    | NetworkPolicy: reachable from Traefik only                                              |
| `kustomization.yaml`    | Flux entry point, reconciled by `clusters/gandalf/mealie.yaml`                          |

There is no Kubernetes Secret: Mealie generates its signing secrets on first start and keeps them in the data directory.

## One-time setup

### 1. Share the TLS certificate with the namespace (after merging)

`k8s/cert-manager/` is not Flux-managed, so apply it by hand:

```sh
kubectl apply -f k8s/cert-manager/certificate.yaml
```

### 2. Replace the default login

Mealie starts with a [publicly documented admin login](https://mealie.io/documentation/getting-started/installation/installation-checklist/): `changeme@example.com` with password `MyPassword`.
Sign in at `https://mealie.vigihome.net` as soon as the pod is ready, and change both the email and the password.
Save the new login in a `Homelab Mealie` vault item.
Open sign-up is off; add anyone else with an invite link or from the admin user page.

## Backup

Restic snapshots `/opt/mealie/data` nightly, under tag `mealie-data`.
The SQLite file is copied while Mealie runs, the same trade-off as Uptime Kuma.
Before an upgrade or a move, also make a backup from Mealie's admin settings.
While this is a trial, the tag is not in the weekly restore drill (`k8s/backup/verify-cronjob.yaml`); add it there if Mealie stays.

## Removing it after the trial

Open a PR that deletes `clusters/gandalf/mealie.yaml` and `k8s/mealie/`, takes `mealie` out of `k8s/cert-manager/certificate.yaml`, and removes the Mealie blocks from `k8s/backup/backup-cronjob.yaml`.
Flux then deletes the namespace and everything in it.
If Tandoor is the one staying, first make a full backup in Mealie's admin settings and import it into Tandoor.
The data stays: the PVs are `Retain`, so `/opt/mealie` is still on gandalf, and the restic snapshots tagged `mealie-data` are kept under the normal retention rules.
Once you are sure, delete the leftovers by hand:

```sh
# on gandalf
kubectl get pv | grep mealie
kubectl delete pv mealie-data
sudo rm -r /opt/mealie
```
