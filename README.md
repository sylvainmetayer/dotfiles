# dotfiles

🔧 🏠 Always WIP

[![https://www.shellcheck.net/](https://img.shields.io/badge/%F0%9F%9B%A1-ShellCheck-brightgreen.svg)](https://www.shellcheck.net/)
[![Ansible Lint](https://github.com/sylvainmetayer/dotfiles/actions/workflows/ansible-lint.yml/badge.svg)](https://github.com/sylvainmetayer/dotfiles/actions/workflows/ansible-lint.yml)
[![Lint](https://github.com/sylvainmetayer/dotfiles/actions/workflows/lint.yml/badge.svg)](https://github.com/sylvainmetayer/dotfiles/actions/workflows/lint.yml)

## Initial Setup

- `dnf install git`
- [Installer mise](https://mise.jdx.dev/getting-started.html)
- `git clone https://github.com/sylvainmetayer/dotfiles.git $HOME/dotfiles`
- `cd $HOME/dotfiles && mise trust && mise install`
- Optionnel, pour l'autocomplétion des commandes ansible :
  - `activate-global-python-argcomplete --dest ~/.bashrc.d/`
  - `chmod +x ~/.bashrc.d/python-argcomplete`

`mise` installe `uv` et Python, et active automatiquement le virtualenv `.venv` (dépendances déclarées dans `pyproject.toml`).

Les collections Galaxy s'installent avec :

```bash
mise run install
```

## Usage

### Playbooks

Les playbooks sont aplatis dans le dossier `playbook/` à la racine. Chaque machine possède un fichier `setup-<host>.yaml` correspondant à une entrée de `inventory.yml`.

| Machine | Fichier | Commande |
|---------|---------|----------|
| Dell (Fedora perso) | `playbook/setup-dell.yaml` | `ansible-playbook playbook/setup-dell.yaml -K` |
| Home (Fedora desktop) | `playbook/setup-home.yaml` | `ansible-playbook playbook/setup-home.yaml -K` (ou `mise run home`) |
| GOP (Laptop entreprise) | `playbook/setup-gop.yaml` | `ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault.txt ansible-playbook playbook/setup-gop.yaml -K` |

Chaque rôle est associé à un tag, ce qui permet de rejouer une partie seulement :

```bash
ansible-playbook playbook/setup-home.yaml -K --tags gnome
```

Variables non sensibles par machine : `host_vars/<host>.yaml`. Variables partagées : `group_vars/all.yaml`.

Pour récupérer la valeur `SSH_AUTH_SOCK` (utile pour KeepassXC) : `systemctl status --user ssh-agent` puis configurer KeepassXC avec ce socket.

### Lint

```bash
mise run lint      # ansible-lint
mise run lint-fix  # ansible-lint --fix
yamllint .
```

### Home (poste neuf ou réinstallé)

Deux choses ne se rejouent pas toutes seules sur le poste `home` :

1. **La clé age.** `host_vars/home.sops.yaml` est versionné, mais la clé privée qui l'ouvre ne l'est pas. La restaurer
   avant le premier passage (une des clés listées dans `.sops.yaml` : perso, pro ou secours) :

   ```bash
   install -d -m 700 ~/.config/sops/age
   install -m 600 /chemin/vers/keys.txt ~/.config/sops/age/keys.txt
   ```

   Sans elle, le playbook va au bout mais `keepass_backup` et `obsidian_config` sautent le déchiffrement et
   l'annoncent : seules les copies locales de KeePass sont en place (pas de restic), et les réglages de
   remotely-save ne sont pas déposés. Une fois la clé restaurée :

   ```bash
   ansible-playbook playbook/setup-home.yaml -K --tags keepass_backup,obsidian_config
   ```

2. **Le disque de données** (`data_disk_device` dans `host_vars/home.yaml`, détails dans `roles/data_disk/README.md`) :
   - disque vierge : le rôle refuse de le chiffrer et de le formater sans accord explicite, à donner une seule fois :

     ```bash
     ansible-playbook playbook/setup-home.yaml -K -e data_disk_format=true
     ```

   - disque déjà chiffré, système réinstallé : le fichier de clé (`/etc/cryptsetup-keys.d/data.key`) a disparu avec
     l'ancien système. Le rôle en génère un nouveau, que le disque ne connaît pas, et s'arrête à l'ouverture.
     L'ajouter avec la phrase de secours gardée dans KeePassXC, puis relancer :

     ```bash
     sudo cryptsetup luksAddKey /dev/disk/by-id/<disque> /etc/cryptsetup-keys.d/data.key
     ```

   - disque débranché : `--skip-tags data_disk`.

### GOP (vault / secrets)

Le playbook GOP ajoute le rôle `gop` contenant des tâches spécifiques. Certains fichiers sont chiffrés via Ansible Vault. Gestion des outils (ex plugins) désormais via `mise_global_plugins` dans `host_vars`.

Pré-requis :

1. Base de données `selfhosted.kdbx` disponible (sinon la télécharger depuis <https://r.sylvain.dev/passwords>).
2. Exécuter `./scripts/extract-secrets.sh DATABASE_LOCATION` pour extraire le mot de passe (stocké dans `~/.ansible_vault.txt`).

Fichiers sensibles :

```bash
FILE=$HOME/dotfiles/roles/gop/templates/aws_config.j2
FILE=$HOME/dotfiles/roles/gop/templates/ssh_hosts.j2
FILE=$HOME/dotfiles/host_vars/gop/vault.yml
```

Opérations Vault :

```bash
ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault.txt ansible-vault view $FILE
ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault.txt ansible-vault edit $FILE
ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault.txt ansible-vault encrypt $FILE
ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault.txt ansible-vault decrypt $FILE
```

Exécution :

```bash
ANSIBLE_VAULT_PASSWORD_FILE=~/.ansible_vault.txt ansible-playbook playbook/setup-gop.yaml -K
```
