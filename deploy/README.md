# Deployment

```mermaid
flowchart LR
  Browser --> Vercel["Vercel Next.js and GitHub sign-in"]
  Vercel --> Render["Render evalcore API"]
  Vercel --> Caddy["Caddy on Amazon EC2"]
  Render --> Caddy
  Render --> CoreDB["Neon: evalcore schema"]
  Caddy --> Targets["RAG, Chat, ML, Assistant, Echo OK, Echo Fail"]
  Targets --> AssistantDB["Neon: assistant schema"]
  GitHub["GitHub Actions"] --> GHCR["SHA-tagged GHCR images"]
  GHCR --> Targets
  GitHub -->|OIDC and SSM| Caddy
```

## First deployment

1. Follow the [Neon instructions](neon/README.md) for the schema roles and first migration. Follow the [AWS checklist](ec2/AWS_SETUP.md) to set cost alerts, provision the VM, establish DNS, and configure SSM. Disable or migrate any previous Render services only after checking whether they hold data you still need.
2. In Render create a free Docker web service from the GitHub repo using the [Blueprint](../render.yaml). Set the pooled evalcore DB URL, LLM settings and the authentication keys. `EVAL_TARGET_ALLOWLIST` is the six comma-separated HTTPS origins with no paths. `CORS_ORIGINS` is the Vercel production origin, with no trailing slash. Note the Render service URL and service-specific Deploy Hook. The configured free service uses CI to migrate before requesting the exact commit from Render.
3. In Vercel import this repository, set the root directory to `web`, use Next.js, and use `main` as the production branch. Expose Vercel's system environment variables for the deployment SHA check.
4. In **GitHub → Settings → Developer settings → OAuth Apps**, register an OAuth app with the Vercel HTTPS homepage and callback URL `https://YOUR_VERCEL_HOST/api/auth/callback/github`. Set the Vercel production values below. Use the reviewer’s GitHub login in Render’s `EVAL_REVIEWERS` list.
5. In **GitHub → Repository Settings → Secrets and variables → Actions**, set the following values. Create the Runner key in Neon as described below. Set `ENABLE_PRODUCTION=true` after the two integrations, VM and DNS are ready. Run **Deploy targets and core** on main with **publish_only** unchecked to bootstrap. GitHub Actions auto-deploys later CI-passing commits, and GitHub integration builds the frontend.
6. Run `bash scripts/warmup.sh <sha>` about five minutes before the demo. Run `bash scripts/smoke_live.sh <sha>` with the service URLs and secrets in your process environment. Open both report links while signed in, then click a check and a case to verify the evidence. Sign in to the playground and send a test message. Record the live URLs and results in the project README and compliance table.

## Managed configuration

| Store | Setting | Value |
|---|---|---|
| Vercel | `EVALCORE_URL` | Render HTTPS origin |
| Vercel | `AUTH_URL` | Vercel production HTTPS origin |
| Vercel | `AUTH_SECRET`, `AUTH_GITHUB_ID`, `AUTH_GITHUB_SECRET` | Random session secret and OAuth app credentials |
| Render | `EVAL_ADMINS`, `EVAL_REVIEWERS`, `EVAL_RUNNERS` | Comma-separated GitHub logins for mutating operations |
| Render | `EVAL_PUBLIC_READ` | `1` (in `render.yaml`): reports readable without sign-in; writes still need a role |
| Render and Vercel | `EVAL_BFF_SECRET` | Shared random server-side credential for exchanging OAuth identity |
| Render | `EVAL_JWT_SECRET` | Distinct random JWT signing secret |
| Render and Vercel | `SERVICE_KEY` | Value of AWS SSM `/evalsvc/INTERNAL_SERVICE_KEY` |
| Vercel | `ASSISTANT_URL` | Assistant HTTPS origin |
| GitHub variables | `ENABLE_PRODUCTION`, `AWS_REGION`, `AWS_DEPLOY_ROLE_ARN`, `AWS_INSTANCE_ID` | Deployment enablement and EC2 routing |
| GitHub variables | `API_URL`, `FRONTEND_URL`, `TARGET_DOMAIN` | Hosted service addresses |
| GitHub secrets | `NEON_MIGRATION_DATABASE_URL`, `RENDER_DEPLOY_HOOK`, `EVAL_RUNNER_API_KEY` | Neon migrator URL, Render service-specific deploy hook, and runner key |

The smoke run requires `API_URL`, `FRONTEND_URL`, `TARGET_DOMAIN`, `EVAL_RUNNER_API_KEY`, and `INTERNAL_SERVICE_KEY`. Treat the report URLs and Auth.js callback URL as distinct from the server credentials. Verify the port policy with the effective EC2 security group and an external, authorized inventory check. The CI certification job records a link to the persisted report and keeps the CLI exit status.

Run the smoke suite before starting a full certification, or after it finishes. Evalcore serializes evaluations within one API process, so a smoke request can time out while a long release evaluation holds the run lock.

Create the CI runner key once after the migration. Use the Neon migrator URL in your
process environment with `EVAL_ENV=prod evalcore keys create --name github-actions --role runner`.
Save the one-time output as the GitHub Actions secret `EVAL_RUNNER_API_KEY`.

## Container artifacts

The images pin the Hugging Face BGE ONNX revision at build time. The RAG image packages the vectors and BM25 index. The Chat image packages scope documents and precomputed intent centroids. The ML Dockerfile verifies each model metadata checksum before copying the artifacts into the runtime image.

Optional annotations for GHCR builds are repository variables `HF_CORPUS_REPO` plus `HF_CORPUS_REVISION`, `HF_MODEL_REPO` plus `HF_MODEL_REVISION`, and `HF_ADULT_REPO` plus `HF_ADULT_REVISION`. Use full Hugging Face commits. A corpus repository supplies `manifest.json` with a `files` map of Markdown basenames to SHA-256 hashes. A model repository supplies `gbm/` and `logreg/` each with `metadata.json` and `model.joblib`; use only artifacts you created and verified. An Adult mirror preserves the three original Adult filenames, bytes, and UCI attribution. Set GitHub secret `HF_TOKEN` for private repos. The default builds use the committed synthetic policy corpus and the hash-pinned UCI files for the local ML training build. The real-world GitLab corpus is excluded from redistributed images.
