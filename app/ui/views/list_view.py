"""Prikaz Lista: zadaci kao stablo (podzadaci ispod roditelja) sa filterima i sortiranjem."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
)

from app.db.models import Priority, TaskStatus
from app.labels import PRIORITY, PRIORITY_COLOR, TASK_STATUS, TASK_STATUS_COLOR
from app.services import tasks as task_service
from app.services.money import format_money
from app.services.tasks import TaskFilter, is_overdue
from app.ui import icons, theme
from app.ui.dialogs.task_dialog import open_new_task, open_task
from app.ui.views.base import ProjectView
from app.ui.widgets.card import Card
from app.ui.widgets.flow import FlowLayout
from app.ui.widgets.paint import PillDelegate, ProgressDelegate

ROLE_ID = Qt.ItemDataRole.UserRole
ROLE_SORT = Qt.ItemDataRole.UserRole + 2

COLUMNS = [
    "Naziv",
    "Status",
    "Prioritet",
    "Početak",
    "Rok",
    "Progres",
    "Procena",
    "Trošak",
    "Tagovi",
    "Nosilac",
    "Faza",
]
C_TITLE, C_STATUS, C_PRIO, C_START, C_DUE, C_PROGRESS, C_EST, C_COST, C_TAGS, C_OWNER, C_PHASE = (
    range(11)
)


class TaskTree(QTreeWidget):
    """Lista zadataka sa prevlačenjem: između redova menja redosled, na red pravi korak."""

    def __init__(self, view: ListView) -> None:
        super().__init__()
        self.view = view
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def drop_target(self, point, indicator) -> tuple[str | None, int, list[str]]:
        """(roditelj, mesto, zadaci koji se pomeraju) za spuštanje na tačku u prikazu."""
        target = self.itemAt(point)
        moving = [
            i.data(C_TITLE, ROLE_ID) for i in self.selectedItems() if not _has_selected_ancestor(i)
        ]
        pos = QAbstractItemView.DropIndicatorPosition
        if target is None or indicator == pos.OnViewport:
            return None, self.topLevelItemCount(), moving
        if indicator == pos.OnItem:
            return target.data(C_TITLE, ROLE_ID), target.childCount(), moving
        parent = target.parent()
        parent_id = parent.data(C_TITLE, ROLE_ID) if parent else None
        count = parent.childCount() if parent else self.topLevelItemCount()
        siblings = [
            (parent.child(k) if parent else self.topLevelItem(k)).data(C_TITLE, ROLE_ID)
            for k in range(count)
        ]
        row = siblings.index(target.data(C_TITLE, ROLE_ID))
        before = siblings[: row + (1 if indicator == pos.BelowItem else 0)]
        return parent_id, len([x for x in before if x not in moving]), moving

    def dropEvent(self, event) -> None:  # noqa: N802
        parent_id, index, moving = self.drop_target(
            event.position().toPoint(), self.dropIndicatorPosition()
        )
        event.setDropAction(Qt.DropAction.IgnoreAction)  # stablo se pravi iznova iz baze
        event.accept()
        if moving and parent_id not in moving:
            QTimer.singleShot(0, lambda: self.view.dropped(moving, parent_id, index))


def _has_selected_ancestor(item: QTreeWidgetItem) -> bool:
    p = item.parent()
    while p is not None:
        if p.isSelected():
            return True
        p = p.parent()
    return False


class TaskItem(QTreeWidgetItem):
    """Sortiranje po pravoj vrednosti (datum, broj), ne po prikazanom tekstu."""

    def __lt__(self, other: QTreeWidgetItem) -> bool:
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, ROLE_SORT), other.data(col, ROLE_SORT)
        if a is not None and b is not None:
            return a < b
        return super().__lt__(other)


def _fmt(d: date | None) -> str:
    return d.strftime("%d.%m.%Y.") if d else ""


class ListView(ProjectView):
    def __init__(self, ctx, parent=None) -> None:
        super().__init__(ctx, parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)

        bar = FlowLayout()  # na uskom prozoru prelama se u novi red
        bar.setContentsMargins(8, 0, 8, 0)
        bar.setSpacing(8)
        self.status_filter = QComboBox()
        self.status_filter.addItem("Svi statusi", None)
        for st, label in TASK_STATUS.items():
            self.status_filter.addItem(label, st)
        self.priority_filter = QComboBox()
        self.priority_filter.addItem("Svi prioriteti", None)
        for pr, label in PRIORITY.items():
            self.priority_filter.addItem(label, pr)
        self.due_filter = QComboBox()
        for key, label in (
            ("", "Svi rokovi"),
            ("overdue", "Kasne"),
            ("week", "Narednih 7 dana"),
            ("none", "Bez roka"),
        ):
            self.due_filter.addItem(label, key)
        self.tag_filter = QComboBox()
        self.owner_filter = QComboBox()
        self.phase_filter = QComboBox()
        self.hide_done = QCheckBox("Sakrij završene")
        self.clear_button = QPushButton("Poništi filtere")
        self.clear_button.setProperty("flat", True)
        self.clear_button.clicked.connect(self.clear_filters)
        for w in self._filters():
            w.currentIndexChanged.connect(lambda _i: self.refresh())
            w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            bar.addWidget(w)
        self.hide_done.toggled.connect(lambda _c: self.refresh())
        bar.addWidget(self.hide_done)
        bar.addWidget(self.clear_button)
        bar.addStretch(1)
        self.count_label = QLabel()
        self.count_label.setProperty("muted", True)
        bar.addWidget(self.count_label)
        lay.addLayout(bar)

        self.tree = TaskTree(self)
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels(COLUMNS)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSortingEnabled(False)
        self.tree.setIndentation(18)
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.itemActivated.connect(lambda item, _c: self._edit_later(item))
        self.tree.setItemDelegateForColumn(C_STATUS, PillDelegate(self.tree))
        self.tree.setItemDelegateForColumn(C_PRIO, PillDelegate(self.tree))
        self.tree.setItemDelegateForColumn(C_PROGRESS, ProgressDelegate(self.tree))
        header = self.tree.header()
        # Naziv uvek ima dovoljno mesta (na uskom prozoru tabela se pomera levo-desno),
        # a poslednja kolona popuni ostatak širine.
        header.setStretchLastSection(True)
        header.setSectionResizeMode(C_TITLE, QHeaderView.ResizeMode.Interactive)
        self.tree.setColumnWidth(C_TITLE, 300)
        for col, width in (
            (C_STATUS, 130),
            (C_PRIO, 105),
            (C_START, 100),
            (C_DUE, 100),
            (C_PROGRESS, 130),
            (C_EST, 80),
            (C_COST, 120),
            (C_TAGS, 150),
            (C_OWNER, 140),
            (C_PHASE, 130),
        ):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.tree.setColumnWidth(col, width)
        # Nosilac i Faza stoje odmah posle statusa.
        header.moveSection(header.visualIndex(C_OWNER), 2)
        header.moveSection(header.visualIndex(C_PHASE), 3)
        header.setSectionsClickable(True)
        header.sectionClicked.connect(self._sort_clicked)
        self._sort_col: int | None = None
        self._sort_order = Qt.SortOrder.AscendingOrder
        self.card = Card(padding=(8, 4, 8, 8))
        self.card.body.addWidget(self.tree)
        lay.addWidget(self.card, 1)

        self.empty = QLabel("Nema zadataka. Dodaj prvi dugmetom „Zadatak“ ili Ctrl+N.")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setProperty("muted", True)
        self.empty.hide()
        lay.addWidget(self.empty)

        for text, key, slot in (
            ("Obriši", QKeySequence.StandardKey.Delete, self.delete_selected),
            ("Uredi", QKeySequence("F2"), lambda: self.edit(self.current())),
            ("Pomeri gore", QKeySequence("Alt+Up"), lambda: self.move(-1)),
            ("Pomeri dole", QKeySequence("Alt+Down"), lambda: self.move(1)),
            ("Uvuci kao korak", QKeySequence("Alt+Right"), self.indent),
            ("Izvuci iz zadatka", QKeySequence("Alt+Left"), self.outdent),
            ("Novi zadatak ispod", QKeySequence("Ctrl+Return"), self.add_below),
        ):
            action = QAction(text, self.tree)
            action.setShortcut(key)
            action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.triggered.connect(slot)
            self.tree.addAction(action)

    # --- filteri ---------------------------------------------------------------------------------

    def current_filter(self) -> TaskFilter:
        return TaskFilter(
            search=self.ctx.search,
            status=self.status_filter.currentData(),
            priority=self.priority_filter.currentData(),
            due=self.due_filter.currentData() or "",
            tag=self.tag_filter.currentData() or "",
            hide_done=self.hide_done.isChecked(),
            owner=self.owner_filter.currentData() or "",
            phase=self.phase_filter.currentData() or "",
        )

    def _filters(self) -> tuple[QComboBox, ...]:
        return (
            self.status_filter,
            self.priority_filter,
            self.due_filter,
            self.owner_filter,
            self.phase_filter,
            self.tag_filter,
        )

    def clear_filters(self) -> None:
        for w in self._filters():
            w.blockSignals(True)
            w.setCurrentIndex(0)
            w.blockSignals(False)
        self.hide_done.blockSignals(True)
        self.hide_done.setChecked(False)
        self.hide_done.blockSignals(False)
        self.refresh()

    def _reload_tags(self, tags: list[str]) -> None:
        self._fill(self.tag_filter, "Svi tagovi", [(f"#{t}", t) for t in tags])

    @staticmethod
    def _fill(combo: QComboBox, first: str, items: list[tuple[str, str]]) -> None:
        current = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(first, "")
        for label, value in items:
            combo.addItem(label, value)
        idx = combo.findData(current) if current else 0
        combo.setCurrentIndex(max(0, idx))
        combo.blockSignals(False)

    # --- punjenje --------------------------------------------------------------------------------

    def reload(self) -> None:
        f = self.current_filter()
        expanded = self._expanded_ids()
        selected = {i.data(C_TITLE, ROLE_ID) for i in self.tree.selectedItems()}
        today = date.today()
        t = theme.tokens()
        with self.ctx.session() as s:
            self._reload_tags(task_service.all_tags(s))
            rows = task_service.tree(s, self.ctx.project_id)
            flat = f.active()
            visible = [(task, d) for task, d in rows if task_service.matches(task, f, today)]
            parents = {task.id: task.title for task, _ in rows}
            data = [
                self._row(task, depth, parents, today)
                for task, depth in (visible if flat else rows)
            ]
            total = len(rows)
            owners = sorted({task.owner for task, _ in rows if task.owner}, key=str.casefold)
            phases = sorted({task.phase for task, _ in rows if task.phase}, key=str.casefold)
        self._fill(self.owner_filter, "Svi nosioci", [(o, o) for o in owners])
        self._fill(self.phase_filter, "Sve faze", [(ph, ph) for ph in phases])
        self.owner_filter.setVisible(bool(owners))
        self.phase_filter.setVisible(bool(phases))

        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        items: dict[str, TaskItem] = {}
        bold = QFont(self.tree.font())
        bold.setWeight(QFont.Weight.Medium)
        num_font = theme.mono(self.tree.font(), -0.5)
        for row in data:
            item = TaskItem()
            parent_item = None if flat else items.get(row["parent_id"])
            (parent_item.addChild(item) if parent_item else self.tree.addTopLevelItem(item))
            items[row["id"]] = item
            item.setData(C_TITLE, ROLE_ID, row["id"])
            title = row["title"]
            if flat and row["parent_title"]:
                title = f"{row['parent_title']}  ›  {title}"
            item.setText(C_TITLE, title)
            item.setData(C_TITLE, ROLE_SORT, row["order"])
            if row["depth"] == 0 and not flat:
                item.setFont(C_TITLE, bold)
            if row["done"]:
                item.setForeground(C_TITLE, QColor(t.faint))
            item.setText(C_STATUS, TASK_STATUS[row["status"]])
            item.setData(C_STATUS, PillDelegate.COLOR_ROLE, TASK_STATUS_COLOR[row["status"]])
            item.setData(C_STATUS, ROLE_SORT, list(TASK_STATUS).index(row["status"]))
            item.setText(C_PRIO, PRIORITY[row["priority"]])
            item.setData(C_PRIO, PillDelegate.COLOR_ROLE, PRIORITY_COLOR[row["priority"]])
            item.setData(C_PRIO, ROLE_SORT, list(PRIORITY).index(row["priority"]))
            item.setText(C_START, _fmt(row["start"]))
            item.setData(C_START, ROLE_SORT, row["start"] or date.max)
            item.setText(C_DUE, _fmt(row["due"]))
            item.setData(C_DUE, ROLE_SORT, row["due"] or date.max)
            if row["overdue"]:
                item.setForeground(C_DUE, QColor(t.danger))
                item.setToolTip(C_DUE, "Rok je prošao")
            item.setData(C_PROGRESS, ProgressDelegate.VALUE_ROLE, row["progress"])
            item.setData(C_PROGRESS, ROLE_SORT, row["progress"])
            if row["estimate"]:
                item.setText(C_EST, f"{row['estimate']:g} h")
            item.setData(C_EST, ROLE_SORT, row["estimate"] or 0)
            item.setTextAlignment(
                C_EST, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            item.setText(C_OWNER, row["owner"])
            item.setData(C_OWNER, ROLE_SORT, row["owner"].casefold() or "\uffff")
            item.setText(C_PHASE, row["phase"])
            item.setData(C_PHASE, ROLE_SORT, row["phase"].casefold() or "\uffff")
            if row["work_type"]:
                item.setToolTip(C_TITLE, f"{row['title']}\nVrsta rada: {row['work_type']}")
            if row["cost"]:
                item.setText(C_COST, format_money(row["cost"]))
            item.setData(C_COST, ROLE_SORT, row["cost"])
            item.setTextAlignment(
                C_COST, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            item.setText(C_TAGS, "  ".join(f"#{x}" for x in row["tags"]))
            item.setForeground(C_TAGS, QColor(t.muted))
            for col in (C_START, C_DUE, C_EST, C_COST):
                item.setFont(col, num_font)
            if row["id"] in selected:
                item.setSelected(True)
        for task_id, item in items.items():
            if item.childCount():
                item.setExpanded(task_id in expanded or not self._seen)
        self._seen = True
        if self._sort_col is not None:
            self.tree.sortItems(self._sort_col, self._sort_order)
        self.tree.setUpdatesEnabled(True)

        shown = len(data)
        self.count_label.setText(f"{shown} od {total}" if flat else f"{total} zadataka")
        self.clear_button.setVisible(flat)
        self.empty.setVisible(total == 0)
        self.tree.setVisible(total > 0)
        if total and not shown:
            self.count_label.setText("Nijedan zadatak ne odgovara filterima")

    _seen = False

    @staticmethod
    def _row(task, depth, parents, today) -> dict:
        return {
            "id": task.id,
            "parent_id": task.parent_id,
            "parent_title": parents.get(task.parent_id, ""),
            "title": task.title,
            "depth": depth,
            "order": task.sort_order,
            "status": task.status,
            "priority": task.priority,
            "start": task.start_date,
            "due": task.due_date,
            "overdue": is_overdue(task, today),
            "done": task.status == TaskStatus.DONE,
            "progress": 100 if task.status == TaskStatus.DONE else task.progress,
            "estimate": task.estimate_hours,
            "cost": task.planned_cost_minor,
            "tags": sorted(tg.name for tg in task.tags),
            "owner": task.owner,
            "phase": task.phase,
            "work_type": task.work_type,
        }

    def _expanded_ids(self) -> set[str]:
        out = set()
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop()
            if it.isExpanded():
                out.add(it.data(C_TITLE, ROLE_ID))
            stack.extend(it.child(i) for i in range(it.childCount()))
        return out

    def _sort_clicked(self, col: int) -> None:
        if self._sort_col == col:
            if self._sort_order == Qt.SortOrder.AscendingOrder:
                self._sort_order = Qt.SortOrder.DescendingOrder
            else:  # treći klik vraća ručni redosled
                self._sort_col = None
                self.tree.header().setSortIndicatorShown(False)
                self.refresh()
                return
        else:
            self._sort_col, self._sort_order = col, Qt.SortOrder.AscendingOrder
        self.tree.header().setSortIndicatorShown(True)
        self.tree.header().setSortIndicator(col, self._sort_order)
        self.tree.sortItems(col, self._sort_order)

    # --- akcije ----------------------------------------------------------------------------------

    def current(self) -> QTreeWidgetItem | None:
        return self.tree.currentItem()

    def selected_ids(self) -> list[str]:
        return [i.data(C_TITLE, ROLE_ID) for i in self.tree.selectedItems()]

    def _edit_later(self, item: QTreeWidgetItem) -> None:
        # Dijalog se otvara posle dvoklika: čuvanje osvežava stablo i briše ovu stavku.
        tid = item.data(C_TITLE, ROLE_ID)
        QTimer.singleShot(0, lambda: open_task(self.ctx, tid, self.window()))

    def edit(self, item: QTreeWidgetItem | None) -> None:
        if item:
            open_task(self.ctx, item.data(C_TITLE, ROLE_ID), self.window())

    def set_status(self, status: TaskStatus) -> None:
        ids = self.selected_ids()

        def work(s):
            for tid in ids:
                task_service.set_status(s, task_service.get(s, tid), status)

        self.ctx.run(work, self.window())

    def set_priority(self, priority: Priority) -> None:
        ids = self.selected_ids()

        def work(s):
            for tid in ids:
                task_service.update(s, task_service.get(s, tid), priority=priority)

        self.ctx.run(work, self.window())

    # --- redosled -------------------------------------------------------------------------------

    def can_reorder(self) -> bool:
        """Redosled se menja samo kad lista nije sortirana po koloni niti filtrirana."""
        if self._sort_col is not None or self.current_filter().active():
            self.ctx.notify(
                "Redosled se menja kad lista nije sortirana ni filtrirana "
                "(klikni naslov kolone dok ne nestane strelica, pa Očisti filtere)."
            )
            return False
        return True

    def _reorder(self, fn) -> None:
        item = self.current()
        if not item or not self.can_reorder():
            return
        tid = item.data(C_TITLE, ROLE_ID)
        self.ctx.run(lambda s: fn(s, task_service.get(s, tid)), self.window())
        self._select_later(tid)

    def move(self, direction: int) -> None:
        self._reorder(lambda s, task: task_service.move(s, task, direction))

    def indent(self) -> None:
        self._reorder(task_service.indent)

    def outdent(self) -> None:
        self._reorder(task_service.outdent)

    def add_below(self) -> None:
        """Novi zadatak odmah ispod izabranog, na istom nivou (isti roditelj i faza)."""
        item = self.current()
        if item is None:
            open_new_task(self.ctx, self.window())
            return
        tid = item.data(C_TITLE, ROLE_ID)
        with self.ctx.session() as s:
            task = task_service.get(s, tid)
            defaults = {
                "parent_id": task.parent_id,
                "after_id": task.id,
                "phase": task.phase,
                "owner": task.owner,
                "work_type": task.work_type,
            }
        new_id = open_new_task(self.ctx, self.window(), **defaults)
        if new_id:
            self._select_later(new_id)

    def sort_by_number(self) -> None:
        item = self.current()
        parent_id = None
        if item is not None and item.parent() is not None:
            parent_id = item.parent().data(C_TITLE, ROLE_ID)
        pid = self.ctx.project_id
        moved = self.ctx.run(lambda s: task_service.sort_by_number(s, pid, parent_id))
        if moved is not None:
            self.ctx.notify(
                "Zadaci su poređani po broju u nazivu." if moved else "Već su poređani."
            )

    def dropped(self, task_ids: list[str], parent_id: str | None, index: int) -> None:
        """Prevlačenje mišem: zadaci idu pod `parent_id` na mesto `index` (posle događaja)."""

        def work(s):
            for offset, tid in enumerate(task_ids):
                task = task_service.get(s, tid)
                if task is not None:
                    task_service.place(s, task, parent_id, index + offset)

        if self.can_reorder():
            self.ctx.run(work, self.window())
        if task_ids:
            self._select_later(task_ids[0])

    def _select_later(self, task_id: str) -> None:
        def select() -> None:
            it = QTreeWidgetItemIterator(self.tree)
            while it.value():
                if it.value().data(C_TITLE, ROLE_ID) == task_id:
                    self.tree.setCurrentItem(it.value())
                    self.tree.scrollToItem(it.value())
                    return
                it += 1

        QTimer.singleShot(0, select)

    def delete_selected(self) -> None:
        from PySide6.QtWidgets import QMessageBox

        ids = self.selected_ids()
        if not ids:
            return
        text = "Obrisati izabrani zadatak?" if len(ids) == 1 else f"Obrisati {len(ids)} zadataka?"
        if (
            QMessageBox.question(
                self.window(), "Obriši", text + "\nPodzadaci se brišu zajedno sa roditeljem."
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        def work(s):
            for tid in ids:
                task = task_service.get(s, tid)
                if task is not None:  # možda je već obrisan kao podzadatak
                    task_service.delete(s, task)

        self.ctx.run(work, self.window())

    def _menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        menu = QMenu(self)
        if item:
            if not item.isSelected():
                self.tree.setCurrentItem(item)
            menu.addAction(icons.icon("edit"), "Uredi…", lambda: self.edit(item))
            tid = item.data(C_TITLE, ROLE_ID)
            menu.addAction(
                icons.icon("plus"),
                "Dodaj podzadatak…",
                lambda: open_new_task(self.ctx, self.window(), parent_id=tid),
            )
            from app.ui.widgets.timer_widget import start_timer

            menu.addAction(
                icons.icon("play"),
                "Pokreni tajmer",
                lambda: start_timer(self.ctx, tid, self.window()),
            )
            status_menu = menu.addMenu("Status")
            for st, label in TASK_STATUS.items():
                status_menu.addAction(label, lambda st=st: self.set_status(st))
            prio_menu = menu.addMenu("Prioritet")
            for pr, label in PRIORITY.items():
                prio_menu.addAction(label, lambda pr=pr: self.set_priority(pr))
            menu.addAction(icons.icon("plus"), "Novi zadatak ispod…  Ctrl+Enter", self.add_below)
            order = menu.addMenu("Redosled")
            order.addAction("Pomeri gore   Alt+↑", lambda: self.move(-1))
            order.addAction("Pomeri dole   Alt+↓", lambda: self.move(1))
            order.addAction("Uvuci kao korak zadatka iznad   Alt+→", self.indent)
            order.addAction("Izvuci iz zadatka   Alt+←", self.outdent)
            order.addSeparator()
            order.addAction("Poređaj po broju u nazivu (1., 2., 3. …)", self.sort_by_number)
            menu.addSeparator()
            menu.addAction(icons.icon("trash"), "Obriši", self.delete_selected)
        else:
            menu.addAction(
                icons.icon("plus"), "Novi zadatak…", lambda: open_new_task(self.ctx, self.window())
            )
        menu.exec(self.tree.viewport().mapToGlobal(pos))
