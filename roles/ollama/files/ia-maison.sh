#!/usr/bin/env bash
# Switch of the home AI: Ollama on this PC, reached through the Pangolin AI gateway under the name « maison »
set -euo pipefail

source_model="gemma3:4b-it-qat"

case "${1:-etat}" in
  on)
    systemctl --user start ollama
    for _ in $(seq 20); do
      ollama list >/dev/null 2>&1 && break
      sleep 0.5
    done
    # The gateway only knows « maison »: another model or machine changes this line, no app
    ollama cp "$source_model" maison >/dev/null
    echo "IA maison allumée. Elle s'arrête toute seule dans 4 h, ou avec : ia-maison off"
    ;;
  off)
    systemctl --user stop ollama
    echo "IA maison éteinte."
    ;;
  etat)
    if systemctl --user is-active --quiet ollama; then
      echo "IA maison allumée."
      ollama ps
    else
      echo "IA maison éteinte."
    fi
    ;;
  *)
    echo "usage : ia-maison on|off|etat" >&2
    exit 2
    ;;
esac
