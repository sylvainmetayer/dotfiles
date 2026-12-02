# yogurt

Installs [Yogurt](https://yogurt.so/) (AI meeting notes, AppImage) for the user: binary in `~/.local/bin/yogurt`,
desktop entry, and a one-time seed of `~/.config/Yogurt/settings.json`.

Yogurt updates itself in place, several times a day. So the role downloads `yogurt_url` only when the binary is
absent and never replaces an installed one; Renovate keeps the URL fresh for a new workstation. Settings are
seeded with `force: false` for the same reason: the app rewrites the file. To version a changed setting, copy it
into `yogurt_settings`. The autostart entry belongs to the app (`openAtLogin`), not to this role.

Meetings, models and the database (`~/.config/Yogurt`, tens of GB) are not managed.

See `defaults` folder for available variables and playbook linked in collection for usage.
