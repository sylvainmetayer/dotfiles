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

It also installs `anonymise` (`files/anonymise.py`, Python standard library only) in `ollama_bin_folder`: regexes
mask the fixed formats (phone, mail, IBAN…), then `gemma3:4b-it-qat` lists names, addresses, organisations and
identifiers, which the script replaces with labels. Anonymised text on stdout, correspondence table on stderr; it
does not start the service. `anonymise --selftest` runs without Ollama.

```bash
anonymise document.txt > anonyme.txt 2> table.json
```

Models (`~/.ollama`) are not managed: `ollama pull <model>` once the service runs.

See `defaults` folder for available variables and playbook linked in collection for usage.
