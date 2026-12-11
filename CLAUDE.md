# QCMScan — guide pour les sessions Claude

Application Windows (PySide6) de QCM papier corrigés par scan, pour
enseignants. Tout en français : interface, commentaires, commits.

## Architecture

- `qcmscan/db.py` — persistance SQLite (schéma + `_migrer()` pour les
  bases existantes : toute nouvelle colonne passe par une migration).
- `qcmscan/latexgen.py` — génération LaTeX des copies (pdflatex, QR par
  copie/page, positions des cases lues dans le `.aux`).
- `qcmscan/omr.py` — analyse des scans : QR (identité + génération),
  marqueurs de coin, homographie, taux d'encre intérieur (`ratio`) et
  autour (`ratio_ext`, cases entourées = annulées).
- `qcmscan/grading.py` — notation (une bonne réponse ; malus optionnel ;
  départage des multiples par `ratio_ext` ; décision manuelle prime).
- `qcmscan/ui/` — pages Qt : `evaluations_page.py` (un sujet de bout en
  bout, quatre étapes en onglets : Composer, Copies, Correction,
  Résultats ; étapes grisées tant qu'impossibles, ouverture sur l'étape
  où en est le sujet), dont les deux dernières viennent de
  `correction_page.py` ; `questions_page.py` (banque), `classes_page.py`.
  `theme.py` (deux palettes + QSS généré), `widgets.py` (délégué deux
  lignes `ListeDeuxLignes`, `Worker` threads).
- Notes : toujours calculées en mode « auto » (les décisions de la
  vérification manuelle priment), recalculées et archivées après chaque
  analyse ou vérification ; plus de bouton « Calculer ».
- `qcmscan/version.py` — version unique + dépôt ; `maj.py` — mise à
  jour en un clic (release GitHub → installation silencieuse).

## Commandes

- Lancer : `python main.py` (ou `QCMScan.pyw` sans console). Sur un
  poste où `python` ouvre le Microsoft Store, utiliser `py`.
- Dépendances de dev : `pip install -r requirements-dev.txt` (pytest).
- Tests : `python -m pytest -q` lance tout : notation (`test_grading`),
  base et migrations (`test_db`), OMR (`test_omr`), mises à jour
  (`test_maj`), LaTeX (`test_latexgen`) et les deux boucles de bout en
  bout (`test_pipeline` synthétique, `test_generation` réelle, sautée
  sans pdflatex). Les deux dernières restent lançables seules.
- CI : `tests.yml` à chaque push (Windows : pytest + `--autotest` ;
  Linux : `test_generation` avec TeX Live). `release.yml` relance les
  tests avant de construire.
- Publier : monter `__version__` dans `qcmscan/version.py`, committer,
  `git tag vX.Y.Z && git push && git push --tags` — le workflow
  `release.yml` teste, construit, vérifie `--autotest`, publie
  l'installateur **et son empreinte `.sha256`** (exigée par `maj.py`).

## Conventions et pièges

- **Jamais de données dans le dépôt** : base en `%APPDATA%\QCMScan`,
  PDF générés dans `Documents\QCMScan` (gitignorés ; attention, sur le
  poste de dev `Documents\qcmscan` == `Documents\QCMScan`, casse
  ignorée par Windows).
- Les copies imprimées référencent les ids de `reponses` : ne jamais
  supprimer/recréer des réponses d'une question générée (modification
  en place dans `sauver_question`).
- Régénérer un sujet incrémente `sujets.generation` (portée par le QR) ;
  les scans d'une génération périmée sont rejetés à l'analyse.
- L'auto-enregistrement (sujets, questions) a des garde-fous : sujet
  généré = composition verrouillée sans clic explicite ; sujet supprimé
  = ne rien re-sauver. Y penser à chaque nouveau flux.
- UI : boutons secondaires discrets, un seul « primaire » par zone ;
  pas d'icônes ; couleurs uniquement via `theme.palette` (deux thèmes).
- pdflatex : toujours `creationflags=_SANS_CONSOLE` (sinon fenêtres de
  console en cascade sous .pyw) ; paquets des questions dans
  `PAQUETS_QUESTIONS` (chargés pour les copies ET l'aperçu).
- Nouvelle colonne ou table : ajouter la migration dans `_migrer()` ;
  `test_db.py` compare le schéma d'une base de la v1.0.0 migrée à
  celui d'une base neuve et échoue si une migration manque.
- `cv2.imwrite`/`cv2.imread` échouent en silence sur un chemin non
  ASCII (profil Windows « Hélène ») : encoder avec `cv2.imencode` et
  écrire les octets en Python.
- `omr.analyser_pdfs` analyse les pages en parallèle (threads) ; seul
  le fil appelant touche la base et pdfium (non réentrant).
- Tout `Worker` (QThread) est attendu à la sortie
  (`Worker.attendre_tous`) : un QThread détruit en cours d'exécution
  fait planter Python (0xC0000409).
- Vérifier les changements sur une **copie** de la base réelle
  (`%APPDATA%\QCMScan\qcmscan.db`), jamais dessus directement ; pour
  l'OMR, monkeypatcher `omr.scans_dir` et `paths.sujets_root`.
