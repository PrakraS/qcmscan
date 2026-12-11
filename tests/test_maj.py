"""Tests de la mise à jour : choix des fichiers de la release, vérification
de l'empreinte SHA-256, commande d'installation. Aucun accès réseau :
urllib.request.urlopen est remplacé par de fausses réponses."""

import hashlib
import io
import json
from pathlib import Path

import pytest

from qcmscan import maj

EXE = "https://exemple.test/QCMScan-Setup.exe"
SHA = EXE + ".sha256"
CONTENU = b"MZ" + b"\x00installateur factice" * 5000


class Reponse(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


@pytest.fixture
def reseau(monkeypatch):
    """Dictionnaire url -> octets servis par le faux urlopen."""
    pages = {}

    def urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        if url not in pages:
            raise OSError(f"hors ligne : {url}")
        return Reponse(pages[url])

    monkeypatch.setattr(maj.urllib.request, "urlopen", urlopen)
    return pages


def release(pages, tag, assets):
    pages[f"https://api.github.com/repos/{maj.DEPOT}/releases/latest"] = \
        json.dumps({"tag_name": tag, "html_url": "https://page.test",
                    "assets": [{"name": n, "browser_download_url": u}
                               for n, u in assets]}).encode()


# ------------------------------------------------------------- verifier

def test_verifier_trouve_exe_et_empreinte(reseau, monkeypatch):
    monkeypatch.setattr(maj, "__version__", "1.0.2")
    release(reseau, "v1.1.0", [("QCMScan-Setup.exe", EXE),
                               ("QCMScan-Setup.exe.sha256", SHA)])
    assert maj.verifier() == ("1.1.0", EXE, SHA)


def test_verifier_sans_empreinte(reseau, monkeypatch):
    monkeypatch.setattr(maj, "__version__", "1.0.2")
    release(reseau, "v1.1.0", [("QCMScan-Setup.exe", EXE)])
    assert maj.verifier() == ("1.1.0", EXE, None)


@pytest.mark.parametrize("tag", ["v1.0.2", "v1.0.1", "v0.9.9"])
def test_verifier_ignore_les_versions_pas_plus_recentes(reseau, monkeypatch,
                                                        tag):
    monkeypatch.setattr(maj, "__version__", "1.0.2")
    release(reseau, tag, [("QCMScan-Setup.exe", EXE)])
    assert maj.verifier() is None


def test_verifier_compare_numeriquement(reseau, monkeypatch):
    monkeypatch.setattr(maj, "__version__", "1.0.9")
    release(reseau, "v1.0.10", [("QCMScan-Setup.exe", EXE)])
    assert maj.verifier()[0] == "1.0.10"


def test_verifier_silencieux_hors_ligne(reseau):
    assert maj.verifier() is None


# ---------------------------------------------------------- telecharger

def test_telechargement_avec_bonne_empreinte(reseau, tmp_path):
    reseau[EXE] = CONTENU
    reseau[SHA] = (hashlib.sha256(CONTENU).hexdigest().upper()
                   + "  QCMScan-Setup.exe").encode()
    etapes = []
    dest = maj.telecharger(EXE, tmp_path / "setup.exe", progress=etapes.append,
                           url_empreinte=SHA)
    assert dest.read_bytes() == CONTENU
    assert etapes and etapes[-1].endswith("100 %")


def test_telechargement_altere_est_supprime(reseau, tmp_path):
    reseau[EXE] = CONTENU
    reseau[SHA] = hashlib.sha256(b"autre chose").hexdigest().encode()
    with pytest.raises(RuntimeError, match="altéré"):
        maj.telecharger(EXE, tmp_path / "setup.exe", url_empreinte=SHA)
    assert not (tmp_path / "setup.exe").exists()


def test_telechargement_refuse_sans_empreinte(reseau, tmp_path):
    reseau[EXE] = CONTENU
    with pytest.raises(RuntimeError, match="empreinte"):
        maj.telecharger(EXE, tmp_path / "setup.exe", url_empreinte=None)
    assert not (tmp_path / "setup.exe").exists()


def test_empreinte_illisible(reseau, tmp_path):
    reseau[EXE] = CONTENU
    reseau[SHA] = b"pas une empreinte"
    with pytest.raises(RuntimeError, match="illisible"):
        maj.telecharger(EXE, tmp_path / "setup.exe", url_empreinte=SHA)


# ---------------------------------------------------------- installation

def test_commande_installation_echappe_les_apostrophes():
    cmd = maj.commande_installation(
        Path(r"C:\Users\N'Guyen\AppData\Local\Temp\QCMScan-Setup-1.1.0.exe"),
        Path(r"C:\Users\N'Guyen\AppData\Local\Programs\QCMScan\QCMScan.exe"))
    assert r"'C:\Users\N''Guyen\AppData\Local\Temp\QCMScan-Setup-1.1.0.exe'" \
        in cmd
    assert cmd.endswith(
        r"'C:\Users\N''Guyen\AppData\Local\Programs\QCMScan\QCMScan.exe'")
    assert "/VERYSILENT" in cmd and "-Wait" in cmd
