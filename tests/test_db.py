"""Tests de la persistance : migrations des anciennes bases, édition des
questions déjà imprimées, import de questions."""

import sqlite3

import pytest

from qcmscan import db

# Schéma de la toute première version publiée (commit 35a786b), avant
# toutes les migrations : sans niveaux, malus, ratio_ext, dates de cycle
# de vie, numéro de génération, table resultats ni table niveaux.
SCHEMA_V0 = """
CREATE TABLE questions (id INTEGER PRIMARY KEY,
    chapitre TEXT NOT NULL DEFAULT '', enonce TEXT NOT NULL,
    actif INTEGER NOT NULL DEFAULT 1);
CREATE TABLE reponses (id INTEGER PRIMARY KEY,
    question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    texte TEXT NOT NULL, correcte INTEGER NOT NULL DEFAULT 0,
    ordre INTEGER NOT NULL DEFAULT 0);
CREATE TABLE classes (id INTEGER PRIMARY KEY, nom TEXT NOT NULL);
CREATE TABLE eleves (id INTEGER PRIMARY KEY,
    classe_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
    nom TEXT NOT NULL, prenom TEXT NOT NULL DEFAULT '');
CREATE TABLE sujets (id INTEGER PRIMARY KEY, titre TEXT NOT NULL,
    classe_id INTEGER NOT NULL REFERENCES classes(id),
    date_creation TEXT NOT NULL DEFAULT (date('now')),
    points_defaut REAL NOT NULL DEFAULT 1.0,
    coef_actifs INTEGER NOT NULL DEFAULT 0,
    etat TEXT NOT NULL DEFAULT 'brouillon');
CREATE TABLE sujet_questions (
    sujet_id INTEGER NOT NULL REFERENCES sujets(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id),
    ordre INTEGER NOT NULL, points REAL NOT NULL DEFAULT 1.0,
    PRIMARY KEY (sujet_id, question_id));
CREATE TABLE copies (id INTEGER PRIMARY KEY,
    sujet_id INTEGER NOT NULL REFERENCES sujets(id) ON DELETE CASCADE,
    eleve_id INTEGER NOT NULL REFERENCES eleves(id) ON DELETE CASCADE,
    numero INTEGER NOT NULL, nb_pages INTEGER NOT NULL DEFAULT 0);
CREATE TABLE copie_questions (
    copie_id INTEGER NOT NULL REFERENCES copies(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id),
    ordre INTEGER NOT NULL, PRIMARY KEY (copie_id, question_id));
CREATE TABLE copie_reponses (
    copie_id INTEGER NOT NULL REFERENCES copies(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id),
    reponse_id INTEGER NOT NULL REFERENCES reponses(id),
    ordre INTEGER NOT NULL,
    PRIMARY KEY (copie_id, question_id, reponse_id));
CREATE TABLE cases (id INTEGER PRIMARY KEY,
    copie_id INTEGER NOT NULL REFERENCES copies(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES questions(id),
    reponse_id INTEGER NOT NULL REFERENCES reponses(id),
    page INTEGER NOT NULL, x_mm REAL NOT NULL, y_mm REAL NOT NULL,
    taille_mm REAL NOT NULL);
CREATE TABLE mesures (
    case_id INTEGER PRIMARY KEY REFERENCES cases(id) ON DELETE CASCADE,
    ratio REAL NOT NULL, etat TEXT NOT NULL, decision TEXT, crop BLOB);
CREATE TABLE pages_scannees (
    copie_id INTEGER NOT NULL REFERENCES copies(id) ON DELETE CASCADE,
    page INTEGER NOT NULL, image_path TEXT NOT NULL,
    PRIMARY KEY (copie_id, page));
CREATE TABLE settings (cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);

INSERT INTO questions(id, chapitre, enonce) VALUES (1, 'Suites', 'Q1');
INSERT INTO reponses VALUES (10, 1, 'a', 1, 0), (11, 1, 'b', 0, 1);
INSERT INTO classes VALUES (1, '1G1');
INSERT INTO eleves VALUES (1, 1, 'DUPONT', 'Alice');
INSERT INTO sujets(id, titre, classe_id, etat) VALUES (1, 'Interro', 1, 'genere');
INSERT INTO sujet_questions VALUES (1, 1, 0, 1.0);
INSERT INTO copies VALUES (1, 1, 1, 1, 1);
INSERT INTO copie_questions VALUES (1, 1, 0);
INSERT INTO copie_reponses VALUES (1, 1, 10, 0), (1, 1, 11, 1);
INSERT INTO cases VALUES (100, 1, 1, 10, 1, 20, 50, 4.5),
                         (101, 1, 1, 11, 1, 20, 60, 4.5);
INSERT INTO mesures VALUES (100, 0.9, 'cochee', NULL, NULL);
INSERT INTO settings VALUES ('theme', 'sombre');
"""


def colonnes(con, table):
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


@pytest.fixture
def base_v0(tmp_path):
    chemin = tmp_path / "ancienne.db"
    brut = sqlite3.connect(chemin)
    brut.executescript(SCHEMA_V0)
    brut.commit()
    brut.close()
    return chemin


# ----------------------------------------------------------- migrations

def test_migration_ajoute_toutes_les_colonnes(base_v0):
    con = db.connect(base_v0)
    assert {"malus_actif", "malus", "generation", "date_generation",
            "date_scan", "date_correction",
            "mode_correction"} <= colonnes(con, "sujets")
    assert "niveau" in colonnes(con, "questions")
    assert "niveau" in colonnes(con, "classes")
    assert "ratio_ext" in colonnes(con, "mesures")
    tables = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"niveaux", "resultats"} <= tables


def test_migration_conserve_les_donnees(base_v0):
    con = db.connect(base_v0)
    s = con.execute("SELECT * FROM sujets WHERE id=1").fetchone()
    assert s["titre"] == "Interro" and s["etat"] == "genere"
    assert s["malus_actif"] == 0 and s["malus"] == 0.5
    assert s["generation"] == 0
    m = con.execute("SELECT * FROM mesures WHERE case_id=100").fetchone()
    assert m["ratio"] == 0.9 and m["ratio_ext"] == 0
    q = con.execute("SELECT * FROM questions WHERE id=1").fetchone()
    assert q["niveau"] == "" and q["chapitre"] == "Suites"
    assert db.get_setting(con, "theme") == "sombre"
    assert db.liste_niveaux(con)[:len(db.NIVEAUX_DEFAUT)] == \
        list(db.NIVEAUX_DEFAUT)


def test_migration_idempotente(base_v0):
    db.connect(base_v0).close()
    con = db.connect(base_v0)          # deuxième ouverture : rien à faire
    assert con.execute("SELECT COUNT(*) FROM niveaux").fetchone()[0] == \
        len(db.NIVEAUX_DEFAUT)
    assert con.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 1


def test_base_migree_utilisable_pour_la_notation(base_v0):
    """Une copie scannée avant les migrations se corrige encore."""
    from qcmscan import grading
    con = db.connect(base_v0)
    con.execute("INSERT INTO mesures(case_id, ratio, etat) "
                "VALUES(101, 0.0, 'vide')")
    con.commit()
    res = grading.corriger_sujet(con, 1)
    assert [q["statut"] for q in res[0]["questions"]] == ["juste"]


def test_ancienne_base_et_nouvelle_ont_le_meme_schema(base_v0, tmp_path):
    migree = db.connect(base_v0)
    neuve = db.connect(tmp_path / "neuve.db")
    tables = [r[0] for r in neuve.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")]
    for t in tables:
        assert colonnes(migree, t) == colonnes(neuve, t), t


# ---------------------------------------------- questions déjà imprimées

def test_modifier_une_question_imprimee_garde_les_ids(base_v0):
    con = db.connect(base_v0)
    db.sauver_question(con, 1, "Suites", "Q1 corrigée",
                       [("a bis", False), ("b bis", True)])
    reps = db.reponses_de(con, 1)
    assert [r["id"] for r in reps] == [10, 11]
    assert [r["texte"] for r in reps] == ["a bis", "b bis"]
    assert [r["correcte"] for r in reps] == [0, 1]


def test_ajouter_une_reponse_a_une_question_imprimee_est_refuse(base_v0):
    con = db.connect(base_v0)
    with pytest.raises(ValueError, match="copies déjà générées"):
        db.sauver_question(con, 1, "Suites", "Q1",
                           [("a", True), ("b", False), ("c", False)])
    # rien n'a bougé
    assert [r["id"] for r in db.reponses_de(con, 1)] == [10, 11]
    assert con.execute("SELECT enonce FROM questions WHERE id=1"
                       ).fetchone()[0] == "Q1"


def test_question_libre_peut_changer_de_nombre_de_reponses(tmp_path):
    con = db.connect(tmp_path / "t.db")
    qid = db.sauver_question(con, None, "C", "E", [("a", True), ("b", False)])
    db.sauver_question(con, qid, "C", "E",
                       [("a", True), ("b", False), ("c", False)])
    assert len(db.reponses_de(con, qid)) == 3


def test_detruire_une_question_utilisee_est_refuse(base_v0):
    con = db.connect(base_v0)
    with pytest.raises(ValueError, match="utilisée"):
        db.detruire_question(con, 1)
    assert con.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 1


def test_niveau_saisi_rejoint_le_catalogue(tmp_path):
    con = db.connect(tmp_path / "t.db")
    db.sauver_question(con, None, "C", "E", [("a", True), ("b", False)],
                       niveau="BTS")
    assert "BTS" in db.liste_niveaux(con)


# ----------------------------------------------------- import de questions

def test_parser_questions_texte():
    texte = """[1SPE | Dérivation]
Soit $f(x)=x^2$. Que vaut $f'(x)$ ?
* $2x$
- $x$
- $x^2$ et une réponse
  qui continue

Énoncé sans en-tête
- faux
* juste"""
    qs = db.parser_questions_texte(texte, chapitre_defaut="Défaut")
    assert len(qs) == 2
    assert qs[0]["niveau"] == "1SPE" and qs[0]["chapitre"] == "Dérivation"
    assert [r["correcte"] for r in qs[0]["reponses"]] == [True, False, False]
    assert qs[0]["reponses"][2]["texte"] == "$x^2$ et une réponse qui continue"
    assert qs[1]["chapitre"] == "Défaut"
    assert [r["correcte"] for r in qs[1]["reponses"]] == [False, True]


def test_parser_refuse_un_bloc_sans_reponse():
    with pytest.raises(ValueError, match="Bloc 1"):
        db.parser_questions_texte("Un énoncé tout seul")


def test_importer_ignore_les_doublons(tmp_path):
    con = db.connect(tmp_path / "t.db")
    data = [{"chapitre": "C", "niveau": "1SPE", "enonce": "E",
             "reponses": [{"texte": "a", "correcte": True},
                          {"texte": "b", "correcte": False}]}]
    assert db.importer_questions(con, data) == (1, 0)
    assert db.importer_questions(con, data) == (0, 1)
    assert db.exporter_questions(con) == data


@pytest.mark.parametrize("reponses, message", [
    ([{"texte": "a", "correcte": True}], "moins de deux"),
    ([{"texte": "a", "correcte": True}, {"texte": "b", "correcte": True}],
     "exactement une"),
    ([{"texte": "a"}, {"texte": "b"}], "exactement une"),
])
def test_importer_valide_les_questions(tmp_path, reponses, message):
    con = db.connect(tmp_path / "t.db")
    with pytest.raises(ValueError, match=message):
        db.importer_questions(con, [{"enonce": "E", "reponses": reponses}])
    assert con.execute("SELECT COUNT(*) FROM questions").fetchone()[0] == 0
