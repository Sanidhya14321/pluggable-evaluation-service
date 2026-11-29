# Neon setup

Create one Neon project in AWS US West (Oregon), near Render and EC2. A fresh deployment starts with empty run and session history. The migration imports reviewed test sets from Git.

In **Roles**, create `evalcore_migrator`, `evalcore_app`, and `assistant_app`. Use SQL Editor as the project owner to set up these roles and namespaces. Neon console-created roles may inherit `neon_superuser`. Revoke that group before using these roles as production credentials. If the project owner uses another admin process, create the login roles through it and omit only the group revocation when membership does not exist.

```sql
REVOKE neon_superuser FROM evalcore_migrator, evalcore_app, assistant_app;
GRANT evalcore_migrator, assistant_app TO CURRENT_USER;
CREATE SCHEMA IF NOT EXISTS evalcore AUTHORIZATION evalcore_migrator;
CREATE SCHEMA IF NOT EXISTS assistant AUTHORIZATION assistant_app;
GRANT USAGE ON SCHEMA evalcore TO evalcore_app;

SET ROLE evalcore_migrator;
ALTER DEFAULT PRIVILEGES IN SCHEMA evalcore
  GRANT SELECT, INSERT, UPDATE ON TABLES TO evalcore_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA evalcore
  GRANT USAGE, SELECT ON SEQUENCES TO evalcore_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA evalcore TO evalcore_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA evalcore TO evalcore_app;
RESET ROLE;
```

Use the **Connect** dialog with the corresponding role and database. Retain `sslmode=require` or stronger TLS verification. Use the pooled URL for the Render `DATABASE_URL` (role `evalcore_app`) and AWS SSM `/evalsvc/DATABASE_URL` (role `assistant_app`). Save the direct `evalcore_migrator` URL in GitHub as `NEON_MIGRATION_DATABASE_URL`.

Run the initial migration from the repo root with the migrator URL in the current process environment. GitHub Actions repeats this before triggering Render.

```sh
python -m pip install '.[postgres]'
python -m deploy.neon.migrate
```

The command checks the published files before seeding, inserts the schema version under a PostgreSQL advisory lock, and rolls back the entire seed transaction on checksum conflict. The API checks the schema version at startup. Assistant workers use the assistant schema and serialize first-start table creation with a separate advisory lock. Add a new numbered migration for future schema changes.

For smoke verification in Neon SQL Editor, use the run IDs printed by `scripts/smoke_live.sh`.

```sql
SELECT id, certified, target_version FROM evalcore.run ORDER BY started_at DESC LIMIT 10;
SELECT action, subject, occurred_at FROM evalcore.auditevent ORDER BY occurred_at DESC LIMIT 10;
SELECT count(*) FROM assistant.assistant_traces;
```
