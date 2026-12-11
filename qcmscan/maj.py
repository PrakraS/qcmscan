"""Vérification et installation des mises à jour via les Releases GitHub.

Aucune donnée n'est envoyée : simple lecture publique de la dernière
release. Silencieux en cas d'absence de réseau ou d'erreur.

L'installateur téléchargé n'est exécuté que si son empreinte SHA-256
correspond à celle publiée à côté de lui dans la release
(QCMScan-Setup.exe.sha256, calculée par le robot de publication) : un
fichier tronqué ou altéré en route n'est jamais lancé.
"""

import hashlib
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

from .version import DEPOT, __version__

SUFFIXE_EMPREINTE = ".sha256"


def _tuple_version(v: str):
    try:
        return tuple(int(x) for x in v.strip().lstrip("v").split("."))
    except ValueError:
        return ()


def verifier(progress=None):
    """Retourne (version, url_de_téléchargement, url_empreinte) si une
    version plus récente que la nôtre est publiée, sinon None.
    url_empreinte vaut None si la release n'en publie pas."""
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{DEPOT}/releases/latest",
            headers={"Accept": "application/vnd.github+json",
                     "User-Agent": f"QCMScan/{__version__}"})
        with urllib.request.urlopen(req, timeout=6) as r:
            data = json.load(r)
    except Exception:                     # noqa: BLE001 — hors ligne, etc.
        return None
    distante = data.get("tag_name", "")
    if _tuple_version(distante) <= _tuple_version(__version__):
        return None
    assets = {a.get("name", ""): a.get("browser_download_url")
              for a in data.get("assets", [])}
    exe = next((n for n in assets if n.endswith(".exe")), None)
    if exe is None:
        return (distante.lstrip("v"),
                data.get("html_url", f"https://github.com/{DEPOT}/releases"),
                None)
    return (distante.lstrip("v"), assets[exe],
            assets.get(exe + SUFFIXE_EMPREINTE))


def _lire_empreinte(url):
    """Empreinte attendue (64 caractères hexadécimaux, minuscules)."""
    req = urllib.request.Request(
        url, headers={"User-Agent": f"QCMScan/{__version__}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        texte = r.read(4096).decode("ascii", errors="replace")
    m = re.search(r"\b[0-9a-fA-F]{64}\b", texte)
    if not m:
        raise RuntimeError("le fichier d'empreinte publié est illisible")
    return m.group(0).lower()


def telecharger(url, destination, progress=None, url_empreinte=None):
    """Télécharge `url` vers `destination` avec progression affichable,
    puis vérifie son empreinte SHA-256. En cas d'empreinte absente ou
    différente, le fichier est supprimé et une erreur est levée."""
    destination = Path(destination)
    if not url_empreinte:
        raise RuntimeError(
            "la publication ne contient pas d'empreinte de vérification")
    attendue = _lire_empreinte(url_empreinte)
    req = urllib.request.Request(
        url, headers={"User-Agent": f"QCMScan/{__version__}"})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=30) as r, \
            open(destination, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        lu = 0
        while True:
            bloc = r.read(1 << 16)
            if not bloc:
                break
            f.write(bloc)
            h.update(bloc)
            lu += len(bloc)
            if progress and total:
                progress("Téléchargement de la mise à jour… "
                         f"{lu * 100 // total} %")
    if h.hexdigest() != attendue:
        destination.unlink(missing_ok=True)
        raise RuntimeError(
            "le fichier téléchargé est incomplet ou altéré (empreinte "
            "SHA-256 différente de celle publiée) ; il a été supprimé")
    return destination


def _ps(chemin) -> str:
    """Chemin entre apostrophes PowerShell (apostrophes internes
    doublées : C:\\Users\\N'Guyen\\…)."""
    return "'" + str(chemin).replace("'", "''") + "'"


def commande_installation(setup: Path, exe: Path) -> str:
    return (
        f"Start-Process -FilePath {_ps(setup)} -ArgumentList "
        "'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',"
        "'/FORCECLOSEAPPLICATIONS' -Wait; "
        f"Start-Process -FilePath {_ps(exe)}")


def installer_et_relancer(setup: Path):
    """Lance l'installation silencieuse puis la relance de l'application.

    À appeler depuis l'application empaquetée, juste avant de quitter :
    un processus détaché attend la fin de l'installation (qui remplace
    nos fichiers une fois l'application fermée) puis redémarre l'exe.
    """
    subprocess.Popen(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden",
         "-Command", commande_installation(setup, Path(sys.executable))],
        creationflags=(subprocess.CREATE_NO_WINDOW
                       | subprocess.DETACHED_PROCESS))
