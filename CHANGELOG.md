# Changelog

## Unreleased

- feat: world scaffolding convention — `worldgen init` now scaffolds `rebuild.sh` and a
  convention `.gitignore` that tracks `sources/raw/` (the ingest input) while ignoring the
  regenerable corpus. `rebuild.sh` wipes the corpus, source manifests, and ingest log, then
  re-ingests every tracked raw source deterministically, rebuilds the index, and validates.
  A `--refresh` hook is provided for worlds with live exports.