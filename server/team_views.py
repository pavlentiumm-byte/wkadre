"""Private creative-team pages and permission-checked mutations."""
import json
import re
import time
from server import communication as com, profiles, teams, project_plan
from server.common import Problem, ROLES, esc, field, select

class TeamViews:
    def team(self,tid):
        uid=self.user["id"]
        row=self.db.execute("""SELECT t.*,m.status member_status,u.name owner_name FROM teams t
           JOIN team_members m ON m.team_id=t.id AND m.person=?
           JOIN users u ON u.id=t.owner WHERE t.id=? AND m.status IN ('accepted','pending')""",(uid,tid)).fetchone()
        if not row:
            raise Problem(404,"Проект не найден.")
        return row

    def team_write_access(self,row):
        uid=self.user["id"]
        if row["member_status"]!="accepted" or row["status"]!="active" or teams.has_conflict(self.db,row["id"],uid):
            raise Problem(403,"Новые действия в проекте недоступны.")

    def team_get(self,path):
        uid=self.user["id"]
        if path=="/teams":
            rows=self.db.execute("""SELECT t.*,m.status member_status,u.name owner_name FROM teams t
                JOIN team_members m ON m.team_id=t.id JOIN users u ON u.id=t.owner
                WHERE m.person=? AND m.status IN ('pending','accepted') ORDER BY t.updated_at DESC,t.id DESC""",(uid,)).fetchall()
            cards=[]
            for row in rows:
                label="Приглашение" if row["member_status"]=="pending" else ("Архив" if row["status"]=="archived" else "Активный проект")
                cards.append(f'<article class="pilot-panel"><span class="tag">{esc(label)}</span><h2><a href="/teams/{row["id"]}">{esc(row["title"])}</a></h2><p>{esc(row["owner_name"])}</p><a class="pilot-secondary" href="/teams/{row["id"]}">Открыть</a></article>')
            self.page("Команды и проекты",'<a class="primary" href="/teams/new">Новый проект</a><div class="pilot-list">'+("".join(cards) or '<p>Пока нет проектов. Создай проект с идеей съемки или привяжи существующую договоренность.</p>')+'</div>')
            return True
        if path=="/teams/new":
            rows=self.db.execute("SELECT s.id,s.terms,s.status FROM shoots s WHERE s.organizer=? AND s.status IN ('pending','confirmed','completed') AND NOT EXISTS (SELECT 1 FROM teams t WHERE t.shoot_id=s.id) ORDER BY s.id DESC",(uid,)).fetchall()
            options=[("","Без привязки, идея проекта")]+[(r["id"],json.loads(r["terms"])["title"]) for r in rows]
            fields=field("title","Название проекта",required=True,limit=100)+field("brief","Общий бриф (будет доступен принятым участникам)",kind="textarea",limit=2000)+select("shoot","Привязать свою съемку",options)
            self.page("Новый проект",'<div class="pilot-panel"><p>Бриф общий для команды. Личные условия и переписка привязанной съемки остаются доступны только ее непосредственным участникам.</p>'+self.form("/teams/new",fields,"Создать проект")+'</div>')
            return True
        if match:=re.fullmatch(r"/teams/([0-9]{1,18})/tasks/([0-9]{1,18})/edit",path):
            tid,task_id=int(match[1]),int(match[2])
            row=self.team(tid)
            self.team_write_access(row)
            task=self.db.execute("SELECT * FROM team_tasks WHERE team_id=? AND id=?",(tid,task_id)).fetchone()
            if row["owner"]!=uid or not task or task["done"]:
                raise Problem(404,"Задача недоступна для редактирования.")
            members=self.db.execute("SELECT u.id,u.name FROM team_members m JOIN users u ON u.id=m.person WHERE m.team_id=? AND m.status='accepted'",(tid,)).fetchall()
            options=[("","Без исполнителя")]+[(m["id"],m["name"]) for m in members]
            fields=f'<input type="hidden" name="revision" value="{task["revision"]}">'+field("title","Название задачи",task["title"],required=True,limit=100)+field("notes","Описание",task["notes"],kind="textarea",limit=1000)+select("assignee","Исполнитель",options,task["assignee"] or "")+field("deadline","Срок (МСК)",task["deadline"],kind="date")+project_plan.stage_field(task["stage"])
            self.page("Редактировать задачу",'<div class="pilot-panel">'+self.form(path,fields)+'</div>')
            return True
        if match:=re.fullmatch(r"/teams/([0-9]{1,18})",path):
            row=self.team(int(match[1]))
            self.team_page(row)
            return True
        return False

    def team_page(self,t):
        uid=self.user["id"]
        tid=t["id"]
        owner=t["owner"]==uid
        if t["member_status"]=="pending":
            conflict=teams.has_conflict(self.db,tid,uid)
            actions=""
            if t["status"]=="active" and not conflict:
                actions+=self.form(f"/teams/{tid}/respond",'<input type="hidden" name="decision" value="accept">',"Принять приглашение")
            actions+=self.form(f"/teams/{tid}/respond",'<input type="hidden" name="decision" value="decline">',"Отклонить")
            self.page(t["title"],f'<div class="pilot-panel"><p>Тебя приглашает {esc(t["owner_name"])}.</p><p>Бриф, участники и материалы будут доступны после принятия приглашения.</p>{actions}</div>')
            return
        conflict=teams.has_conflict(self.db,tid,uid)
        writable=t["status"]=="active" and not conflict
        if conflict and not owner:
            self.page("Доступ к проекту приостановлен",'<div class="pilot-panel"><p>Из-за блокировки между участниками общение и материалы проекта временно недоступны. Можно покинуть команду.</p>'+self.form(f"/teams/{tid}/leave",'<label><input type="checkbox" name="confirm" required value="1"> Покинуть проект</label>',"Покинуть проект")+'</div>')
            return
        participants=self.db.execute("""SELECT m.*,u.name FROM team_members m JOIN users u ON u.id=m.person
             WHERE team_id=? ORDER BY CASE WHEN m.person=? THEN 0 ELSE 1 END,m.created_at""",(tid,t["owner"])).fetchall()
        active=[(r["person"],r["name"]) for r in participants if r["status"]=="accepted"]
        body=f'<div class="pilot-panel"><span class="tag">{"Активный проект" if t["status"]=="active" else "Архив"}</span><p class="pilot-text">{esc(t["brief"])}</p>'
        if t["shoot_id"]:
            shoot=self.db.execute("SELECT id FROM shoots WHERE id=? AND (organizer=? OR recipient=?)",(t["shoot_id"],uid,uid)).fetchone()
            if shoot:
                body+=f'<a class="pilot-secondary" href="/shoots/{shoot["id"]}">Связанная договоренность о съемке</a>'
        if conflict:
            body+='<p role="alert">Из-за блокировки новые действия приостановлены. Проверь состав участников.</p>'
        if owner:
            body+=f'<p><a class="pilot-secondary" href="/teams/{tid}/budget">Личная смета проекта</a></p>'
        if owner and writable:
            fields=f'<input type="hidden" name="revision" value="{t["revision"]}">'+field("title","Название",t["title"],required=True,limit=100)+field("brief","Общий бриф",t["brief"],kind="textarea",limit=2000)
            body+=self.form(f"/teams/{tid}/edit",fields,"Обновить бриф")
        if owner:
            state="archived" if t["status"]=="active" else "active"
            body+=self.form(f"/teams/{tid}/state",f'<input type="hidden" name="revision" value="{t["revision"]}"><input type="hidden" name="state" value="{state}">',"В архив" if state=="archived" else "Вернуть из архива")
        else:
            body+=self.form(f"/teams/{tid}/leave",'<label><input type="checkbox" name="confirm" required value="1"> Покинуть проект</label>',"Покинуть")
        body+='</div><div class="pilot-panel"><h2>Команда</h2>'
        for r in participants:
            if not owner and r["status"]!="accepted":
                continue
            body+=f'<article class="pilot-service"><p>{esc(r["name"])} · {esc(r["role"])} · {esc(teams.MEMBER_LABELS[r["status"]])}</p>'
            if owner and r["person"]!=uid and r["status"] in ("pending","accepted"):
                body+=self.form(f'/teams/{tid}/members/{r["person"]}/remove','<label><input type="checkbox" name="confirm" value="1" required> Убрать участника</label>',"Убрать")
            body+='</article>'
        if owner and writable:
            known={r["person"] for r in participants if r["status"] in ("pending","accepted")}
            people=self.db.execute("SELECT id,name,role FROM users WHERE id!=? ORDER BY name,id LIMIT 500",(uid,)).fetchall()
            candidates=[(p["id"],p["name"]+" · "+p["role"]) for p in people if p["id"] not in known and not any(com.blocked(self.db,p["id"],other) for other,_ in active)]
            if candidates:
                body+=self.form(f"/teams/{tid}/invite",select("person","Кого пригласить",candidates)+select("role","Роль в проекте",[(r,r) for r in ROLES]),"Пригласить")
        body+='</div>'
        tasks=self.db.execute("""SELECT t.*,u.name assignee_name FROM team_tasks t
           LEFT JOIN users u ON u.id=t.assignee WHERE team_id=? ORDER BY done,id""",(tid,)).fetchall()
        body+='<div class="pilot-panel" id="tasks"><h2>Задачи и этапы</h2><p>Этапы помогают спланировать подготовку, день съемки и передачу результата. Только принятые участники видят задачи; личные условия и смета отдельно.</p>'
        for stage,label in project_plan.STAGES.items():
            group=[task for task in tasks if task["stage"]==stage]
            if not group:
                continue
            done=sum(task["done"] for task in group)
            body+=f'<h3 class="pilot-task-stage">{esc(label)} · {done} из {len(group)}</h3>'
            for task in group:
                body+=f'<article class="pilot-service"><span class="tag">{esc(project_plan.task_label(task))}</span><h3>{esc(task["title"])}</h3><p>{esc(task["assignee_name"] or "Без исполнителя")} · {esc(task["deadline"] or "Без срока")}</p><p class="pilot-text">{esc(task["notes"])}</p>'
                if writable and owner and not task["done"]:
                    body+=f'<a class="pilot-secondary" href="/teams/{tid}/tasks/{task["id"]}/edit">Изменить задачу</a>'
                if writable and (owner or task["assignee"]==uid):
                    body+=self.form(f'/teams/{tid}/tasks/{task["id"]}/toggle',f'<input type="hidden" name="revision" value="{task["revision"]}">',"Вернуть в работу" if task["done"] else "Выполнено")
                body+='</article>'
        if writable:
            options=[("","Без исполнителя")]+active if owner else [(uid,self.user["name"])]
            fields=field("title","Новая задача",required=True,limit=100)+field("notes","Описание",kind="textarea",limit=1000)+select("assignee","Исполнитель",options)+field("deadline","Срок (МСК)",kind="date")+project_plan.stage_field()
            body+=self.form(f"/teams/{tid}/tasks",fields,"Добавить задачу")
        body+='</div><div class="pilot-panel"><h2>Референсы</h2>'
        references=self.db.execute("SELECT r.*,u.name FROM team_references r JOIN users u ON u.id=r.author WHERE team_id=? ORDER BY r.id DESC",(tid,)).fetchall()
        for ref in references:
            body+=f'<article class="pilot-service"><a href="{esc(ref["url"])}" target="_blank" rel="noopener noreferrer">{esc(ref["title"])}</a><p>{esc(ref["name"])}</p>'
            if writable and (owner or ref["author"]==uid):
                body+=self.form(f'/teams/{tid}/references/{ref["id"]}/delete','<label><input type="checkbox" name="confirm" value="1" required> Удалить ссылку</label>',"Удалить")
            body+='</article>'
        if writable:
            body+=self.form(f"/teams/{tid}/references",field("title","Название референса",required=True,limit=100)+field("url","HTTPS-ссылка",kind="url",required=True,limit=2048),"Добавить референс")
        body+='</div><div class="pilot-panel"><h2>Обсуждение</h2>'
        messages=self.db.execute("SELECT m.*,u.name FROM team_messages m JOIN users u ON u.id=m.author WHERE team_id=? ORDER BY m.id DESC LIMIT 100",(tid,)).fetchall()
        body+=''.join(f'<div class="pilot-message"><strong>{esc(m["name"])}</strong><p>{esc(m["body"])}</p></div>' for m in reversed(messages))
        if writable:
            body+=self.form(f"/teams/{tid}/message",field("body","Сообщение",kind="textarea",required=True,limit=2000),"Отправить сообщение")
        body+='</div>'
        self.page(t["title"],body)

    def team_post(self,path,f):
        uid=self.user["id"]
        now=int(time.time())
        if path=="/teams/new":
            title=profiles.valid_text(f.get("title",""),"Название",100,True)
            brief=profiles.valid_text(f.get("brief",""),"Бриф",2000)
            linked=profiles.optional_int(f.get("shoot",""),"Связанная съемка",1,999999999)
            self.db.execute("BEGIN IMMEDIATE")
            if linked is not None:
                shoot=self.db.execute("SELECT 1 FROM shoots WHERE id=? AND organizer=? AND status IN ('pending','confirmed','completed')",(linked,uid)).fetchone()
                if not shoot or self.db.execute("SELECT 1 FROM teams WHERE shoot_id=?",(linked,)).fetchone():
                    raise Problem(409,"Эта съемка недоступна для привязки.")
            if self.db.execute("SELECT COUNT(*) FROM teams WHERE owner=? AND status='active'",(uid,)).fetchone()[0]>=20:
                raise Problem(400,"До 20 активных проектов на аккаунт.")
            c=self.db.execute("INSERT INTO teams(owner,shoot_id,title,brief,status,created_at,updated_at) VALUES (?,?,?,?,'active',?,?)",(uid,linked,title,brief,now,now))
            tid=c.lastrowid
            self.db.execute("INSERT INTO team_members VALUES (?,?,?,'accepted',?,?)",(tid,uid,self.user["role"],now,now))
            self.db.commit()
            self.redirect(f"/teams/{tid}")
            return True
        match=re.fullmatch(r"/teams/([0-9]{1,18})/(edit|state|invite|respond|leave|message|tasks|references|members/[0-9]{1,18}/remove|tasks/[0-9]{1,18}/(?:toggle|edit)|references/[0-9]{1,18}/delete)",path)
        if not match:
            return False
        tid,action=int(match[1]),match[2]
        self.db.execute("BEGIN IMMEDIATE")
        row=self.team(tid)
        owner=row["owner"]==uid
        if action=="respond":
            if row["member_status"]!="pending":
                raise Problem(409,"Приглашение уже обработано.")
            decision=f.get("decision","")
            if decision not in ("accept","decline"):
                raise Problem(400,"Выбери действие.")
            if decision=="accept" and (row["status"]!="active" or teams.has_conflict(self.db,tid,uid)):
                raise Problem(403,"Приглашение недоступно.")
            state="accepted" if decision=="accept" else "declined"
            self.db.execute("UPDATE team_members SET status=?,updated_at=? WHERE team_id=? AND person=?",(state,now,tid,uid))
            com.notify(self.db,row["owner"],uid,"team_response","Приглашение в команду принято" if state=="accepted" else "Отказ от приглашения в команду",f"/teams/{tid}",now)
            self.db.commit()
            self.redirect(f"/teams/{tid}" if state=="accepted" else "/teams")
            return True
        if row["member_status"]!="accepted":
            raise Problem(403,"Сначала прими приглашение.")
        if action=="leave":
            if owner or f.get("confirm")!="1":
                raise Problem(400,"Подтверди выход. Организатор может архивировать проект.")
            self.db.execute("UPDATE team_members SET status='left',updated_at=? WHERE team_id=? AND person=?",(now,tid,uid))
            self.db.execute("UPDATE team_tasks SET assignee=NULL,revision=revision+1,updated_at=? WHERE team_id=? AND assignee=? AND done=0",(now,tid,uid))
            self.db.commit()
            self.redirect("/teams")
            return True
        if action.startswith("members/"):
            pid=int(action.split("/")[1])
            if not owner or pid==uid or f.get("confirm")!="1":
                raise Problem(403,"Действие недоступно.")
            c=self.db.execute("UPDATE team_members SET status='removed',updated_at=? WHERE team_id=? AND person=? AND status IN ('accepted','pending')",(now,tid,pid))
            if c.rowcount!=1:
                raise Problem(404,"Участник не найден.")
            self.db.execute("UPDATE team_tasks SET assignee=NULL,revision=revision+1,updated_at=? WHERE team_id=? AND assignee=? AND done=0",(now,tid,pid))
            self.db.commit()
            self.redirect(f"/teams/{tid}")
            return True
        if action=="state":
            state=f.get("state","")
            if not owner or f.get("revision")!=str(row["revision"]) or state not in ("active","archived") or state==row["status"]:
                raise Problem(409,"Статус проекта изменился или действие недоступно.")
            if state=="active" and self.db.execute("SELECT COUNT(*) FROM teams WHERE owner=? AND status='active'",(uid,)).fetchone()[0]>=20:
                raise Problem(409,"До 20 активных проектов на аккаунт.")
            self.db.execute("UPDATE teams SET status=?,revision=revision+1,updated_at=? WHERE id=?",(state,now,tid))
            self.db.commit()
            self.redirect(f"/teams/{tid}")
            return True
        self.team_write_access(row)
        if action=="edit":
            if not owner or f.get("revision")!=str(row["revision"]):
                raise Problem(409,"Бриф изменился или действие недоступно.")
            title=profiles.valid_text(f.get("title",""),"Название",100,True)
            brief=profiles.valid_text(f.get("brief",""),"Бриф",2000)
            self.db.execute("UPDATE teams SET title=?,brief=?,revision=revision+1,updated_at=? WHERE id=?",(title,brief,now,tid))
            teams.notify_team(self.db,tid,uid,"team_brief","Общий бриф изменен",now)
        elif action=="invite":
            if not owner:
                raise Problem(403,"Приглашать может организатор.")
            pid=profiles.optional_int(f.get("person",""),"Участник",1,999999999)
            role=f.get("role","")
            if not pid or pid==uid or role not in ROLES or not self.db.execute("SELECT 1 FROM users WHERE id=?",(pid,)).fetchone():
                raise Problem(400,"Некорректный участник.")
            active=teams.members(self.db,tid)
            pending=teams.members(self.db,tid,"pending")
            if pid in active or pid in pending or len(active)+len(pending)>=20 or any(com.blocked(self.db,pid,p) for p in active):
                raise Problem(409,"Участник уже приглашен, лимит достигнут или приглашение недоступно.")
            self.db.execute("""INSERT INTO team_members VALUES (?,?,?,'pending',?,?)
                ON CONFLICT(team_id,person) DO UPDATE SET role=excluded.role,status='pending',updated_at=excluded.updated_at""",(tid,pid,role,now,now))
            com.notify(self.db,pid,uid,"team_invite","Приглашение в творческую команду",f"/teams/{tid}",now)
        elif action=="tasks":
            title=profiles.valid_text(f.get("title",""),"Название задачи",100,True)
            notes=profiles.valid_text(f.get("notes",""),"Описание",1000)
            due=teams.valid_task_date(f.get("deadline",""))
            stage=project_plan.validate(f)
            assignee=profiles.optional_int(f.get("assignee",""),"Исполнитель",1,999999999)
            if (not owner and assignee!=uid) or (assignee is not None and assignee not in teams.members(self.db,tid)):
                raise Problem(403,"Назначение недоступно.")
            if self.db.execute("SELECT COUNT(*) FROM team_tasks WHERE team_id=?",(tid,)).fetchone()[0]>=100:
                raise Problem(400,"До 100 задач на проект.")
            self.db.execute("INSERT INTO team_tasks(team_id,author,assignee,title,notes,deadline,created_at,updated_at,stage) VALUES (?,?,?,?,?,?,?,?,?)",(tid,uid,assignee,title,notes,due,now,now,stage))
            if assignee:
                com.notify(self.db,assignee,uid,"team_task","Новая задача в проекте",f"/teams/{tid}",now)
        elif action.startswith("tasks/"):
            task_id=int(action.split("/")[1])
            task=self.db.execute("SELECT * FROM team_tasks WHERE id=? AND team_id=?",(task_id,tid)).fetchone()
            if not task or (not owner and task["assignee"]!=uid):
                raise Problem(404,"Задача не найдена.")
            if f.get("revision")!=str(task["revision"]):
                raise Problem(409,"Задача изменена. Обнови страницу.")
            if action.endswith("/edit"):
                if not owner or task["done"]:
                    raise Problem(403,"Редактировать можно только незавершенную задачу организатора.")
                title=profiles.valid_text(f.get("title",""),"Название задачи",100,True)
                notes=profiles.valid_text(f.get("notes",""),"Описание",1000)
                due=teams.valid_task_date(f.get("deadline",""))
                stage=project_plan.validate(dict(f,stage=f.get("stage",task["stage"])))
                assignee=profiles.optional_int(f.get("assignee",""),"Исполнитель",1,999999999)
                if assignee is not None and assignee not in teams.members(self.db,tid):
                    raise Problem(403,"Исполнитель не входит в команду.")
                self.db.execute("UPDATE team_tasks SET title=?,notes=?,deadline=?,assignee=?,stage=?,revision=revision+1,updated_at=? WHERE id=?",(title,notes,due,assignee,stage,now,task_id))
                if assignee:
                    com.notify(self.db,assignee,uid,"team_task","Задача обновлена",f"/teams/{tid}",now)
            else:
                self.db.execute("UPDATE team_tasks SET done=1-done,revision=revision+1,updated_at=? WHERE id=?",(now,task_id))
                if not owner:
                    com.notify(self.db,row["owner"],uid,"team_task_progress","Статус задачи изменен",f"/teams/{tid}",now)
        elif action=="references":
            title=profiles.valid_text(f.get("title",""),"Название",100,True)
            url=teams.valid_reference(f.get("url",""))
            if self.db.execute("SELECT COUNT(*) FROM team_references WHERE team_id=?",(tid,)).fetchone()[0]>=100:
                raise Problem(400,"До 100 референсов на проект.")
            if self.db.execute("SELECT 1 FROM team_references WHERE team_id=? AND url=?",(tid,url)).fetchone():
                raise Problem(409,"Этот референс уже добавлен.")
            self.db.execute("INSERT INTO team_references(team_id,author,title,url,created_at) VALUES (?,?,?,?,?)",(tid,uid,title,url,now))
        elif action.startswith("references/"):
            ref=int(action.split("/")[1])
            item=self.db.execute("SELECT author FROM team_references WHERE id=? AND team_id=?",(ref,tid)).fetchone()
            if not item or (not owner and item["author"]!=uid):
                raise Problem(404,"Ссылка не найдена.")
            if f.get("confirm")!="1":
                raise Problem(400,"Подтверди удаление.")
            self.db.execute("DELETE FROM team_references WHERE id=? AND team_id=?",(ref,tid))
        elif action=="message":
            body=profiles.valid_text(f.get("body",""),"Сообщение",2000,True)
            if self.db.execute("SELECT COUNT(*) FROM team_messages WHERE author=? AND created_at>=?",(uid,now-60)).fetchone()[0]>=30:
                raise Problem(429,"Слишком много сообщений. Попробуй через минуту.")
            self.db.execute("INSERT INTO team_messages(team_id,author,body,created_at) VALUES (?,?,?,?)",(tid,uid,body,now))
            teams.notify_team(self.db,tid,uid,"team_message","Новое сообщение в проекте",now)
        else:
            raise Problem(404,"Действие не найдено.")
        self.db.execute("UPDATE teams SET updated_at=? WHERE id=?",(now,tid))
        self.db.commit()
        self.redirect(f"/teams/{tid}")
        return True
