# gnome

GNOME settings through `community.general.dconf`. That module needs `psutil` on the interpreter running the
modules, so the role installs `python3-psutil` itself (`gnome_packages`) instead of relying on a host's package list.

See `defaults` folder for available variables and playbook linked in collection for usage.
