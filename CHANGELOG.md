# Changelog

## Unreleased

- feat: world scaffolding convention — `worldgen init` now scaffolds `rebuild.sh` and a
  convention `.gitignore` that tracks `sources/raw/` (the ingest input) while ignoring the
  regenerable corpus. `rebuild.sh` wipes the corpus, source manifests, and ingest log, then
  re-ingests every tracked raw source deterministically, rebuilds the index, and validates.
  A `--refresh` hook is provided for worlds with live exports.
- docs: rewritten README as a purpose/scope pitch with fast install directions; added
  MkDocs documentation site (`mkdocs.yml`, `docs/index.md`) deployed to GitHub Pages via
  a new `pages.yaml` workflow (build on push to main, deploy via the github-pages
  environment).