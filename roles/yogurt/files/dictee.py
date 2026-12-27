#!/usr/bin/python3 -I
"""Dictée locale (raccourci Super+D) : un appui écoute, le suivant écrit le texte.

Yogurt ne dicte pas sous Linux, mais il embarque le moteur (parakeet.cpp) et le
modèle : ils sont copiés une fois, une mise à jour de Yogurt ne casse donc rien.
Le moteur ne tourne que pendant la dictée, l'enregistrement reste en mémoire vive
et est effacé une fois écrit. Le texte remplace le presse-papiers.

  dictee              écoute, ou écrit si l'écoute est en cours
  dictee fichier.wav  affiche le texte du fichier
"""
import fcntl
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HOME = Path.home()
YOGURT = HOME / ".local/bin/yogurt"
MODEL = "ggml-parakeet-tdt-0.6b-v3-q8_0.bin"
YOGURT_MODEL = HOME / ".config/Yogurt/models/asr" / MODEL
ENGINE = HOME / ".local/share/dictee"
WAV = Path(os.environ["XDG_RUNTIME_DIR"]) / "dictee.wav"
PORT = 8791


def notify(title, body=""):
    subprocess.run(["notify-send", "-a", "Dictée", "-i", "audio-input-microphone", "-e",
                    "-h", "string:x-canonical-private-synchronous:dictee", title, body], check=False)


def install():
    """Copie le moteur et le modèle de Yogurt ; le dossier n'apparaît que complet."""
    if ENGINE.is_dir():
        return
    if not YOGURT_MODEL.is_file():
        raise RuntimeError("modèle absent : ouvre Yogurt, il le télécharge au premier lancement")
    notify("Dictée", "Première utilisation : préparation du moteur…")
    ENGINE.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".dictee-", dir=ENGINE.parent))
    mount = subprocess.Popen([YOGURT, "--appimage-mount"], stdout=subprocess.PIPE, text=True)
    try:
        source = Path(mount.stdout.readline().strip()) / "resources/bin"
        for path in [source / "parakeet-server", *source.glob("lib*.so*")]:
            shutil.copy2(path, tmp)
        # btrfs : copie instantanée, sans place en plus.
        subprocess.run(["cp", "--reflink=auto", YOGURT_MODEL, tmp], check=True)
        tmp.rename(ENGINE)
    finally:
        mount.terminate()
        mount.wait()
        shutil.rmtree(tmp, ignore_errors=True)


def active(unit):
    return subprocess.run(["systemctl", "--user", "-q", "is-active", unit], check=False).returncode == 0


def run_unit(unit, max_seconds, command, *properties):
    if not active(unit):
        subprocess.run(["systemd-run", "--user", "-q", "--collect", f"--unit={unit}",
                        f"--property=RuntimeMaxSec={max_seconds}", *properties, *command], check=True)


def stop_unit(unit):
    subprocess.run(["systemctl", "--user", "-q", "stop", unit], check=False, stderr=subprocess.DEVNULL)


def start_engine():
    install()
    run_unit("dictee-moteur", 420, [ENGINE / "parakeet-server", "-m", ENGINE / MODEL, "--port", str(PORT)],
             f"--setenv=LD_LIBRARY_PATH={ENGINE}", "--property=MemoryMax=2G")


def transcribe(wav):
    for _ in range(150):
        try:
            socket.create_connection(("127.0.0.1", PORT), 1).close()
            break
        except OSError:
            time.sleep(0.2)
    else:
        raise RuntimeError("le moteur ne démarre pas : journalctl --user -u dictee-moteur")
    answer = subprocess.run(["curl", "-sSf", "-m", "120", f"http://127.0.0.1:{PORT}/inference", "-F", f"file=@{wav}"],
                            check=True, capture_output=True, text=True).stdout
    return json.loads(answer)["text"].strip()


def paste():
    """Maj+Inser sur un clavier virtuel : colle partout, terminal compris."""
    set_event, set_key, setup, create, destroy = 0x40045564, 0x40045565, 0x405C5503, 0x5501, 0x5502
    shift, insert = 42, 110
    with open("/dev/uinput", "wb", buffering=0) as device:
        fcntl.ioctl(device, set_event, 1)
        for key in (shift, insert):
            fcntl.ioctl(device, set_key, key)
        fcntl.ioctl(device, setup, struct.pack("HHHH80sI", 3, 1, 1, 1, b"dictee", 0))
        fcntl.ioctl(device, create)
        time.sleep(0.4)  # le temps que GNOME voie le clavier
        for key, down in ((shift, 1), (insert, 1), (insert, 0), (shift, 0)):
            device.write(struct.pack("llHHi", 0, 0, 1, key, down) + struct.pack("llHHi", 0, 0, 0, 0, 0))
            time.sleep(0.02)
        time.sleep(0.1)
        fcntl.ioctl(device, destroy)


def listen():
    try:
        start_engine()
        # 5 minutes au plus : un oubli n'enregistre pas toute la journée.
        run_unit("dictee-micro", 300, ["pw-record", "--rate", "16000", "--channels", "1", WAV])
        time.sleep(0.3)
        if not active("dictee-micro"):
            raise RuntimeError("le micro ne répond pas")
    except BaseException:
        stop_unit("dictee-moteur")
        WAV.unlink(missing_ok=True)
        raise
    notify("Je t'écoute", "Super+D pour écrire le texte")


def write():
    stop_unit("dictee-micro")
    try:
        start_engine()
        text = transcribe(WAV)
        # Le presse-papiers et la sélection : les terminaux collent la seconde.
        for option in ([], ["--primary"]) if text else ():
            subprocess.run(["wl-copy", *option], input=text, text=True, check=True)
        WAV.unlink()
    except BaseException as error:
        kept = WAV.replace(WAV.with_name("dictee-echec.wav"))
        raise RuntimeError(f"{error}. Rien n'est perdu : dictee {kept}") from error
    finally:
        stop_unit("dictee-moteur")
    if not text:
        notify("Rien entendu")
        return
    try:
        paste()
        notify("Dictée écrite")
    except OSError:
        notify("Texte prêt", "Ctrl+V pour le coller")


def toggle():
    # Un appui pendant la transcription ou l'installation ne fait rien.
    with open(WAV.with_suffix(".lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        # Un enregistrement oublié ne se colle pas des heures plus tard.
        if WAV.exists() and time.time() - WAV.stat().st_mtime > 600:
            WAV.unlink()
        if WAV.exists():
            write()
        else:
            listen()


def main():
    try:
        if len(sys.argv) > 1:
            start_engine()
            try:
                print(transcribe(sys.argv[1]))
            finally:
                stop_unit("dictee-moteur")
        else:
            toggle()
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        notify("Dictée en échec", str(error))
        sys.exit(f"dictee: {error}")


if __name__ == "__main__":
    main()
