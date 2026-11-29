#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $EUID == 0 ]] || { echo "Run as root"; exit 2; }
[[ -r /etc/evalsvc/stack.env ]] || { echo "Create /etc/evalsvc/stack.env first"; exit 2; }

dnf install -y docker cronie python3 awscli-2
systemctl enable --now docker crond amazon-ssm-agent
if ! docker compose version >/dev/null 2>&1; then
  version=v2.40.3
  asset=docker-compose-linux-x86_64
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  base="https://github.com/docker/compose/releases/download/$version"
  curl --fail --silent --show-error --location "$base/$asset" -o "$tmp/$asset"
  curl --fail --silent --show-error --location "$base/checksums.txt" -o "$tmp/checksums.txt"
  (cd "$tmp" && awk -v asset="$asset" '$2 == asset || $2 == "*" asset' checksums.txt | sha256sum --check --strict)
  install -D -m 0755 "$tmp/$asset" /usr/local/lib/docker/cli-plugins/docker-compose
fi

if [[ ! -f /swapfile ]]; then
  fallocate -l 2G /swapfile
  chmod 0600 /swapfile
  mkswap /swapfile
fi
swapon --show=NAME --noheadings | grep -qx /swapfile || swapon /swapfile
grep -q '^/swapfile ' /etc/fstab || printf '/swapfile none swap defaults 0 0\n' >> /etc/fstab

cat > /etc/cron.d/evalsvc-security <<'CRON'
25 3 * * * root /usr/bin/dnf -y upgrade --security --releasever=latest
CRON
if [[ ${ENABLE_CLOUDWATCH:-0} == 1 ]]; then
  dnf install -y amazon-cloudwatch-agent
  echo "Install a CloudWatch agent configuration before starting data collection."
fi

exec "$(dirname "$0")/deploy.sh" "${1:?provide initial image SHA}"
