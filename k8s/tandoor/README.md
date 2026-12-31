# Tandoor

[Tandoor Recipes](https://docs.tandoor.dev/) at `https://tandoor.vigihome.net`: recipes, meal calendar, shopping list, cook log and a light pantry.
It is on trial side by side with [Mealie](../mealie/README.md), and one of the two will be removed.

It is reachable on the LAN and the tailnet only, like every `*.vigihome.net` host.
It has its own local accounts and is not behind Authentik, so an Authentik outage does not affect it.

## Files

| File                        | Purpose                                                                             |
| --------------------------- | ----------------------------------------------------------------------------------- |
| `namespace.yaml`            | Namespace `tandoor`                                                                 |
| `pv-pvc.yaml`               | PVs and PVCs for `/opt/tandoor/postgres` and `/opt/tandoor/media` on gandalf        |
| `postgres-helmrelease.yaml` | `bitnami/postgresql` HelmRelease (release name MUST be `postgres`)                  |
| `external-secret.yaml`      | ESO `ExternalSecret` sourcing `tandoor-secrets` from BWS                            |
| `secret.example.yaml`       | Template documenting the `tandoor-secrets` keys (never applied)                     |
| `deployment.yaml`           | Tandoor `Deployment` and `Service` (raw, because upstream ships no chart)           |
| `ingress-vigihome.yaml`     | Ingress for `tandoor.vigihome.net`                                                  |
| `netpol-tandoor.yaml`       | NetworkPolicies: the app is reachable from Traefik only, postgres from the app only |
| `kustomization.yaml`        | Flux entry point, reconciled by `clusters/gandalf/tandoor.yaml`                     |

## One-time setup

### 1. Create the secrets (done)

The three BWS secrets exist and their UUIDs are in `external-secret.yaml`.
They were created with:

```sh
./scripts/bws-bootstrap-secrets.sh <<'EOF'
tandoor-secret-key|Homelab Tandoor|secret-key|hex:32
tandoor-postgres-password|Homelab Tandoor|postgres-password|hex:24
tandoor-postgres-superuser-password|Homelab Tandoor|postgres-superuser-password|hex:24
EOF
```

The script generates the values, stores them in the `Homelab Tandoor` vault item, and prints one UUID per secret.
On a rebuild there is nothing to do here.
Do not run it again with the same names: BWS would get duplicates.

### 2. Share the TLS certificate with the namespace (after merging)

`k8s/cert-manager/` is not Flux-managed, so apply it by hand:

```sh
kubectl apply -f k8s/cert-manager/certificate.yaml
```

### 3. Wait for the first start

```sh
flux get kustomizations tandoor
kubectl -n tandoor get pods
```

The first boot runs every database migration, so allow a few minutes.

### 4. Create the accounts

Open `https://tandoor.vigihome.net` straight away.
The first visitor gets a setup page that creates the admin account, so do not leave it unclaimed.
Save the login in the `Homelab Tandoor` vault item.
Open sign-up is off; add anyone else with an invite link from the space settings.

## Moving recipes from Mealie

Tandoor imports a full Mealie backup `.zip` (Mealie's admin settings, Backups), including comments and timeline events.
Exporting only the recipe data from Mealie gives an incomplete import.

## Upgrades

Tandoor migrates its database on boot and [cannot be downgraded](https://docs.tandoor.dev/install/docker).
Read the release notes before merging a Renovate bump, and restore the previous night's snapshots if you have to go back.

## Backup

Restic snapshots both directories nightly, under tags `tandoor-postgres` and `tandoor-media`.
While this is a trial, the tags are not in the weekly restore drill (`k8s/backup/verify-cronjob.yaml`); add them there if Tandoor stays.

## Removing it after the trial

Open a PR that deletes `clusters/gandalf/tandoor.yaml` and `k8s/tandoor/`, takes `tandoor` out of `k8s/cert-manager/certificate.yaml`, and removes the Tandoor blocks from `k8s/backup/backup-cronjob.yaml`.
Flux then deletes the namespace and everything in it.
The shared `bitnami` HelmRepository may be deleted with it; the other apps that list it recreate it at their next reconcile, within about 10 minutes.
The data stays: the PVs are `Retain`, so `/opt/tandoor` is still on gandalf, and the restic snapshots tagged `tandoor-postgres` and `tandoor-media` are kept under the normal retention rules.
Once you are sure, delete the leftovers by hand:

```sh
# on gandalf
kubectl get pv | grep tandoor
kubectl delete pv tandoor-postgres-data tandoor-media
sudo rm -r /opt/tandoor
```
