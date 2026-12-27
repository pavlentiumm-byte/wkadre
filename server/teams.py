"""Private team workspaces with explicit member consent, tasks and reference links."""
from __future__ import annotations
from datetime import date
import re
import ipaddress
from urllib.parse import urlsplit
from server import communication as com

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
 id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
 shoot_id INTEGER UNIQUE REFERENCES shoots(id), title TEXT NOT NULL, brief TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','archived')), revision INTEGER NOT NULL DEFAULT 1,
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS team_members (
 team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
 person INTEGER NOT NULL REFERENCES users(id),
 role TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','accepted','declined','left','removed')),
 created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
 PRIMARY KEY(team_id,person)
);
CREATE INDEX IF NOT EXISTS team_member_index ON team_members(person,status);
CREATE TABLE IF NOT EXISTS team_tasks (
 id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
 author INTEGER NOT NULL REFERENCES users(id), assignee INTEGER REFERENCES users(id),
 title TEXT NOT NULL, notes TEXT NOT NULL, deadline TEXT NOT NULL,
 done INTEGER NOT NULL DEFAULT 0 CHECK(done IN (0,1)),
 revision INTEGER NOT NULL DEFAULT 1, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS team_task_index ON team_tasks(team_id);
CREATE TABLE IF NOT EXISTS team_references (
 id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
 author INTEGER NOT NULL REFERENCES users(id), title TEXT NOT NULL, url TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS team_reference_index ON team_references(team_id);
CREATE TABLE IF NOT EXISTS team_messages (
 id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
 author INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS team_message_index ON team_messages(team_id,id);
"""
MEMBER_LABELS={"pending":"Приглашен","accepted":"В команде","declined":"Отказался","left":"Вышел","removed":"Исключен"}
def valid_reference(value):
    value=value.strip()
    if not 1<=len(value)<=2048 or any(ord(c)<32 or c.isspace() for c in value) or "\\" in value:
        raise ValueError("Укажи корректную HTTPS-ссылку на референс.")
    try:
        parts=urlsplit(value)
        if parts.scheme!="https" or not parts.hostname or parts.username is not None or parts.password is not None:
            raise ValueError()
        _=parts.port
        if not re.fullmatch(r"[a-zA-Z0-9.-]+",parts.hostname) or "." not in parts.hostname or parts.hostname.startswith(".") or parts.hostname.endswith(".") or parts.hostname.endswith((".local",".internal",".localhost")):
            raise ValueError()
        try:
            ipaddress.ip_address(parts.hostname)
        except ValueError:
            pass
        else:
            raise ValueError()
    except ValueError:
        raise ValueError("Допустимы только HTTPS-ссылки без логинов и паролей.") from None
    return value

def valid_task_date(value):
    if not value:
        return ""
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}",value) or not 1900<=date.fromisoformat(value).year<=2100:
            raise ValueError()
    except ValueError:
        raise ValueError("Некорректный срок задачи.") from None
    return value

def members(db,tid,status="accepted"):
    return [r[0] for r in db.execute("SELECT person FROM team_members WHERE team_id=? AND status=?",(tid,status))]

def has_conflict(db,tid,person):
    return any(com.blocked(db,person,p) for p in members(db,tid) if p!=person)

def notify_team(db,tid,actor,category,label,now,exclude=()):
    for person in members(db,tid):
        if person!=actor and person not in exclude and not has_conflict(db,tid,person):
            com.notify(db,person,actor,category,label,f"/teams/{tid}",now)
