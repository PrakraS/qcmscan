"""Tests des validations avant compilation LaTeX."""

import pytest

from qcmscan.latexgen import (PAQUETS_QUESTIONS, LatexError, paquets_apercu,
                              verifier_texte_question)


def test_apercu_allege_sans_tikz():
    p = paquets_apercu(r"Soit $f(x)=x^2$.", "$2x$", "$x$")
    assert r"\usepackage{tikz}" not in p
    assert r"\usepackage{tkz-tab}" not in p
    assert r"\usepackage{amsmath,amssymb}" in p


@pytest.mark.parametrize("enonce, reponse", [
    (r"\begin{tikzpicture}\draw (0,0)--(1,1);\end{tikzpicture}", "a"),
    (r"\tikz \draw (0,0) circle (1);", "a"),
    (r"\begin{tikzpicture}\tkzTabInit{$x$/1}{$0$,$1$}\end{tikzpicture}", "a"),
    ("Énoncé", r"\textcolor{red}{rouge}"),
    ("Énoncé", r"\pgfmathparse{2+2}\pgfmathresult"),
])
def test_apercu_complet_si_tikz_ou_couleur(enonce, reponse):
    assert paquets_apercu(enonce, reponse) == PAQUETS_QUESTIONS


def test_ampersand_literal_is_reported():
    with pytest.raises(LatexError, match="non échappé"):
        verifier_texte_question("SVT & maths", "La réponse 1")


def test_escaped_ampersand_is_accepted():
    verifier_texte_question(r"SVT \& maths", "La réponse 1")


def test_ampersand_after_two_backslashes_is_reported():
    with pytest.raises(LatexError, match="non échappé"):
        verifier_texte_question(r"texte\\&", "La réponse 1")


def test_ampersand_accepted_inside_array():
    verifier_texte_question(
        r"$\begin{array}{|c|c|} \hline x & 1 \\ \hline \end{array}$",
        "L'énoncé")


def test_ampersand_accepted_with_tkztab():
    verifier_texte_question(
        r"\tkzTabInit{$x$/1}{$-\infty$,$+\infty$} avec x & y", "L'énoncé")


def test_ampersand_accepted_inside_cases():
    verifier_texte_question(
        r"$f(x)=\begin{cases} 1 & x>0 \\ 0 & sinon \end{cases}$",
        "L'énoncé")
