#!/usr/bin/env bash
# Publish a docs build to the gh-pages branch of a git remote, which GitHub Pages serves:
#
#   scripts/push-docs.sh REMOTE BUILD DOCS_VERSION
#
# It checks out the branch, or starts it if the remote has none, lets publish_docs.py put the build
# into the site, and pushes one commit. It never force-pushes: main and a release can publish at
# the same time, so a failed push is retried on top of the branch's new tip.
set -euo pipefail

remote="$1"
build="$(cd "$2" && pwd)"
docs_version="$3"
branch="gh-pages"

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_commit="$(git -C "$repo" rev-parse --short HEAD)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

for attempt in 1 2 3; do
  site="$work/site-$attempt"
  git init --quiet --initial-branch="$branch" "$site"
  if git ls-remote --exit-code --heads "$remote" "$branch" >/dev/null; then
    git -C "$site" fetch --quiet --depth=1 "$remote" "$branch"
    git -C "$site" reset --quiet --hard FETCH_HEAD
  fi

  python3 "$repo/scripts/publish_docs.py" \
    --build="$build" --site="$site" --docs-version="$docs_version"

  git -C "$site" add --all
  if git -C "$site" rev-parse --quiet --verify HEAD >/dev/null \
    && git -C "$site" diff --cached --quiet; then
    echo "The $docs_version docs on $branch are already up to date."
    exit 0
  fi
  git -C "$site" commit --quiet --message="Publish the $docs_version docs from $source_commit"
  if git -C "$site" push --quiet "$remote" "HEAD:refs/heads/$branch"; then
    echo "Published the $docs_version docs to $branch."
    exit 0
  fi
  echo "The push to $branch failed (attempt $attempt); retrying on its tip." >&2
  sleep $((attempt * 5))
done
echo "Could not publish the $docs_version docs to $branch." >&2
exit 1
