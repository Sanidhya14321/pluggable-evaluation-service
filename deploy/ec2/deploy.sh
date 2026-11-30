#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $EUID == 0 ]] || { echo "Run as root"; exit 2; }
sha="${1:-}"
[[ $sha =~ ^[a-f0-9]{40}$ ]] || { echo "Expected a full Git SHA"; exit 2; }

install -d -m 0700 /etc/evalsvc /opt/evalsvc/releases
exec 9>/opt/evalsvc/.deploy.lock
flock -n 9 || { echo "Another deployment is active"; exit 2; }

stack=/etc/evalsvc/stack.env
owner="$(awk -F= '$1=="IMAGE_OWNER" {print $2}' "$stack")"
login="$(awk -F= '$1=="GHCR_USER" {print $2}' "$stack")"
domain="$(awk -F= '$1=="DOMAIN" {print $2}' "$stack")"
[[ $owner =~ ^[a-z0-9][a-z0-9-]*$ ]]
public_images="$(awk -F= '$1=="GHCR_PUBLIC" {print $2}' "$stack")"
if [[ $public_images != 1 ]]; then
  [[ $login =~ ^[a-zA-Z0-9][a-zA-Z0-9-]*$ ]]
fi
[[ $domain =~ ^[a-z0-9][a-z0-9.-]+[a-z0-9]$ ]]
region="$(awk -F= '$1=="AWS_REGION" {print $2}' "$stack")"
[[ $region =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]]
export AWS_DEFAULT_REGION="$region"

parameter() {
  aws ssm get-parameter --name "/evalsvc/$1" --with-decryption --query Parameter.Value --output text
}
write_env() {
  local file="$1" tmp value key name
  shift
  tmp="$(mktemp "/etc/evalsvc/.$file.XXXXXX")"
  for key in "$@"; do
    name="${key#*:}"
    key="${key%%:*}"
    value="$(parameter "$key")" || { rm -f "$tmp"; return 1; }
    [[ -n $value && $value != *$'\n'* && $value != *$'\r'* ]] || {
      rm -f "$tmp"; echo "Invalid value for $key"; return 1;
    }
    printf '%s=%s\n' "$name" "$value" >> "$tmp"
  done
  mv "$tmp" "/etc/evalsvc/$file"
}
write_env internal.env INTERNAL_SERVICE_KEY:SERVICE_KEY
write_env assistant.env DATABASE_URL
write_env llm.env LLM_API_KEY LLM_BASE_URL LLM_MODEL LLM_DAILY_TOKEN_BUDGET
printf 'LLM_SEED=\n' >> /etc/evalsvc/llm.env
reasoning_effort="$(awk -F= '$1=="LLM_REASONING_EFFORT" {print $2}' "$stack")"
if [[ -n $reasoning_effort ]]; then
  [[ $reasoning_effort =~ ^(minimal|low|medium|high)$ ]]
  printf 'LLM_REASONING_EFFORT=%s\n' "$reasoning_effort" >> /etc/evalsvc/llm.env
fi

export DOCKER_CONFIG
DOCKER_CONFIG="$(mktemp -d)"
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
if [[ $public_images != 1 ]]; then
  parameter GHCR_READ_TOKEN | docker login ghcr.io --username "$login" --password-stdin
fi

root=/opt/evalsvc
release="$root/releases/$sha"
source="$(cd "$(dirname "$0")" && pwd)"
active="$(readlink "$root/active" || true)"
if [[ "$source" != "$release" ]]; then
  mkdir -p "$release"
  install -m 0600 "$source/docker-compose.yml" "$source/Caddyfile" "$release/"
fi
printf 'IMAGE_SHA=%s\n' "$sha" > "$release/images.env"
compose() {
  local dir="$1"
  shift
  docker compose --project-name evalsvc --env-file "$stack" --env-file "$dir/images.env" \
    -f "$dir/docker-compose.yml" "$@"
}

check_public_routes() {
  local host
  for host in rag chat ml assistant echo-ok echo-fail; do
    curl --fail --silent --show-error --retry 10 --retry-all-errors --retry-delay 4 \
      --max-time 8 --resolve "$host.$domain:443:127.0.0.1" "https://$host.$domain/health" |
      python3 -c 'import json,sys; assert json.load(sys.stdin)["git_sha"] == sys.argv[1]' "$sha" ||
      return 1
  done
}

compose "$release" pull
if compose "$release" up -d --wait --wait-timeout 180 && check_public_routes; then
  ln -sfn "$release" "$root/active.next"
  mv -Tf "$root/active.next" "$root/active"
  echo "Deployed $sha"
else
  echo "Deployment failed for $sha" >&2
  if [[ -n $active ]]; then
    compose "$active" up -d --wait --wait-timeout 180
    echo "Rolled back to ${active##*/}" >&2
  else
    compose "$release" down
  fi
  exit 1
fi
