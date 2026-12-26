# scan_secrets

Every Sunday, gitleaks looks for secrets written in clear in the Obsidian vault (`~/obsidian/perso/Perso`), which is
synced to kDrive. The report, without any value, is the note `_meta/Claude/Scan secrets coffre - rapport`.

The alert goes to the phone (ntfy topic `scripts`) and the desktop, only for what is new since the last scan, and when
the scan itself fails. A second secret of the same kind replacing one just removed from the same note is not seen as new.

The phone alert needs the homelab's `ntfy_scripts_token` (write-only on that topic) in
`~/.config/scan-secrets/ntfy-token`, mode 0600, not managed here: `~/ranger-cles.sh` puts it there. Without it the unit ends
failed (the desktop is told, the alert is retried at the next run) and the journal says why.

By hand: `systemctl --user start scan-secrets-coffre`, then `journalctl --user -u scan-secrets-coffre`.
Self-check: `scan-secrets-coffre --selftest`. The work vault (`pro`) is not scanned.
