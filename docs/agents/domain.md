# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`docs/project/glossary.md`**: the project's ubiquitous language (this repo's equivalent of `CONTEXT.md`).
- **`docs/decisions/`**: ADRs that touch the area you're about to work in.

Single-context repo. There is no `CONTEXT-MAP.md`.

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in the glossary. Don't drift to synonyms the glossary lists under "Avoid".

If the concept you need isn't in the glossary yet, that's a signal. Either you're inventing language the project doesn't use (reconsider), or there's a real gap (add it to the glossary).

## Flag ADR conflicts

If your output contradicts an existing ADR, say so explicitly rather than silently overriding it:

> _Contradicts ADR-003 (revision strategy), but worth reopening because…_

New ADRs follow `docs/decisions/README.md` (numbered `NNN-title.md`), not `docs/adr/`.
