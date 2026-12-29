# ollama

Installs a systemd user service for [Ollama](https://ollama.com/), listening on `ollama_host` (loopback only, the
API has no authentication). The binary is not installed here: it comes from mise (`github:ollama/ollama` in
`mise_global_plugins`), and the unit calls its shim.

The service is neither enabled nor started, and the unit has no `[Install]` section: nothing runs, and no VRAM is
held, until it is asked for.

```bash
systemctl --user start ollama   # before any ollama call
systemctl --user stop ollama    # when done
```

Its memory is capped (`ollama_memory_max`, no swap) and the runner's prompt caches are off: without that, it took
5.6 GB and was killed by the kernel. Over the cap, only ollama dies and `anonymise` fails without writing anything.

`ollama_runtime_max` stops a service left on.

`ia-maison on|off|etat` (`files/ia-maison.sh`) is the switch of the home AI: it starts or stops that same service and
gives the model the name `maison`, the only one the Pangolin AI gateway knows (homelab,
`docs/runbooks/passerelle-ia.md`). Nothing private goes through it: the gateway keeps the questions 90 days.

It also installs `anonymise` (`files/anonymise.py`, Python standard library only) in `ollama_bin_folder`: regexes
mask the fixed formats (phone, mail, IBAN…), then `gemma3:4b-it-qat` lists names, addresses, organisations and
identifiers, which the script replaces with labels. Anonymised text on stdout, correspondence table on stderr; it
does not start the service. `anonymise --selftest` runs without Ollama.

```bash
anonymise document.txt > anonyme.txt 2> table.json
anonymise contrat.pdf > anonyme.txt 2> table.json   # PDF avec texte : lu par pdftotext (poppler-utils, installé par le rôle)
```

PDF and long documents:

- A PDF is recognised by its content (`%PDF-`), not its extension. Only the text goes out: metadata, comments, form
  fields and attachments are never written. A form, an attachment or a large image (its text is not read) is reported
  under `_avertissements` in the table (stderr), which stays valid JSON. The text then starts with a line saying so. Known limit: a full
  name printed letter by letter with single spaces (« D U P O N T J E A N ») is glued together and may stay.
- A PDF with a page without text (scan, even one page among others) fails with the page numbers and produces nothing.
  No OCR: it needs `tesseract` and `tesseract-langpack-fra`, not installed by the role (a scan is read by eye, or OCR'd
  by hand before).
- The text is cut in chunks of about 6000 characters overlapping by 600, the model lists each chunk, the lists are
  merged and the replacements run on the whole document with the same labels. A chunk whose answer is cut
  (`done_reason` other than `stop`: the model loops on long tables), unreadable, or near the 16384-token window is
  cut in chunks of 1800, then in halves, and asked again; still so under 500 characters, the whole run fails, with nothing on stdout.
- Layout artefacts (ligatures, non-breaking spaces, soft hyphens, line-end hyphenation, spaced letters, an IBAN or a
  name on two lines) are normalised before the regexes and the model; a value is replaced under its variants of case,
  accents, spaces and line breaks.

Models (`~/.ollama`) are not managed: `ollama pull <model>` once the service runs.

See `defaults` folder for available variables and playbook linked in collection for usage.

`tests/bench.py` builds fake contracts (LibreOffice), runs `anonymise` on them and counts the seeded values left in the
output (`python3 roles/ollama/tests/bench.py WORKDIR 3 long12`, Ollama started by hand, one document at a time).
