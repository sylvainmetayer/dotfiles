#!/usr/bin/env bash

# Keep a long history, and add to the file instead of replacing it when several terminals close.
HISTSIZE=100000
HISTFILESIZE=200000
HISTCONTROL=ignoreboth # a command typed after a space is not kept
shopt -s histappend

# Ctrl+R: search the history as you type
if [[ $- == *i* ]] && command -v fzf >/dev/null; then
  eval "$(fzf --bash)"
fi

alias gp='git pull'
alias mr='mise run'
alias me='mise exec --'

# va <folder>: go there (zoxide), pull, open Claude
va() {
  z "$@" || return
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git pull --ff-only || echo "git pull refusé : je continue sans."
  fi
  claude
}
