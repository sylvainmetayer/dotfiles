# yogurt

Installs [Yogurt](https://yogurt.so/) (AI meeting notes, AppImage) for the user: binary in `~/.local/bin/yogurt`,
desktop entry, and a one-time seed of `~/.config/Yogurt/settings.json`.

Yogurt updates itself in place, several times a day. So the role downloads `yogurt_url` only when the binary is
absent and never replaces an installed one; Renovate keeps the URL fresh for a new workstation. Settings are
seeded with `force: false` for the same reason: the app rewrites the file. To version a changed setting, copy it
into `yogurt_settings`. The autostart entry belongs to the app (`openAtLogin`), not to this role.

Meetings, models and the database (`~/.config/Yogurt`, tens of GB) are not managed.

## Dictation

Yogurt does not dictate on Linux. `~/.local/bin/dictee`, bound to Super+D (`yogurt_dictation_shortcut`), does it with
Yogurt's own engine and French-capable model (Parakeet v3), entirely on the workstation: press, speak, press again,
the text is pasted where the cursor is. It replaces the clipboard, and stops listening
after 5 minutes; a recording forgotten for 10 more is dropped. If something fails, the recording is kept in memory until
logout and the notification says how to read it.

The first press copies the engine and the model to `~/.local/share/dictee` (instant and free on btrfs), so a Yogurt
update cannot break it; delete that folder to take a newer engine. Nothing runs between two dictations. During one,
the engine takes about 1 GB of graphics memory: a running game or Ollama model leaves less room.

Writing to `/dev/uinput` (the simulated Shift+Insert) needs the access Steam's or xremap's udev rule gives; without
it the text only waits in the clipboard. `dictee file.wav` prints the text of a recording.

See `defaults` folder for available variables and playbook linked in collection for usage.
