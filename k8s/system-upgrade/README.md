# system-upgrade

Rancher's [system-upgrade-controller](https://github.com/rancher/system-upgrade-controller) keeps k3s on the stable channel.
Flux owns everything here (`clusters/gandalf/system-upgrade.yaml`).

## What it does

Two `Plan`s in `k3s-plan.yaml` follow `https://update.k3s.io/v1-release/channels/stable`:

- `k3s-server` upgrades gandalf (the only control plane).
- `k3s-agent` upgrades every other node, one at a time, and only after `k3s-server` has finished.

Both run only on Saturdays between 10:00 and 14:00 America/New_York, so upgrades land while someone can watch.
Each node is cordoned, not drained: the k3s binary swap restarts the service but leaves running containers alone.

## Day-to-day

```sh
kubectl -n system-upgrade get plans          # LATEST VERSION resolved from the channel
kubectl -n system-upgrade get jobs,pods      # upgrade Jobs, one per node per version
kubectl get nodes                            # versions converge after the window
```

To hold upgrades, suspend the Flux Kustomization and delete the Plans, or narrow the `window`.
Pinning a specific version instead of a channel means replacing `channel:` with `version: vX.Y.Z+k3s1` on both Plans.

## After an upgrade

Check what the new k3s release bundled, not just Kubernetes itself.
The v1.35 to v1.37 jump (2026-12-05) shipped Traefik chart 42, which ignored the old `service.type` override in `system/traefik-helmchartconfig.yaml` and took ingress down until the override moved to `service.spec.type`.
Quick checks:

```sh
kubectl -n kube-system get pods | grep -E 'traefik|svclb'   # no svclb-traefik pods, Traefik Running
flux get kustomizations                                     # all Ready
```

## Caveats

- The server must move one minor version at a time.
  Stable advances one minor at a time and the controller follows it continuously, so this holds while the controller is healthy.
  If it has been down for a long time, compare `kubectl version` with the stable channel and step through minors by hand first.
- New Pis join at gandalf's current version (`ansible/provision-pi.yml` reads it at run time), so a freshly joined agent never needs catching up.
