# pc_backup

Copies once a day into `~/kDrive/80-Backups/pc-<hostname>/` what exists only on the workstation. kDrive syncs it, the
homelab mirrors kDrive on the NAS.

| Folder | Source | Left out |
|---|---|---|
| `documents` | `~/Documents`, except git repositories | games (`opengoal`, `jack`), files over 100 MB, `node_modules`, `.venv`, links |
| `digikam` | the digiKam databases (tags, faces), through SQLite's backup, safe while digiKam runs | thumbnails, digiKam rebuilds them |
| `steam_captures` | `~/Images/steam_captures` | |
| `opengoal` | the Jak and Daxter saves (`~/.config/OpenGOAL/*/saves`) | the other games, whose saves Steam keeps online |
| `claude-memory` | `~/.claude/projects/*/memory` | conversations |

Nothing is ever deleted from the copy: a file removed on the workstation stays there. A git repository with commits
never pushed is not covered. KeePass has its own role (`keepass_backup`).

A failure raises a desktop notification. Run it by hand: `systemctl --user start pc-backup`, then
`journalctl --user -u pc-backup`.

Restore: copy the files back. For digiKam, close it first, then put the three `.db` files back in `~/digikam`.
