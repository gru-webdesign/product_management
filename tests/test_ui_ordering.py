"""Lista: prevlačenje i mesto u listi; Gant: bočni skrol; dijalozi u granicama ekrana."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QPushButton, QVBoxLayout

from app.services import tasks as task_service
from app.ui.dialogs import base as dialog_base
from app.ui.dialogs.task_dialog import TaskDialog
from app.ui.main_window import MainWindow
from scripts.seed_demo import seed


def make_window(qtbot, db) -> MainWindow:
    with db.session() as s:
        seed(s, today=date.today())
        s.commit()
    w = MainWindow(db)
    w.resize(1400, 860)
    qtbot.addWidget(w)
    w.show()
    return w


def roots(w):
    with w.db.session() as s:
        return [t for t, _ in task_service.tree(s, w.ctx.project_id) if t.parent_id is None]


def test_drop_and_position_in_dialog(qtbot, db):
    w = make_window(qtbot, db)
    view = w.views[0]
    first, *_, last = roots(w)
    view.dropped([last.id], None, 0)
    assert roots(w)[0].id == last.id
    # novi zadatak „Posle: prvog“ iz dijaloga
    after = roots(w)[0]
    dlg = TaskDialog(w.ctx, None, w, defaults={"after_id": after.id})
    qtbot.addWidget(dlg)
    assert dlg.position.currentData() == after.id
    dlg.title_edit.setText("Ubačen posle prvog")
    dlg._save()
    assert roots(w)[1].title == "Ubačen posle prvog"
    # postojeći zadatak: Na početku
    dlg = TaskDialog(w.ctx, roots(w)[2].id, w)
    qtbot.addWidget(dlg)
    dlg.position.setCurrentIndex(dlg.position.findData("__first__"))
    dlg._save()
    assert roots(w)[0].id == dlg.task_id


def test_gantt_wheel_scrolls_sideways(qtbot, db):
    w = make_window(qtbot, db)
    w.tabs.setCurrentIndex(2)
    chart = w.views[2].chart
    QApplication.processEvents()
    bar = chart.horizontalScrollBar()
    assert bar.isVisible() and bar.maximum() > 0
    bar.setValue(bar.maximum() // 2)
    start = bar.value()
    pos = QPointF(300, 200)
    ev = QWheelEvent(
        pos, chart.viewport().mapToGlobal(pos), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.ShiftModifier,
        Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    chart.wheelEvent(ev)
    assert bar.value() > start


def test_tall_dialog_fits_small_screen(qtbot, monkeypatch):
    monkeypatch.setattr(dialog_base, "available_area", lambda _w: QRect(0, 0, 900, 500))
    dlg = QDialog()
    qtbot.addWidget(dlg)
    lay = QVBoxLayout(dlg)
    for i in range(40):
        lay.addWidget(QLabel(f"Red {i}"))
    save = QPushButton("Sačuvaj")
    lay.addWidget(save)
    dialog_base.fit_to_content(dlg)
    assert dlg.height() <= 500 - 2 * dialog_base.SCREEN_MARGIN
    assert dlg.findChild(dialog_base.QScrollArea) is not None
    assert save.parent() is dlg  # dugme ostaje van skrola, uvek vidljivo


def test_full_screen_toggle(qtbot, db):
    w = make_window(qtbot, db)
    w.header.full_button.click()
    assert w.is_full()
    assert "Izađi" in w.header.full_button.toolTip()
    w.toggle_full_screen()
    assert not w.is_full()


def test_title_suggestions_search_as_you_type(qtbot, db):
    w = make_window(qtbot, db)
    dlg = TaskDialog(w.ctx, None, w)
    qtbot.addWidget(dlg)
    items = dlg.title_suggestions()
    assert roots(w)[0].title in items  # zadaci iz projekta
    assert "Interni kick-off i imenovanje nosilaca" in items  # iz šablona
    completer = dlg.title_edit.completer()
    completer.setCompletionPrefix("kick-off")  # deo reči iz sredine naziva
    assert completer.completionCount() >= 1
    dlg.show_title_list()
