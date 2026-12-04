"""Glavni prozor: sidebar sa projektima levo, zaglavlje projekta i tabovi prikaza desno."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, __version__
from app.db.base import Database
from app.labels import PROJECT_STATUS
from app.services import projects as project_service
from app.services.defaults import get_setting
from app.ui import icons, theme
from app.ui.context import AppContext
from app.ui.sidebar import Sidebar
from app.ui.views.base import ProjectView


def _fmt(d) -> str:
    return d.strftime("%d.%m.%Y.") if d else "?"


class EmptyState(QWidget):
    def __init__(self, on_create, parent=None, on_import=None) -> None:
        super().__init__(parent)
        from app.ui.widgets.card import Card
        from app.ui.widgets.kpi import IconChip

        lay = QVBoxLayout(self)
        lay.addStretch(1)
        card = Card(padding=(36, 32, 36, 32))
        card.setFixedWidth(460)
        chip = IconChip("folder", "accent", 52)
        card.body.addWidget(chip, 0, Qt.AlignmentFlag.AlignCenter)
        card.body.addSpacing(6)
        title = QLabel("Još nema projekata")
        title.setObjectName("EmptyTitle")
        text = QLabel(
            "Napravi prvi projekat, prazan ili iz šablona, pa dodaj zadatke, rokove i budžet. "
            "Zadatke koje već imaš u tabeli možeš da uvezeš iz Excel-a."
        )
        text.setObjectName("EmptyText")
        text.setWordWrap(True)
        self.button = button = QPushButton("Novi projekat")
        button.setProperty("primary", True)
        button.setIcon(icons.icon("plus", theme.tokens().primary_text))
        button.clicked.connect(on_create)
        for w in (title, text):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card.body.addWidget(w)
        card.body.addSpacing(8)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button)
        if on_import is not None:
            self.import_button = QPushButton("Uvezi iz Excel-a")
            self.import_button.setIcon(icons.icon("upload"))
            self.import_button.clicked.connect(on_import)
            row.addWidget(self.import_button)
        row.addStretch(1)
        card.body.addLayout(row)
        lay.addWidget(card, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addStretch(2)


class ProjectHeader(QFrame):
    def __init__(self, ctx: AppContext, parent=None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setObjectName("Header")
        # Gore: naziv levo, pretraga i dugmad desno. Ispod, preko cele širine: meta red.
        lay = QVBoxLayout(self)
        lay.setContentsMargins(30, 22, 28, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(10)
        from app.ui.widgets.elided import ElidedLabel
        from app.ui.widgets.flow import FlowLayout

        self.title = ElidedLabel()  # dug naziv se skrati sa „…“, ceo je u opisu
        self.title.setObjectName("ProjectTitle")
        top.addWidget(self.title, 1)
        lay.addLayout(top)
        meta = FlowLayout(spacing=14, v_spacing=4)  # na uskom prozoru ide u dva reda
        self.client = QLabel()
        self.client.setTextFormat(Qt.TextFormat.PlainText)
        self.client.setProperty("muted", True)
        self.status = QLabel()
        self.status.setObjectName("StatusChip")
        self.dates = QLabel()
        self.dates.setProperty("muted", True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedSize(90, 6)
        self.progress_bar.setTextVisible(False)
        self.progress_text = QLabel()
        self.progress_text.setProperty("muted", True)
        progress_box = QWidget()
        progress = QHBoxLayout(progress_box)
        progress.setContentsMargins(0, 0, 0, 0)
        progress.setSpacing(8)
        progress.addWidget(self.progress_bar)
        progress.addWidget(self.progress_text)
        for w in (self.client, self.status, self.dates, progress_box):
            meta.addWidget(w)
        lay.addLayout(meta)

        self.search = QLineEdit()
        self.search.setObjectName("SearchField")
        self.search.setPlaceholderText("Pretraži zadatke (Ctrl+F)")
        self.search.addAction(icons.icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(170)
        self.search.setMaximumWidth(260)
        self._debounce = QTimer(self, singleShot=True, interval=200)
        self._debounce.timeout.connect(lambda: ctx.set_search(self.search.text()))
        self.search.textChanged.connect(lambda _t: self._debounce.start())
        top.addWidget(self.search)

        self.full_button = QPushButton()
        self.full_button.setObjectName("FullScreenButton")
        self.full_button.setIcon(icons.icon("fullscreen"))
        self.full_button.setToolTip("Ceo ekran (F11), Esc za izlaz")
        top.addWidget(self.full_button)

        self.share_button = QPushButton("Podeli")
        self.share_button.setIcon(icons.icon("share"))
        top.addWidget(self.share_button)

        self.add_task_button = QPushButton("Zadatak")
        self.add_task_button.setProperty("primary", True)
        self.add_task_button.setIcon(icons.icon("plus", theme.tokens().primary_text))
        self.add_task_button.setToolTip("Novi zadatak (Ctrl+N)")
        top.addWidget(self.add_task_button)

    def reload(self) -> None:
        pid = self.ctx.project_id
        if not pid:
            return
        with self.ctx.session() as s:
            p = project_service.get(s, pid)
            if p is None:
                return
            done, total, pct = project_service.progress(s, pid)
            self.title.setText(p.name)
            who = ", ".join(x for x in (p.project_type, p.client) if x)
            self.client.setText(who)
            self.client.setVisible(bool(who))
            self.client.setToolTip(
                "\n".join(
                    f"{label}: {value}"
                    for label, value in (
                        ("Vrsta", p.project_type),
                        ("Partner / klijent", p.client),
                        ("Sponzor", p.sponsor),
                        ("Vođa projekta", p.manager),
                        ("Odeljenje", p.department),
                    )
                    if value
                )
            )
            self.status.setText("Arhiviran" if p.archived else PROJECT_STATUS[p.status])
            has_dates = bool(p.start_date or p.end_date)
            self.dates.setText(f"{_fmt(p.start_date)} - {_fmt(p.end_date)}" if has_dates else "")
            self.dates.setVisible(has_dates)
            self.progress_bar.setValue(pct)
            self.progress_text.setText(f"{done} od {total} zadataka završeno, {pct}%")

    def meta_text(self) -> str:
        return "  ".join(
            w.text() for w in (self.client, self.status, self.dates, self.progress_text) if w.text()
        )


def _scrollable(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setObjectName("ViewScroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(widget)
    area.viewport().setAutoFillBackground(False)
    widget.setAutoFillBackground(False)
    return area


def _under_debugger() -> bool:
    import sys

    return sys.gettrace() is not None or "debugpy" in sys.modules


def _stamp(session) -> tuple:
    from sqlalchemy import func, select

    from app.db.models import Project, Task

    return (
        session.scalar(select(func.count(Project.id))),
        session.scalar(select(func.count(Task.id))),
        session.scalar(select(func.max(Task.updated_at))),
    )


class MainWindow(QMainWindow):
    def __init__(self, db: Database) -> None:
        super().__init__()
        self.db = db
        self.ctx = AppContext(db)
        self._db_stamp = None
        self._was_maximized = False
        self._full = False  # ceo ekran sa naslovnom trakom (preko Windows trake zadataka)
        self._normal_geometry = None
        self.setWindowTitle(APP_NAME)
        self.resize(1360, 840)
        self.setMinimumSize(1024, 640)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        with db.session() as s:
            last = get_setting(s, "last_project_id")
            if last and project_service.get(s, last) is not None:
                self.ctx.project_id = last
        self.sidebar = Sidebar(self.ctx)
        self.sidebar.settings_requested.connect(self.open_settings)
        self.sidebar.theme_toggle_requested.connect(self.toggle_theme)
        root.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.empty = EmptyState(self.sidebar.new_project, on_import=self.import_tasks)
        self.stack.addWidget(self.empty)

        project_page = QWidget()
        page = QVBoxLayout(project_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        self.header = ProjectHeader(self.ctx)
        self.header.add_task_button.clicked.connect(self.new_task)
        self.header.share_button.clicked.connect(self.open_share)
        self.header.full_button.clicked.connect(self.toggle_full_screen)
        page.addWidget(self.header)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("ViewTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.views: list[ProjectView] = self._make_views()
        for view in self.views:
            # Prikaz se nikad ne gnječi ispod svoje minimalne veličine (mali ekran, uvećan font):
            # tada se pojavi traka za pomeranje umesto isečenog sadržaja.
            self.tabs.addTab(_scrollable(view), icons.icon(view.icon_name), view.title)
        tabs_wrap = QWidget()
        tw = QVBoxLayout(tabs_wrap)
        tw.setContentsMargins(22, 4, 22, 14)
        tw.addWidget(self.tabs)
        page.addWidget(tabs_wrap, 1)
        self.stack.addWidget(project_page)
        from app.ui.views.dashboard_view import DashboardView

        self.dashboard = DashboardView(self.ctx)
        self.stack.addWidget(self.dashboard)
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.statusBar().setSizeGripEnabled(False)
        from app.ui.widgets.timer_widget import TimerWidget

        self.timer_widget = TimerWidget(self.ctx)
        self.statusBar().addPermanentWidget(self.timer_widget)
        self.ctx.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        if _under_debugger():
            note = QLabel("Pokrenuto kroz debager (F5): sporije i troši više procesora")
            note.setProperty("faint", True)
            note.setToolTip(
                "Za normalan rad pokreni bez debagera: Ctrl+F5 u VS Code-u, "
                "Terminal → Run Task → Etapa: demo (brzo), ili python -m app.main"
            )
            self.statusBar().addPermanentWidget(note)
        self.ctx.project_changed.connect(self._project_changed)
        self.ctx.show_dashboard.connect(lambda: self.stack.setCurrentWidget(self.dashboard))
        self.ctx.data_changed.connect(self.header.reload)
        self.ctx.data_changed.connect(self._remember_stamp)
        self.ctx.open_task_requested.connect(self.open_task)
        theme.manager().changed.connect(self._theme_changed)

        self._make_menu()
        self._project_changed(self.ctx.project_id)

        # deljenje: broj novih komentara na dugmetu, automatsko ažuriranje linka posle izmena
        self._auto_timer = QTimer(self, singleShot=True, interval=6000)
        self._auto_timer.timeout.connect(self._auto_publish)
        self.ctx.data_changed.connect(self._update_share_badge)
        self.ctx.data_changed.connect(self._schedule_auto_publish)
        self.ctx.project_changed.connect(lambda _p: self._update_share_badge())
        self._update_share_badge()
        self._restore_window()

        from PySide6.QtGui import QIcon

        from app.ui.reminders import ReminderManager

        icon_path = Path(__file__).resolve().parents[1] / "resources" / "icons" / "app.png"
        self.setWindowIcon(QIcon(str(icon_path)))
        self.reminders = ReminderManager(self.ctx, self, self.windowIcon())

        from app.ui.lan_share import LanShare

        self.lan = LanShare(self.ctx, self)
        self.ctx.lan = self.lan
        self.lan.sync()

    # --- sastavljanje ----------------------------------------------------------------------------

    def _make_views(self) -> list[ProjectView]:
        from app.ui.views.budget_view import BudgetView
        from app.ui.views.gantt.gantt_view import GanttView
        from app.ui.views.kanban_view import KanbanView
        from app.ui.views.list_view import ListView
        from app.ui.views.registry_view import RegistryView

        views: list[ProjectView] = []
        for cls, title, icon_name in (
            (ListView, "Lista", "list"),
            (KanbanView, "Kanban", "kanban"),
            (GanttView, "Gant", "gantt"),
            (BudgetView, "Budžet", "wallet"),
            (RegistryView, "Registar", "registry"),
        ):
            view = cls(self.ctx)
            view.title, view.icon_name = title, icon_name
            views.append(view)
        return views

    def _make_menu(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&Datoteka")
        self._action(file_menu, "Novi projekat", "Ctrl+Shift+N", self.sidebar.new_project)
        self._action(file_menu, "Novi zadatak", "Ctrl+N", self.new_task)
        file_menu.addSeparator()
        self._action(file_menu, "Uvezi zadatke iz Excel-a…", "Ctrl+Shift+I", self.import_tasks)
        export_menu = file_menu.addMenu(icons.icon("download"), "Izvezi")
        self._action(export_menu, "PDF izveštaj…", "Ctrl+P", self.export_pdf)
        self._action(export_menu, "Projekat u Excel…", "Ctrl+Shift+X", self.export_xlsx)
        self._action(export_menu, "Zadaci ili troškovi u CSV…", "Ctrl+E", self.export_csv)
        self._action(file_menu, "Otvori folder sa podacima", None, self.open_data_folder)
        self._action(file_menu, "Vrati bazu iz kopije…", None, self.restore_backup)
        file_menu.addSeparator()
        self._action(file_menu, "Podešavanja…", "Ctrl+,", self.open_settings)
        self._action(file_menu, "Izlaz", "Ctrl+Q", self.close)

        project_menu = bar.addMenu("&Projekat")
        self._action(project_menu, "Uredi projekat…", "Ctrl+Shift+E", self.sidebar.edit_current)
        self._action(project_menu, "Arhiviraj / vrati", None, self.sidebar.toggle_archive_current)
        self._action(project_menu, "Podeli linkom…", "Ctrl+Shift+S", self.open_share)
        project_menu.addSeparator()
        self._action(project_menu, "Sačuvaj kao šablon…", None, self.save_template)
        self._action(project_menu, "Šabloni projekata…", None, self.manage_templates)
        self._action(project_menu, "Liste predloga (partneri, ljudi, faze)…", None, self.open_lists)
        project_menu.addSeparator()
        self._action(project_menu, "Obriši projekat…", None, self.sidebar.delete_current)

        view_menu = bar.addMenu("&Prikaz")
        self._action(view_menu, "Pregled svih projekata", "Ctrl+0", self.ctx.show_dashboard.emit)
        for i, view in enumerate(self.views):
            self._action(
                view_menu, view.title, f"Ctrl+{i + 1}", lambda i=i: self.tabs.setCurrentIndex(i)
            )
        view_menu.addSeparator()
        self._action(view_menu, "Pretraga", "Ctrl+F", self.focus_search)
        self._action(view_menu, "Ceo ekran", "F11", self.toggle_full_screen)
        theme_menu = view_menu.addMenu("Tema")
        for mode, label in (("system", "Kao sistem"), ("light", "Svetla"), ("dark", "Tamna")):
            self._action(theme_menu, label, None, lambda m=mode: self.set_theme(m))

        help_menu = bar.addMenu("Po&moć")
        self._action(help_menu, "Prečice na tastaturi", "F1", self.shortcuts)
        self._action(
            help_menu, "Proveri rokove sada", None, lambda: self.reminders.check(force=True)
        )
        self._action(help_menu, "Proveri novu verziju…", None, self.check_updates)
        self._action(help_menu, f"O programu {APP_NAME}", None, self.about)

    def _action(self, menu, text, shortcut, slot) -> QAction:
        action = QAction(text, self)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda _c=False: slot())
        menu.addAction(action)
        self.addAction(action)
        return action

    # --- stanje ----------------------------------------------------------------------------------

    def _project_changed(self, pid: str) -> None:
        if self.sidebar.dashboard_mode and pid:
            self.sidebar.select(pid)
        if self.sidebar.dashboard_mode:
            return
        self.stack.setCurrentIndex(1 if pid else 0)
        self.header.reload()

    def _theme_changed(self) -> None:
        for i, view in enumerate(self.views):
            self.tabs.setTabIcon(i, icons.icon(view.icon_name))
        t = theme.tokens()
        self.header.add_task_button.setIcon(icons.icon("plus", t.primary_text))
        self.header.share_button.setIcon(icons.icon("share"))
        self._update_full_button()
        self.header.search.actions()[0].setIcon(icons.icon("search"))
        self.empty.button.setIcon(icons.icon("plus", t.primary_text))
        self.ctx.data_changed.emit()

    def current_view(self) -> ProjectView:
        return self.views[self.tabs.currentIndex()]

    # --- pamćenje stanja prozora ----------------------------------------------------------------

    def _restore_window(self) -> None:
        import os

        from PySide6.QtCore import QSettings

        if os.environ.get("ETAPA_TEST"):
            return
        qs = QSettings(APP_NAME, APP_NAME)
        geometry = qs.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
            self.fit_to_screen()
        # podrazumevano ceo ekran; ako korisnik izađe (Esc/F11) i zatvori, pamti se njegov izbor
        if str(qs.value("window/fullscreen", "true")).lower() == "true":
            QTimer.singleShot(0, self.toggle_full_screen)
        tab = qs.value("window/tab", 0)
        try:
            self.tabs.setCurrentIndex(int(tab))
        except (TypeError, ValueError):
            pass

    def fit_to_screen(self) -> None:
        """Prozor u granicama radne površine (npr. posle promene monitora ili rezolucije)."""
        if self.isMaximized() or self._full:
            return
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        frame = self.frameGeometry()
        extra_w = frame.width() - self.width()
        extra_h = frame.height() - self.height()
        w = min(self.width(), area.width() - extra_w)
        h = min(self.height(), area.height() - extra_h)
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
        frame = self.frameGeometry()
        x = min(max(frame.x(), area.left()), area.right() - frame.width() + 1)
        y = min(max(frame.y(), area.top()), area.bottom() - frame.height() + 1)
        self.move(x, y)

    def is_full(self) -> bool:
        return self._full

    def toggle_full_screen(self) -> None:
        """F11: prozor preko celog monitora (i trake zadataka), naslovna traka ostaje.

        F11 ili Esc vraća prethodno stanje (uvećan ili običan prozor).
        """
        from app.ui import winscreen

        if self._full:
            self._full = False
            winscreen.mark_fullscreen(int(self.winId()), False)
            if self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)
            self.showMaximized() if self._was_maximized else self.showNormal()
        else:
            self._was_maximized = self.isMaximized()
            self._normal_geometry = self.normalGeometry()
            if self.isMaximized():
                self.showNormal()
            screen = self.screen() or QGuiApplication.primaryScreen()
            mon = screen.geometry()
            title = max(0, self.geometry().top() - self.frameGeometry().top())
            # ivice prozora (nevidljive na Windows-u) idu van ekrana, naslov ostaje vidljiv
            self.setGeometry(mon.left(), mon.top() + title, mon.width(), mon.height() - title)
            self._full = True
            winscreen.mark_fullscreen(int(self.winId()), True)
            self.ctx.notify("Ceo ekran: Esc ili F11 za izlaz.")
        self._update_full_button()

    def _update_full_button(self) -> None:
        full = self._full
        self.header.full_button.setIcon(icons.icon("fullscreen-exit" if full else "fullscreen"))
        self.header.full_button.setToolTip(
            "Izađi iz celog ekrana (Esc ili F11)" if full else "Ceo ekran (F11)"
        )

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape and self._full:
            self.toggle_full_screen()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == event.Type.WindowStateChange and self._full and self.isMaximized()
        ):  # korisnik je kliknuo Uvećaj: to više nije ceo ekran
            self._full = False
            from app.ui import winscreen

            winscreen.mark_fullscreen(int(self.winId()), False)
            self._update_full_button()
        if event.type() == event.Type.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(0, self.check_external_changes)

    def check_external_changes(self) -> bool:
        """Ako je baza menjana van ovog prozora (npr. seed_demo dok je Etapa otvorena), osveži.

        Bez ovoga prozor drži projekat i zadatke koji više ne postoje, pa ni jedan zadatak ne
        može da se otvori ni sačuva.
        """
        from sqlalchemy import select

        from app.db.models import Project

        shown = {
            self.sidebar.list.item(i).data(Qt.ItemDataRole.UserRole)
            for i in range(self.sidebar.list.count())
        }
        with self.ctx.session() as s:
            ids = set(s.scalars(select(Project.id)))
            stamp = _stamp(s)
        stale = not shown <= ids or (self.ctx.project_id and self.ctx.project_id not in ids)
        changed = stale or (self._db_stamp is not None and stamp != self._db_stamp)
        self._db_stamp = stamp
        if not changed:
            return False
        self.sidebar.reload()
        self.ctx.data_changed.emit()
        return True

    def _remember_stamp(self) -> None:
        with self.ctx.session() as s:
            self._db_stamp = _stamp(s)

    def closeEvent(self, event) -> None:
        from PySide6.QtCore import QSettings

        from app.services.defaults import set_setting

        qs = QSettings(APP_NAME, APP_NAME)
        if not self._full:  # u celom ekranu ostaje zapamćen običan prozor
            qs.setValue("window/geometry", self.saveGeometry())
        qs.setValue("window/fullscreen", self._full)
        qs.setValue("window/tab", self.tabs.currentIndex())
        pid = self.ctx.project_id
        with self.db.session() as s:
            set_setting(s, "last_project_id", pid)
            s.commit()
        self.reminders.shutdown()
        self.lan.stop()
        super().closeEvent(event)

    def shortcuts(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        rows = [
            ("Ctrl+N", "Novi zadatak"),
            ("Ctrl+Shift+N", "Novi projekat"),
            ("Ctrl+F", "Pretraga"),
            ("Ctrl+1 do Ctrl+4", "Lista, Kanban, Gant, Budžet"),
            ("F2 / Enter", "Otvori izabrani zadatak (Lista)"),
            ("Delete", "Obriši izabrano (Lista, zavisnost na Gantu)"),
            ("Ctrl+točkić", "Zum na Gantu"),
            ("Shift+točkić", "Skrol levo-desno na Gantu"),
            ("Ctrl+0", "Pregled svih projekata"),
            ("Ctrl+P", "PDF izveštaj"),
            ("Ctrl+Shift+X", "Izvoz u Excel"),
            ("Ctrl+Shift+I", "Uvoz zadataka iz Excel-a"),
            ("F11", "Ceo ekran (Esc za izlaz)"),
            ("Alt+↑ / Alt+↓", "Pomeri zadatak gore / dole (Lista)"),
            ("Alt+→ / Alt+←", "Uvuci kao korak / izvuci (Lista)"),
            ("Ctrl+Enter", "Novi zadatak ispod izabranog (Lista)"),
            ("Ctrl+E", "Izvoz u CSV"),
            ("Ctrl+Shift+S", "Podeli linkom"),
            ("Ctrl+,", "Podešavanja"),
            ("Ctrl+Q", "Izlaz"),
        ]
        html = (
            "<table cellpadding='4'>"
            + "".join(f"<tr><td><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows)
            + "</table>"
        )
        QMessageBox.information(self, "Prečice na tastaturi", html)

    # --- akcije ----------------------------------------------------------------------------------

    def focus_search(self) -> None:
        self.header.search.setFocus()
        self.header.search.selectAll()

    def new_task(self) -> None:
        if not self.ctx.project_id:
            return
        from app.ui.dialogs.task_dialog import open_new_task

        open_new_task(self.ctx, self)

    def open_task(self, task_id: str) -> None:
        from app.ui.dialogs.task_dialog import open_task

        open_task(self.ctx, task_id, self)

    def save_template(self) -> None:
        from app.ui.dialogs.templates_dialog import save_current_as_template

        save_current_as_template(self.ctx, self)

    def manage_templates(self) -> None:
        from app.ui.dialogs.templates_dialog import TemplatesDialog

        TemplatesDialog(self.ctx, self).exec()

    def open_share(self) -> None:
        if not self.ctx.project_id:
            return
        from app.ui.dialogs.share_dialog import ShareDialog

        ShareDialog(self.ctx, self).exec()
        self._update_share_badge()

    def open_settings(self) -> None:
        from app.ui.dialogs.settings_dialog import SettingsDialog

        SettingsDialog(self.ctx, self).exec()

    def import_tasks(self) -> None:
        from app.ui.dialogs.import_dialog import import_dialog

        if import_dialog(self.ctx, self):
            self.sidebar.reload()

    def open_lists(self, name: str = "client") -> None:
        from app.ui.dialogs.settings_dialog import SettingsDialog

        SettingsDialog(self.ctx, self, tab=f"lists:{name}").exec()

    def export_csv(self) -> None:
        from app.ui.export import export_tasks_dialog

        export_tasks_dialog(self.ctx, self)

    def export_xlsx(self) -> None:
        from app.ui.export import export_xlsx_dialog

        export_xlsx_dialog(self.ctx, self)

    def export_pdf(self) -> None:
        from app.ui.export import export_pdf_dialog

        export_pdf_dialog(self.ctx, self)

    # --- deljenje u pozadini ---------------------------------------------------------------------

    def _update_share_badge(self) -> None:
        pid = self.ctx.project_id
        if not pid:
            return
        from app.services import sharing

        with self.ctx.session() as s:
            n = sharing.unread_count(s, pid)
            link = sharing.active_link(s, pid)
            shared = bool(link and link.last_published_at)
        text = "Podeli"
        if n:
            word = "novi komentar" if n == 1 else ("nova komentara" if n < 5 else "novih komentara")
            text = f"Podeli · {n} {word}"
        self.header.share_button.setText(text)
        self.header.share_button.setToolTip(
            "Projekat je podeljen linkom" if shared else "Podeli projekat linkom za pregled"
        )

    def _schedule_auto_publish(self) -> None:
        self._auto_timer.start()

    def _auto_publish(self) -> None:
        pid = self.ctx.project_id
        if not pid:
            return
        from app.services import sharing

        with self.ctx.session() as s:
            link = sharing.active_link(s, pid)
            if sharing.mode(s) != "cloud":
                return
            if not (link and link.auto_update and link.last_published_at and sharing.configured(s)):
                return

        def work(s):
            with sharing.make_client(s) as client:
                sharing.publish(s, client, pid)

        from app.ui import background

        background.run(
            self.db,
            work,
            lambda _r: self.ctx.notify("Link za deljenje je ažuriran."),
            lambda err: self.ctx.notify(f"Link nije ažuriran: {err}"),
        )

    def sync_comments_in_background(self) -> None:
        from app.services import sharing
        from app.ui import background

        with self.ctx.session() as s:
            if sharing.mode(s) != "cloud" or not sharing.configured(s):
                return

        def work(s):
            with sharing.make_client(s) as client:
                return sharing.sync_all(s, client)

        def done(n):
            if n:
                self.ctx.notify(f"Stiglo je novih komentara sa linka: {n}.")
                self.ctx.data_changed.emit()

        background.run(self.db, work, done, lambda _e: None)

    def open_data_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.db.paths.data_dir)))

    def restore_backup(self) -> None:
        from app.ui.dialogs.restore_dialog import RestoreDialog

        RestoreDialog(self.ctx, self).exec()

    def toggle_theme(self) -> None:
        self.set_theme("light" if theme.tokens().name == "dark" else "dark")

    def set_theme(self, mode: str) -> None:
        theme.apply(QApplication.instance(), mode)
        from app.services.defaults import set_setting

        self.ctx.run(lambda s: set_setting(s, "theme", mode))

    def check_updates(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices, QGuiApplication
        from PySide6.QtWidgets import QMessageBox

        from app.services import updates

        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = updates.check()
        except Exception:  # bez interneta, GitHub nedostupan, ograničenje upita
            QGuiApplication.restoreOverrideCursor()
            QMessageBox.warning(
                self,
                "Nova verzija",
                "Provera nije uspela. Proveri internet vezu i pokušaj ponovo.",
            )
            return
        QGuiApplication.restoreOverrideCursor()
        if info is None or not info.newer:
            QMessageBox.information(
                self, "Nova verzija", f"Imaš najnoviju verziju ({__version__})."
            )
            return
        answer = QMessageBox.question(
            self,
            "Nova verzija",
            f"Dostupna je verzija {info.latest}. Ti koristiš {__version__}.\n\n"
            "Otvoriti stranicu za preuzimanje?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl(info.url))

    def about(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.about(
            self,
            f"O programu {APP_NAME}",
            f"<b>{APP_NAME}</b> v{__version__}<br><br>"
            "Upravljanje projektima, rokovima i budžetom.<br>"
            "Svi podaci su lokalno na ovom računaru.<br><br>"
            f"Podaci: {self.db.paths.data_dir}",
        )


def initial_theme(db: Database) -> str:
    with db.session() as s:
        return get_setting(s, "theme") or "dark"
