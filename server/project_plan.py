"""Shared team task stages; personal deadlines visible to accepted members only."""
from server.pilot_clock import pilot_today
from server.common import Problem, esc, select
from server import teams

STAGES={"unspecified":"Без этапа","preparation":"Подготовка","shoot":"День съемки","delivery":"Передача материалов"}

def migrate(db):
    columns={r[1] for r in db.execute("PRAGMA table_info(team_tasks)")}
    if "stage" not in columns:
        db.execute("""ALTER TABLE team_tasks ADD COLUMN stage TEXT NOT NULL DEFAULT 'unspecified'
                   CHECK(stage IN ('unspecified','preparation','shoot','delivery'))""")

def validate(f):
    stage=f.get("stage","unspecified")
    if stage not in STAGES:
        raise Problem(400,"Выбери этап задачи.")
    return stage

def stage_field(stage="unspecified"):
    return select("stage","Этап проекта",list(STAGES.items()),stage)

def task_label(task):
    if task["done"]:
        return "Готово"
    if task["deadline"] and task["deadline"]<pilot_today().isoformat():
        return "В работе · срок прошел"
    return "В работе"

def personal_tasks(db,uid):
    rows=db.execute("""SELECT task.*,t.title project_title FROM team_tasks task JOIN teams t ON t.id=task.team_id
            JOIN team_members m ON m.team_id=t.id AND m.person=? AND m.status='accepted'
            WHERE task.assignee=? AND task.done=0 AND t.status='active'
            ORDER BY CASE WHEN task.deadline='' THEN 1 ELSE 0 END,task.deadline,task.id""",(uid,uid)).fetchall()
    return [r for r in rows if not teams.has_conflict(db,r["team_id"],uid)]

def dashboard_actions(db,uid):
    return [(("Моя задача · срок прошел" if r["deadline"] and r["deadline"]<pilot_today().isoformat() else "Моя задача"),r["title"],"Открыть проект",f'/teams/{r["team_id"]}#tasks') for r in personal_tasks(db,uid)[:3]]

def calendar_panel(db,uid):
    rows=[r for r in personal_tasks(db,uid) if r["deadline"]]
    if not rows:
        return ""
    body="".join(f'<li>{esc(r["deadline"])} · <a href="/teams/{r["team_id"]}#tasks">{esc(r["title"])}</a> · {esc(r["project_title"])} · {esc(task_label(r))}</li>' for r in rows[:30])
    return '<section class="pilot-panel"><h2>Мои задачи с дедлайнами (МСК)</h2><ul class="pilot-history">'+body+'</ul></section>'
