"""Authenticated communication and reporting routes."""
import re
import time
from server import communication as com, profiles
from server.common import Problem, esc, field, select

class CommunicationViews:
    def contact(self,pid):
        if pid==self.user["id"]:
            raise Problem(404,"Профиль не найден.")
        p=self.db.execute("SELECT id,name,role,city FROM users WHERE id=?",(pid,)).fetchone()
        if not p:
            raise Problem(404,"Профиль не найден.")
        return p

    def dialog(self,did):
        uid=self.user["id"]
        row=self.db.execute("""SELECT d.*,u.id peer_id,u.name peer_name FROM dialogs d
            JOIN users u ON u.id=CASE WHEN d.person_a=? THEN d.person_b ELSE d.person_a END
            WHERE d.id=? AND (d.person_a=? OR d.person_b=?)""",(uid,did,uid,uid)).fetchone()
        if not row:
            raise Problem(404,"Диалог не найден.")
        return row

    def communication_get(self,path):
        uid=self.user["id"]
        if path=="/dialogs":
            rows=self.db.execute("""SELECT d.*,u.id peer_id,u.name peer_name,
                (SELECT body FROM dialog_messages m WHERE m.dialog_id=d.id ORDER BY m.id DESC LIMIT 1) last_body
                FROM dialogs d JOIN users u ON u.id=CASE WHEN d.person_a=? THEN d.person_b ELSE d.person_a END
                WHERE d.person_a=? OR d.person_b=? ORDER BY d.updated_at DESC,d.id DESC""",(uid,uid,uid)).fetchall()
            cards=[]
            for row in rows:
                unread=self.db.execute("SELECT COUNT(*) FROM notifications WHERE recipient=? AND path=? AND read_at IS NULL",(uid,f'/dialogs/{row["id"]}')).fetchone()[0]
                cards.append(f'<article class="pilot-panel"><h2><a href="/dialogs/{row["id"]}">{esc(row["peer_name"])}</a></h2><p>{esc((row["last_body"] or "")[:120])}</p>'+ (f'<span class="tag">Новых: {unread}</span>' if unread else '')+'</article>')
            self.page("Сообщения",'<div class="pilot-list">'+("".join(cards) or '<p>Пока нет диалогов. Открой профиль специалиста и напиши ему.</p>')+'</div>')
            return True
        if match:=re.fullmatch(r"/people/([0-9]{1,18})/dialog",path):
            peer=self.contact(int(match[1]))
            a,b=sorted((uid,peer["id"]))
            existing=self.db.execute("SELECT id FROM dialogs WHERE person_a=? AND person_b=?",(a,b)).fetchone()
            if existing:
                self.redirect(f'/dialogs/{existing["id"]}')
            elif com.blocked(self.db,uid,peer["id"]):
                raise Problem(404,"Профиль недоступен.")
            else:
                self.page("Новое сообщение",f'<div class="pilot-panel"><h2>{esc(peer["name"])}</h2>'+self.form(path,field("body","Сообщение",kind="textarea",required=True,limit=2000),"Отправить сообщение")+'</div>')
            return True
        if match:=re.fullmatch(r"/dialogs/([0-9]{1,18})",path):
            d=self.dialog(int(match[1]))
            rows=self.db.execute("""SELECT m.*,u.name FROM dialog_messages m JOIN users u ON u.id=m.sender
                WHERE dialog_id=? ORDER BY m.id DESC LIMIT 100""",(d["id"],)).fetchall()
            bubbles=''.join(f'<div class="pilot-message'+(' pilot-own-message' if m["sender"]==uid else '')+f'"><strong>{esc(m["name"])}</strong><p>{esc(m["body"])}</p></div>' for m in reversed(rows))
            allowed=not com.blocked(self.db,uid,d["peer_id"])
            composer=self.form(f'/dialogs/{d["id"]}/message',field("body","Сообщение",kind="textarea",required=True,limit=2000),"Отправить сообщение") if allowed else "<p>Новые сообщения недоступны из-за блокировки. История сохранена.</p>"
            marks=self.form(f'/dialogs/{d["id"]}/read',"","Отметить прочитанным")
            report=f'<a class="pilot-secondary" href="/people/{d["peer_id"]}/report">Пожаловаться</a>'
            self.page(d["peer_name"],f'<div class="pilot-panel">{report}{marks}{bubbles or "<p>Пока нет сообщений.</p>"}{composer}</div>')
            return True
        if path=="/notifications":
            rows=self.db.execute("SELECT n.*,u.name actor_name FROM notifications n JOIN users u ON u.id=n.actor WHERE recipient=? ORDER BY id DESC LIMIT 100",(uid,)).fetchall()
            cards=''.join(f'<article class="pilot-panel"><span class="tag">{"Новое" if r["read_at"] is None else "Прочитано"}</span><p>{esc(r["actor_name"])} · {esc(r["label"])}</p><a class="pilot-secondary" href="{esc(r["path"])}">Открыть</a>'+ (self.form(f'/notifications/{r["id"]}/read',"","Отметить прочитанным") if r["read_at"] is None else "")+'</article>' for r in rows)
            self.page("Уведомления",self.form("/notifications/read-all","","Отметить все прочитанными")+'<div class="pilot-list">'+(cards or "<p>Пока нет уведомлений.</p>")+'</div>')
            return True
        if path=="/blocks":
            rows=self.db.execute("SELECT u.id,u.name FROM blocked_users b JOIN users u ON u.id=b.blocked WHERE b.blocker=? ORDER BY b.created_at DESC",(uid,)).fetchall()
            cards=''.join(f'<article class="pilot-panel"><h2>{esc(r["name"])}</h2><a class="pilot-secondary" href="/people/{r["id"]}/report">Пожаловаться</a>'+self.form(f'/people/{r["id"]}/unblock',"","Разблокировать")+'</article>' for r in rows)
            self.page("Заблокированные аккаунты",'<p>Блокировка скрывает профили друг от друга и прекращает новые сообщения и приглашения. Старые договоренности не удаляются.</p><div class="pilot-list">'+(cards or "<p>Пока нет заблокированных аккаунтов.</p>")+'</div>')
            return True
        if match:=re.fullmatch(r"/people/([0-9]{1,18})/report",path):
            peer=self.contact(int(match[1]))
            fields=select("reason","Причина",[(r,r) for r in com.REASONS])+field("description","Дополнительные детали",kind="textarea",limit=1000)
            self.page("Пожаловаться на профиль",f'<div class="pilot-panel"><p>Профиль: {esc(peer["name"])}</p><p>Жалоба сохраняется в закрытой очереди модератора, собеседнику не показывается.</p>'+self.form(path,fields,"Отправить жалобу")+'</div>')
            return True
        return False

    def communication_post(self,path,f):
        uid=self.user["id"]
        if match:=re.fullmatch(r"/people/([0-9]{1,18})/(dialog|block|unblock|report)",path):
            peer=self.contact(int(match[1]))
            pid=peer["id"]
            action=match[2]
            now=int(time.time())
            self.db.execute("BEGIN IMMEDIATE")
            if action=="block":
                if f.get("confirm")!="1":
                    raise Problem(400,"Подтверди блокировку.")
                self.db.execute("INSERT OR IGNORE INTO blocked_users VALUES (?,?,?)",(uid,pid,now))
                self.db.commit()
                self.redirect("/blocks")
                return True
            if action=="unblock":
                self.db.execute("DELETE FROM blocked_users WHERE blocker=? AND blocked=?",(uid,pid))
                self.db.commit()
                self.redirect("/blocks")
                return True
            if action=="report":
                reason=f.get("reason","")
                if reason not in com.REASONS:
                    raise Problem(400,"Выбери причину жалобы.")
                note=profiles.valid_text(f.get("description",""),"Комментарий",1000)
                if self.db.execute("SELECT 1 FROM reports WHERE reporter=? AND target=? AND status='open'",(uid,pid)).fetchone():
                    raise Problem(409,"Жалоба на этот профиль уже ожидает рассмотрения.")
                self.db.execute("INSERT INTO reports(reporter,target,reason,description,created_at) VALUES (?,?,?,?,?)",(uid,pid,reason,note,now))
                self.db.commit()
                self.page("Жалоба сохранена","<p>Она доступна модератору пилота в закрытой очереди. Никаких действий над другим профилем автоматически не выполнено.</p>")
                return True
            if com.blocked(self.db,uid,pid):
                raise Problem(403,"Новые сообщения недоступны.")
            a,b=sorted((uid,pid))
            self.db.execute("INSERT OR IGNORE INTO dialogs(person_a,person_b,updated_at) VALUES (?,?,?)",(a,b,now))
            did=self.db.execute("SELECT id FROM dialogs WHERE person_a=? AND person_b=?",(a,b)).fetchone()[0]
            self.write_dialog_message(did,pid,f.get("body",""),now)
            self.db.commit()
            self.redirect(f"/dialogs/{did}")
            return True
        if match:=re.fullmatch(r"/dialogs/([0-9]{1,18})/(message|read)",path):
            self.db.execute("BEGIN IMMEDIATE")
            d=self.dialog(int(match[1]))
            now=int(time.time())
            if match[2]=="message":
                if com.blocked(self.db,uid,d["peer_id"]):
                    raise Problem(403,"Новые сообщения недоступны.")
                self.write_dialog_message(d["id"],d["peer_id"],f.get("body",""),now)
            else:
                self.db.execute("UPDATE notifications SET read_at=? WHERE recipient=? AND path=? AND read_at IS NULL",(now,uid,f'/dialogs/{d["id"]}'))
            self.db.commit()
            self.redirect(f'/dialogs/{d["id"]}')
            return True
        if path=="/notifications/read-all" or (match:=re.fullmatch(r"/notifications/([0-9]{1,18})/read",path)):
            now=int(time.time())
            if path=="/notifications/read-all":
                self.db.execute("UPDATE notifications SET read_at=? WHERE recipient=? AND read_at IS NULL",(now,uid))
            else:
                nid=int(match[1])
                row=self.db.execute("SELECT 1 FROM notifications WHERE id=? AND recipient=?",(nid,uid)).fetchone()
                if not row:
                    raise Problem(404,"Уведомление не найдено.")
                self.db.execute("UPDATE notifications SET read_at=? WHERE id=? AND recipient=? AND read_at IS NULL",(now,nid,uid))
            self.db.commit()
            self.redirect("/notifications")
            return True
        return False

    def write_dialog_message(self,did,recipient,body,now):
        uid=self.user["id"]
        body=profiles.valid_text(body,"Сообщение",2000,True)
        count=self.db.execute("SELECT COUNT(*) FROM dialog_messages WHERE sender=? AND created_at>=?",(uid,now-60)).fetchone()[0]
        if count>=30:
            raise Problem(429,"Слишком много сообщений. Попробуй через минуту.")
        self.db.execute("INSERT INTO dialog_messages(dialog_id,sender,body,created_at) VALUES (?,?,?,?)",(did,uid,body,now))
        self.db.execute("UPDATE dialogs SET updated_at=? WHERE id=?",(now,did))
        com.notify(self.db,recipient,uid,"dialog_message","Новое сообщение",f"/dialogs/{did}",now)
