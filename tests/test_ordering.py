"""Redosled zadataka: ubacivanje na mesto, nove faze po broju, premeštanje, uvlačenje."""

from __future__ import annotations

import pytest

from app.services import projects as projects_svc
from app.services import tasks as tasks_svc


def titles(session, pid, parent_id=None):
    return [t.title for t, _ in tasks_svc.tree(session, pid) if t.parent_id == parent_id]


@pytest.fixture
def phases(session):
    p = projects_svc.create(session, name="Onboarding")
    made = {}
    for title in ("1. Inicijacija", "2. Due diligence", "3. Ugovaranje", "5. Operativa",
                  "7. Puštanje u rad"):  # fmt: skip
        made[title] = tasks_svc.create(session, p.id, title=title)
    return p, made


def test_new_numbered_phase_goes_to_its_place(session, phases):
    p, _ = phases
    tasks_svc.create(session, p.id, title="4. Priprema dokumentacije za NBS")
    tasks_svc.create(session, p.id, title="6. Tehnička integracija")
    tasks_svc.create(session, p.id, title="Bez broja")  # bez broja ide na kraj
    assert titles(session, p.id) == [
        "1. Inicijacija", "2. Due diligence", "3. Ugovaranje", "4. Priprema dokumentacije za NBS",
        "5. Operativa", "6. Tehnička integracija", "7. Puštanje u rad", "Bez broja",
    ]  # fmt: skip


def test_insert_after_and_place_and_indent(session, phases):
    p, made = phases
    ug = made["3. Ugovaranje"]
    a = tasks_svc.create(session, p.id, title="Nacrt ugovora", parent_id=ug.id)
    c = tasks_svc.create(session, p.id, title="Potpisivanje", parent_id=ug.id)
    b = tasks_svc.create(session, p.id, title="Pregovori", after_id=a.id)
    assert b.parent_id == ug.id
    assert titles(session, p.id, ug.id) == ["Nacrt ugovora", "Pregovori", "Potpisivanje"]
    tasks_svc.place(session, c, ug.id, 0)
    assert titles(session, p.id, ug.id) == ["Potpisivanje", "Nacrt ugovora", "Pregovori"]
    tasks_svc.move(session, c, 1)
    assert titles(session, p.id, ug.id) == ["Nacrt ugovora", "Potpisivanje", "Pregovori"]
    # uvlačenje: Pregovori postaje korak zadatka iznad (Potpisivanje), pa izvlačenje nazad
    assert tasks_svc.indent(session, b)
    assert b.parent_id == c.id
    assert tasks_svc.outdent(session, b)
    assert titles(session, p.id, ug.id) == ["Nacrt ugovora", "Potpisivanje", "Pregovori"]
    # glavni zadatak u drugu fazu, na tačno mesto
    tasks_svc.place(session, a, made["5. Operativa"].id, 0)
    assert titles(session, p.id, made["5. Operativa"].id) == ["Nacrt ugovora"]
    assert titles(session, p.id, ug.id) == ["Potpisivanje", "Pregovori"]
    with pytest.raises(ValueError):
        tasks_svc.place(session, ug, c.id, 0)  # ne može pod svoj korak


def test_sort_by_number(session, phases):
    p, made = phases
    tasks_svc.place(session, made["1. Inicijacija"], None, 4)
    assert titles(session, p.id)[0] == "2. Due diligence"
    assert tasks_svc.sort_by_number(session, p.id) > 0
    assert titles(session, p.id)[0] == "1. Inicijacija"
