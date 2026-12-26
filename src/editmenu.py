"""输入框右键菜单：白底中文（替换 Qt 默认的英文深色菜单）。"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QTextEdit, QWidget

import theme


class _EditContextFilter(QObject):
    def eventFilter(self, obj, ev):
        try:
            if ev.type() == QEvent.Type.ContextMenu:
                w = self._owner(obj)
                if w is not None:
                    self._popup(w, ev.globalPos())
                    return True
        except Exception:
            pass
        return False

    @staticmethod
    def _owner(obj):
        if isinstance(obj, (QLineEdit, QPlainTextEdit, QTextEdit)):
            return obj
        # QPlainTextEdit / QTextEdit 的右键事件目标可能是 viewport
        if isinstance(obj, QWidget):
            par = obj.parentWidget()
            if isinstance(par, (QPlainTextEdit, QTextEdit)) and obj is par.viewport():
                return par
        return None

    @staticmethod
    def _is_password(e: QLineEdit) -> bool:
        try:
            return e.echoMode() != QLineEdit.EchoMode.Normal
        except Exception:
            return False

    def _popup(self, w, pos):
        menu = theme.RoundMenu(w, white=True)

        read_only = bool(w.isReadOnly())
        if isinstance(w, QLineEdit):
            pwd = self._is_password(w)
            has_sel = w.hasSelectedText() and not pwd
            can_undo = w.isUndoAvailable() and not read_only
            can_redo = w.isRedoAvailable() and not read_only
            can_cut = has_sel and not read_only
            can_copy = has_sel
            can_paste = not read_only
            can_delete = has_sel and not read_only
            has_text = bool(w.text())
        else:
            cur = w.textCursor()
            has_sel = cur.hasSelection()
            doc = w.document()
            can_undo = doc.isUndoAvailable() and not read_only
            can_redo = doc.isRedoAvailable() and not read_only
            can_cut = has_sel and not read_only
            can_copy = has_sel
            can_paste = not read_only
            can_delete = has_sel and not read_only
            has_text = not doc.isEmpty()

        def add(text, fn, enabled):
            act = menu.addAction(text)
            act.setEnabled(bool(enabled))
            if enabled:
                act.triggered.connect(fn)
            return act

        add("撤销", w.undo, can_undo)
        add("重做", w.redo, can_redo)
        menu.addSeparator()
        add("剪切", w.cut, can_cut)
        add("复制", w.copy, can_copy)
        add("粘贴", w.paste, can_paste)
        add("删除", lambda: self._delete(w), can_delete)
        menu.addSeparator()
        add("全选", w.selectAll, has_text)
        menu.exec(pos)

    @staticmethod
    def _delete(w):
        if isinstance(w, QLineEdit):
            w.del_()
            return
        cur = w.textCursor()
        if cur.hasSelection():
            cur.removeSelectedText()
        else:
            cur.deleteChar()
        w.setTextCursor(cur)


def install(app) -> _EditContextFilter:
    flt = _EditContextFilter(app)
    app.installEventFilter(flt)
    return flt
