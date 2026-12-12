#!/usr/bin/env bash
# Check and unit-test the homelab alert rules with promtool.
# Runs locally and in CI (.github/workflows/lint.yml, job alert-rules).
#
# promtool reads plain Prometheus rule files, not the PrometheusRule CRD,
# so the rule groups are pulled out of `.spec` first.
# Keep the image tag in step with the live Prometheus version.
set -euo pipefail

PROMTOOL_IMAGE=quay.io/prometheus/prometheus:v3.14.0
CONTAINER_RUNTIME=${CONTAINER_RUNTIME:-docker}

root=$(git rev-parse --show-toplevel)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# mktemp makes the dir 0700, and the prometheus image runs as `nobody`, so
# under rootful docker (CI) the container can't read the bind mount.
chmod 755 "$work"

yq '.spec' "$root/k8s/homelab-monitoring/prometheusrule.yaml" >"$work/homelab-alerts.rules.yaml"
cp "$root/k8s/homelab-monitoring/tests/homelab-alerts.test.yaml" "$work/"

promtool() {
  "$CONTAINER_RUNTIME" run --rm -v "$work:/w" -w /w --entrypoint /bin/promtool "$PROMTOOL_IMAGE" "$@"
}

promtool check rules homelab-alerts.rules.yaml
promtool test rules homelab-alerts.test.yaml
