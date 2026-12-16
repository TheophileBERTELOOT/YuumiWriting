from __future__ import annotations

import re
import unicodedata

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QCompleter, QPlainTextEdit

REFERENCE = re.compile(r"#\[([^\]\n]+)\]\(yuumi:([a-zA-Z0-9_-]+)\)")


def search_text(text):
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))


class ReferenceHighlighter(QSyntaxHighlighter):
    def highlightBlock(self, text):
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#4f9bd8"))
        fmt.setFontUnderline(True)
        for match in REFERENCE.finditer(text):
            start = len(text[:match.start()].encode("utf-16-le")) // 2
            length = len(match.group(0).encode("utf-16-le")) // 2
            self.setFormat(start, length, fmt)


class ReferenceEditor(QPlainTextEdit):
    referenceActivated = Signal(str)

    def __init__(self, nodes, parent=None):
        super().__init__(parent)
        self.nodes = nodes
        self._suggestions = {}
        self._prefix_start = None
        self.highlighter = ReferenceHighlighter(self.document())
        self.setMouseTracking(True)
        self.completer = QCompleter(self)
        self.completer.setWidget(self)
        self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.completer.setModel(QStringListModel(self.completer))
        self.completer.activated[str].connect(self._insert_reference)
        self.textChanged.connect(self._update_completion)

    def _update_completion(self):
        cursor = self.textCursor()
        before = cursor.block().text()[:cursor.positionInBlock()]
        match = re.search(r"(?:^|\s)#([^#\[\]\n]*)$", before)
        if not match or match.group(1).startswith(" "):
            self.completer.popup().hide()
            self._prefix_start = None
            return
        query = search_text(match.group(1))
        matches = [node for node in self.nodes() if query in search_text(node["name"])]
        self._suggestions = {}
        for node in matches:
            label = f"{node['name']}  ·  {node['id'][:8]}"
            if label in self._suggestions:
                label = f"{label}  ·  {node['id']}"
            self._suggestions[label] = node
        if not self._suggestions:
            self.completer.popup().hide()
            return
        self._prefix_start = cursor.position() - len(match.group(1)) - 1
        self.completer.model().setStringList(list(self._suggestions))
        rect = self.cursorRect()
        rect.setWidth(300)
        self.completer.complete(rect)

    def _insert_reference(self, label):
        node = self._suggestions.get(label)
        if node is None or self._prefix_start is None:
            return
        cursor = self.textCursor()
        cursor.setPosition(self._prefix_start, QTextCursor.MoveMode.KeepAnchor)
        name = node["name"].replace("]", "").replace("\n", " ") or "Référence"
        cursor.insertText(f"#[{name}](yuumi:{node['id']}) ")
        self.setTextCursor(cursor)
        self.completer.popup().hide()
        self._prefix_start = None

    def keyPressEvent(self, event):
        popup = self.completer.popup()
        if popup.isVisible():
            key = event.key()
            if key in (Qt.Key.Key_Enter, Qt.Key.Key_Return, Qt.Key.Key_Tab):
                index = popup.currentIndex()
                if not index.isValid():
                    index = self.completer.completionModel().index(0, 0)
                if index.isValid():
                    self._insert_reference(index.data())
                event.accept()
                return
            if key == Qt.Key.Key_Escape:
                popup.hide()
                event.accept()
                return
            if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                count = self.completer.completionModel().rowCount()
                if count:
                    row = popup.currentIndex().row()
                    row = (row + (1 if key == Qt.Key.Key_Down else -1)) % count
                    popup.setCurrentIndex(self.completer.completionModel().index(row, 0))
                event.accept()
                return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            cursor = self.cursorForPosition(event.position().toPoint())
            position = cursor.positionInBlock()
            for match in REFERENCE.finditer(cursor.block().text()):
                if match.start() <= position <= match.end():
                    self.referenceActivated.emit(match.group(2))
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        cursor = self.cursorForPosition(event.position().toPoint())
        position = cursor.positionInBlock()
        is_reference = any(match.start() <= position <= match.end() for match in REFERENCE.finditer(cursor.block().text()))
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if is_reference else Qt.CursorShape.IBeamCursor)
        super().mouseMoveEvent(event)
