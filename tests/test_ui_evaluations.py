"""Écran Évaluations : étapes accessibles et étape d'ouverture selon l'état
du sujet (brouillon, généré, scanné avec ou sans cases à vérifier)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from qcmscan import grading  # noqa: E402
from qcmscan.ui import theme  # noqa: E402
from qcmscan.ui.evaluations_page import (COMPOSER, COPIES,  # noqa: E402
                                         CORRECTION, RESULTATS,
                                         EvaluationsPage)
from qcmscan.ui.widgets import ROLE_META  # noqa: E402
from test_grading import fabriquer, mesurer, remplir  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyleSheet(theme.qss(False))
    return a


def page_sur(con, app):
    p = EvaluationsPage(con)
    app.processEvents()
    return p


def onglets(p):
    return [p.etapes.isTabEnabled(i) for i in range(4)]


def generer(con):
    con.execute("UPDATE sujets SET etat='genere', generation=1, "
                "date_generation='2026-12-01' WHERE id=1")
    con.commit()


def test_brouillon(tmp_path, app):
    con, _ = fabriquer(tmp_path)
    p = page_sur(con, app)
    assert p.sujet_id == 1                       # la plus récente s'ouvre
    assert onglets(p) == [True, True, False, False]
    assert p.etapes.currentIndex() == COMPOSER
    assert p.total.text() == "3 questions · total 3 pts"


def test_genere_non_scanne(tmp_path, app):
    con, _ = fabriquer(tmp_path)
    generer(con)
    p = page_sur(con, app)
    assert onglets(p) == [True, True, True, False]
    assert p.etapes.currentIndex() == COPIES


def test_scanne_avec_case_a_verifier(tmp_path, app):
    con, cases = fabriquer(tmp_path)
    generer(con)
    remplir(con, cases, q1=[0], q2=[1])
    mesurer(con, cases[(1, 3, 0)], 0.2)          # douteuse
    p = page_sur(con, app)
    assert onglets(p) == [True, True, True, True]
    assert p.etapes.currentIndex() == CORRECTION
    assert p.correction.b_verifier.text() == "Vérifier les cases (1)"
    assert p.correction.b_verifier.isEnabled()

    # la vérification faite, les résultats s'affichent d'eux-mêmes
    case = grading.cases_a_reviser(con, 1)[0]
    grading.trancher(con, case["case_id"], "cochee")
    p._apres_correction()
    assert p.etapes.currentIndex() == RESULTATS
    assert p.resultats.t_notes.rowCount() == 1
    assert p.resultats.t_notes.item(0, 1).text() == "2 / 3"


def test_scanne_sans_case_a_verifier_calcule_et_archive(tmp_path, app):
    con, cases = fabriquer(tmp_path, nb_copies=2)
    generer(con)
    remplir(con, cases, 1, q1=[0], q2=[0], q3=[0])
    remplir(con, cases, 2, q1=[1])
    p = page_sur(con, app)
    assert p.etapes.currentIndex() == RESULTATS
    assert p.resultats.t_notes.rowCount() == 2
    s = con.execute("SELECT date_correction FROM sujets WHERE id=1"
                    ).fetchone()
    assert s["date_correction"]                  # premier calcul archivé
    assert con.execute("SELECT COUNT(*) FROM resultats").fetchone()[0] == 2
    meta = p.liste.currentItem().data(ROLE_META)
    assert meta.startswith("Test · corrigée")


def test_absent_exclu_de_la_moyenne(tmp_path, app):
    con, cases = fabriquer(tmp_path, nb_copies=2)
    generer(con)
    remplir(con, cases, 1, q1=[0], q2=[0], q3=[0])   # copie 2 non scannée
    for (n, _q, _j), cid in cases.items():
        if n == 2:
            con.execute("DELETE FROM mesures WHERE case_id=?", (cid,))
    con.commit()
    p = page_sur(con, app)
    assert "<b>1 copie(s)</b>" in p.resultats.resume.text()
    assert "moyenne <b>20/20</b>" in p.resultats.resume.text()


def test_nouvelle_evaluation(tmp_path, app):
    con, _ = fabriquer(tmp_path)
    generer(con)
    p = page_sur(con, app)
    p.nouveau()
    assert p.sujet_id is None
    assert onglets(p) == [True, True, False, False]
    assert p.etapes.currentIndex() == COMPOSER
    assert p.table.rowCount() == 0
