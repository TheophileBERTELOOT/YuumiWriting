from __future__ import annotations

import html
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlparse

from PySide6.QtCore import QMarginsF, QUrl
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPdfWriter, QTextDocument

from app.core.worldbuilding import NODE_TYPES, WorldbuildingStore
from app.ui.worldbuilding_references import REFERENCE


def walk(node):
    yield node
    for child in node["children"]:
        yield from walk(child)


def complete(node):
    return all(complete(child) for child in node["children"]) if node["children"] else node["done"]


class WorldbuildingReport:
    def __init__(self, store: WorldbuildingStore, tree: dict):
        self.store = store
        self.tree = tree
        self.nodes = {node["id"]: node for node in walk(tree)}
        self.images = {}

    def text(self, text):
        text = str(text)
        pieces = []
        last = 0
        for match in REFERENCE.finditer(text):
            pieces.append(html.escape(text[last:match.start()]))
            key = match.group(2)
            label = html.escape(self.nodes[key]["name"] if key in self.nodes else match.group(1))
            pieces.append(f'<a href="#node-{key}">{label}</a>' if key in self.nodes else f"{label} (référence introuvable)")
            last = match.end()
        pieces.append(html.escape(text[last:]))
        return "".join(pieces).replace("\n", "<br>")

    def read_json(self, path):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError(f"Impossible de lire {path.name} : {exc}") from exc

    def text_content(self, path):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"Impossible de lire {path.name} : {exc}") from exc
        if not text.strip():
            return "<p><i>Fiche vide.</i></p>"
        document = QTextDocument()
        document.setMarkdown(text)
        generated = document.toHtml()
        match = re.search(r"<body\b[^>]*>(.*)</body>", generated, re.DOTALL)
        body = match.group(1) if match else ""

        def reference_link(match):
            key = match.group(1)
            node = self.nodes.get(key)
            if node is None:
                return re.sub(r"<[^>]*>", "", match.group(2)) + " (référence introuvable)"
            return f'<a href="#node-{key}">{html.escape(node["name"])}</a>'

        body = re.sub(r'#?<a href="yuumi:([a-zA-Z0-9_-]+)">(.*?)</a>', reference_link, body, flags=re.DOTALL)

        def embed_image(match):
            url = html.unescape(match.group(1))
            parsed = urlparse(url)
            if parsed.scheme not in ("", "file"):
                return match.group(0)
            image_path = Path(unquote(parsed.path))
            if not image_path.is_absolute():
                image_path = path.parent / image_path
            image = QImage(str(image_path))
            if image.isNull():
                return match.group(0)
            if image.width() > 600 or image.height() > 700:
                from PySide6.QtCore import Qt
                image = image.scaled(600, 700, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            name = hashlib.sha256(str(image_path.resolve()).encode("utf-8")).hexdigest()
            resource = f"yuumi-note-image:{name}"
            self.images[resource] = image
            return f'src="{resource}" width="{image.width()}" height="{image.height()}"'

        return re.sub(r'src="([^"]+)"', embed_image, body)

    def content(self, node):
        key, kind = node["id"], node["type"]
        if kind == "rubrique":
            return ""
        objects = self.store.root / "Objets"
        if kind not in {"graphe", "frise", "hierarchie", "tableau", "image"}:
            path = self.store.root / "Fiches" / f"{key}.md"
            return self.text_content(path) if path.exists() else "<p><i>Aucune fiche enregistrée.</i></p>"
        path = objects / f"{key}.{kind}.json"
        if not path.exists():
            return "<p><i>Aucun contenu enregistré.</i></p>"
        data = self.read_json(path)
        try:
            if kind == "graphe":
                nodes, edges = data["nodes"], data["edges"]
                names = {str(item["id"]): item.get("name", "") for item in nodes}
                result = ["<h3>Nœuds du graphe</h3>"]
                for item in nodes:
                    result.append(f"<p><b>{self.text(item.get('name', ''))}</b> · {self.text(item.get('type', ''))}<br>{self.text(item.get('text', ''))}</p>")
                result.append("<h3>Relations</h3>")
                for edge in edges:
                    result.append(f"<p><b>{self.text(names.get(str(edge['source']), edge['source']))} → {self.text(names.get(str(edge['target']), edge['target']))}</b> · {self.text(edge.get('type', ''))}<br>{self.text(edge.get('text', ''))}</p>")
                return "".join(result)
            if kind == "frise":
                return "".join(f"<p><b>{self.text(event['date'] or 'Date à préciser')} — {self.text(event['name'])}</b><br>{self.text(event['detail'])}</p>" for event in data["events"]) or "<p><i>Aucun événement.</i></p>"
            if kind == "hierarchie":
                def branch(items):
                    return "<ul>" + "".join(f"<li>{self.text(item['name'])}{branch(item['children']) if item['children'] else ''}</li>" for item in items) + "</ul>"
                return branch(data["items"]) if data["items"] else "<p><i>Hiérarchie vide.</i></p>"
            if kind == "tableau":
                headers = "".join(f"<th>{self.text(col)}</th>" for col in data["columns"])
                rows = "".join("<tr>" + "".join(f"<td>{self.text(cell)}</td>" for cell in row) + "</tr>" for row in data["rows"])
                return f'<table border="1" cellspacing="0" cellpadding="5"><tr>{headers}</tr>{rows}</table>'
            if not data["has_image"]:
                return "<p><i>Aucune image.</i></p>"
            name = data.get("file", f"{key}.image")
            if not isinstance(name, str) or Path(name).name != name or not name.startswith(f"{key}.image"):
                raise ValueError("Chemin d'image invalide")
            image = QImage(str(objects / name))
            if image.isNull():
                raise ValueError("Image introuvable ou illisible")
            if image.width() > 600 or image.height() > 700:
                from PySide6.QtCore import Qt
                image = image.scaled(600, 700, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            url = f"yuumi-image:{key}"
            self.images[url] = image
            return f'<p><img src="{url}" width="{image.width()}" height="{image.height()}"></p>'
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
            raise ValueError(f"Contenu invalide dans {path.name} : {exc}") from exc

    def html(self):
        self.images = {}
        result = ['<html><head><style>body { font-family: sans-serif; color: #202c3e; font-size: 10pt; } h1 { color: #274b61; } h2 { color: #246a56; margin-top: 22px; } h3 { color: #365b6e; } a { color: #256a96; } th { background-color: #dceae4; }</style></head><body>',
                  '<h1>Rapport de worldbuilding</h1>', '<p>Organisation, contenu et état des éléments de la carte.</p>', '<h2>Sommaire</h2>']
        def summary(node, depth=0):
            result.append(f'<p style="margin-left:{depth * 15}px"><a href="#node-{node["id"]}">{self.text(node["name"])}</a> — {"Validé" if complete(node) else "À explorer"}</p>')
            for child in node["children"]:
                summary(child, depth + 1)
        summary(self.tree)
        def section(node, depth=0, parents=()):
            title = self.text(node["name"])
            level = min(depth + 2, 6)
            breadcrumb = " / ".join(self.text(name) for name in parents)
            result.append(f'<h{level}><a name="node-{node["id"]}"></a>{title}</h{level}>')
            if breadcrumb:
                result.append(f"<p><small>{breadcrumb}</small></p>")
            result.append(f'<p><i>{html.escape(NODE_TYPES[node["type"]][0])} · {"Validé" if complete(node) else "À explorer"}</i></p>')
            result.append(self.content(node))
            for child in node["children"]:
                section(child, depth + 1, (*parents, node["name"]))
        section(self.tree)
        # Notes libres hors fiches liées ; les objets internes et métadonnées sont exclus.
        notes = [path for path in self.store.root.rglob("*") if path.is_file() and path.suffix.lower() in (".md", ".txt")
                 and path.relative_to(self.store.root).parts[0] not in ("Fiches", "Objets") and not any(part.startswith(".") for part in path.relative_to(self.store.root).parts)]
        if notes:
            result.append("<h1>Autres notes de planification</h1>")
            for path in sorted(notes):
                result.append(f"<h2>{html.escape(path.relative_to(self.store.root).as_posix())}</h2>{self.text_content(path)}")
        result.append("</body></html>")
        return "".join(result)

    def export_pdf(self, output: Path):
        source = self.html()
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".pdf", delete=False) as temp:
                temp_path = Path(temp.name)
            writer = QPdfWriter(str(temp_path))
            writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
            writer.setPageMargins(QMarginsF(18, 18, 18, 18), QPageLayout.Unit.Millimeter)
            document = QTextDocument()
            for url, image in self.images.items():
                document.addResource(QTextDocument.ResourceType.ImageResource, QUrl(url), image)
            document.setHtml(source)
            document.print_(writer)
            del writer
            if not temp_path.exists() or temp_path.stat().st_size == 0:
                raise OSError("Le PDF généré est vide.")
            os.replace(temp_path, output)
        finally:
            if temp_path and temp_path.exists():
                temp_path.unlink()
