"""Osnova za dijaloge: dugmad Sačuvaj/Otkaži i prikaz greške validacije u samom dijalogu."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.ui import theme

SCREEN_MARGIN = 24  # razmak od ivice radne površine (traka zadataka nije deo nje)


def available_area(widget: QWidget):
    """Radna površina ekrana na kom je prozor: ekran bez Windows trake zadataka."""
    screen = widget.screen() or QGuiApplication.primaryScreen()
    parent = widget.parentWidget()
    if parent is not None and parent.window().screen() is not None:
        screen = parent.window().screen()
    return screen.availableGeometry()


def _make_scrollable(dialog: QDialog) -> None:
    """Sadržaj dijaloga ide u oblast sa skrolom, a dugmad (Sačuvaj/Otkaži) ostaju dole."""
    if dialog.property("etapa_scroll"):
        return
    root = dialog.layout()
    # premeštanje u drugi roditelj sakrije widget: zapamti ko je bio vidljiv
    hidden = {w: w.isHidden() for w in dialog.findChildren(QWidget) if w.parent() is dialog}
    body = QWidget()
    body.setObjectName("ScrollBody")
    inner = QVBoxLayout(body)
    m = root.contentsMargins()
    inner.setContentsMargins(m.left(), m.top(), m.right(), 0)
    inner.setSpacing(root.spacing())
    # poslednji red (dugmad Sačuvaj/Otkaži/Obriši) ostaje van skrola, uvek vidljiv
    last = root.takeAt(root.count() - 1) if root.count() > 1 else None
    keep = []
    while root.count():
        item = root.takeAt(0)
        w = item.widget()
        if w is not None and isinstance(w, QDialogButtonBox):
            keep.append(w)
        elif w is not None:
            inner.addWidget(w)
        elif item.layout() is not None:
            lay = item.layout()
            lay.setParent(None)
            inner.addLayout(lay)
        else:
            inner.addItem(item)
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(body)
    root.setContentsMargins(0, 0, 0, m.bottom())
    root.addWidget(area, 1)
    if last is not None:
        if last.widget() is not None:
            keep.append(last.widget())
        elif last.layout() is not None:
            lay = last.layout()
            lay.setParent(None)
            lay.setContentsMargins(m.left(), 8, m.right(), 0)
            root.addLayout(lay)
    for w in keep:
        holder = QHBoxLayout()
        holder.setContentsMargins(m.left(), 8, m.right(), 0)
        holder.addWidget(w)
        root.addLayout(holder)
    area.setVisible(dialog.isVisible())
    for w, was_hidden in hidden.items():
        w.setVisible(not was_hidden)
    dialog.setProperty("etapa_scroll", True)


def fit_to_content(dialog: QDialog) -> None:
    """Dijalog je onoliki koliko sadržaj traži, ali nikad veći od radne površine ekrana.

    Kad sadržaj ne staje u visinu (mali ekran, uvećan font), dobija skrol, a dugmad ostaju
    vidljiva iznad trake zadataka. Poziva se pri prikazu svakog dijaloga (widgets/wrapfix.py).
    """
    layout = dialog.layout()
    if layout is None:
        return
    layout.activate()
    area = available_area(dialog)
    max_w = area.width() - 2 * SCREEN_MARGIN
    max_h = area.height() - 2 * SCREEN_MARGIN
    want = dialog.size().expandedTo(dialog.sizeHint()).expandedTo(layout.minimumSize())
    if want.height() > max_h and not isinstance(dialog, QMessageBox):
        _make_scrollable(dialog)
        layout = dialog.layout()
        layout.activate()
    need = layout.minimumSize()
    dialog.setMinimumSize(min(need.width(), max_w), min(need.height(), max_h))
    width = min(max(want.width(), need.width()), max_w)
    height = min(max(want.height(), need.height()), max_h)
    dialog.resize(width, height)
    # ceo dijalog na radnoj površini (ne ispod trake zadataka ni van ekrana)
    frame = dialog.frameGeometry()
    x = min(max(frame.x(), area.left() + 8), area.right() - frame.width() - 8)
    y = min(max(frame.y(), area.top() + 8), area.bottom() - frame.height() - 8)
    if (x, y) != (frame.x(), frame.y()):
        dialog.move(max(area.left(), x), max(area.top(), y))


class FormDialog(QDialog):
    def __init__(self, title: str, parent: QWidget | None = None, save_text: str = "Sačuvaj"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(460)

        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(20, 18, 20, 16)
        self.root.setSpacing(12)

        self.form = QFormLayout()
        self.form.setHorizontalSpacing(14)
        self.form.setVerticalSpacing(10)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self.root.addLayout(self.form)

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet(f"color: {theme.tokens().danger};")
        self.error.hide()
        self.root.addWidget(self.error)

        self.buttons = QDialogButtonBox()
        self.save_button = self.buttons.addButton(save_text, QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_button.setProperty("primary", True)
        self.save_button.setDefault(True)
        self.buttons.addButton("Otkaži", QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self._try_accept)
        self.buttons.rejected.connect(self.reject)
        self.root.addWidget(self.buttons)

    def validate(self) -> None:
        """Podklasa baca ValueError sa porukom ako forma nije ispravna."""

    def _try_accept(self) -> None:
        try:
            self.validate()
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.accept()

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()
