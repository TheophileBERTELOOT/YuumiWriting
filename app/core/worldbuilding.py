from __future__ import annotations

import json
import os
import tempfile
import re
from pathlib import Path

WORLD_DIRNAME = "Worldbuilding"
DEFAULT_FOLDERS = ("Intrigue", "Personnages", "Lieux", "Histoire", "Sociétés", "Croyances", "Magie", "Recherches")

# Chaque type de fiche fournit une trame adaptée ; les rubriques organisent l'arbre.
NODE_TYPES = {
    "rubrique": ("Rubrique", None),
    "note": ("Note libre", ""),
    "graphe": ("Graphe", ""),
    "frise": ("Frise chronologique", ""),
    "hierarchie": ("Hiérarchie", ""),
    "tableau": ("Tableau", ""),
    "image": ("Image", ""),
    "personnage": ("Personnage", "## Identité\n\n## Motivations\n\n## Relations\n\n## Évolution\n"),
    "lieu": ("Lieu", "## Description\n\n## Histoire\n\n## Habitants et usages\n\n## Rôle dans l'intrigue\n"),
    "intrigue": ("Intrigue", "## Prémisse\n\n## Enjeux et conflit\n\n## Étapes\n\n## Dénouement\n"),
    "divinite": ("Divinité", "## Identité et attributs\n\n## Mythes\n\n## Culte et influence\n"),
    "magie": ("Magie", "## Principes\n\n## Limites et coût\n\n## Usages et conséquences\n"),
    "organisation": ("Organisation", "## Rôle et objectifs\n\n## Membres et fonctionnement\n\n## Alliances et conflits\n"),
    "evenement": ("Événement", "## Contexte\n\n## Déroulement\n\n## Conséquences\n"),
    "culture": ("Culture", "## Valeurs et coutumes\n\n## Vie quotidienne\n\n## Histoire et relations\n"),
    "objet": ("Objet", "## Description\n\n## Origine\n\n## Usages et importance\n"),
}

# Identifiants stables : les libellés peuvent évoluer sans perdre les validations.
CHECKLIST = (
    ("intrigue", "Intrigue", (
        ("premisse", "Prémisse et thèmes", ()),
        ("conflit", "Conflit central et enjeux", ()),
        ("structure", "Structure, rythme et dénouement", ()),
        ("personnages", "Personnages", (
            ("protagonistes", "Protagonistes et motivations", ()),
            ("antagonistes", "Antagonistes et oppositions", ()),
            ("arcs", "Évolution des personnages", ()),
            ("relations", "Relations entre les personnages", ()),
        )),
        ("sous_intrigues", "Sous-intrigues et liens avec l'intrigue principale", ()),
    )),
    ("lieux", "Lieux et géographie", (
        ("geographie", "Géographie, climat et environnement", ()),
        ("lieux_importants", "Lieux importants et leur rôle dans l'histoire", ()),
        ("voyages", "Distances, voyages et frontières", ()),
    )),
    ("histoire", "Histoire de l'univers", (
        ("passe", "Origines et événements marquants", ()),
        ("heritage", "Conséquences du passé et mémoire collective", ()),
    )),
    ("societes", "Peuples et sociétés", (
        ("cultures", "Cultures, langues et coutumes", ()),
        ("pouvoir", "Pouvoir, lois et institutions", ()),
        ("economie", "Économie, ressources et vie quotidienne", ()),
        ("conflits_sociaux", "Alliances, tensions et conflits", ()),
    )),
    ("croyances", "Croyances et divinités", (
        ("divinites", "Divinités, mythes et origines", ()),
        ("pratiques", "Cultes, rites et influence sur la société", ()),
    )),
    ("magie", "Magie et technologies", (
        ("regles", "Règles, limites et coût", ()),
        ("acces", "Accès, usages et conséquences", ()),
    )),
    ("coherence", "Cohérence et préparation", (
        ("regles_univers", "Cohérence des règles et des événements", ()),
        ("revelations", "Informations révélées au lecteur", ()),
        ("questions", "Questions à résoudre et recherches", ()),
    )),
)


class WorldbuildingStore:
    def __init__(self, project_root: Path) -> None:
        self.root = project_root.resolve() / WORLD_DIRNAME
        self.checklist_path = self.root / ".checklist.json"
        self.tree_path = self.root / ".arbre.json"

    def initialize(self) -> None:
        if self.root.exists():
            return
        self.root.mkdir(parents=True)
        for name in DEFAULT_FOLDERS:
            (self.root / name).mkdir()

    def load_completed(self) -> set[str]:
        if not self.checklist_path.exists():
            return set()
        data = json.loads(self.checklist_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("completed"), list) or not all(isinstance(item, str) for item in data["completed"]):
            raise ValueError("Le fichier de checklist est invalide.")
        return set(data["completed"])

    def save_completed(self, completed: set[str]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as temp:
                temp_path = Path(temp.name)
                json.dump({"completed": sorted(completed)}, temp, ensure_ascii=False, indent=2)
                temp.write("\n")
            os.replace(temp_path, self.checklist_path)
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink()

    def load_tree(self) -> dict:
        if not self.tree_path.exists():
            completed = self.load_completed()
            def convert(entries, inherited=False):
                return [dict(id=key, name=name, type="rubrique" if children else "note",
                             done=key in completed or inherited,
                             children=convert(children, inherited or key in completed))
                        for key, name, children in entries]
            return dict(id="root", name="Mon univers", type="rubrique", done=False,
                        children=convert(CHECKLIST))
        data = json.loads(self.tree_path.read_text(encoding="utf-8"))
        seen = set()
        def validate(node):
            if not isinstance(node, dict) or not all(key in node for key in ("id", "name", "type", "done", "children")):
                raise ValueError("Format d'arbre invalide.")
            key = node["id"]
            if (not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", key)
                    or key in seen or not isinstance(node["name"], str) or not node["name"].strip()
                    or not isinstance(node["type"], str) or node["type"] not in NODE_TYPES or not isinstance(node["done"], bool)
                    or not isinstance(node["children"], list)):
                raise ValueError("Nœud invalide dans l'arbre.")
            seen.add(key)
            for child in node["children"]:
                validate(child)
        validate(data)
        return data

    def save_tree(self, tree: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root, delete=False) as temp:
                temp_path = Path(temp.name)
                json.dump(tree, temp, ensure_ascii=False, indent=2)
                temp.write("\n")
            os.replace(temp_path, self.tree_path)
        finally:
            if temp_path is not None and temp_path.exists():
                temp_path.unlink()
