"""Private dialogs, notifications and moderation records."""
from __future__ import annotations
import re
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS dialogs (
 id INTEGER PRIMARY KEY,
 person_a INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 person_b INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 updated_at INTEGER NOT NULL,
 UNIQUE(person_a,person_b), CHECK(person_a < person_b)
);
CREATE TABLE IF NOT EXISTS dialog_messages (
 id INTEGER PRIMARY KEY, dialog_id INTEGER NOT NULL REFERENCES dialogs(id) ON DELETE CASCADE,
 sender INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, created_at INTEGER NOT NULL, read_at INTEGER
);
CREATE INDEX IF NOT EXISTS dialog_messages_thread ON dialog_messages(dialog_id,id);
CREATE TABLE IF NOT EXISTS blocked_users (
 blocker INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 blocked INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 created_at INTEGER NOT NULL,
 PRIMARY KEY(blocker,blocked), CHECK(blocker != blocked)
);
CREATE TABLE IF NOT EXISTS notifications (
 id INTEGER PRIMARY KEY, recipient INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 actor INTEGER NOT NULL REFERENCES users(id), category TEXT NOT NULL, label TEXT NOT NULL,
 path TEXT NOT NULL, created_at INTEGER NOT NULL, read_at INTEGER
);
CREATE INDEX IF NOT EXISTS notification_inbox ON notifications(recipient,read_at,id);
CREATE TABLE IF NOT EXISTS reports (
 id INTEGER PRIMARY KEY, reporter INTEGER NOT NULL REFERENCES users(id), target INTEGER NOT NULL REFERENCES users(id),
 reason TEXT NOT NULL, description TEXT NOT NULL, created_at INTEGER NOT NULL,
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','reviewed','dismissed')),
 resolution TEXT NOT NULL DEFAULT '', reviewed_at INTEGER,
 CHECK(reporter != target)
);
CREATE INDEX IF NOT EXISTS report_queue ON reports(status,id);
"""
REASONS=("Спам", "Оскорбления или преследование", "Поддельный профиль", "Нарушение правил", "Другое")

def migrate(db):
    if "read_at" not in {r[1] for r in db.execute("PRAGMA table_info(dialog_messages)")}:
        db.execute("ALTER TABLE dialog_messages ADD COLUMN read_at INTEGER")
    db.execute("CREATE INDEX IF NOT EXISTS dialog_unread ON dialog_messages(dialog_id,read_at,sender)")

def unread_messages(db,uid):
    return db.execute("""SELECT COUNT(*) FROM dialog_messages m JOIN dialogs d ON d.id=m.dialog_id
        WHERE (d.person_a=? OR d.person_b=?) AND m.sender!=? AND m.read_at IS NULL""",(uid,uid,uid)).fetchone()[0]

def blocked(db,a,b):
    if a==b:
        return False
    return db.execute("SELECT 1 FROM blocked_users WHERE (blocker=? AND blocked=?) OR (blocker=? AND blocked=?)",(a,b,b,a)).fetchone() is not None

def excluded_people(db,user_id):
    return {r[0] for r in db.execute("SELECT blocked FROM blocked_users WHERE blocker=? UNION SELECT blocker FROM blocked_users WHERE blocked=?",(user_id,user_id))}

def notify(db,recipient,actor,category,label,path,now=None):
    if recipient==actor:
        return
    if not re.fullmatch(r"(?:/(?:dialogs|castings|teams)/[0-9]{1,18}|/shoots/[0-9]{1,18}(?:/deliverables)?)",path):
        raise ValueError("Invalid notification destination.")
    if blocked(db,recipient,actor) and category not in ("shoot_closed",):
        return
    db.execute("INSERT INTO notifications(recipient,actor,category,label,path,created_at) VALUES (?,?,?,?,?,?)",(recipient,actor,category,label,path,now or int(time.time())))
