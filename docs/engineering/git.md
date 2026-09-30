# Git

## Changes

- Small, cohesive changes, one concern per change where practical.
- Docs updated in the same change as the behavior they describe.
- Branch per change once collaborators or PRs are involved; `main` stays green.

## Conventional commits

```text
<type>(<scope>): <summary in imperative mood>
```

Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`, `build`, `perf`.
Scopes (suggested): `psa`, `bsp`, `doe`, `dbt`, `infra`, `ci`, `docs`.

Example: `feat(psa): add idempotent CPI load into raw schema`

## Before declaring work complete

1. `git status`: no stray, generated, or local-data files.
2. `git diff`: read every line.
3. Remove debugging artifacts (prints, commented-out code, temp files).
4. Check ignored/generated files aren't staged (`.env`, `data/`, caches).
5. Confirm no secrets (see [security](security.md#secret-scanning)).

## Agents

Agents **never commit, tag, or rewrite history unless explicitly asked.** They push only after the
work is tested and verified and CI is green (see AGENTS.md, "Pushing"); never force-push.
They prepare the change and propose a commit message.
