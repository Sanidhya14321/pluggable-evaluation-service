#!/usr/bin/env bash
set -euo pipefail
[[ ${DEPLOY_SHA:?} =~ ^[a-f0-9]{40}$ ]]
[[ ${INSTANCE_ID:?} =~ ^i-[a-f0-9]+$ ]]
[[ ${GITHUB_REPOSITORY:?} =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]
base="https://raw.githubusercontent.com/$GITHUB_REPOSITORY/$DEPLOY_SHA/deploy/ec2"
script="$(cat <<EOF
set -eu
umask 077
tmp=\$(mktemp -d)
trap 'rm -rf "\$tmp"' EXIT
for file in bootstrap.sh deploy.sh docker-compose.yml Caddyfile; do
  curl -fsSL --max-time 30 "$base/\$file" -o "\$tmp/\$file"
done
chmod 0700 "\$tmp/"*.sh
if [ -e /opt/evalsvc/active ]; then
  "\$tmp/deploy.sh" "$DEPLOY_SHA"
else
  "\$tmp/bootstrap.sh" "$DEPLOY_SHA"
fi
EOF
)"
params="$(jq -nc --arg commands "$script" '{commands:[$commands],executionTimeout:["1200"]}')"
id="$(aws ssm send-command --instance-ids "$INSTANCE_ID" --document-name AWS-RunShellScript \
  --parameters "$params" --query Command.CommandId --output text)"
for ((attempt=0; attempt<125; attempt++)); do
  status="$(aws ssm get-command-invocation --command-id "$id" --instance-id "$INSTANCE_ID" \
    --query Status --output text 2>/dev/null || true)"
  case "$status" in
    Success) echo "SSM deployed $DEPLOY_SHA"; exit 0 ;;
    Cancelled|Failed|TimedOut|Cancelling) echo "SSM command $id ended: $status" >&2; exit 1 ;;
  esac
  sleep 10
done
echo "SSM command $id did not finish in time" >&2
exit 1
