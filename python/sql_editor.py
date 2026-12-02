"""Incremental SQL coloring; document text is never rewritten by highlighting."""
import re

from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextDocument
from PyQt6.QtWidgets import QPlainTextEdit, QWidget

MAX_FORMAT_CHARS = 200_000
MAX_HIGHLIGHT_LINE = 16_384
KEYWORDS = frozenset("""
SELECT FROM WHERE JOIN LEFT RIGHT INNER OUTER FULL CROSS ON AS AND OR NOT NULL
IS IN EXISTS BETWEEN LIKE ESCAPE ORDER BY GROUP HAVING ASC DESC UNION ALL EXCEPT
INTERSECT WITH OVER PARTITION ROWS RANGE TOP DISTINCT OFFSET FETCH NEXT ONLY
INSERT INTO VALUES UPDATE SET DELETE MERGE USING WHEN MATCHED THEN ELSE END CASE
CREATE ALTER DROP TABLE VIEW PROCEDURE FUNCTION INDEX DATABASE SCHEMA DECLARE
EXEC EXECUTE BEGIN COMMIT ROLLBACK TRANSACTION IF WHILE RETURN PRINT GO USE
INT BIGINT DECIMAL NUMERIC FLOAT BIT VARCHAR NVARCHAR DATETIME DATE CONVERT CAST
COUNT COUNT_BIG SUM AVG MIN MAX COALESCE ISNULL GETDATE
""".split())
TOKENS = re.compile(
    r"--[^\n]*|/\*|\*/|'|\"|\[|@@?\w+|"
    r"\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z_0-9$]*\b"
)


class SqlHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.formats = {}
        for name, color in (("keyword", "#569cd6"), ("string", "#ce9178"),
                            ("comment", "#6a9955"), ("number", "#b5cea8"),
                            ("identifier", "#dcdcaa"), ("variable", "#9cdcfe")):
            style = QTextCharFormat()
            style.setForeground(QColor(color))
            self.formats[name] = style

    def highlightBlock(self, text):
        # Bound synchronous work even for a pasted single-line generated query.
        if len(text) > MAX_HIGHLIGHT_LINE:
            self.setCurrentBlockState(0)
            return
        offsets = [0]
        for char in text:
            offsets.append(offsets[-1] + (2 if ord(char) > 0xffff else 1))

        def paint(start, end, kind):
            self.setFormat(offsets[start], offsets[end] - offsets[start], self.formats[kind])

        state = max(0, self.previousBlockState())
        pos = 0
        while pos < len(text):
            if state >= 10:
                start = pos
                depth = state - 9
                while pos < len(text) and depth:
                    opening = text.find("/*", pos)
                    closing = text.find("*/", pos)
                    if opening >= 0 and (closing < 0 or opening < closing):
                        depth += 1
                        pos = opening + 2
                        continue
                    elif closing < 0:
                        pos = len(text)
                    else:
                        depth -= 1
                        pos = closing + 2
                        continue
                    break
                paint(start, pos, "comment")
                state = depth + 9 if depth else 0
                continue
            if state in (1, 2, 3):
                delimiter = {1: "'", 2: '"', 3: "]"}[state]
                start = pos
                while pos < len(text):
                    end = text.find(delimiter, pos)
                    if end < 0:
                        pos = len(text)
                        break
                    pos = end + 1
                    if pos < len(text) and text[pos] == delimiter:
                        pos += 1
                    else:
                        state = 0
                        break
                paint(start, pos, "string" if delimiter == "'" else "identifier")
                continue
            match = TOKENS.search(text, pos)
            if not match:
                break
            token = match.group()
            start, pos = match.span()
            if token.startswith("--"):
                paint(start, pos, "comment")
            elif token == "/*":
                paint(start, pos, "comment")
                state = 10
            elif token in ("'", '"', "["):
                state = {"'": 1, '"': 2, "[": 3}[token]
                paint(start, pos, "string" if state == 1 else "identifier")
            elif token.upper() in KEYWORDS:
                paint(start, pos, "keyword")
            elif token.startswith("@"):
                paint(start, pos, "variable")
            elif token[0].isdigit():
                paint(start, pos, "number")
        self.setCurrentBlockState(state)


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setAccessibleName("Numeros de linea")

    def sizeHint(self):
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class SqlEditor(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.highlighter = SqlHighlighter(self.document())
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.line_numbers = LineNumberArea(self)
        self.blockCountChanged.connect(self.update_line_number_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.line_numbers.update)
        self.update_line_number_width()

    def line_number_width(self):
        return 16 + self.fontMetrics().horizontalAdvance("9") * len(str(self.blockCount()))

    def update_line_number_width(self, *_):
        width = self.line_number_width()
        if self.viewportMargins().left() != width:
            self.setViewportMargins(width, 0, 0, 0)
        self.position_line_numbers()

    def position_line_numbers(self):
        rect = self.contentsRect()
        self.line_numbers.setGeometry(rect.left(), rect.top(),
                                      self.line_number_width(), rect.height())

    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_numbers.scroll(0, dy)
        else:
            self.line_numbers.update(0, rect.y(), self.line_numbers.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_line_numbers()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and hasattr(self, "line_numbers"):
            self.update_line_number_width()
            self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
            self.line_numbers.update()

    def paint_line_numbers(self, event):
        painter = QPainter(self.line_numbers)
        painter.fillRect(event.rect(), QColor("#252526"))
        painter.setFont(self.font())
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        active = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            height = self.blockBoundingRect(block).height()
            if block.isVisible() and top + height >= event.rect().top():
                painter.setPen(QColor("#d4d4d4" if block.blockNumber() == active else "#858585"))
                painter.drawText(0, round(top), self.line_numbers.width() - 8,
                                 self.fontMetrics().height(),
                                 Qt.AlignmentFlag.AlignRight, str(block.blockNumber() + 1))
            top += height
            block = block.next()

    def find_text(self, text, backwards=False):
        if not text:
            return False
        flags = (QTextDocument.FindFlag.FindBackward if backwards
                 else QTextDocument.FindFlag(0))
        cursor = self.textCursor()
        start = cursor.selectionStart() if backwards else cursor.selectionEnd()
        found = self.document().find(text, start, flags)
        if found.isNull():
            boundary = self.document().characterCount() - 1 if backwards else 0
            found = self.document().find(text, boundary, flags)
        if found.isNull():
            return False
        self.setTextCursor(found)
        self.ensureCursorVisible()
        return True

    def replace_current(self, text, replacement):
        """Replace the current selection if it exactly matches. Returns True if replaced."""
        if not text:
            return False
        cursor = self.textCursor()
        if not cursor.hasSelection() or cursor.selectedText() != text:
            return False
        cursor.beginEditBlock()
        try:
            cursor.insertText(replacement or "")
        finally:
            cursor.endEditBlock()
        self.setTextCursor(cursor)
        return True

    def replace_all(self, text, replacement):
        """Replace every occurrence in one undo step. Returns the count."""
        if not text:
            return 0
        if replacement is None:
            replacement = ""
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        count = 0
        try:
            found = self.document().find(text, 0)
            while not found.isNull():
                found.insertText(replacement)
                count += 1
                found = self.document().find(text, found.position())
        finally:
            cursor.endEditBlock()
        self.ensureCursorVisible()
        return count

    def _selected_block_range(self):
        """Bloques tocados por el cursor o la selección (línea completa si no hay selección)."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            start_block = self.document().findBlock(cursor.selectionStart())
            end_block = self.document().findBlock(cursor.selectionEnd())
            if (cursor.selectionEnd() == end_block.position()
                    and end_block.blockNumber() > start_block.blockNumber()):
                end_block = end_block.previous()
        else:
            start_block = end_block = cursor.block()
        return start_block, end_block

    def toggle_comment(self):
        """Comenta/descomenta con -- las líneas tocadas. Un solo paso de undo."""
        start_block, end_block = self._selected_block_range()
        first_line = start_block.blockNumber()
        last_line = end_block.blockNumber()
        had_selection = self.textCursor().hasSelection()
        column = self.textCursor().positionInBlock()
        blocks = []
        block = start_block
        while True:
            blocks.append(block)
            if block == end_block:
                break
            block = block.next()
        targets = [block for block in blocks if block.text().strip()]
        if not targets:
            return False
        commented = all(re.match(r"\s*--", block.text()) for block in targets)
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        try:
            for block in blocks:
                text = block.text()
                if not text.strip():
                    continue
                inner = QTextCursor(block)
                if commented:
                    match = re.match(r"(\s*)-- ?", text)
                    if match:
                        inner.setPosition(block.position() + len(match.group(1)))
                        inner.setPosition(inner.position() + len(match.group(0)) - len(match.group(1)),
                                          QTextCursor.MoveMode.KeepAnchor)
                        inner.removeSelectedText()
                else:
                    indent = len(text) - len(text.lstrip())
                    inner.setPosition(block.position() + indent)
                    inner.insertText("-- ")
        finally:
            edit.endEditBlock()
        restore = QTextCursor(self.document())
        first = self.document().findBlockByNumber(first_line)
        last = self.document().findBlockByNumber(last_line)
        if had_selection and first.isValid() and last.isValid():
            restore.setPosition(first.position())
            restore.setPosition(last.position() + len(last.text()),
                                QTextCursor.MoveMode.KeepAnchor)
        elif first.isValid():
            restore.setPosition(first.position() + min(column, len(first.text())))
        self.setTextCursor(restore)
        return True

    def duplicate_lines(self):
        """Duplica la línea actual o las líneas seleccionadas debajo."""
        cursor = self.textCursor()
        start_block, end_block = self._selected_block_range()
        lines = []
        block = start_block
        while True:
            lines.append(block.text())
            if block == end_block:
                break
            block = block.next()
        column = cursor.positionInBlock()
        insert_at = end_block.position() + len(end_block.text())
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        try:
            edit.setPosition(insert_at)
            edit.insertText("\n" + "\n".join(lines))
        finally:
            edit.endEditBlock()
        first_dup = self.document().findBlockByNumber(end_block.blockNumber() + 1)
        if first_dup.isValid():
            place = QTextCursor(self.document())
            place.setPosition(first_dup.position() + min(column, len(first_dup.text())))
            self.setTextCursor(place)
        return True

    def delete_lines(self):
        """Elimina la línea actual o las líneas seleccionadas completas."""
        start_block, end_block = self._selected_block_range()
        next_block = end_block.next()
        if next_block.isValid():
            start, end = start_block.position(), next_block.position()
        elif start_block.blockNumber() > 0:
            start = start_block.previous().position() + len(start_block.previous().text())
            end = end_block.position() + len(end_block.text())
        else:
            start, end = start_block.position(), end_block.position() + len(end_block.text())
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        try:
            edit.setPosition(start)
            edit.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            edit.removeSelectedText()
        finally:
            edit.endEditBlock()
        place = QTextCursor(self.document())
        place.setPosition(min(start, max(0, self.document().characterCount() - 1)))
        self.setTextCursor(place)
        return True

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            cursor = self.textCursor()
            prefix = cursor.block().text()[:cursor.positionInBlock()]
            indent = re.match(r"[ \t]*", prefix).group()
            cursor.beginEditBlock()
            cursor.insertText("\n" + indent)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            return
        super().keyPressEvent(event)
