"""Fenêtre principale : navigation latérale + pages empilées."""

import sys
import tempfile
import webbrowser
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel,
                               QListWidget, QMainWindow, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from .. import db, maj
from ..version import __version__
from . import theme
from .classes_page import ClassesPage
from .evaluations_page import EvaluationsPage
from .questions_page import QuestionsPage
from .widgets import Worker, confirmer, erreur


class MainWindow(QMainWindow):
    def __init__(self, con):
        super().__init__()
        self.con = con
        self.sombre = db.get_setting(con, "theme", "clair") == "sombre"
        self.setWindowTitle("QCMScan")
        # taille initiale bornée par l'écran (portable à 150 % : 1280×752
        # pixels logiques disponibles)
        dispo = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1180, int(dispo.width() * 0.95)),
                    min(760, int(dispo.height() * 0.92)))

        central = QWidget()
        lay = QHBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        cote = QWidget()
        clay = QVBoxLayout(cote)
        clay.setContentsMargins(0, 0, 0, 0)
        clay.setSpacing(0)
        logo = QLabel("QCMSCAN")
        logo.setObjectName("logo")
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.addItems(["Évaluations", "Banque de questions",
                           "Classes"])
        self.nav.setFixedWidth(210)
        logo.setFixedWidth(210)
        clay.addWidget(logo)
        clay.addWidget(self.nav, 1)
        self.b_theme = QToolButton()
        self.b_theme.setObjectName("themeToggle")
        self.b_theme.setFixedWidth(210)
        self.b_theme.setCursor(Qt.PointingHandCursor)
        self.b_theme.clicked.connect(self._basculer_theme)
        clay.addWidget(self.b_theme)
        self.b_version = QToolButton()
        self.b_version.setObjectName("versionInfo")
        self.b_version.setFixedWidth(210)
        self.b_version.setText(f"version {__version__}")
        clay.addWidget(self.b_version)
        lay.addWidget(cote)

        self.pages = QStackedWidget()
        conteneur = QWidget()
        plage = QVBoxLayout(conteneur)
        plage.setContentsMargins(22, 16, 22, 14)
        plage.addWidget(self.pages)
        lay.addWidget(conteneur, 1)

        self.p_evaluations = EvaluationsPage(con)
        self.p_questions = QuestionsPage(con)
        self.p_classes = ClassesPage(con)
        for p in (self.p_evaluations, self.p_questions, self.p_classes):
            self.pages.addWidget(p)

        self.nav.currentRowChanged.connect(self._changer_page)
        self.nav.setCurrentRow(0)
        self.setCentralWidget(central)
        self._maj_bouton_theme()

        # vérification de mise à jour, en arrière-plan et sans bruit
        self._maj_worker = Worker(lambda progress=None: maj.verifier())
        self._maj_worker.done.connect(self._maj_disponible)
        self._maj_worker.start()

    def _maj_disponible(self, resultat):
        if resultat is None:
            return
        self._maj = resultat
        version = resultat[0]
        self.b_version.setText(f"Version {version} disponible  ↗")
        self.b_version.setToolTip(
            "Une nouvelle version est disponible : cliquer pour la "
            "télécharger et l'installer automatiquement. Vos données "
            "sont conservées.")
        self.b_version.setCursor(Qt.PointingHandCursor)
        self.b_version.setProperty("maj", True)
        self.b_version.style().unpolish(self.b_version)
        self.b_version.style().polish(self.b_version)
        self.b_version.clicked.connect(self._lancer_maj)

    def _lancer_maj(self):
        version, url, url_empreinte = self._maj
        if not getattr(sys, "frozen", False) or not url.endswith(".exe"):
            webbrowser.open(url)         # depuis les sources : navigateur
            return
        if not confirmer(
                self, "Mettre à jour",
                f"Installer la version {version} maintenant ?\n"
                "L'application se fermera puis redémarrera toute seule ; "
                "vos données sont conservées."):
            return
        self.b_version.setEnabled(False)
        destination = Path(tempfile.gettempdir(),
                           f"QCMScan-Setup-{version}.exe")
        self._dl = Worker(maj.telecharger, url, destination,
                          url_empreinte=url_empreinte)
        self._dl.progress.connect(self.b_version.setText)
        self._dl.done.connect(self._maj_telechargee)
        self._dl.error.connect(self._maj_echec)
        self._dl.start()

    def _maj_telechargee(self, setup):
        maj.installer_et_relancer(Path(setup))
        self.close()                     # auto-enregistrement puis sortie

    def _maj_echec(self, msg):
        self.b_version.setEnabled(True)
        version = self._maj[0]
        self.b_version.setText(f"Version {version} disponible  ↗")
        erreur(self, "Mise à jour",
               f"Téléchargement impossible : {msg}\n"
               "Vous pouvez réessayer, ou passer par la page Releases.")

    def _changer_page(self, row):
        ancien = self.pages.currentWidget()
        if ancien is not None and hasattr(ancien, "quitter"):
            ancien.quitter()             # enregistrement automatique
        self.pages.setCurrentIndex(row)
        page = self.pages.currentWidget()
        if hasattr(page, "refresh"):
            page.refresh()

    def closeEvent(self, event):
        page = self.pages.currentWidget()
        if page is not None and hasattr(page, "quitter"):
            page.quitter()
        super().closeEvent(event)

    # -------------------------------------------------------------- thème
    def _basculer_theme(self):
        self.sombre = not self.sombre
        db.set_setting(self.con, "theme",
                       "sombre" if self.sombre else "clair")
        QApplication.instance().setStyleSheet(theme.qss(self.sombre))
        self._maj_bouton_theme()
        # les couleurs posées hors feuille de style (colonne Points)
        self.p_evaluations._toggle_coefs(
            self.p_evaluations.coefs.isChecked())

    def _maj_bouton_theme(self):
        self.b_theme.setText("☀   Mode clair" if self.sombre
                             else "☾   Mode sombre")
