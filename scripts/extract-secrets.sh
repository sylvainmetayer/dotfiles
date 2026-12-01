#!/usr/bin/env bash
set -euo pipefail

usage() {
    echo "Usage : $0 database.kdbx"
    echo "Require: keepassxc-cli"
}

if [[ "$#" -ne 1 ]]; then
    usage
    exit 1
fi

target=~/.ansible_vault.txt

# The vault password must not be readable by other accounts (Fedora umask: 0022, file in 0644).
umask 077
# An existing file may still be in 0644 (written before this umask), and stays in place if the extraction fails.
[[ ! -e "$target" ]] || chmod 600 "$target"

# Written next to the target, then renamed: a wrong passphrase or a missing entry
# leaves the current password file as it was, instead of an empty one.
tmp=$(mktemp "${target}.XXXXXX")
trap 'rm -f "$tmp"' EXIT

keepassxc-cli show -a password -s "$1" /dotfiles/work_vault_password > "$tmp"

if [[ ! -s "$tmp" ]]; then
    echo "keepassxc-cli returned an empty password, ${target} left untouched" >&2
    exit 1
fi

mv -f "$tmp" "$target"
