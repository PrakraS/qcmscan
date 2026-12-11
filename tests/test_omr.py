"""Tests de l'analyse des scans : lecture du QR (coins puis page entière),
reconstitution d'un marqueur de coin rogné, leurre d'une case noircie."""

import math

import cv2
import numpy as np
import pytest

from qcmscan import config as C
from qcmscan.omr import (PageIgnoree, lire_qr, mesurer_cases,
                         ordonner_marqueurs, redresser, trouver_marqueurs)
from test_pipeline import dessiner_case, deformer, mm, page_vierge

# Cases près du coin bas-gauche (marqueur centré en 13, 284 mm) : la
# pleine est un leurre plausible quand ce marqueur manque.
PLEINE = {"id": 1, "x_mm": 25.0, "y_mm": 262.0, "taille_mm": C.CASE_MM}
VIDE = {"id": 2, "x_mm": 25.0, "y_mm": 252.0, "taille_mm": C.CASE_MM}


def page(effaces=(), leurre=True):
    img = page_vierge(1, 1, 1)
    for k in effaces:
        cx, cy = C.MARK_CENTERS_TOP[k]
        s = C.MARK_MM / 2 + 1
        cv2.rectangle(img, (mm(cx - s), mm(cy - s)), (mm(cx + s), mm(cy + s)),
                      255, -1)
    if leurre:
        dessiner_case(img, PLEINE["x_mm"], PLEINE["y_mm"], "plein")
        dessiner_case(img, VIDE["x_mm"], VIDE["y_mm"])
    return img


def affine(img, angle=1.5, dx=12, dy=-8):
    """Scan à plat légèrement de travers : rotation et décalage."""
    h, w = img.shape
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    M[:, 2] += (dx, dy)
    return cv2.warpAffine(img, M, (w, h), borderValue=255)


def tourner(img, sens):
    return {"droit": img, "180": cv2.rotate(img, cv2.ROTATE_180),
            "90": cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)}[sens]


def distance_max(a, b):
    return max(math.hypot(p[0] - q[0], p[1] - q[1]) for p, q in zip(a, b))


def mesures_apres_redressement(img):
    *_, qr = lire_qr(img)
    marqueurs, reconstitue = trouver_marqueurs(img)
    rect = redresser(img, ordonner_marqueurs(marqueurs, qr))
    m = mesurer_cases(rect, [PLEINE, VIDE])
    return m[1][0], m[2][0], reconstitue


# ------------------------------------------------------------------- QR

@pytest.mark.parametrize("sens", ["droit", "180", "90"])
def test_qr_lu_dans_un_coin(sens):
    s, c, p, gen, centre = lire_qr(tourner(page_vierge(1, 7, 2), sens))
    assert (s, c, p, gen) == (1, 7, 2, None)


def test_qr_hors_des_coins_lu_sur_la_page_entiere():
    img = page_vierge(1, 3, 1)
    x0, y0 = mm(C.QR_POS_PDF[0]), mm(297 - C.QR_POS_PDF[1] - C.QR_SIZE_MM)
    side = mm(C.QR_SIZE_MM)
    qr = img[y0:y0 + side, x0:x0 + side].copy()
    img[y0:y0 + side, x0:x0 + side] = 255
    cy, cx = img.shape[0] // 2, img.shape[1] // 2
    img[cy:cy + side, cx:cx + side] = qr
    s, c, p, _gen, (qx, qy) = lire_qr(img)
    assert (s, c, p) == (1, 3, 1)
    assert abs(qx - (cx + side / 2)) < 10 and abs(qy - (cy + side / 2)) < 10


def test_page_sans_qr():
    with pytest.raises(PageIgnoree, match="QR"):
        lire_qr(np.full((2339, 1654), 255, np.uint8))


# ------------------------------------------------------------ marqueurs

def test_page_intacte_avec_leurre_non_reconstituee():
    pleine, vide, reconstitue = mesures_apres_redressement(affine(page()))
    assert not reconstitue
    assert pleine > 0.9 and vide < 0.05


@pytest.mark.parametrize("sens", ["droit", "180", "90"])
@pytest.mark.parametrize("k", range(4))
def test_marqueur_efface_reconstitue(k, sens):
    intact = tourner(affine(page(leurre=False)), sens)
    attendus, rec = trouver_marqueurs(intact)
    assert not rec
    abime = tourner(affine(page(effaces=[k], leurre=False)), sens)
    obtenus, rec = trouver_marqueurs(abime)
    assert rec
    assert distance_max(attendus, obtenus) < 3          # pixels à 200 dpi


@pytest.mark.parametrize("sens", ["droit", "180", "90"])
def test_leurre_ecarte_quand_le_marqueur_manque(sens):
    """Marqueur bas-gauche absent : la case noircie voisine serait prise
    pour lui ; elle doit être écartée et les mesures rester justes."""
    img = tourner(affine(page(effaces=[2])), sens)
    pleine, vide, reconstitue = mesures_apres_redressement(img)
    assert reconstitue
    assert pleine > 0.9 and vide < 0.05


def test_perspective_legere_tolere():
    """Perspective synthétique des tests de bout en bout : la
    reconstitution reste à moins de 1,5 mm de la vraie position."""
    attendus, _ = trouver_marqueurs(deformer(page(leurre=False)))
    obtenus, rec = trouver_marqueurs(deformer(page(effaces=[3],
                                                   leurre=False)))
    assert rec
    assert distance_max(attendus, obtenus) < 1.5 * C.SCAN_DPI / 25.4


def test_deux_marqueurs_manquants_page_ignoree():
    with pytest.raises(PageIgnoree, match="marqueurs"):
        trouver_marqueurs(affine(page(effaces=[0, 3], leurre=False)))
