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
- docs: generalized `docs/examples/sources.md` — all source types in one guide (ChatGPT
  export acquisition steps, markdown repos, Kubernetes/ArgoCD/Ansible infrastructure
  ingest) plus a walkthrough for adding new source adapters. Replaces the
  infrastructure-sources-only page.
- docs: removed Personal World POC milestone documentation (`personal-world-poc.md`,
  `knowledge-format-hardening.md`) and charter POC sections; charter now describes
  current source adapters and future directions.
- skills: added `.agents/skills/worldgen-add-source/` — procedure for extending Worldgen
  with a new source type (extractor contract, registration, fixtures, docs).