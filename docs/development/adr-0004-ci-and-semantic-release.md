# ADR 0004: CI Pipeline and Git-Tag Semantic Versions

## Status

Accepted.

## Context

Worldgen can be installed and built with uv, but the repository has no GitHub Actions pipeline and the package version is a static `0.1.0` string. SecretZero already uses uv in CI, conventional-commit version bumps, and git tags as the version source. Worldgen should follow that release shape without taking on SecretZero's docs, schema, or end-to-end jobs.

## Decision

- Run unit tests, ruff lint and format checks, pip-audit, bandit, and `uv build` on pushes and pull requests.
- Derive the package version from git tags with hatch-vcs. A tag builds as that version. Later commits build as the next development version. The fallback is `0.1.0` when git metadata is unavailable.
- On pushes to `main`, create an annotated semver tag from commit subjects since the previous tag:
  - `feat!:`, `fix!:`, and `BREAKING CHANGE` increment the major version.
  - `feat:` and `feat(scope):` increment the minor version.
  - `fix:`, `refactor:`, and `perf:`, with an optional scope, increment the patch version.
  - Any other subject does not create a release. The highest bump in the range wins.
- On that tag, build the sdist and wheel with `uv build`, publish to TestPyPI and then PyPI, and attach the distributions to the GitHub release.
- Use a personal access token (`PAT_TOKEN`) for the tag push so the tag can start the publish workflow. The default `GITHUB_TOKEN` remains the fallback for creating the tag itself.

## Consequences

### Positive

- The same checks can run locally with `task ci`.
- Released artifacts carry the git tag as their version.
- Release intent stays visible in the commit subject.

### Tradeoffs

- PyPI publish stays red until the `testpypi` and `production` environments trust this repository.
- Subjects that do not use a release prefix do not ship, even when they contain code changes.
- The generated `src/worldgen/_version.py` is local build output and is not committed.
