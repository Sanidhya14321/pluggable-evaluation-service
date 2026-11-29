# EC2 target stack

The [AWS console checklist](AWS_SETUP.md) covers the instance, IAM, Systems Manager, DNS, and budgets. Use Amazon Linux 2023 x86_64 on `c7i-flex.large` or `m7i-flex.large`, 30 GiB gp3, and an inbound web-only security group. The stack defines six target services using five GHCR packages. Both Echo services share one image. The bridge provides outbound access for LLMs, Neon and certificate issuance. Only Caddy publishes ports.

The production workflow supplies the four deployment files from the same Git SHA it built. On the first deployment it calls `bootstrap.sh <sha>` through SSM. For a manual deployment, put `bootstrap.sh`, `deploy.sh`, `docker-compose.yml`, and `Caddyfile` from the desired commit in one directory on the VM, then run:

```sh
sudo bash ./bootstrap.sh FULL_GIT_SHA
```

Pass `ENABLE_CLOUDWATCH=1` to install the optional agent and configure it for the log groups or metrics you want. The bootstrap installs Docker, enables a security-update job, and activates 2 GiB swap. Later deploys stage the Compose configuration under `/opt/evalsvc/releases/<sha>`, pull pinned images and wait for Docker health and HTTPS routing. A failed rollout restores the prior images and Compose configuration and returns an error to CI. Caddy retains certificates across deployments. Access logs omit credential headers and request URIs.

Use `sudo docker compose -p evalsvc --env-file /etc/evalsvc/stack.env --env-file /opt/evalsvc/active/images.env -f /opt/evalsvc/active/docker-compose.yml ps` in a Session Manager shell to inspect runtime health. Verify the EC2 security group's effective ingress and test the instance's HTTPS endpoints from another network before publishing demo URLs.

For publicly readable GHCR packages, set `GHCR_PUBLIC=1` in `/etc/evalsvc/stack.env`.
Private registries use the configured GitHub username and SSM read token.
