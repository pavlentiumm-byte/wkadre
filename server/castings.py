"""Casting data layer for the authenticated local Wkadre pilot."""
from __future__ import annotations
import re
from datetime import date
from server.pilot_clock import pilot_today

SCHEMA = """
CREATE TABLE IF NOT EXISTS castings (
 id INTEGER PRIMARY KEY,
 owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 terms TEXT NOT NULL, deadline TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('open','closed')),
 revision INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS casting_owner ON castings(owner);
CREATE TABLE IF NOT EXISTS casting_roles (
 casting_id INTEGER NOT NULL REFERENCES castings(id) ON DELETE CASCADE,
 role TEXT NOT NULL, capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 10),
 PRIMARY KEY(casting_id,role)
);
CREATE TABLE IF NOT EXISTS casting_applications (
 id INTEGER PRIMARY KEY, casting_id INTEGER NOT NULL REFERENCES castings(id) ON DELETE CASCADE,
 applicant INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 role TEXT NOT NULL, note TEXT NOT NULL, status TEXT NOT NULL
 CHECK(status IN ('applied','invited','rejected','withdrawn')),
 shoot_id INTEGER UNIQUE REFERENCES shoots(id), created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1,
 UNIQUE(casting_id,applicant)
);
CREATE INDEX IF NOT EXISTS casting_application_casting ON casting_applications(casting_id);
CREATE INDEX IF NOT EXISTS casting_application_user ON casting_applications(applicant);
CREATE TABLE IF NOT EXISTS casting_assessments (
 application_id INTEGER PRIMARY KEY REFERENCES casting_applications(id) ON DELETE CASCADE,
 stage TEXT NOT NULL CHECK(stage IN ('review','shortlist','reserve')),
 notes TEXT NOT NULL, updated_at INTEGER NOT NULL
);
"""
ASSESSMENTS={"review":"На рассмотрении","shortlist":"Шорт-лист","reserve":"Резерв"}

def migrate(db):
    # Existing pilot databases have no application revision. Keep the prior rows intact.
    columns={r[1] for r in db.execute("PRAGMA table_info(casting_applications)")}
    if "revision" not in columns:
        db.execute("ALTER TABLE casting_applications ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")

STATUSES={"applied":"Отклик отправлен","invited":"Приглашение отправлено","rejected":"Отклонен","withdrawn":"Отозван"}
def validate_role_slots(form, allowed_roles):
    items={}
    for i in range(1,5):
        role=form.get(f"role_{i}","").strip()
        capacity=form.get(f"count_{i}","").strip()
        if not role:
            if capacity:
                raise ValueError("Для количества мест выбери профессию.")
            continue
        if role not in allowed_roles or role in items:
            raise ValueError("Выбери уникальные профессии для поиска команды.")
        if not re.fullmatch(r"[0-9]{1,2}",capacity) or not 1<=int(capacity)<=10:
            raise ValueError("Для каждой профессии укажи от 1 до 10 мест.")
        items[role]=int(capacity)
    if not items or sum(items.values())>30:
        raise ValueError("Нужно от 1 до 30 участников, не более 4 профессий.")
    return items

def validate_deadline(val, shoot_date, existing=None):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",val):
        raise ValueError("Укажи срок подачи заявок.")
    try:
        until=date.fromisoformat(val)
    except ValueError:
        raise ValueError("Укажи корректный срок подачи заявок.") from None
    if (until<pilot_today() and val!=existing) or val>shoot_date:
        raise ValueError("Срок подачи заявок не может быть раньше сегодня или позже даты съемки.")
    return val

def open_for_applications(row):
    return row["status"]=="open" and row["deadline"]>=pilot_today().isoformat()

def roles_for(db,cid):
    return {r["role"]:r["capacity"] for r in db.execute("SELECT role,capacity FROM casting_roles WHERE casting_id=? ORDER BY rowid",(cid,))}

def reserved(db,cid):
    """Pending invitations reserve places; a cancelled invitation releases one immediately."""
    rows=db.execute("""SELECT a.role,COUNT(*) n FROM casting_applications a
        JOIN shoots s ON s.id=a.shoot_id
        WHERE a.casting_id=? AND a.status='invited' AND s.status IN ('pending','confirmed','completed')
        GROUP BY a.role""",(cid,))
    return {r["role"]:r["n"] for r in rows}

def open_slots(db,cid):
    capacity=roles_for(db,cid)
    assigned=reserved(db,cid)
    return {r:n-assigned.get(r,0) for r,n in capacity.items()}
