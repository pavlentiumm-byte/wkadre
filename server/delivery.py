"""Private, two-directional result handoff. No external files are fetched or stored."""
from server.pilot_clock import pilot_today
import json
import re
import time
from urllib.parse import urlsplit
from server import communication as com, reviews, teams, profiles
from server.common import Problem, esc, field

SCHEMA="""
CREATE TABLE IF NOT EXISTS shoot_deliveries(
 shoot_id INTEGER NOT NULL REFERENCES shoots(id) ON DELETE CASCADE,
 sender INTEGER NOT NULL REFERENCES users(id),
 note TEXT NOT NULL, url TEXT NOT NULL, response_note TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL CHECK(status IN ('submitted','received','changes_requested','withdrawn')),
 revision INTEGER NOT NULL DEFAULT 1, updated_at INTEGER NOT NULL,
 PRIMARY KEY(shoot_id,sender)
);
CREATE TABLE IF NOT EXISTS delivery_events(
 id INTEGER PRIMARY KEY,
 shoot_id INTEGER NOT NULL REFERENCES shoots(id) ON DELETE CASCADE,
 sender INTEGER NOT NULL REFERENCES users(id), actor INTEGER NOT NULL REFERENCES users(id),
 action TEXT NOT NULL CHECK(action IN ('submitted','received','changes_requested','withdrawn')),
 revision INTEGER NOT NULL, created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS delivery_history ON delivery_events(shoot_id,sender,id);
"""
LABELS={"submitted":"Передано, ждет отметки получения","received":"Получение отмечено","changes_requested":"Запрошены исправления","withdrawn":"Передача отозвана","waiting":"Ожидает передачи"}
EVENTS={"submitted":"Результат передан","received":"Получение отмечено","changes_requested":"Запрошены исправления","withdrawn":"Передача отозвана"}

def row(db,sid,sender):
    return db.execute("SELECT * FROM shoot_deliveries WHERE shoot_id=? AND sender=?",(sid,sender)).fetchone()

def plan(s,sender):
    t=json.loads(s["terms"])
    return t.get("organizer_deliverable" if sender==s["organizer"] else "recipient_deliverable","")

def due(s):
    return json.loads(s["terms"]).get("delivery_date","")

def allowed(s):
    # Completed terms are immutable. Never imply that delivery establishes actual mutual completion.
    return s["status"]=="completed" and reviews.ended(s)

def valid_url(value):
    if not value.strip():
        return ""
    value=teams.valid_reference(value)
    parts=urlsplit(value)
    if parts.query or parts.fragment or parts.port not in (None,443):
        raise ValueError("Используй HTTPS-ссылку без параметров, фрагментов, нестандартного порта или секретных ключей.")
    return value

def pending_actions(db,uid):
    actions=[]
    for s in db.execute("SELECT * FROM shoots WHERE (organizer=? OR recipient=?) AND status='completed' ORDER BY updated_at DESC,id DESC",(uid,uid)):
        peer=s["recipient"] if s["organizer"]==uid else s["organizer"]
        if not allowed(s) or com.blocked(db,uid,peer):
            continue
        t=json.loads(s["terms"])
        own,incoming=row(db,s["id"],uid),row(db,s["id"],peer)
        if incoming and incoming["status"]=="submitted":
            actions.append(("Проверь полученный результат",t["title"],"Открыть передачу",f'/shoots/{s["id"]}/deliverables'))
        if (own and own["status"]=="changes_requested") or (plan(s,uid) and (not own or own["status"]=="withdrawn")):
            label="Исправить переданный результат" if own and own["status"]=="changes_requested" else "Передать результат"
            if due(s) and due(s)<pilot_today().isoformat():
                label+=" · срок прошел"
            actions.append((label,t["title"],"Открыть передачу",f'/shoots/{s["id"]}/deliverables'))
    return actions[:4]

def calendar_panel(db,uid):
    items=[]
    for s in db.execute("SELECT * FROM shoots WHERE (organizer=? OR recipient=?) AND status IN ('confirmed','completed')",(uid,uid)):
        peer=s["recipient"] if s["organizer"]==uid else s["organizer"]
        if com.blocked(db,uid,peer) or not due(s) or not plan(s,uid):
            continue
        own=row(db,s["id"],uid)
        status=own["status"] if own else "waiting"
        label=LABELS[status]
        if due(s)<pilot_today().isoformat() and status in ("waiting","changes_requested","withdrawn"):
            label+=" · срок прошел"
        items.append((due(s),s["id"],json.loads(s["terms"])["title"],label))
    if not items:
        return ""
    body="".join(f'<li>{esc(d)} · <a href="/shoots/{sid}/deliverables">{esc(title)}</a> · {esc(label)}</li>' for d,sid,title,label in sorted(items)[:30])
    return '<section class="pilot-panel"><h2>Сроки моей передачи материалов</h2><p>Это согласованные сроки по МСК, не автоматические напоминания или бронирования.</p><ul class="pilot-history">'+body+'</ul></section>'

class DeliveryViews:
    def delivery_summary(self,s):
        if s["status"] not in ("confirmed","completed"):
            return ""
        uid=self.user["id"]
        own=row(self.db,s["id"],uid)
        incoming=row(self.db,s["id"],s["recipient"] if uid==s["organizer"] else s["organizer"])
        return f'<section class="pilot-panel"><h2>Результаты и передача</h2><p>Моя передача: {esc(LABELS[own["status"] if own else "waiting"])}. Получение от другой стороны: {esc(LABELS[incoming["status"] if incoming else "waiting"])}.</p>'+ (f'<p>Срок: {esc(due(s))}</p>' if due(s) else '')+f'<a class="pilot-secondary" href="/shoots/{s["id"]}/deliverables">Открыть передачу результатов</a><p class="pilot-muted">Только два непосредственных участника; команда не видит частные ссылки и статусы.</p></section>'

    def delivery_get(self,path):
        match=re.fullmatch(r"/shoots/([0-9]{1,18})/deliverables",path)
        if not match:
            return False
        s=self.shoot(int(match[1]))
        if s["status"] not in ("confirmed","completed"):
            raise Problem(404,"Передача недоступна для этой съемки.")
        uid=self.user["id"]
        restricted=com.blocked(self.db,s["organizer"],s["recipient"])
        enabled=allowed(s) and not restricted
        body=f'<p><a class="pilot-secondary" href="/shoots/{s["id"]}">Вернуться к съемке</a> <span class="tag">Только участникам</span></p><section class="pilot-panel"><p>Здесь можно явно передать результат и отдельно отметить его получение. Эта отметка не подтверждает качество, оплату, права использования или факт проведения съемки. ВКадре не загружает файлы и не проверяет внешние ссылки.</p>'
        if not allowed(s):
            body+='<p>Отправка открывается после фактического согласованного времени окончания и отметки организатора о завершении съемки.</p>'
        if restricted:
            body+='<p>Новые передачи и ответы закрыты из-за блокировки. Можно отозвать ранее отправленную свою ссылку; внешнее хранилище управляется отдельно.</p>'
        body+='</section>'
        for sender in (uid,s["recipient"] if uid==s["organizer"] else s["organizer"]):
            mine=sender==uid
            r=row(self.db,s["id"],sender)
            status=r["status"] if r else "waiting"
            revision=r["revision"] if r else 0
            name=s["organizer_name"] if sender==s["organizer"] else s["recipient_name"]
            body+=f'<section class="pilot-panel pilot-delivery"><h2>{"Моя передача" if mine else "Передача от другой стороны"}</h2><p>{esc(name)} · <span class="tag">{esc(LABELS[status])}</span></p>'
            body+=f'<p class="pilot-text"><strong>Согласованный результат:</strong> {esc(plan(s,sender) or "Не указан")}</p>'
            if due(s):
                body+=f'<p>Срок: {esc(due(s))}'+(' · <strong>Срок прошел</strong>' if due(s)<pilot_today().isoformat() and status in ("waiting","withdrawn","changes_requested") else '')+'</p>'
            if r and status!="withdrawn":
                body+=f'<p class="pilot-text">{esc(r["note"])}</p>'
                if r["url"]:
                    if restricted and not mine:
                        body+='<p>Ссылка скрыта из-за блокировки.</p>'
                    else:
                        body+=f'<p><a class="pilot-secondary" href="{esc(r["url"])}" rel="noopener noreferrer" target="_blank">Открыть внешний альбом</a></p><p class="pilot-muted pilot-url">{esc(r["url"])} · содержимое не проверено; открывай только знакомые ссылки.</p>'
                if r["response_note"]:
                    body+=f'<p class="pilot-text"><strong>Ответ получателя:</strong> {esc(r["response_note"])}</p>'
            hidden=f'<input type="hidden" name="delivery_revision" value="{revision}"><input type="hidden" name="sender" value="{sender}">'
            target=f'/shoots/{s["id"]}/deliverables'
            if mine and enabled:
                fields=hidden+'<input type="hidden" name="action" value="submit">'+field("note","Что передаю",r["note"] if r and status!="withdrawn" else "",kind="textarea",required=True,limit=1000)+field("url","Ссылка HTTPS (по желанию)",r["url"] if r and status!="withdrawn" else "",kind="url",limit=2048)
                fields+='<p class="pilot-muted">Не вставляй пароли, закрытые токены или ссылки с параметрами доступа. Разрешение на просмотр настраивается тобой во внешнем сервисе. Новая версия отменяет прежнюю отметку получения.</p><label><input type="checkbox" name="confirm" value="1" required> Передаю этот текст и ссылку только второму участнику, имею на это разрешение</label>'
                body+=self.form(target,fields,"Передать новую версию" if r else "Передать результат")
            if mine and r and status!="withdrawn" and allowed(s):
                body+=self.form(target,hidden+'<input type="hidden" name="action" value="withdraw"><label><input type="checkbox" name="confirm" value="1" required> Отозвать ссылку и текст в ВКадре (не удаляет внешние файлы/копии)</label>',"Отозвать передачу")
            if not mine and enabled and status=="submitted":
                body+=self.form(target,hidden+'<input type="hidden" name="action" value="receive"><label><input type="checkbox" name="confirm" value="1" required> Получил указанный результат</label>',"Отметить получение")
                body+=self.form(target,hidden+'<input type="hidden" name="action" value="request_changes">'+field("response_note","Что необходимо исправить",kind="textarea",required=True,limit=1000),"Попросить исправить")
            events=self.db.execute("SELECT action,revision,created_at FROM delivery_events WHERE shoot_id=? AND sender=? ORDER BY id DESC LIMIT 50",(s["id"],sender)).fetchall()
            if events:
                body+='<details><summary>История версий</summary><ol class="pilot-history">'+"".join(f'<li>{esc(EVENTS[e["action"]])} · версия {e["revision"]}</li>' for e in events)+'</ol></details>'
            body+='</section>'
        self.page("Передача результатов",body)
        return True

    def delivery_post(self,path,f):
        match=re.fullmatch(r"/shoots/([0-9]{1,18})/deliverables",path)
        if not match:
            return False
        self.db.execute("BEGIN IMMEDIATE")
        s=self.shoot(int(match[1]))
        uid=self.user["id"]
        if not allowed(s):
            raise Problem(403,"Передача доступна после окончания и завершения съемки.")
        if f.get("sender") not in (str(s["organizer"]),str(s["recipient"])):
            raise Problem(404,"Передача не найдена.")
        sender=int(f["sender"])
        recipient=s["recipient"] if sender==s["organizer"] else s["organizer"]
        action=f.get("action","")
        restricted=com.blocked(self.db,sender,recipient)
        if restricted and action!="withdraw":
            raise Problem(403,"Новая передача и ответ недоступны из-за блокировки.")
        previous=row(self.db,s["id"],sender)
        if f.get("delivery_revision")!=str(previous["revision"] if previous else 0):
            raise Problem(409,"Передача уже изменилась. Открой актуальную версию.")
        rev=(previous["revision"] if previous else 0)+1
        now=int(time.time())
        if action in ("submit","withdraw"):
            if sender!=uid or f.get("confirm")!="1":
                raise Problem(403,"Только отправитель может явно передать или отозвать результат.")
            if action=="withdraw":
                if not previous or previous["status"]=="withdrawn":
                    raise Problem(409,"Нет активной передачи.")
                status,note,url="withdrawn","",""
            else:
                status="submitted"
                note=profiles.valid_text(f.get("note",""),"Результат",1000,True)
                url=valid_url(f.get("url",""))
            self.db.execute("""INSERT INTO shoot_deliveries(shoot_id,sender,note,url,response_note,status,revision,updated_at)
                VALUES(?,?,?,?,'',?,?,?) ON CONFLICT(shoot_id,sender) DO UPDATE SET note=excluded.note,url=excluded.url,
                response_note='',status=excluded.status,revision=excluded.revision,updated_at=excluded.updated_at""",
                (s["id"],sender,note,url,status,rev,now))
            peer=recipient
        elif action in ("receive","request_changes"):
            if uid!=recipient:
                raise Problem(403,"Только получатель может отметить получение или попросить исправить.")
            if not previous or previous["status"]!="submitted":
                raise Problem(409,"Нет новой передачи для ответа.")
            if action=="receive" and f.get("confirm")!="1":
                raise Problem(400,"Подтверди получение.")
            status="received" if action=="receive" else "changes_requested"
            response=profiles.valid_text(f.get("response_note",""),"Комментарий",1000,True) if action=="request_changes" else ""
            self.db.execute("UPDATE shoot_deliveries SET status=?,response_note=?,revision=?,updated_at=? WHERE shoot_id=? AND sender=?",(status,response,rev,now,s["id"],sender))
            peer=sender
        else:
            raise Problem(400,"Неизвестное действие.")
        self.db.execute("INSERT INTO delivery_events(shoot_id,sender,actor,action,revision,created_at) VALUES(?,?,?,?,?,?)",(s["id"],sender,uid,status,rev,now))
        if not restricted:
            com.notify(self.db,peer,uid,"delivery_status",EVENTS[status],path,now)
        self.db.commit()
        self.redirect(path)
        return True
