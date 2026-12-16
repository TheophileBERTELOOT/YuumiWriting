# AuthorTool — éditeur de roman modulaire

Prototype Python/PySide6 d'un éditeur de texte pour roman avec :

- barre d'outils en haut ;
- arborescence de fichiers à gauche ;
- éditeur central ;
- indicateurs d'écriture à droite ;
- architecture modulaire pour ajouter des analyseurs de style.

Les menus suivent les étapes du livre : **Univers et planification** ouvre un
espace séparé, avec une carte de l'univers enregistrée par projet, une arborescence
de notes dans le dossier `Worldbuilding` et l'accès au graphe existant. Sélectionnez
une carte pour ajouter, modifier ou supprimer une branche, ou pour la valider.
Les types de fiches (personnage, lieu, intrigue et autres) proposent chacun une
trame de notes. Les types graphe, frise chronologique, hiérarchie, tableau et image
ouvrent chacun leur outil. Dans les champs de texte, tapez `#` pour insérer une
référence vers un élément de la carte ; un clic permet de l'ouvrir. Les rubriques
servent à organiser l'arbre. La validation d'une
branche s'applique à tous ses descendants. Les dossiers et éléments proposés sont
à adapter au roman.

Le bouton **Exporter le rapport PDF** rassemble la carte, les fiches, les outils
enregistrés et les autres notes de planification. Son sommaire et les références
pointent vers les sections correspondantes. Si des documents ouverts ont des
modifications non enregistrées, l'application propose de les sauvegarder avant l'export.

Les notes de worldbuilding acceptent le Markdown : titres, texte en gras ou en
italique, listes, citations, liens, images et tableaux. Le bouton **Aperçu Markdown**
affiche le rendu sans modifier le fichier ; **Modifier le texte** permet de revenir
à la saisie. Les chemins d'images relatifs partent du dossier de la note. Le rapport
PDF reprend la mise en forme Markdown et les références vers la carte.
**Écriture** regroupe les statistiques du texte, la progression et
les exports ; **Édition** rassemble les outils de révision, les analyses et le
suivi des chapitres. Le menu **Ventes** réserve une place aux futurs outils.
Les statistiques d'écriture et d'édition s'ouvrent séparément depuis leur menu.

Dans la fenêtre **Graphe**, le bouton **Exporter en HTML** crée un fichier autonome
à ouvrir dans un navigateur, même sans connexion Internet. Il conserve les positions,
les couleurs et les notes du graphe. Cliquez sur les nœuds ou les liens pour consulter
leurs informations, glissez les nœuds pour les déplacer et le fond pour naviguer,
ou utilisez la molette et les boutons pour zoomer. **Tout afficher** recadre le graphe
et **Positions initiales** rétablit la disposition exportée.

## Installation

```bash
cd author_tool
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
# .venv\Scripts\activate  # Windows
pip install -r requirements.txt
python main.py
```

## Structure

```text
author_tool/
├── main.py
├── requirements.txt
├── app/
│   ├── core/
│   │   ├── document_manager.py
│   │   └── settings.py
│   ├── analysis/
│   │   ├── analyzer_base.py
│   │   ├── basic_stats.py
│   │   └── registry.py
│   ├── ui/
│   │   ├── editor.py
│   │   ├── file_tree.py
│   │   ├── indicators_panel.py
│   │   └── main_window.py
│   └── utils/
│       └── text.py
```
