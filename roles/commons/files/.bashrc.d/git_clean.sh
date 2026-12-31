#!/usr/bin/env bash

# Branches whose remote is gone: read from the tracking state, never from the commit subject.
git_branch_list() {
  git fetch -p
  LC_ALL=C git for-each-ref --format='%(upstream:track) %(refname:short)' refs/heads | sed -n 's/^\[gone\] //p'
}

git_branch_clean() {
  local b
  git_branch_list | while IFS= read -r b; do git branch -D "$b"; done
}
