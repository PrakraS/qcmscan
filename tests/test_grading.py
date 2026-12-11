"""Tests unitaires de la notation (grading.py), sans OMR ni LaTeX.

Chaque test fabrique une petite base : questions à quatre réponses (la
bonne est toujours la première, j=0), un sujet, des copies, puis écrit
directement les mesures des cases comme le ferait l'analyse des scans.
"""

import pytest

from qcmscan import config as C
from qcmscan import db, grading
from qcmscan.omr import etat_depuis_ratio

PLEIN = 0.9          # case franchement noircie
ANNEAU = 0.4         # case entourée (cf. config.SEUIL_ANNULEE)


def fabriquer(tmp_path, nb_questions=3, nb_copies=1, points_defaut=1.0,
              coefs=None, malus=None):
    """Retourne (con, cases) ; cases[(numero, qid, j)] = case_id."""
    con = db.connect(tmp_path / "t.db")
    con.execute("INSERT INTO classes(id, nom) VALUES(1, 'Test')")
    for e in range(1, nb_copies + 1):
        con.execute("INSERT INTO eleves(id, classe_id, nom, prenom) "
                    "VALUES(?, 1, ?, 'X')", (e, f"ELEVE{e}"))
    qids = list(range(1, nb_questions + 1))
    for qid in qids:
        con.execute("INSERT INTO questions(id, enonce) VALUES(?, ?)",
                    (qid, f"Question {qid}"))
        for j in range(4):
            con.execute(
                "INSERT INTO reponses(id, question_id, texte, correcte, ordre)"
                " VALUES(?,?,?,?,?)", (qid * 10 + j, qid, f"r{j}", int(j == 0), j))
    con.execute(
        "INSERT INTO sujets(id, titre, classe_id, points_defaut, coef_actifs,"
        " malus_actif, malus) VALUES(1, 'S', 1, ?, ?, ?, ?)",
        (points_defaut, int(coefs is not None), int(malus is not None),
         malus or 0.0))
    for i, qid in enumerate(qids):
        con.execute("INSERT INTO sujet_questions VALUES(1, ?, ?, ?)",
                    (qid, i, coefs[i] if coefs else 1.0))
    cases = {}
    for num in range(1, nb_copies + 1):
        cid = con.execute(
            "INSERT INTO copies(sujet_id, eleve_id, numero, nb_pages) "
            "VALUES(1, ?, ?, 1)", (num, num)).lastrowid
        for i, qid in enumerate(qids):
            con.execute("INSERT INTO copie_questions VALUES(?,?,?)",
                        (cid, qid, i))
            for j in range(4):
                con.execute("INSERT INTO copie_reponses VALUES(?,?,?,?)",
                            (cid, qid, qid * 10 + j, j))
                cases[(num, qid, j)] = con.execute(
                    "INSERT INTO cases(copie_id, question_id, reponse_id, page,"
                    " x_mm, y_mm, taille_mm) VALUES(?,?,?,1,0,0,4.5)",
                    (cid, qid, qid * 10 + j)).lastrowid
    con.commit()
    return con, cases


def mesurer(con, case_id, ratio, ratio_ext=0.0, decision=None):
    con.execute(
        "INSERT OR REPLACE INTO mesures(case_id, ratio, ratio_ext, etat,"
        " decision) VALUES(?,?,?,?,?)",
        (case_id, ratio, ratio_ext, etat_depuis_ratio(ratio), decision))
    con.commit()


def remplir(con, cases, numero=1, **plan):
    """plan : q<id>=liste des j noircis (les autres cases restent vides).
    Les questions absentes du plan sont laissées blanches."""
    qids = {qid for (n, qid, _j) in cases if n == numero}
    for qid in qids:
        noircis = plan.get(f"q{qid}", [])
        for j in range(4):
            mesurer(con, cases[(numero, qid, j)],
                    PLEIN if j in noircis else 0.0)


def statuts(res, numero=1):
    r = next(r for r in res if r["numero"] == numero)
    return [q["statut"] for q in r["questions"]]


def resultat(res, numero=1):
    return next(r for r in res if r["numero"] == numero)


# ---------------------------------------------------------------- règles

def test_juste_faux_blanc(tmp_path):
    con, cases = fabriquer(tmp_path)
    remplir(con, cases, q1=[0], q2=[2])          # q3 blanche
    res = grading.corriger_sujet(con, 1)
    assert statuts(res) == ["juste", "faux", "blanc"]
    r = resultat(res)
    assert r["note"] == 1.0 and r["total"] == 3.0
    assert r["note20"] == pytest.approx(6.67)


def test_reponses_multiples_valent_zero(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=1)
    remplir(con, cases, q1=[0, 1])
    res = grading.corriger_sujet(con, 1)
    assert statuts(res) == ["multiple"]
    assert resultat(res)["note"] == 0.0


def test_malus_sur_faux_et_multiple_pas_sur_blanc(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=4, malus=0.5)
    remplir(con, cases, q1=[0], q2=[0], q3=[1], q4=[])
    res = grading.corriger_sujet(con, 1)
    assert statuts(res) == ["juste", "juste", "faux", "blanc"]
    assert resultat(res)["note"] == pytest.approx(1.5)

    remplir(con, cases, q1=[0], q2=[0], q3=[1, 2], q4=[])
    res = grading.corriger_sujet(con, 1)
    assert statuts(res)[2] == "multiple"
    assert resultat(res)["note"] == pytest.approx(1.5)


def test_note_plancher_a_zero(tmp_path):
    con, cases = fabriquer(tmp_path, malus=1.0)
    remplir(con, cases, q1=[1], q2=[2], q3=[3])
    res = grading.corriger_sujet(con, 1)
    assert statuts(res) == ["faux", "faux", "faux"]
    assert resultat(res)["note"] == 0.0
    assert resultat(res)["note20"] == 0.0


def test_sans_malus_actif_le_faux_ne_retire_rien(tmp_path):
    con, cases = fabriquer(tmp_path)
    remplir(con, cases, q1=[0], q2=[1], q3=[1])
    assert resultat(grading.corriger_sujet(con, 1))["note"] == 1.0


def test_coefficients_par_question(tmp_path):
    con, cases = fabriquer(tmp_path, coefs=[2.0, 3.0, 0.5])
    remplir(con, cases, q2=[0], q3=[0])
    r = resultat(grading.corriger_sujet(con, 1))
    assert r["total"] == 5.5
    assert r["note"] == 3.5


def test_points_par_defaut_ignorent_les_coefficients(tmp_path):
    con, cases = fabriquer(tmp_path, points_defaut=2.0)
    con.execute("UPDATE sujet_questions SET points=7")   # inactifs
    con.commit()
    remplir(con, cases, q1=[0])
    r = resultat(grading.corriger_sujet(con, 1))
    assert r["total"] == 6.0 and r["note"] == 2.0


# ------------------------------------------- changement de réponse (anneau)

def test_case_entouree_departage_les_multiples(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=1)
    mesurer(con, cases[(1, 1, 0)], PLEIN)                    # retenue
    mesurer(con, cases[(1, 1, 1)], PLEIN, ratio_ext=ANNEAU)  # annulée
    for j in (2, 3):
        mesurer(con, cases[(1, 1, j)], 0.0)
    res = grading.corriger_sujet(con, 1)
    assert statuts(res) == ["juste"]
    assert res[0]["questions"][0]["cochees"] == [10]


def test_deux_cases_entourees_restent_multiples(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=1)
    mesurer(con, cases[(1, 1, 0)], PLEIN, ratio_ext=ANNEAU)
    mesurer(con, cases[(1, 1, 1)], PLEIN, ratio_ext=ANNEAU)
    for j in (2, 3):
        mesurer(con, cases[(1, 1, j)], 0.0)
    assert statuts(grading.corriger_sujet(con, 1)) == ["multiple"]


def test_anneau_juste_sous_le_seuil_ne_departage_pas(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=1)
    mesurer(con, cases[(1, 1, 0)], PLEIN)
    mesurer(con, cases[(1, 1, 1)], PLEIN,
            ratio_ext=C.SEUIL_ANNULEE - 0.01)
    for j in (2, 3):
        mesurer(con, cases[(1, 1, j)], 0.0)
    assert statuts(grading.corriger_sujet(con, 1)) == ["multiple"]


def test_une_seule_case_entouree_reste_la_reponse(tmp_path):
    """Une case noircie puis entourée, sans autre case : l'anneau ne sert
    qu'à départager, la réponse unique reste comptée (et la case passe
    en révision manuelle, voir test_cases_a_reviser)."""
    con, cases = fabriquer(tmp_path, nb_questions=1)
    mesurer(con, cases[(1, 1, 1)], PLEIN, ratio_ext=ANNEAU)
    for j in (0, 2, 3):
        mesurer(con, cases[(1, 1, j)], 0.0)
    assert statuts(grading.corriger_sujet(con, 1)) == ["faux"]


# ------------------------------------------------- décisions manuelles

def test_decision_manuelle_prime_sur_la_mesure(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=2)
    remplir(con, cases, q1=[], q2=[0])
    grading.trancher(con, cases[(1, 1, 0)], "cochee")   # vide -> cochée
    grading.trancher(con, cases[(1, 2, 0)], "vide")     # pleine -> vide
    assert statuts(grading.corriger_sujet(con, 1)) == ["juste", "blanc"]


def test_decision_cochee_prime_sur_l_anneau(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=1)
    mesurer(con, cases[(1, 1, 0)], PLEIN, ratio_ext=ANNEAU)
    mesurer(con, cases[(1, 1, 1)], PLEIN, ratio_ext=ANNEAU,
            decision="cochee")
    for j in (2, 3):
        mesurer(con, cases[(1, 1, j)], 0.0)
    res = grading.corriger_sujet(con, 1)
    assert statuts(res) == ["faux"]
    assert res[0]["questions"][0]["cochees"] == [11]


# ------------------------------------------------ modes auto / manuel

def test_case_douteuse_selon_le_mode(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=2)
    remplir(con, cases)
    douteuse = (C.SEUIL_AUTO + C.SEUIL_COCHEE) / 2      # > coupure auto
    legere = (C.SEUIL_VIDE + C.SEUIL_AUTO) / 2          # < coupure auto
    mesurer(con, cases[(1, 1, 0)], douteuse)
    mesurer(con, cases[(1, 2, 0)], legere)
    assert etat_depuis_ratio(douteuse) == "douteuse"
    assert etat_depuis_ratio(legere) == "douteuse"

    assert statuts(grading.corriger_sujet(con, 1, mode="manuel")) == \
        ["a_reviser", "a_reviser"]
    assert statuts(grading.corriger_sujet(con, 1, mode="auto")) == \
        ["juste", "blanc"]

    grading.trancher(con, cases[(1, 2, 0)], "cochee")
    assert statuts(grading.corriger_sujet(con, 1, mode="manuel")) == \
        ["a_reviser", "juste"]


def test_copie_non_scannee_est_incomplete(tmp_path):
    con, _cases = fabriquer(tmp_path, nb_questions=2)
    r = resultat(grading.corriger_sujet(con, 1))
    assert [q["statut"] for q in r["questions"]] == ["incomplet"] * 2
    assert r["pages_manquantes"] == [1]
    assert r["note"] == 0.0


def test_page_scannee_n_est_plus_manquante(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=1)
    remplir(con, cases, q1=[0])
    con.execute("INSERT INTO pages_scannees VALUES(1, 1, 'x.png')")
    con.commit()
    assert resultat(grading.corriger_sujet(con, 1))["pages_manquantes"] == []


# ----------------------------------------------------- révision, stats

def test_cases_a_reviser(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=3)
    remplir(con, cases, q1=[0], q2=[], q3=[0])
    mesurer(con, cases[(1, 2, 1)], 0.2)                      # douteuse
    mesurer(con, cases[(1, 3, 0)], PLEIN, ratio_ext=ANNEAU)  # entourée
    a_voir = {r["case_id"] for r in grading.cases_a_reviser(con, 1)}
    assert a_voir == {cases[(1, 2, 1)], cases[(1, 3, 0)]}

    grading.trancher(con, cases[(1, 2, 1)], "vide")
    a_voir = {r["case_id"] for r in grading.cases_a_reviser(con, 1)}
    assert a_voir == {cases[(1, 3, 0)]}


def test_lettres_suivent_l_ordre_imprime(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=1)
    # sur la copie, la bonne réponse (id 10) est imprimée en C
    for rid, ordre in ((10, 2), (11, 0), (12, 1), (13, 3)):
        con.execute("UPDATE copie_reponses SET ordre=? WHERE reponse_id=?",
                    (ordre, rid))
    con.commit()
    remplir(con, cases, q1=[0])
    q = resultat(grading.corriger_sujet(con, 1))["questions"][0]
    assert q["lettres"][q["correcte_id"]] == "C"


def test_stats_questions(tmp_path):
    con, cases = fabriquer(tmp_path, nb_questions=2, nb_copies=4)
    remplir(con, cases, 1, q1=[0], q2=[0])
    remplir(con, cases, 2, q1=[0], q2=[1])
    remplir(con, cases, 3, q1=[1], q2=[0, 1])
    remplir(con, cases, 4, q1=[], q2=[0])
    res = grading.corriger_sujet(con, 1)
    stats = {s["num"]: s for s in grading.stats_questions(con, 1, res)}
    assert stats[1]["juste"] == 2 and stats[1]["faux"] == 1
    assert stats[1]["blanc"] == 1 and stats[1]["reussite"] == 0.5
    assert stats[2]["juste"] == 2 and stats[2]["faux"] == 1
    assert stats[2]["multiple"] == 1
