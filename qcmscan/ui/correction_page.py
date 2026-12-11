"""Étapes Correction (scans, cases à vérifier) et Résultats (notes,
statistiques, exports) de l'écran Évaluations."""

import statistics
from datetime import date
from pathlib import Path

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout,
                               QLabel, QListWidget, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .. import config as C
from .. import exports, grading
from ..omr import analyser_pdfs
from ..paths import subject_dir
from . import theme
from .widgets import (Worker, bouton, erreur, ligne_boutons, ouvrir_fichier)


class HistogrammeNotes(QWidget):
    """Répartition des notes sur 20, par tranches de 2 points."""

    def __init__(self):
        super().__init__()
        self.notes = []
        self.setMinimumHeight(180)

    def set_notes(self, notes):
        self.notes = list(notes)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = theme.palette
        p.fillRect(self.rect(), QColor(pal["surface"]))
        if not self.notes:
            p.end()
            return
        bins = [0] * 10
        for n in self.notes:
            bins[min(int(n // 2), 9)] += 1
        haut = max(bins)
        m_g, m_b, m_h = 22, 26, 22
        w = (self.width() - 2 * m_g) / 10
        zone_h = self.height() - m_b - m_h
        p.setPen(QColor(pal["bord"]))
        p.drawLine(m_g, self.height() - m_b,
                   self.width() - m_g, self.height() - m_b)
        for i, n in enumerate(bins):
            x = m_g + i * w
            h = zone_h * n / haut if haut else 0
            y = self.height() - m_b - h
            if n:
                p.fillRect(int(x + w * 0.15), int(y),
                           int(w * 0.7), int(h), QColor(pal["accent"]))
                p.setPen(QColor(pal["texte"]))
                p.drawText(int(x), int(y - 18), int(w), 16,
                           Qt.AlignCenter, str(n))
            p.setPen(QColor(pal["texte2"]))
            # borne basse de la tranche, sous le bord gauche de la barre
            p.drawText(int(x - w / 2), self.height() - m_b + 4, int(w), 18,
                       Qt.AlignCenter, str(2 * i))
        p.drawText(int(m_g + 10 * w - w / 2), self.height() - m_b + 4,
                   int(w), 18, Qt.AlignCenter, "20")
        p.end()


class DialogRevision(QDialog):
    """Passe en revue les cases à vérifier : douteuses (marquage léger)
    et noircies-mais-entourées (réponse annulée par l'élève)."""

    def __init__(self, con, sujet_id, parent=None):
        super().__init__(parent)
        self.con = con
        self.sujet_id = sujet_id
        self.setWindowTitle("Cases à vérifier")
        self.resize(760, 520)

        lay = QVBoxLayout(self)
        self.contexte = QLabel("")
        self.contexte.setWordWrap(True)
        lay.addWidget(self.contexte)
        self.image = QLabel()
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setMinimumHeight(220)
        lay.addWidget(self.image, 1)
        self.ratio = QLabel("")
        self.ratio.setObjectName("sousTitre")
        lay.addWidget(self.ratio)

        b_cochee = bouton("Cochée  (C)", "primaire",
                          lambda: self.trancher("cochee"))
        b_vide = bouton("Vide / annulée  (V)", None,
                        lambda: self.trancher("vide"))
        b_stop = bouton("Terminer plus tard", None, self.accept)
        lay.addWidget(ligne_boutons(b_cochee, b_vide, b_stop))
        b_cochee.setShortcut("C")
        b_vide.setShortcut("V")

        self.suivante()

    def suivante(self):
        rows = grading.cases_a_reviser(self.con, self.sujet_id)
        if not rows:
            self.accept()
            return
        self.case = rows[0]
        reste = len(rows)
        lettre = chr(65 + self.case["r_ordre"])
        if self.case["etat"] == "cochee":
            nature = ("Case noircie mais <b>entourée</b> : l'élève semble "
                      "l'avoir annulée. Comptée seulement si vous "
                      "choisissez « Cochée ».")
        else:
            nature = "Marquage léger ou ambigu."
        self.contexte.setText(
            f"<b>{self.case['nom']} {self.case['prenom']}</b> "
            f"(copie {self.case['numero']}) — "
            f"question {self.case['q_ordre'] + 1}, réponse "
            f"<b>{lettre}</b> (encadrée en rouge)."
            f"<br>{nature}{self._autres_cases()}"
            f"<br>{reste} case(s) à vérifier.")
        pm = self._image_question()
        if pm is None:
            pm = QPixmap()
            if self.case["crop"]:
                pm.loadFromData(self.case["crop"])
        self.image.setPixmap(pm)
        self.ratio.setText(
            f"Noircissement intérieur : {self.case['ratio']:.0%} — "
            f"encre autour : {self.case['ratio_ext']:.0%}")

    def _autres_cases(self):
        """Avertit si d'autres cases de la même question sont noircies :
        trancher « cochée » donnerait alors une réponse multiple."""
        autres = self.con.execute(
            "SELECT cr.ordre, m.ratio, m.etat, m.decision FROM cases ca "
            "JOIN mesures m ON m.case_id = ca.id "
            "JOIN copie_reponses cr ON cr.copie_id = ca.copie_id "
            "  AND cr.question_id = ca.question_id "
            "  AND cr.reponse_id = ca.reponse_id "
            "WHERE ca.copie_id=? AND ca.question_id=? AND ca.id<>? "
            "ORDER BY cr.ordre",
            (self.case["copie_id"], self.case["question_id"],
             self.case["case_id"])).fetchall()
        noircies = [f"{chr(65 + a['ordre'])} ({a['ratio']:.0%})"
                    for a in autres
                    if (a["decision"] == "cochee"
                        or (a["decision"] is None and a["etat"] == "cochee"))]
        if not noircies:
            return "<br>Aucune autre case de la question n'est noircie."
        return ("<br>⚠ Autre(s) case(s) déjà noircie(s) sur cette "
                "question : <b>" + ", ".join(noircies) + "</b> — "
                "« Cochée » ici donnerait une réponse multiple.")

    def _image_question(self):
        """Découpe la question entière dans la page redressée et encadre
        la case à trancher. None si la page n'est plus disponible."""
        row = self.con.execute(
            "SELECT image_path FROM pages_scannees WHERE copie_id=? "
            "AND page=?", (self.case["copie_id"],
                           self.case["page"])).fetchone()
        if row is None or not Path(row["image_path"]).exists():
            return None
        cases = self.con.execute(
            "SELECT * FROM cases WHERE copie_id=? AND question_id=? "
            "AND page=?", (self.case["copie_id"], self.case["question_id"],
                           self.case["page"])).fetchall()
        if not cases:
            return None
        k = C.RECT_PX_PER_MM
        y0 = min(c["y_mm"] for c in cases) - 6
        y1 = max(c["y_mm"] + c["taille_mm"] for c in cases) + 5
        x0 = min(c["x_mm"] for c in cases) - 6
        x1 = C.PAGE_W_MM - 14
        page = QPixmap(row["image_path"])
        pm = page.copy(QRect(int(x0 * k), int(y0 * k),
                             int((x1 - x0) * k), int((y1 - y0) * k)))
        moi = next(c for c in cases if c["id"] == self.case["case_id"])
        p = QPainter(pm)
        p.setPen(QPen(QColor(theme.palette["rouge"]), 2))
        m = 3
        p.drawRect(int((moi["x_mm"] - x0) * k) - m,
                   int((moi["y_mm"] - y0) * k) - m,
                   int(moi["taille_mm"] * k) + 2 * m,
                   int(moi["taille_mm"] * k) + 2 * m)
        p.end()
        largeur = max(self.width() - 60, 400)
        if pm.width() > largeur:
            pm = pm.scaledToWidth(largeur, Qt.SmoothTransformation)
        elif pm.width() < largeur * 0.7:
            pm = pm.scaledToWidth(int(largeur * 0.85),
                                  Qt.SmoothTransformation)
        return pm

    def trancher(self, decision):
        grading.trancher(self.con, self.case["case_id"], decision)
        self.suivante()


def nb_cases_a_verifier(con, sujet_id):
    return len(grading.cases_a_reviser(con, sujet_id)) if sujet_id else 0


class EtapeCorrection(QWidget):
    """Scans d'un sujet : ajout des PDF, analyse, cases à vérifier.
    Émet `mesures_changees` après une analyse ou une vérification."""

    mesures_changees = Signal()

    def __init__(self, con):
        super().__init__()
        self.con = con
        self.sujet_id = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        self.fichiers = QListWidget()
        self.fichiers.setMaximumHeight(120)
        self.b_ajouter = bouton("Ajouter des PDF…", None, self.ajouter_pdf)
        self.b_vider = bouton("Vider", None, self.fichiers.clear)
        lay.addWidget(ligne_boutons(self.b_ajouter, self.b_vider))
        lay.addWidget(self.fichiers)
        self.b_analyser = bouton("Analyser", "primaire", self.analyser)
        self.b_verifier = bouton("Vérifier les cases", None, self.verifier)
        lay.addWidget(ligne_boutons(self.b_analyser, self.b_verifier))
        self.statut = QLabel("")
        self.statut.setObjectName("sousTitre")
        self.statut.setWordWrap(True)
        lay.addWidget(self.statut)
        lay.addStretch()
        self._maj_boutons()

    def set_sujet(self, sid):
        if sid != self.sujet_id:
            self.fichiers.clear()
            self.statut.setText("")
        self.sujet_id = sid
        self._maj_boutons()

    def _maj_boutons(self):
        n = nb_cases_a_verifier(self.con, self.sujet_id)
        self.b_verifier.setEnabled(n > 0)
        self.b_verifier.setText(f"Vérifier les cases ({n})" if n
                                else "Vérifier les cases")
        self.b_analyser.setEnabled(self.sujet_id is not None)

    def ajouter_pdf(self):
        chemins, _ = QFileDialog.getOpenFileNames(
            self, "PDF scannés", "", "PDF (*.pdf)")
        for c in chemins:
            self.fichiers.addItem(c)

    def analyser(self):
        pdfs = [self.fichiers.item(i).text()
                for i in range(self.fichiers.count())]
        if not pdfs:
            self.ajouter_pdf()
            pdfs = [self.fichiers.item(i).text()
                    for i in range(self.fichiers.count())]
            if not pdfs:
                return
        self.b_analyser.setEnabled(False)
        self._worker = Worker(self._analyser_fn, self.sujet_id, pdfs)
        self._worker.progress.connect(self.statut.setText)
        self._worker.done.connect(self._analyse_ok)
        self._worker.error.connect(self._analyse_err)
        self._worker.start()

    def _analyser_fn(self, sid, pdfs, progress=None):
        return analyser_pdfs(self.con, sid, pdfs, progress=progress)

    def _analyse_ok(self, rapport):
        msg = [f"{rapport['pages_ok']} page(s) analysée(s)."]
        if rapport["autre_sujet"]:
            msg.append(f"{rapport['autre_sujet']} page(s) d'un autre sujet "
                       "ignorée(s).")
        if rapport.get("autre_generation"):
            msg.append(
                f"⚠ {rapport['autre_generation']} page(s) d'une "
                "génération antérieure du sujet ignorée(s) : le sujet a "
                "été régénéré depuis l'impression de ces copies.")
        if rapport.get("marqueur_reconstitue"):
            n = len(rapport["marqueur_reconstitue"])
            msg.append(
                f"{n} page(s) au marqueur de coin rogné ou masqué, "
                "reconstitué à partir des trois autres "
                "(vérifiez-les dans les copies annotées).")
        if rapport["pages_ignorees"]:
            details = " ; ".join(f"{ref} ({raison})" for ref, raison
                                 in rapport["pages_ignorees"][:8])
            msg.append(f"{len(rapport['pages_ignorees'])} page(s) non "
                       f"exploitables : {details}")
        self.statut.setText(" ".join(msg))
        self._maj_boutons()
        self.mesures_changees.emit()

    def _analyse_err(self, msg):
        self._maj_boutons()
        erreur(self, "Analyse", msg)

    def verifier(self):
        DialogRevision(self.con, self.sujet_id, self).exec()
        self._maj_boutons()
        self.mesures_changees.emit()


class EtapeResultats(QWidget):
    """Notes, répartition, réussite par question et exports d'un sujet."""

    def __init__(self, con):
        super().__init__()
        self.con = con
        self.sujet_id = None
        self.resultats = None
        self.stats = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        tete = QHBoxLayout()
        self.resume = QLabel("")
        tete.addWidget(self.resume, 1)
        self.b_exporter = bouton("Exporter…", "primaire", self.exporter)
        tete.addWidget(self.b_exporter)
        lay.addLayout(tete)

        split = QSplitter(Qt.Vertical)
        haut = QSplitter()
        self.t_notes = QTableWidget(0, 5)
        self.t_notes.setHorizontalHeaderLabels(
            ["Élève", "Note", "/20", "Anomalies", "Détail"])
        self.t_notes.setColumnWidth(0, 190)
        self.t_notes.setColumnWidth(1, 70)
        self.t_notes.setColumnWidth(2, 50)
        self.t_notes.setColumnWidth(3, 140)
        self.t_notes.horizontalHeader().setStretchLastSection(True)
        self.t_notes.setEditTriggers(QTableWidget.NoEditTriggers)
        self.t_notes.verticalHeader().setVisible(False)
        haut.addWidget(self.t_notes)
        self.histogramme = HistogrammeNotes()
        haut.addWidget(self.histogramme)
        haut.setSizes([640, 300])
        split.addWidget(haut)

        self.t_stats = QTableWidget(0, 6)
        self.t_stats.setHorizontalHeaderLabels(
            ["N°", "Chapitre", "Réussite", "Faux", "Blancs", "Énoncé"])
        self.t_stats.horizontalHeaderItem(0).setToolTip(
            "Ordre des questions dans le sujet (les copies les mélangent)")
        self.t_stats.setColumnWidth(0, 40)
        self.t_stats.horizontalHeader().setStretchLastSection(True)
        self.t_stats.setEditTriggers(QTableWidget.NoEditTriggers)
        self.t_stats.verticalHeader().setVisible(False)
        split.addWidget(self.t_stats)
        split.setSizes([360, 240])
        lay.addWidget(split, 1)

        self.statut = QLabel("")
        self.statut.setObjectName("sousTitre")
        lay.addWidget(self.statut)

    def set_sujet(self, sid):
        """Affiche les dernières notes calculées du sujet, s'il y en a."""
        self.sujet_id = sid
        self.resultats = self.stats = None
        self.t_notes.setRowCount(0)
        self.t_stats.setRowCount(0)
        self.histogramme.set_notes([])
        self.resume.setText("")
        self.statut.setText("")
        if sid is None:
            return
        a_mesures = self.con.execute(
            "SELECT 1 FROM mesures m JOIN cases ca ON ca.id=m.case_id "
            "JOIN copies co ON co.id=ca.copie_id WHERE co.sujet_id=? "
            "LIMIT 1", (sid,)).fetchone()
        if a_mesures:
            s = self.con.execute(
                "SELECT date_correction FROM sujets WHERE id=?",
                (sid,)).fetchone()
            # scanné mais jamais calculé : premier calcul, archivé
            self.calculer(archiver=not s["date_correction"])

    def calculer(self, archiver=True):
        """Calcule les notes (les décisions de la vérification priment,
        les autres cases suivent la coupure automatique). archiver :
        enregistre les notes et la date de correction."""
        sid = self.sujet_id
        self.resultats = grading.corriger_sujet(self.con, sid, "auto")
        self.stats = grading.stats_questions(self.con, sid, self.resultats)
        if archiver:
            self.con.execute(
                "DELETE FROM resultats WHERE copie_id IN "
                "(SELECT id FROM copies WHERE sujet_id=?)", (sid,))
            for r in self.resultats:
                self.con.execute(
                    "INSERT INTO resultats(copie_id, note, total, note20) "
                    "VALUES(?,?,?,?)",
                    (r["copie_id"], r["note"], r["total"], r["note20"]))
            self.con.execute(
                "UPDATE sujets SET date_correction=date('now','localtime'),"
                " mode_correction='auto' WHERE id=?", (sid,))
            self.con.commit()
        self._afficher()

    def _afficher(self):
        # copies dont au moins une page a été scannée (un absent ne
        # compte pas comme un zéro dans la moyenne)
        corriges = [r for r in self.resultats
                    if any(q["statut"] != "incomplet"
                           for q in r["questions"])]
        self.t_notes.setRowCount(0)
        for res in sorted(self.resultats,
                          key=lambda r: (r["nom"], r["prenom"])):
            r = self.t_notes.rowCount()
            self.t_notes.insertRow(r)
            anomalies = []
            if res["pages_manquantes"]:
                anomalies.append("pages manquantes : " + ",".join(
                    map(str, res["pages_manquantes"])))
            nb_mult = sum(1 for q in res["questions"]
                          if q["statut"] == "multiple")
            if nb_mult:
                anomalies.append(f"{nb_mult} réponse(s) multiple(s)")
            detail = "  ".join(
                f"{q['ordre']}:{self._sym(q)}" for q in res["questions"])
            vals = [res["eleve"],
                    f"{res['note']:g} / {res['total']:g}",
                    f"{res['note20']:g}",
                    ", ".join(anomalies), detail]
            for c, v in enumerate(vals):
                self.t_notes.setItem(r, c, QTableWidgetItem(v))

        self.t_stats.setRowCount(0)
        for s in self.stats:
            r = self.t_stats.rowCount()
            self.t_stats.insertRow(r)
            vals = [str(s["num"]), s["chapitre"],
                    f"{s['reussite']:.0%}", str(s["faux"]),
                    str(s["blanc"]),
                    " ".join(s["enonce"].split())]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 2:
                    t = s["reussite"]
                    couleur = ("vert" if t >= 2 / 3
                               else "orange" if t >= 1 / 3 else "rouge")
                    it.setForeground(QColor(theme.palette[couleur]))
                if c == 5:
                    it.setToolTip(s["enonce"])
                self.t_stats.setItem(r, c, it)

        notes20 = [res["note20"] for res in corriges]
        self.histogramme.set_notes(notes20)
        if notes20:
            def fr(x):
                return f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",")
            self.resume.setText(
                f"<b>{len(notes20)} copie(s)</b> — "
                f"moyenne <b>{fr(statistics.mean(notes20))}/20</b>, "
                f"médiane {fr(statistics.median(notes20))}, "
                f"min {fr(min(notes20))}, max {fr(max(notes20))}")
        else:
            self.resume.setText("")

    @staticmethod
    def _sym(q):
        return {"juste": "J", "faux": "F", "blanc": "B", "multiple": "M",
                "incomplet": "?", "a_reviser": "R"}.get(q["statut"], "?")

    # ----------------------------------------------------------- exports
    def exporter(self):
        if not self.resultats:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Exporter les résultats")
        lay = QVBoxLayout(dlg)
        cases = {
            "csv": QCheckBox("Notes en CSV (Nom;Prénom;Note;Note/20)"),
            "pronote": QCheckBox("CSV pour Pronote (note sur 20)"),
            "pdf": QCheckBox("Copies annotées (un PDF, cases surlignées)"),
            "stats": QCheckBox("Statistiques par question (CSV)"),
        }
        for c in cases.values():
            c.setChecked(True)
            lay.addWidget(c)
        lay.addWidget(ligne_boutons(
            bouton("Exporter", "primaire", dlg.accept),
            bouton("Annuler", None, dlg.reject)))
        if dlg.exec() != QDialog.Accepted:
            return
        base = subject_dir(self.con, self.sujet_id) / "exports"
        base.mkdir(exist_ok=True)
        self.b_exporter.setEnabled(False)
        self._worker = Worker(self._exporter_fn, base,
                              {k: c.isChecked() for k, c in cases.items()})
        self._worker.progress.connect(self.statut.setText)
        self._worker.done.connect(self._export_ok)
        self._worker.error.connect(self._export_err)
        self._worker.start()

    def _exporter_fn(self, base, choix, progress=None):
        jour = date.today().isoformat()
        faits = []
        if choix["csv"]:
            progress("Export CSV…")
            faits.append(exports.export_csv_notes(
                self.resultats, base / f"notes_{jour}.csv"))
        if choix["pronote"]:
            progress("Export Pronote…")
            faits.append(exports.export_pronote(
                self.resultats, base / f"pronote_{jour}.csv"))
        if choix["stats"]:
            progress("Export statistiques…")
            faits.append(exports.export_stats(
                self.stats, base / f"stats_{jour}.csv"))
        if choix["pdf"]:
            progress("Copies annotées…")
            faits.append(exports.export_pdf_annotes(
                self.con, self.resultats, base / f"copies_{jour}.pdf"))
        return base, faits

    def _export_ok(self, res):
        base, faits = res
        self.b_exporter.setEnabled(True)
        self.statut.setText(f"{len(faits)} fichier(s) exporté(s) "
                            f"dans {base}.")
        ouvrir_fichier(base)

    def _export_err(self, msg):
        self.b_exporter.setEnabled(True)
        erreur(self, "Export", msg)
