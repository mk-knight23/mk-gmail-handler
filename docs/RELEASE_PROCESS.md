# Release Process — MK Gmail Handler

Synchronized versioning with **MK AutoApply** (the sibling product, separate repo).

## Rules

- Version source of truth: root `VERSION` file. The package reads it; it is
  mirrored to `pyproject.toml`, README, CLI `--version`, dashboard
  `/api/health`, the website footer, `CHANGELOG.md` and the GitHub release.
- Patch increment: **+0.0.1** per released, tested version:
  `1.0.0 → 1.0.1 → 1.0.2 → …`
- Never bump for a single commit — bump only when preparing a verified release.
- Coordinate release numbers with MK AutoApply through the owner, but never
  modify the AutoApply repository.
- If only one product changes, the other may take a documented maintenance
  release explicitly noted as "no functional changes". Never invent work to
  match numbers.
- Urgent security fixes ship without waiting for the sibling; document the
  exception and reconcile at the next shared release.
- Never rewrite history, never overwrite tags. If a version tag already exists,
  use an `aligned-` prefix and document it.

## Release checklist

1. Audit: run `pytest -q` (all green) and `bash scripts/security_check.sh`.
2. Optional: `./.venv/bin/python scripts/analysis/eval_classifier.py`.
3. Bump `VERSION`; mirror to `pyproject.toml`, README, website (`build_site.py`
   reads `__version__`), and `CHANGELOG.md` (new section, date).
4. Commit with a clear message; push `main`.
5. Tag: `git tag -a vX.Y.Z -m "MK Gmail Handler vX.Y.Z"` and push the tag.
6. Create the GitHub release:
   `gh release create vX.Y.Z --title "<title>" --notes-file <notes>`.
7. Record the **actual release timestamp** separately from the baseline
   timestamp in the release notes.
8. Rebuild + publish the report: `bash scripts/ops/publish_site.sh`.

## Baseline

`v1.0.0` — synchronized baseline `2026-12-15T12:51:02+05:30` (Asia/Kolkata),
paired with MK AutoApply v1.0.0.
