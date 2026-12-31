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
    # The gateway only knows « maison »: another model or machine changes source_model, no app.
    # Open WebUI sends its tools with every message and ollama answers 400 when the template has no
    # « .Tools »: named here and not shown to the model, they are ignored.
    modelfile=$(mktemp)
    trap 'rm -f "$modelfile"' EXIT
    # On its own line: inside printf's arguments, a missing model would not stop the script.
    template=$(ollama show "$source_model" --template)
    printf 'FROM %s\nTEMPLATE """{{ if .Tools }}{{ end }}%s"""\n' "$source_model" "$template" >"$modelfile"
    ollama create maison -f "$modelfile" >/dev/null 2>&1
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
