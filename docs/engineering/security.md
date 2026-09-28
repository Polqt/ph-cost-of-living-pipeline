# Security

**Never commit credentials.** No exceptions for "local only" passwords.

## Configuration and secrets

- All configuration that varies by environment or is secret comes from **environment variables**, read through `pydantic-settings` (see [python](python.md)).
- `.env` is for local development only and is git-ignored (already in `.gitignore`).
- `.env.example` is committed and lists every variable with a placeholder value and a comment. Add it when the first variable exists (M1). Not before.
- Code never has default values for secrets. Missing secret = fail at startup with the variable name.

## Database

- Local Docker Postgres credentials come from `.env`, never from `docker-compose.yml` literals.
- Least privilege once roles exist: the ingestion role writes only `raw` (and run metadata); the dbt role reads `raw` and owns downstream schemas; the BI role is read-only on marts. This is introduced when there is more than one consumer (by M5 at the latest).

## Cloud (M6)

- No long-lived access keys in CI. Prefer GitHub Actions OIDC → IAM role.
- IAM scoped to specific buckets/prefixes and warehouse roles.
- Snowflake: key-pair auth or OIDC, never a personal password.

## Dependency hygiene

- `uv.lock` committed; upgrades are deliberate commits.
- Enable Dependabot (or Renovate) for security updates once the repo is on GitHub.
- Consider `pip-audit` in CI (cheap), decided in M1.

## Secret scanning

- Enable GitHub secret scanning and push protection on the repository.
- Optionally a local pre-commit hook (e.g. gitleaks). Decide in M1. It must not be required for CI to pass.
- Review `git diff` for secrets before every commit (see [git](git.md)).

If a secret is committed: **rotate it first**, then remove it from history. Removal alone is not enough.
