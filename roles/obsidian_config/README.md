# obsidian_config

Seeds the stable `.obsidian` settings of a vault (app, daily notes, templates, community plugins) and the
remotely-save settings, always with `force: false`: an existing file is never overwritten.

Connection details of remotely-save (WebDAV address, user, remote folder) come from a sops-encrypted vars
file, `host_vars/<host>.sops.yaml`, decrypted with any of the post-quantum age keys listed in `.sops.yaml` (perso, pro, secours; `sops host_vars/home.sops.yaml` to edit).
The password is never managed: it stays empty in the seed and is typed once in Obsidian, which then re-saves
the file obfuscated. The plugin itself is installed from Obsidian, not by this role.

The command line interface (Settings → General → Advanced) is enabled by merging `"cli": true` into
`~/.config/obsidian/obsidian.json`, the app-wide file Obsidian writes itself (vault list): nothing else in it is
touched. It is skipped until Obsidian has created the file (first launch) and while Obsidian runs, since it saves
that file from memory; rerun with Obsidian closed. The `obsidian` command is the link `generic_app` makes to the
AppImage, which acts as the CLI client of the running app. Enabling from the settings instead installs a faster
native client at the same path, which the next `generic_app` run replaces with the link.

See `defaults` folder for available variables and playbook linked in collection for usage.
