#!/usr/bin/env bash
# Print the next semantic version from commit subjects since the last tag.
# Prefixes, with an optional scope, decide the bump:
#   BREAKING CHANGE, or type!:  -> major
#   feat:                       -> minor
#   fix:, refactor:, perf:      -> patch
# Other subjects do not bump. When nothing bumps, print nothing and exit 0.
set -euo pipefail

baseline="0.1.0"
prev_tag="$(git describe --tags --abbrev=0 --match '[0-9]*.[0-9]*.[0-9]*' 2>/dev/null || true)"
if [[ -n "$prev_tag" ]]; then
  prev_version="${prev_tag#v}"
  range="${prev_tag}..HEAD"
else
  prev_version="$baseline"
  range="HEAD"
fi

classify() {
  local subject="$1"
  local head
  if [[ "$subject" == *"BREAKING CHANGE"* ]]; then
    printf 'major'
    return
  fi
  case "$subject" in
    *:*) head="${subject%%:*}" ;;
    *) printf 'none'; return ;;
  esac
  local bang=0
  case "$head" in
    *!)
      bang=1
      head="${head%!}"
      ;;
  esac
  if [[ "$head" == *'('* ]]; then
    head="${head%%\(*}"
  fi
  if [[ $bang -eq 1 ]]; then
    printf 'major'
  elif [[ "$head" == "feat" ]]; then
    printf 'minor'
  elif [[ "$head" == "fix" || "$head" == "refactor" || "$head" == "perf" ]]; then
    printf 'patch'
  else
    printf 'none'
  fi
}

rank=0
while IFS= read -r subject; do
  if [[ -z "$subject" ]]; then
    continue
  fi
  case "$(classify "$subject")" in
    major) rank=3 ;;
    minor)
      if [[ $rank -lt 2 ]]; then
        rank=2
      fi
      ;;
    patch)
      if [[ $rank -lt 1 ]]; then
        rank=1
      fi
      ;;
  esac
done < <(git log --pretty=tformat:%s "$range")

if [[ $rank -eq 0 ]]; then
  exit 0
fi

version="${prev_version%%+*}"
version="${version%%-*}"
IFS='.' read -r major minor patch <<< "$version"
major="${major:-0}"
minor="${minor:-0}"
patch="${patch%%[^0-9]*}"
patch="${patch:-0}"

if [[ $rank -eq 3 ]]; then
  major=$((major + 1))
  minor=0
  patch=0
elif [[ $rank -eq 2 ]]; then
  minor=$((minor + 1))
  patch=0
else
  patch=$((patch + 1))
fi

printf '%s.%s.%s\n' "$major" "$minor" "$patch"
